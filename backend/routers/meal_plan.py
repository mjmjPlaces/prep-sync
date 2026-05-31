"""주간 식단 생성 (전제: 수·목·금 점심 어른용, 매일 저녁 가족용)."""

from __future__ import annotations

import random
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.database.deps import get_session
from backend.models import Recipe
from backend.routers.shopping import _recipe_to_calc_dict
from backend.schemas.budget_plan import (
    BudgetMealPlanResponse,
    BudgetPlanRequest,
    BudgetRecipeOut,
    RecipeIngredientOut,
    ScoreBreakdown,
)
from backend.schemas.meal_plan import DayPlanOut, MealSlotOut, WeeklyMealPlanResponse
from backend.services.recommendation_engine import BudgetMealPlanner, plan_budget_meal
from backend.services.shopping_response import build_shopping_list_response
from backend.services.shopping_calculator import generate_shopping_list

router = APIRouter(prefix="/meal-plan", tags=["meal-plan"])

DAY_LABELS = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")
ADULT_LUNCH_DAY_INDEXES = frozenset({2, 3, 4})  # 수·목·금

# 가족(아이) 저녁에서 제외할 매운맛 키워드 (제목 기준)
FAMILY_AVOID_TITLE_KEYWORDS: tuple[str, ...] = (
    "매운",
    "매콤",
    "얼큰",
    "칼칼",
    "불닭",
    "마라",
    "핵매운",
    "캡사이",
    "불타",
    "떡볶이",
    "불족발",
    "마늘불고기",
    "고추장불",
    "청양고추",
    "청양",
    "불갈비",
    "짬뽕",
    "라볶이",
    "닭발",
    "낙지",
)

BREAKFAST_POOL: tuple[dict[str, str | list[str]], ...] = (
    {"name": "그릭 요거트 & 과일", "cook_time": "5분", "tags": ["아침", "밀프렙"]},
    {"name": "오트밀 바나나볼", "cook_time": "10분", "tags": ["아침", "밀프렙"]},
    {"name": "전자레인지 계란찜", "cook_time": "8분", "tags": ["아침", "간단"]},
    {"name": "토스트 & 스크램블 에그", "cook_time": "12분", "tags": ["아침", "밀프렙"]},
    {"name": "바나나 스무디", "cook_time": "5분", "tags": ["아침", "간단"]},
    {"name": "팬케이크 & 시럽", "cook_time": "20분", "tags": ["아침", "주말"]},
    {"name": "브런치 플레이트", "cook_time": "25분", "tags": ["아침", "주말"]},
)

SIMPLE_LUNCH_POOL: tuple[dict[str, str | list[str]], ...] = (
    {"name": "김치볶음밥", "cook_time": "15분", "tags": ["원팬", "점심"]},
    {"name": "들기름 막국수", "cook_time": "20분", "tags": ["점심", "15분"]},
    {"name": "냉모밀 & 만두", "cook_time": "15분", "tags": ["점심", "간편"]},
    {"name": "치킨 샐러드 랩", "cook_time": "15분", "tags": ["점심", "밀프렙"]},
)


def _estimate_cook_time(ingredient_count: int) -> str:
    minutes = min(60, max(15, ingredient_count * 2))
    return f"{minutes}분"


def _is_family_friendly_dinner(recipe: Recipe) -> bool:
    title = recipe.title.replace(" ", "")
    return not any(keyword in title for keyword in FAMILY_AVOID_TITLE_KEYWORDS)


def _pick_unique_recipes(pool: list[Recipe], count: int, used_ids: set[str]) -> list[Recipe]:
    picked: list[Recipe] = []
    for recipe in pool:
        if recipe.post_id in used_ids:
            continue
        picked.append(recipe)
        used_ids.add(recipe.post_id)
        if len(picked) >= count:
            break
    return picked


def _recipe_to_meal_slot(
    recipe: Recipe,
    slot: str,
    *,
    badge: str | None,
    tags: list[str],
) -> MealSlotOut:
    return MealSlotOut(
        slot=slot,
        name=recipe.title,
        post_id=recipe.post_id,
        source_url=recipe.source_url,
        cook_time=_estimate_cook_time(len(recipe.ingredients)),
        tags=tags,
        badge=badge,
    )


def _budget_plan_response(
    result: dict[str, object],
    *,
    total_meals_requested: int,
    debug: bool = False,
) -> BudgetMealPlanResponse:
    recipes_out = [
        BudgetRecipeOut(
            id=r["id"],
            title=r["title"],
            post_id=r.get("post_id"),
            ingredient_count=len(r.get("ingredients") or []),
            recipe_type=r.get("recipe_type"),
            protein_cluster=r.get("protein_cluster"),
            day=r.get("day"),
            meal_type=r.get("meal_type"),
            prep_time_mins=r.get("prep_time_mins"),
            is_spicy=r.get("is_spicy"),
            ingredients=[
                RecipeIngredientOut(
                    name=ing.get("name", ""),
                    amount_raw=ing.get("amount_raw", ""),
                    amount=ing.get("amount"),
                    unit=ing.get("unit"),
                )
                for ing in (r.get("ingredients") or [])
            ],
        )
        for r in result.get("selected_recipes") or []
    ]

    raw_debug = result.get("debug_scores")
    debug_scores_out: list[ScoreBreakdown] | None = None
    if debug and raw_debug:
        debug_scores_out = [ScoreBreakdown(**d) for d in raw_debug]

    return BudgetMealPlanResponse(
        target_budget=result.get("target_budget", 70_000),  # 21끼 기준 증액
        total_budget=result.get("total_budget", 0),
        selected_recipe_count=result.get("selected_recipe_count", 0),
        total_meals_requested=total_meals_requested,
        selected_recipes=recipes_out,
        items_to_buy=result.get("shopping_list") or [],
        pantry_items=result.get("pantry_items") or [],
        optional_pantry=result.get("optional_pantry") or [],
        message=result.get("message", ""),
        warnings=result.get("warnings") or [],
        soft_budget_cap=result.get("soft_budget_cap"),
        soft_margin_applied=bool(result.get("soft_margin_applied")),
        recipe_type_flow=list(result.get("recipe_type_flow") or []),
        locked_recipe_ids_applied=list(result.get("locked_recipe_ids_applied") or []),
        candidate_pool_size=int(result.get("candidate_pool_size") or 0),
        debug_scores=debug_scores_out,
    )


