from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.database.deps import get_session
from backend.models import Recipe
from backend.schemas.shopping import ShoppingListRequest, ShoppingListResponse
from backend.services.shopping_calculator import generate_shopping_list
from backend.services.shopping_response import build_shopping_list_response

router = APIRouter(prefix="/shopping-list", tags=["shopping"])


def _recipe_to_calc_dict(recipe: Recipe) -> dict:
    return {
        "id": recipe.id,
        "post_id": recipe.post_id,
        "title": recipe.title,
        "ingredients": [
            {
                "name": ing.name,
                "ingredient_id": ing.ingredient_id,
                "amount_raw": ing.amount_raw,
                "amount": float(ing.amount) if ing.amount is not None else None,
                "unit": ing.unit,
            }
            for ing in recipe.ingredients
        ],
    }


@router.post("", response_model=ShoppingListResponse)
async def create_shopping_list(
    body: ShoppingListRequest,
    session: AsyncSession = Depends(get_session),
) -> ShoppingListResponse:
    """선택한 레시피들의 식재료를 합산해 장바구니·가예산을 반환한다."""
    unique_ids = list(dict.fromkeys(body.post_ids))

    result = await session.execute(
        select(Recipe)
        .options(selectinload(Recipe.ingredients))
        .where(Recipe.post_id.in_(unique_ids))
    )
    recipes = result.scalars().all()
    found_ids = {r.post_id for r in recipes}
    not_found = [pid for pid in unique_ids if pid not in found_ids]

    calc_input = [_recipe_to_calc_dict(r) for r in recipes]
    calc_result = generate_shopping_list(calc_input)

    return build_shopping_list_response(recipes, calc_result, not_found=not_found)


@router.get("/sample", response_model=ShoppingListResponse)
async def sample_shopping_list(
    count: int = Query(5, ge=1, le=10, description="무작위 레시피 개수"),
    session: AsyncSession = Depends(get_session),
) -> ShoppingListResponse:
    """DB에서 무작위 레시피를 뽑아 장바구니·가예산을 계산한다 (데모/테스트용)."""
    result = await session.execute(
        select(Recipe)
        .options(selectinload(Recipe.ingredients))
        .order_by(func.random())
        .limit(count)
    )
    recipes = result.scalars().all()

    calc_input = [_recipe_to_calc_dict(r) for r in recipes]
    calc_result = generate_shopping_list(calc_input)

    return build_shopping_list_response(recipes, calc_result)
