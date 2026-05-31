#!/usr/bin/env python3
"""
레시피 메타데이터 자동 태깅 스크립트

Gemini API를 사용하여 레시피의 특성을 분류:
- meal_time: '아침', '점심', '저녁', '무관'
- is_spicy: 매운지 여부 (Boolean)
- prep_time_mins: 예상 조리 시간 (분)

Usage:
    python scripts/tag_recipes_meta.py --limit 50
    python scripts/tag_recipes_meta.py --dry-run --limit 10
"""

import argparse
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import google.generativeai as genai
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import selectinload

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.database.connection import async_session_factory
from backend.models.recipe import Recipe, RecipeIngredient

# Load environment variables
load_dotenv(PROJECT_ROOT / ".env")

# Configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
MODEL_NAME = "gemini-2.5-flash"
BATCH_SLEEP_SEC = 13.0  # 5 RPM = 13초 간격


# ========== Pydantic 스키마 ==========
class RecipeMetadata(BaseModel):
    """Gemini가 반환할 레시피 메타데이터 구조"""
    meal_time: str = Field(
        description="식사 시간대: '아침', '점심', '저녁', '무관' 중 하나"
    )
    is_spicy: bool = Field(
        description="매운 식재료(고춧가루, 청양고추, 마라 등) 포함 여부"
    )
    prep_time_mins: int = Field(
        description="예상 조리 시간(분 단위, 5~180 범위)"
    )


class BatchRecipeMetadata(BaseModel):
    """배치 응답 래퍼"""
    results: list[RecipeMetadata]


# ========== Gemini API 설정 ==========
def setup_gemini() -> genai.GenerativeModel:
    """Gemini 모델 초기화"""
    if not GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY not found in .env")
    
    genai.configure(api_key=GEMINI_API_KEY)
    
    return genai.GenerativeModel(
        model_name=MODEL_NAME,
        generation_config={
            "temperature": 0.2,
            "response_mime_type": "application/json",
            "response_schema": BatchRecipeMetadata,
        },
    )


# ========== 프롬프트 생성 ==========
def build_classification_prompt(recipes: list[dict[str, Any]]) -> str:
    """
    레시피 배치를 Gemini에 전달할 프롬프트 생성
    
    Args:
        recipes: 레시피 정보 리스트 (id, title, ingredients)
    
    Returns:
        분류 요청 프롬프트
    """
    recipe_texts = []
    for r in recipes:
        ing_text = ", ".join(r["ingredients"]) if r["ingredients"] else "(재료 정보 없음)"
        recipe_texts.append(f"- [{r['id']}] {r['title']} (재료: {ing_text})")
    
    recipes_block = "\n".join(recipe_texts)
    
    prompt = f"""다음 한식 레시피들을 분석하여 각각의 메타데이터를 JSON 배열로 반환하세요.

# 분류 기준

## meal_time (식사 시간대)
- '아침': 소화가 잘되고 조리가 10분 내외로 매우 짧은 메뉴
  예) 계란국, 누룽지, 토스트, 미역국, 죽, 샐러드
- '점심': 15분 내외로 조리가 간편한 한 그릇 요리나 면류
  예) 볶음밥, 덮밥, 라면, 국수, 비빔밥, 김밥
- '저녁': 고기/생선 등 메인 요리 중심, 20분 이상 소요
  예) 불고기, 제육볶음, 찌개류, 생선구이, 탕류
- '무관': 시간대 구분이 애매하거나 간식/반찬류
  예) 잡채, 전, 장아찌, 나물 반찬

## is_spicy (매운 정도)
- true: 고춧가루, 청양고추, 마라, 고추장(매운맛), 칠리 등 매운 식재료가 포함
  → 어린이가 먹기 어려운 수준
- false: 매운 식재료가 없거나 극소량(예: 국간장용 고춧가루 약간)

## prep_time_mins (조리 시간)
- 재료 손질 + 조리 시간의 합리적 추정 (5~180분)
- 예시:
  - 계란국: 10분
  - 김치찌개: 25분
  - 불고기: 35분 (재료 손질 + 볶기)
  - 갈비찜: 120분 (압력솥 기준)

# 입력 레시피
{recipes_block}

# 출력 형식
각 레시피에 대해 순서대로 분류한 결과를 JSON 배열로 반환하세요.
"""
    
    return prompt


# ========== DB 조회 및 업데이트 ==========
async def load_recipes_to_tag(limit: int | None = None) -> list[dict[str, Any]]:
    """
    아직 태깅되지 않은 레시피 조회
    
    Args:
        limit: 최대 조회 개수
    
    Returns:
        레시피 정보 리스트 (id, title, ingredients)
    """
    async with async_session_factory() as session:
        stmt = (
            select(Recipe)
            .where(Recipe.meal_time.is_(None))  # 아직 태깅되지 않은 것만
            .options(selectinload(Recipe.ingredients))
            .order_by(Recipe.id)
        )
        
        if limit:
            stmt = stmt.limit(limit)
        
        result = await session.execute(stmt)
        recipes = result.scalars().all()
        
        # 필요한 정보만 추출
        recipe_list = []
        for r in recipes:
            ingredient_names = [ing.name for ing in r.ingredients]
            recipe_list.append({
                "id": r.id,
                "title": r.title,
                "ingredients": ingredient_names,
            })
        
        return recipe_list


