from pydantic import BaseModel, Field


class IngredientOut(BaseModel):
    name: str
    amount_raw: str
    amount: float | None = None
    unit: str | None = None

    model_config = {"from_attributes": True}


class RecipeOut(BaseModel):
    post_id: str
    source: str
    source_url: str | None = None
    source_title: str | None = None
    title: str
    servings: int | None = None
    parse_model: str | None = None
    ingredients: list[IngredientOut]

    model_config = {"from_attributes": True}


class RecipeListItem(BaseModel):
    post_id: str
    title: str
    source_url: str | None = None
    servings: int | None = None
    ingredient_count: int

    model_config = {"from_attributes": True}


class RecipeStatsResponse(BaseModel):
    """GET /recipes/stats — DB 집계 + shopping_calculator 가격 모델 메타."""

    recipe_count: int = Field(..., ge=0, description="레시피 총 건수")
    recipe_ingredient_rows: int = Field(
        ...,
        ge=0,
        description="recipe_ingredients 행 수",
    )
    avg_ingredients_per_recipe: float = Field(
        ...,
        ge=0,
        description="레시피당 평균 재료 행 수",
    )
    ingredient_master_count: int = Field(..., ge=0)
    linked_ingredient_rows: int = Field(
        ...,
        ge=0,
        description="ingredient_id가 채워진 재료 행",
    )
    unlinked_ingredient_rows: int = Field(
        ...,
        ge=0,
        description="ingredient_id가 NULL인 재료 행",
    )
    distinct_ingredient_ids_in_recipes: int = Field(
        ...,
        ge=0,
        description="레시피에 등장하는 고유 ingredient_id 수",
    )
    quantified_ingredient_rows: int = Field(
        ...,
        ge=0,
        description="amount·unit이 모두 있는 행",
    )
    unquantified_ingredient_rows: int = Field(
        ...,
        ge=0,
        description="수량 미정( NULL 또는 모호 표현) 행",
    )
    mart_product_count: int = Field(..., ge=0)
    mart_covered_ingredient_ids: int = Field(
        ...,
        ge=0,
        description="mart_products에 SKU가 있는 고유 ingredient_id (레시피 기준)",
    )
    mart_fallback_ingredient_ids: int = Field(
        ...,
        ge=0,
        description="레시피에 쓰이지만 mart SKU 없음 → 장보기 시 폴백 단가 적용",
    )
    mart_fallback_price_per_line: int = Field(
        ...,
        ge=0,
        description="shopping_calculator.MART_FALLBACK_PRICE와 동일",
    )
    estimated_mart_fallback_exposure: int = Field(
        ...,
        ge=0,
        description="mart_fallback_ingredient_ids × mart_fallback_price_per_line (1회 구매 가정)",
    )
