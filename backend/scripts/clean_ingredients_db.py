"""
DB recipe_ingredients 정제 (조리 문장·단위 불일치 제거)

사용법 (프로젝트 루트):
    python -m backend.scripts.clean_ingredients_db
    python -m backend.scripts.clean_ingredients_db --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from backend.database.connection import DATABASE_URL, async_session_factory
from backend.models import Recipe, RecipeIngredient
from backend.services.ingredient_cleanup import clean_ingredient_list


def _to_decimal(value: float | int | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


async def clean_all(*, dry_run: bool = False) -> None:
    removed_rows = 0
    updated_recipes = 0
    kept_rows = 0

    async with async_session_factory() as session:
        result = await session.execute(
            select(Recipe).options(selectinload(Recipe.ingredients))
        )
        recipes = list(result.scalars().all())

        for recipe in recipes:
            before = len(recipe.ingredients)
            raw = [
                {
                    "name": ing.name,
                    "amount_raw": ing.amount_raw,
                    "amount": float(ing.amount) if ing.amount is not None else None,
                    "unit": ing.unit,
                }
                for ing in recipe.ingredients
            ]
            cleaned = clean_ingredient_list(
                raw,
                recipe_title=recipe.title or recipe.source_title or "",
            )
            after = len(cleaned)
            if before == after and all(
                ing.name == cleaned[i]["name"]
                and (ing.unit or "") == (cleaned[i].get("unit") or "")
                for i, ing in enumerate(sorted(recipe.ingredients, key=lambda x: x.sort_order))
            ):
                kept_rows += after
                continue

            removed_rows += before - after
            updated_recipes += 1

            if dry_run:
                kept_rows += after
                continue

            await session.execute(
                delete(RecipeIngredient).where(RecipeIngredient.recipe_id == recipe.id)
            )
            for sort_order, ing in enumerate(cleaned):
                session.add(
                    RecipeIngredient(
                        recipe_id=recipe.id,
                        sort_order=sort_order,
                        name=ing["name"],
                        amount_raw=ing.get("amount_raw") or "",
                        amount=_to_decimal(ing.get("amount")),
                        unit=ing.get("unit"),
                    )
                )
            kept_rows += after

        if not dry_run:
            await session.commit()

        count_result = await session.execute(
            select(func.count()).select_from(RecipeIngredient)
        )
        total_ing = count_result.scalar_one()

    print("=" * 60)
    print("  DB 식재료 정제")
    print("=" * 60)
    print(f"[DB]   {DATABASE_URL}")
    print(f"[MODE] {'dry-run (변경 없음)' if dry_run else '적용'}")
    print(f"[REC]  레시피 {updated_recipes}건 갱신")
    print(f"[ROW]  제거 추정 {removed_rows}행 | 유지 {kept_rows}행")
    if not dry_run:
        print(f"[TOTAL] recipe_ingredients {total_ing}행")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="변경 없이 영향만 출력",
    )
    args = parser.parse_args()
    asyncio.run(clean_all(dry_run=args.dry_run))


if __name__ == "__main__":
    main()
