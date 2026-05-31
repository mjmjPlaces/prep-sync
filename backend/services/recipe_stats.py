"""
레시피·재료·마트 SKU 통계 — SQLite JOIN 단일 쿼리.

shopping_calculator._pricing_with_mart_product / ShoppingItemOut 키와 호환되는
가격 메타(mart_fallback_price_per_line)를 노출한다.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.schemas.recipe import RecipeStatsResponse
from backend.services.shopping_calculator import MART_FALLBACK_PRICE

logger = logging.getLogger(__name__)


class RecipeStatsError(RuntimeError):
    """통계 집계 실패."""


# 모호 수량 키워드 — shopping_calculator.VAGUE_AMOUNT_KEYWORDS와 동기화
_VAGUE_SQL = """
    ri.amount_raw LIKE '%약간%'
    OR ri.amount_raw LIKE '%적당%'
    OR ri.amount_raw LIKE '%조금%'
    OR ri.amount_raw LIKE '%넉넉%'
    OR ri.amount_raw LIKE '%톡톡%'
    OR ri.amount_raw LIKE '%취향%'
    OR ri.amount_raw LIKE '%한 줌%'
    OR ri.amount_raw LIKE '%조금씩%'
    OR ri.amount_raw LIKE '%적량%'
"""

# 단일 라운드트립: 서브쿼리 + LEFT JOIN (N+1 없음)
_STATS_SQL = text(
    f"""
    SELECT
        (SELECT COUNT(*) FROM recipes) AS recipe_count,
        (SELECT COUNT(*) FROM recipe_ingredients) AS recipe_ingredient_rows,
        (SELECT COUNT(*) FROM ingredient_master) AS ingredient_master_count,
        (SELECT COUNT(*) FROM mart_products) AS mart_product_count,
        (
            SELECT COUNT(*)
            FROM recipe_ingredients ri
            WHERE ri.ingredient_id IS NOT NULL
        ) AS linked_ingredient_rows,
        (
            SELECT COUNT(*)
            FROM recipe_ingredients ri
            WHERE ri.ingredient_id IS NULL
        ) AS unlinked_ingredient_rows,
        (
            SELECT COUNT(DISTINCT ri.ingredient_id)
            FROM recipe_ingredients ri
            WHERE ri.ingredient_id IS NOT NULL
        ) AS distinct_ingredient_ids_in_recipes,
        (
            SELECT COUNT(*)
            FROM recipe_ingredients ri
            WHERE ri.amount IS NOT NULL
              AND ri.unit IS NOT NULL
              AND TRIM(COALESCE(ri.unit, '')) != ''
              AND NOT ({_VAGUE_SQL})
        ) AS quantified_ingredient_rows,
        (
            SELECT COUNT(*)
            FROM recipe_ingredients ri
            WHERE ri.amount IS NULL
               OR ri.unit IS NULL
               OR TRIM(COALESCE(ri.unit, '')) = ''
               OR ({_VAGUE_SQL})
        ) AS unquantified_ingredient_rows,
        (
            SELECT COUNT(DISTINCT ri.ingredient_id)
            FROM recipe_ingredients ri
            INNER JOIN mart_products mp
                ON ri.ingredient_id = mp.ingredient_id
            WHERE ri.ingredient_id IS NOT NULL
        ) AS mart_covered_ingredient_ids,
        (
            SELECT COUNT(DISTINCT ri.ingredient_id)
            FROM recipe_ingredients ri
            LEFT JOIN mart_products mp
                ON ri.ingredient_id = mp.ingredient_id
            WHERE ri.ingredient_id IS NOT NULL
              AND mp.ingredient_id IS NULL
        ) AS mart_fallback_ingredient_ids
    """
)


def _row_to_stats(row: dict[str, Any]) -> RecipeStatsResponse:
    recipe_count = int(row["recipe_count"] or 0)
    ingredient_rows = int(row["recipe_ingredient_rows"] or 0)
    avg = (
        round(ingredient_rows / recipe_count, 2) if recipe_count > 0 else 0.0
    )
    fallback_ids = int(row["mart_fallback_ingredient_ids"] or 0)
    fallback_price = int(MART_FALLBACK_PRICE)

    return RecipeStatsResponse(
        recipe_count=recipe_count,
        recipe_ingredient_rows=ingredient_rows,
        avg_ingredients_per_recipe=avg,
        ingredient_master_count=int(row["ingredient_master_count"] or 0),
        linked_ingredient_rows=int(row["linked_ingredient_rows"] or 0),
        unlinked_ingredient_rows=int(row["unlinked_ingredient_rows"] or 0),
        distinct_ingredient_ids_in_recipes=int(
            row["distinct_ingredient_ids_in_recipes"] or 0
        ),
        quantified_ingredient_rows=int(row["quantified_ingredient_rows"] or 0),
        unquantified_ingredient_rows=int(
            row["unquantified_ingredient_rows"] or 0
        ),
        mart_product_count=int(row["mart_product_count"] or 0),
        mart_covered_ingredient_ids=int(row["mart_covered_ingredient_ids"] or 0),
        mart_fallback_ingredient_ids=fallback_ids,
        mart_fallback_price_per_line=fallback_price,
        estimated_mart_fallback_exposure=fallback_ids * fallback_price,
    )


async def fetch_recipe_stats(session: AsyncSession) -> RecipeStatsResponse:
    """비동기 세션으로 통계 1회 조회."""
    try:
        result = await session.execute(_STATS_SQL)
        mapping = result.mappings().one()
        stats = _row_to_stats(dict(mapping))
        logger.info(
            "recipe stats loaded: recipes=%s ingredients=%s mart_skus=%s",
            stats.recipe_count,
            stats.recipe_ingredient_rows,
            stats.mart_product_count,
        )
        return stats
    except SQLAlchemyError as exc:
        logger.exception("SQLAlchemy error while loading recipe stats")
        raise RecipeStatsError("Database error while aggregating recipe stats") from exc
