"""
IngredientMaster 1차 마이그레이션

기존 recipe_ingredients.name (DISTINCT) → 표준명·카테고리 정형화 → ingredient_master 적재
→ recipe_ingredients.ingredient_id 연결

사용법 (프로젝트 루트):
    python -m backend.scripts.migrate_ingredients_master
    python -m backend.scripts.migrate_ingredients_master --dry-run
    python -m backend.scripts.migrate_ingredients_master --no-llm
    python -m backend.scripts.migrate_ingredients_master --batch-size 20
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"
BATCH_SLEEP_SEC = 5
GEMINI_MODEL = "gemini-2.5-flash"

VALID_CATEGORIES = frozenset(
    {"육류", "채소류", "수산물", "양념/소스", "유제품", "곡류/가공품", "기타"}
)
VALID_STORAGE = frozenset({"냉장", "냉동", "실온"})

INGREDIENT_MIGRATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ingredients": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "raw_name": {"type": "string"},
                    "standard_name": {"type": "string"},
                    "category": {"type": "string"},
                    "storage_type": {"type": "string"},
                },
                "required": [
                    "raw_name",
                    "standard_name",
                    "category",
                    "storage_type",
                ],
            },
        }
    },
    "required": ["ingredients"],
}


class IngredientNormalized(BaseModel):
    raw_name: str
    standard_name: str
    category: str
    storage_type: str


class IngredientMigrationResponse(BaseModel):
    ingredients: list[IngredientNormalized]


def generate_ingredient_id(standard_name: str) -> str:
    clean = re.sub(r"\s+", "", standard_name.strip())
    clean = re.sub(r"[^\w가-힣]", "_", clean)
    return f"ING_{clean}"


def infer_category(standard_name: str) -> str:
    from backend.services.ingredient_cleanup import (
        is_optional_pantry_item,
        is_pantry_staple_powder,
    )
    from backend.services.ingredient_unit_policy import (
        is_dairy_drink,
        is_meat,
    )

    n = standard_name
    if is_optional_pantry_item(n) or is_pantry_staple_powder(n):
        return "양념/소스"
    if is_meat(n) or any(
        k in n for k in ("닭", "돼지", "소고기", "삼겹", "갈비", "햄", "베이컨", "오징어", "새우")
    ):
        if any(k in n for k in ("오징어", "새우", "고등어", "갈치", "명태", "연어", "참치")):
            return "수산물"
        return "육류"
    if is_dairy_drink(n) or any(k in n for k in ("우유", "치즈", "버터", "요거트", "크림")):
        return "유제품"
    if any(k in n for k in ("면", "떡", "밥", "쌀", "국수", "라면", "빵", "가루", "전분")):
        return "곡류/가공품"
    if any(
        k in n
        for k in ("양파", "파", "배추", "무", "당근", "감자", "호박", "상추", "깻잎", "버섯", "나물")
    ):
        return "채소류"
    return "기타"


def infer_storage(standard_name: str, category: str) -> str:
    if "냉동" in standard_name:
        return "냉동"
    if category in ("육류", "수산물", "유제품"):
        return "냉장"
    if category == "채소류" and any(k in standard_name for k in ("시금치", "콩나물", "두부")):
        return "냉장"
    return "실온"


def rule_normalize(raw_name: str) -> IngredientNormalized | None:
    from backend.services.ingredient_cleanup import sanitize_ingredient_name

    standard = sanitize_ingredient_name(raw_name)
    if not standard:
        return None
    category = infer_category(standard)
    if category not in VALID_CATEGORIES:
        category = "기타"
    storage = infer_storage(standard, category)
    if storage not in VALID_STORAGE:
        storage = "실온"
    return IngredientNormalized(
        raw_name=raw_name,
        standard_name=standard,
        category=category,
        storage_type=storage,
    )


def normalize_ingredients_batch_llm(raw_names: list[str]) -> list[IngredientNormalized]:
    import google.generativeai as genai

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY 또는 GOOGLE_API_KEY가 필요합니다.")

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(
        model_name=GEMINI_MODEL,
        generation_config=genai.GenerationConfig(
            response_mime_type="application/json",
            response_schema=INGREDIENT_MIGRATION_SCHEMA,
        ),
    )

    prompt = f"""
당신은 가성비 식단 가이드 서비스의 데이터 엔지니어입니다.
아래 원본 식재료 리스트 각 항목에 대해 raw_name(입력값과 동일), standard_name, category, storage_type을 반환하세요.

[category] 육류, 채소류, 수산물, 양념/소스, 유제품, 곡류/가공품, 기타 중 하나
[storage_type] 냉장, 냉동, 실온 중 하나

[통일 규칙]
- 통삼겹, 삼겹살 → 돼지삼겹살
- 다진마늘, 통마늘 → 마늘
- 통후추, 순후추 → 후추
- 고춧가루, 고춧 → 고춧가루

