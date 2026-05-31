from pydantic import BaseModel, Field


class ShoppingListRequest(BaseModel):
    post_ids: list[str] = Field(
        ...,
        min_length=1,
        max_length=30,
        description="장바구니에 담을 레시피 post_id 목록",
    )


class ShoppingItemOut(BaseModel):
    name: str
    total_amount: float
    unit: str
    estimated_cost: int
    ingredient_id: str | None = None
    category: str | None = None
    product_id: str | None = None
    market_product_name: str | None = None
    package_qty: float | None = None
    package_unit: str | None = None
    buy_packages: int | None = None
    unit_price: int | None = None


class RecipeSummaryOut(BaseModel):
    post_id: str
    title: str
    servings: int | None = None
    ingredient_count: int


class PantryOptionalOut(BaseModel):
    name: str
    note: str = "집에 보통 있어요 · 없으면 추가"


class ShoppingListResponse(BaseModel):
    recipe_count: int
    recipes: list[RecipeSummaryOut]
    items_to_buy: list[ShoppingItemOut]
    pantry_items: list[str]
    optional_pantry: list[PantryOptionalOut] = Field(default_factory=list)
    estimated_total_budget: int
    not_found: list[str] = Field(
        default_factory=list,
        description="DB에 없는 post_id",
    )
