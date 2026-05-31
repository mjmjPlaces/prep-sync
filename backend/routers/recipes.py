import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.database.deps import get_session
from backend.models import Recipe, RecipeIngredient
from backend.schemas.recipe import RecipeListItem, RecipeOut, RecipeStatsResponse
from backend.services.recipe_stats import RecipeStatsError, fetch_recipe_stats

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/recipes", tags=["recipes"])


@router.get("", response_model=list[RecipeListItem])
async def list_recipes(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> list[RecipeListItem]:
    """재료 수는 서브쿼리 1회로 집계(selectinload N+1 방지)."""
    ingredient_count_sq = (
        select(func.count(RecipeIngredient.id))
        .where(RecipeIngredient.recipe_id == Recipe.id)
        .correlate(Recipe)
        .scalar_subquery()
    )
    try:
        result = await session.execute(
            select(Recipe, ingredient_count_sq.label("ingredient_count"))
            .order_by(Recipe.id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = result.all()
    except Exception:
        logger.exception("list_recipes failed limit=%s offset=%s", limit, offset)
        raise HTTPException(
            status_code=500,
            detail="Failed to list recipes",
        ) from None

    return [
        RecipeListItem(
            post_id=recipe.post_id,
            title=recipe.title,
            source_url=recipe.source_url,
            servings=recipe.servings,
            ingredient_count=int(count or 0),
        )
        for recipe, count in rows
    ]


@router.get("/stats", response_model=RecipeStatsResponse)
async def recipe_stats(
    session: AsyncSession = Depends(get_session),
) -> RecipeStatsResponse:
    """
    레시피·재료·마트 SKU 통계.

    단일 SQL(서브쿼리 + JOIN)로 집계하며 ORM 관계 순회(N+1)를 사용하지 않는다.
    가격 폴백 메타는 shopping_calculator.MART_FALLBACK_PRICE와 동기화된다.
    """
    try:
        return await fetch_recipe_stats(session)
    except RecipeStatsError as exc:
        logger.warning("recipe_stats unavailable: %s", exc)
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc
    except Exception:
        logger.exception("recipe_stats unexpected error")
        raise HTTPException(
            status_code=500,
            detail="Failed to load recipe statistics",
        ) from None


@router.get("/{post_id}", response_model=RecipeOut)
async def get_recipe(
    post_id: str,
    session: AsyncSession = Depends(get_session),
) -> RecipeOut:
    try:
        result = await session.execute(
            select(Recipe)
            .options(selectinload(Recipe.ingredients))
            .where(Recipe.post_id == post_id)
        )
        recipe = result.scalar_one_or_none()
    except Exception:
        logger.exception("get_recipe failed post_id=%s", post_id)
        raise HTTPException(
            status_code=500,
            detail="Failed to load recipe",
        ) from None

    if not recipe:
        raise HTTPException(status_code=404, detail="Recipe not found")

    return RecipeOut(
        post_id=recipe.post_id,
        source=recipe.source,
        source_url=recipe.source_url,
        source_title=recipe.source_title,
        title=recipe.title,
        servings=recipe.servings,
        parse_model=recipe.parse_model,
        ingredients=recipe.ingredients,
    )