[원본 식재료]
{json.dumps(raw_names, ensure_ascii=False)}
"""
    response = model.generate_content(prompt)
    text = (response.text or "").strip()
    parsed = IngredientMigrationResponse.model_validate_json(text)
    return parsed.ingredients


def prepare_database_schema(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS ingredient_master (
            ingredient_id TEXT PRIMARY KEY,
            standard_name TEXT NOT NULL,
            category TEXT NOT NULL,
            storage_type TEXT NOT NULL,
            canonical_unit TEXT
        );
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_ingredient_master_standard_name
        ON ingredient_master (standard_name);
        """
    )
    cols = {
        row[1] for row in cursor.execute("PRAGMA table_info(recipe_ingredients)").fetchall()
    }
    if "ingredient_id" not in cols:
        cursor.execute(
            "ALTER TABLE recipe_ingredients ADD COLUMN ingredient_id TEXT;"
        )
        print("[SCHEMA] recipe_ingredients.ingredient_id 컬럼 추가")


def apply_items(
    cursor: sqlite3.Cursor,
    items: list[IngredientNormalized],
    *,
    dry_run: bool,
) -> int:
    applied = 0
    for item in items:
        if item.category not in VALID_CATEGORIES:
            item = item.model_copy(update={"category": "기타"})
        if item.storage_type not in VALID_STORAGE:
            item = item.model_copy(update={"storage_type": "실온"})

        ing_id = generate_ingredient_id(item.standard_name)
        if dry_run:
            applied += 1
            continue

        cursor.execute(
            """
            INSERT OR IGNORE INTO ingredient_master
            (ingredient_id, standard_name, category, storage_type)
            VALUES (?, ?, ?, ?);
            """,
            (ing_id, item.standard_name, item.category, item.storage_type),
        )
        cursor.execute(
            """
            UPDATE recipe_ingredients
            SET ingredient_id = ?
            WHERE name = ?;
            """,
            (ing_id, item.raw_name),
        )
        applied += 1
    return applied


def merge_batch_results(
    raw_names: list[str],
    llm_items: list[IngredientNormalized],
) -> list[IngredientNormalized]:
    by_raw = {i.raw_name: i for i in llm_items}
    out: list[IngredientNormalized] = []
    for raw in raw_names:
        if raw in by_raw:
            out.append(by_raw[raw])
            continue
        ruled = rule_normalize(raw)
        if ruled:
            out.append(ruled)
    return out


def run_migration(
    *,
    dry_run: bool = False,
    use_llm: bool = True,
    batch_size: int = 30,
    sleep_sec: float = BATCH_SLEEP_SEC,
) -> None:
    if not DB_PATH.exists():
        raise FileNotFoundError(f"DB 없음: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    prepare_database_schema(cursor)
    if not dry_run:
        conn.commit()

    cursor.execute(
        """
        SELECT DISTINCT name FROM recipe_ingredients
        WHERE name IS NOT NULL AND TRIM(name) != '';
        """
    )
    all_raw_names = [row[0] for row in cursor.fetchall()]
    print(f"[TARGET] 고유 식재료 {len(all_raw_names)}개")
    print(f"[MODE]   {'dry-run' if dry_run else 'apply'} | LLM={'on' if use_llm else 'off'}")

    total_applied = 0
    for i in range(0, len(all_raw_names), batch_size):
        batch = all_raw_names[i : i + batch_size]
        end = min(i + batch_size, len(all_raw_names))
        print(f"[BATCH]  {i + 1} ~ {end} / {len(all_raw_names)}")

        if use_llm:
            try:
                llm_items = normalize_ingredients_batch_llm(batch)
                items = merge_batch_results(batch, llm_items)
            except Exception as e:
                print(f"[WARN]   LLM 실패, 규칙 기반 폴백: {e}")
                items = [rule_normalize(r) for r in batch]
                items = [x for x in items if x]
        else:
            items = [rule_normalize(r) for r in batch]
            items = [x for x in items if x]

        n = apply_items(cursor, items, dry_run=dry_run)
        total_applied += n
        if not dry_run:
            conn.commit()
        print(f"[OK]     {n}건 처리")

        if use_llm and i + batch_size < len(all_raw_names):
            time.sleep(sleep_sec)

    if not dry_run:
        master_count = cursor.execute(
            "SELECT COUNT(*) FROM ingredient_master"
        ).fetchone()[0]
        linked = cursor.execute(
            "SELECT COUNT(*) FROM recipe_ingredients WHERE ingredient_id IS NOT NULL"
        ).fetchone()[0]
        total_rows = cursor.execute(
            "SELECT COUNT(*) FROM recipe_ingredients"
        ).fetchone()[0]
        print("=" * 60)
        print(f"[DONE]   ingredient_master {master_count}종")
        print(f"[LINK]   recipe_ingredients {linked}/{total_rows}행 연결")
        print("=" * 60)

    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="IngredientMaster 1차 마이그레이션")
    parser.add_argument("--dry-run", action="store_true", help="DB 변경 없이 시뮬레이션")
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="LLM 없이 cleanup 규칙만으로 마스터 생성",
    )
    parser.add_argument("--batch-size", type=int, default=30)
    parser.add_argument("--sleep", type=float, default=BATCH_SLEEP_SEC)
    args = parser.parse_args()

    run_migration(
        dry_run=args.dry_run,
        use_llm=not args.no_llm,
        batch_size=max(1, args.batch_size),
        sleep_sec=args.sleep,
    )


if __name__ == "__main__":
    main()