@router.post("/budget", response_model=BudgetMealPlanResponse)
async def create_budget_meal_plan(
    body: BudgetPlanRequest,
    debug: bool = Query(False, description="true 시 각 끼니 선택 점수 분해(debug_scores) 반환"),
) -> BudgetMealPlanResponse:
    """
    예산 역추적 식단 추천 (Lock / Exclude 지원).

    - ``locked_recipe_ids``: 장바구니 기선점으로 먼저 편성
    - ``excluded_recipe_ids`` / ``excluded_keywords``: 후보군 선행 제거
    - ``?debug=true``: 각 끼니 선택 이유(점수 분해)를 ``debug_scores`` 필드에 포함
    """
    result = plan_budget_meal(body, debug=debug)
    return _budget_plan_response(result, total_meals_requested=body.total_meals, debug=debug)


@router.get("/budget", response_model=BudgetMealPlanResponse)
async def generate_budget_meal_plan_get(
    target_budget: int = Query(70_000, ge=5_000, le=500_000),  # 21끼 기준 증액
    total_meals: int = Query(21, ge=1, le=30),  # 21끼 고정 권장
    seed: int | None = Query(None),
    debug: bool = Query(False, description="true 시 각 끼니 선택 점수 분해(debug_scores) 반환"),
) -> BudgetMealPlanResponse:
    """GET 호환 (Lock/Exclude 없음). POST /budget 권장."""
    body = BudgetPlanRequest(
        target_budget=target_budget,
        total_meals=total_meals,
        seed=seed,
    )
    result = plan_budget_meal(body, debug=debug)
    return _budget_plan_response(result, total_meals_requested=total_meals, debug=debug)


@router.get("/weekly", response_model=WeeklyMealPlanResponse)
async def generate_weekly_meal_plan(
    session: AsyncSession = Depends(get_session),
) -> WeeklyMealPlanResponse:
    """
  - 매일 저녁: DB 레시피 1개 (가족용)
  - 수·목·금 점심: DB 레시피 1개 (어른용)
  - 그 외 점심·아침: 가벼운 고정 메뉴 풀에서 랜덤
  - 선정된 DB 레시피로 장보기·가예산 산출
    """
    result = await session.execute(
        select(Recipe)
        .options(selectinload(Recipe.ingredients))
        .order_by(func.random())
        .limit(80)
    )
    pool = list(result.scalars().all())
    if len(pool) < 10:
        raise HTTPException(
            status_code=503,
            detail="레시피 DB에 데이터가 부족합니다. seed_blog_recipes를 먼저 실행하세요.",
        )

    family_pool = [r for r in pool if _is_family_friendly_dinner(r)]
    if len(family_pool) < 7:
        family_pool = pool

    used_ids: set[str] = set()
    dinners = _pick_unique_recipes(family_pool, 7, used_ids)
    adult_lunches = _pick_unique_recipes(pool, 3, used_ids)

    breakfasts = random.sample(list(BREAKFAST_POOL), 7)
    simple_lunches = random.sample(list(SIMPLE_LUNCH_POOL), 4)

    days: list[DayPlanOut] = []
    lunch_simple_idx = 0
    adult_lunch_idx = 0

    for day_i, day_label in enumerate(DAY_LABELS):
        bf = breakfasts[day_i]
        meals: list[MealSlotOut] = [
            MealSlotOut(
                slot="아침",
                name=str(bf["name"]),
                cook_time=str(bf["cook_time"]),
                tags=list(bf["tags"]),
            )
        ]

        if day_i in ADULT_LUNCH_DAY_INDEXES:
            recipe = adult_lunches[adult_lunch_idx]
            adult_lunch_idx += 1
            meals.append(
                _recipe_to_meal_slot(
                    recipe,
                    "점심",
                    badge="점심(어른용)",
                    tags=["원팬", "건강", "고단백"],
                )
            )
        else:
            sl = simple_lunches[lunch_simple_idx]
            lunch_simple_idx += 1
            meals.append(
                MealSlotOut(
                    slot="점심",
                    name=str(sl["name"]),
                    cook_time=str(sl["cook_time"]),
                    tags=list(sl["tags"]),
                )
            )

        dinner = dinners[day_i]
        meals.append(
            _recipe_to_meal_slot(
                dinner,
                "저녁",
                badge="저녁(가족용)",
                tags=["가족", "메인"],
            )
        )

        days.append(DayPlanOut(label=day_label, meals=meals))

    db_recipes = dinners + adult_lunches
    calc_input = [_recipe_to_calc_dict(r) for r in db_recipes]
    calc_result = generate_shopping_list(calc_input)

    now = datetime.now()
    week_label = f"{now.month}월 {now.isocalendar()[1]}주차"

    shopping = build_shopping_list_response(db_recipes, calc_result)

    return WeeklyMealPlanResponse(week_label=week_label, days=days, shopping=shopping)
