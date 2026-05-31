from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from backend.schemas.shopping import PantryOptionalOut, ShoppingItemOut


class RecipeIngredientOut(BaseModel):
    """레시피 식재료 정보."""
    name: str = Field(description="식재료명")
    amount_raw: str = Field(description="원문 분량 (예: '1컵', '약간')")
    amount: float | None = Field(default=None, description="수치화된 양")
    unit: str | None = Field(default=None, description="단위 (g, ml, 개 등)")


class BudgetPlanRequest(BaseModel):
    """POST /meal-plan/budget 요청 본문."""

    target_budget: int = Field(
        default=70_000,  # 21끼 기준으로 증액
        ge=5_000,
        le=500_000,
        description="목표 예산 제한(원)",
    )
    total_meals: int = Field(
        default=21,  # 주간 식단 (7일 x 3끼)
        ge=1,
        le=30,
        description="구성할 총 끼니 수",
    )
    seed: int | None = Field(default=None, description="랜덤 시드 (재현용)")

    locked_recipe_ids: list[int] = Field(
        default_factory=list,
        description="반드시 포함할 레시피 ID (순서 유지)",
    )
    excluded_recipe_ids: list[int] = Field(
        default_factory=list,
        description="원천 배제할 레시피 ID",
    )
    excluded_keywords: list[str] = Field(
        default_factory=list,
        description="제목에 포함 시 제외할 키워드",
    )

    # 향후 공식 식품영양성분 DB 연동 예약 (현재 엔진 미사용)
    protein_score_per_g: float | None = Field(
        default=None,
        ge=0,
        le=500,
        description="(예약) 단백질 g당 가중치",
    )
    weekly_protein_target_g: float | None = Field(
        default=None,
        ge=0,
        le=5000,
        description="(예약) 주간 단백질 목표 g",
    )
    protein_bonus_enabled: bool | None = Field(
        default=None,
        description="(예약) 영양 보너스 활성화",
    )

    @field_validator("locked_recipe_ids", "excluded_recipe_ids", mode="before")
    @classmethod
    def _dedupe_ids(cls, value: list[int] | None) -> list[int]:
        if not value:
            return []
        return list(dict.fromkeys(int(v) for v in value))

    @field_validator("excluded_keywords", mode="before")
    @classmethod
    def _strip_keywords(cls, value: list[str] | None) -> list[str]:
        if not value:
            return []
        return [str(kw).strip() for kw in value if str(kw).strip()]


class ScoreBreakdown(BaseModel):
    """그리디 1 스텝의 점수 분해 (debug=true 시 반환)."""

    step: int = Field(description="끼니 순번 (1-indexed)")
    day: str = Field(description="요일 (월~일)")
    meal_type: str = Field(description="식사 시간대 (아침/점심/저녁)")
    recipe_id: int
    recipe_title: str
    recipe_type: str
    protein_cluster: str
    reuse_count: int = Field(description="재활용 재료 수")
    reuse_ratio: float = Field(description="재활용 비율 (0~1)")
    reuse_score: float = Field(description="reuse_ratio × reuse_weight")
    marginal_cost: int = Field(description="이 레시피 추가 시 증분 예산(원)")
    diversity_penalty: float = Field(description="다양성 패널티 점수")
    final_score: float = Field(description="최종 score = reuse_score - marginal_cost - diversity_penalty")
    budget_after: int = Field(description="선택 후 누적 예산(원)")
    reuse_detail: str = Field(description="재활용된 재료명 (예: 대파/양파/마늘)")
    candidates_evaluated: int = Field(description="후보 풀 크기")
    candidates_budget_ok: int = Field(description="예산 통과 후보 수")
    selection_reason: str = Field(description="선택 이유 요약")


class BudgetRecipeOut(BaseModel):
    id: int
    title: str
    post_id: str | None = None
    ingredient_count: int = 0
    recipe_type: str | None = None
    protein_cluster: str | None = None
    day: str | None = Field(default=None, description="요일 (월~일)")
    meal_type: str | None = Field(default=None, description="식사 시간대 (아침/점심/저녁)")
    prep_time_mins: int | None = Field(default=None, description="조리 시간(분)")
    is_spicy: bool | None = Field(default=None, description="매운지 여부")
    ingredients: list[RecipeIngredientOut] = Field(
        default_factory=list,
        description="레시피 식재료 목록",
    )
    estimated_protein_g: float | None = Field(
        default=None,
        description="(예약) 레시피 추정 단백질 g",
    )
    protein_coverage: float | None = Field(
        default=None,
        description="(예약) 영양 추정 재료 비율 (0~1)",
    )


class BudgetMealPlanResponse(BaseModel):
    target_budget: int
    total_budget: int
    selected_recipe_count: int
    total_meals_requested: int
    selected_recipes: list[BudgetRecipeOut]
    items_to_buy: list[ShoppingItemOut]
    pantry_items: list[str] = Field(default_factory=list)
    optional_pantry: list[PantryOptionalOut] = Field(default_factory=list)
    message: str = ""
    warnings: list[str] = Field(default_factory=list)
    soft_budget_cap: int | None = None
    soft_margin_applied: bool = False
    recipe_type_flow: list[str] = Field(default_factory=list)
    locked_recipe_ids_applied: list[int] = Field(default_factory=list)
    candidate_pool_size: int = 0
    debug_scores: list[ScoreBreakdown] | None = Field(
        default=None,
        description="?debug=true 시 각 끼니 선택 이유 (점수 분해)",
    )
    total_protein_g: float | None = Field(
        default=None,
        description="(예약) 선정 식단 추정 단백질 합(g)",
    )
    weekly_protein_target_g: float | None = Field(
        default=None,
        description="(예약) 주간 단백질 목표(g)",
    )
    protein_score_per_g: float | None = Field(
        default=None,
        description="(예약) 단백질 g당 가중치",
    )
