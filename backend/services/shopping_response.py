"""장바구니 API 응답 조립."""

from __future__ import annotations

from typing import Any

from backend.models import Recipe
from backend.schemas.shopping import (
    PantryOptionalOut,
    RecipeSummaryOut,
    ShoppingItemOut,
    ShoppingListResponse,
)


def build_shopping_list_response(
    recipes: list[Recipe],
    calc_result: dict[str, Any],
    *,
    not_found: list[str] | None = None,
) -> ShoppingListResponse:
    return ShoppingListResponse(
        recipe_count=len(recipes),
        recipes=[
            RecipeSummaryOut(
                post_id=r.post_id,
                title=r.title,
                servings=r.servings,
                ingredient_count=len(r.ingredients),
            )
            for r in recipes
        ],
        items_to_buy=[ShoppingItemOut(**item) for item in calc_result["items_to_buy"]],
        pantry_items=calc_result["pantry_items"],
        optional_pantry=[
            PantryOptionalOut(**item) for item in calc_result.get("optional_pantry", [])
        ],
        estimated_total_budget=calc_result["estimated_total_budget"],
        not_found=not_found or [],
    )