async def update_recipe_metadata(
    recipe_id: int,
    meal_time: str,
    is_spicy: bool,
    prep_time_mins: int,
) -> None:
    """
    레시피 메타데이터 업데이트
    
    Args:
        recipe_id: 레시피 ID
        meal_time: 식사 시간대
        is_spicy: 매운지 여부
        prep_time_mins: 조리 시간
    """
    async with async_session_factory() as session:
        stmt = (
            update(Recipe)
            .where(Recipe.id == recipe_id)
            .values(
                meal_time=meal_time,
                is_spicy=is_spicy,
                prep_time_mins=prep_time_mins,
                updated_at=datetime.now(timezone.utc),
            )
        )
        await session.execute(stmt)
        await session.commit()


# ========== Gemini 호출 ==========
def classify_recipes_batch(
    model: genai.GenerativeModel,
    recipes: list[dict[str, Any]],
    max_retries: int = 3,
) -> list[RecipeMetadata] | None:
    """
    Gemini API를 사용하여 레시피 배치 분류
    
    Args:
        model: Gemini 모델 인스턴스
        recipes: 레시피 리스트
        max_retries: 최대 재시도 횟수
    
    Returns:
        분류 결과 리스트 (실패 시 None)
    """
    prompt = build_classification_prompt(recipes)
    
    for attempt in range(1, max_retries + 1):
        try:
            print(f"[GEMINI] Calling API for {len(recipes)} recipes (attempt {attempt}/{max_retries})...")
            response = model.generate_content(prompt)
            
            # JSON 파싱
            batch_result = BatchRecipeMetadata.model_validate_json(response.text)
            
            # 결과 개수 검증
            if len(batch_result.results) != len(recipes):
                print(f"[WARN] Expected {len(recipes)} results, got {len(batch_result.results)}")
            
            return batch_result.results
        
        except Exception as e:
            print(f"[ERROR] API call failed (attempt {attempt}/{max_retries}): {e}")
            
            if attempt < max_retries:
                wait_time = 2 ** attempt  # exponential backoff
                print(f"[RETRY] Waiting {wait_time}s before retry...")
                time.sleep(wait_time)
            else:
                print(f"[FAIL] Max retries reached for batch")
                return None
    
    return None


# ========== 메인 로직 ==========
async def tag_all_recipes(
    limit: int | None = None,
    dry_run: bool = False,
    batch_size: int = 10,
) -> None:
    """
    레시피 자동 태깅 메인 함수
    
    Args:
        limit: 최대 처리 개수
        dry_run: True면 DB 업데이트 생략
        batch_size: 한 번에 처리할 레시피 개수
    """
    print(f"[START] Loading recipes to tag (limit={limit})...")
    recipes = await load_recipes_to_tag(limit=limit)
    
    if not recipes:
        print("[INFO] No recipes to tag. All done!")
        return
    
    print(f"[INFO] Found {len(recipes)} recipes to tag")
    
    model = setup_gemini()
    
    total_tagged = 0
    total_failed = 0
    
    # 배치 단위로 처리
    for i in range(0, len(recipes), batch_size):
        batch = recipes[i : i + batch_size]
        batch_num = (i // batch_size) + 1
        total_batches = (len(recipes) + batch_size - 1) // batch_size
        
        print(f"\n[BATCH {batch_num}/{total_batches}] Processing {len(batch)} recipes...")
        
        # Gemini API 호출
        results = classify_recipes_batch(model, batch)
        
        if results is None:
            print(f"[SKIP] Batch {batch_num} failed, skipping...")
            total_failed += len(batch)
            continue
        
        # DB 업데이트
        for recipe, metadata in zip(batch, results):
            print(f"  [{recipe['id']}] {recipe['title'][:40]}")
            print(f"    -> meal_time={metadata.meal_time}, is_spicy={metadata.is_spicy}, prep_time={metadata.prep_time_mins}min")
            
            if not dry_run:
                await update_recipe_metadata(
                    recipe_id=recipe["id"],
                    meal_time=metadata.meal_time,
                    is_spicy=metadata.is_spicy,
                    prep_time_mins=metadata.prep_time_mins,
                )
            
            total_tagged += 1
        
        # Rate limit 대응
        if i + batch_size < len(recipes):
            print(f"[SLEEP] Waiting {BATCH_SLEEP_SEC}s for rate limit...")
            time.sleep(BATCH_SLEEP_SEC)
    
    # 최종 요약
    print("\n" + "=" * 60)
    print("[SUMMARY]")
    print(f"  Total recipes: {len(recipes)}")
    print(f"  Tagged: {total_tagged}")
    print(f"  Failed: {total_failed}")
    if dry_run:
        print("  (DRY RUN - no DB updates)")
    print("=" * 60)


# ========== CLI ==========
def main():
    parser = argparse.ArgumentParser(
        description="레시피 메타데이터 자동 태깅 (Gemini API)"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="최대 처리 개수 (기본: 전체)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="DB 업데이트 없이 결과만 출력",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="한 번에 처리할 레시피 개수 (기본: 10)",
    )
    
    args = parser.parse_args()
    
    # 비동기 실행
    import asyncio
    asyncio.run(tag_all_recipes(
        limit=args.limit,
        dry_run=args.dry_run,
        batch_size=args.batch_size,
    ))


if __name__ == "__main__":
    main()
