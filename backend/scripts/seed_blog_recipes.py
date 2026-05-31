"""
parsed_blog_recipes.jsonl -> DB 적재 (Task-008)

사용법 (프로젝트 루트):
    python -m backend.scripts.init_db
    python -m backend.scripts.seed_blog_recipes
"""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path

from sqlalchemy import delete, select

from backend.database.connection import DATABASE_URL, async_session_factory
from backend.models import Recipe, RecipeIngredient
from backend.services.ingredient_cleanup import clean_ingredient_list

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
JSONL_PATH = PROJECT_ROOT / "processed_data" / "parsed_blog_recipes.jsonl"
BATCH_SIZE = 50


def _load_jsonl_rows() -> list[dict]:
    if not JSONL_PATH.exists():
        raise FileNotFoundError(f"JSONL 없음: {JSONL_PATH}")
    rows: list[dict] = []
    with JSONL_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _to_decimal(value: float | int | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


async def seed() -> None:
    rows = _load_jsonl_rows()
    inserted = 0
    updated = 0
    skipped = 0

    async with async_session_factory() as session:
        for idx, row in enumerate(rows, start=1):
            post_id = str(row["post_id"])
            recipe_data = row.get("recipe") or {}
            title = recipe_data.get("title") or row.get("source_title") or ""
            ingredients = clean_ingredient_list(
                recipe_data.get("ingredients") or [],
                recipe_title=title,
            )
            if not ingredients:
                skipped += 1
                continue

            result = await session.execute(
                select(Recipe).where(Recipe.post_id == post_id)
            )
            existing = result.scalar_one_or_none()

            if existing:
                existing.source = row.get("source", "tistory_blog")
                existing.source_url = row.get("source_url")
                existing.source_title = row.get("source_title")
                existing.title = recipe_data.get("title") or row.get("source_title", "")
                existing.servings = recipe_data.get("servings")
                existing.body_len = row.get("body_len")
                existing.parse_model = row.get("model")
                await session.execute(
                    delete(RecipeIngredient).where(
                        RecipeIngredient.recipe_id == existing.id
                    )
                )
                recipe_obj = existing
                updated += 1
            else:
                recipe_obj = Recipe(
                    post_id=post_id,
                    source=row.get("source", "tistory_blog"),
                    source_url=row.get("source_url"),
                    source_title=row.get("source_title"),
                    title=recipe_data.get("title") or row.get("source_title", ""),
                    servings=recipe_data.get("servings"),
                    body_len=row.get("body_len"),
                    parse_model=row.get("model"),
                )
                session.add(recipe_obj)
                await session.flush()
                inserted += 1

            for sort_order, ing in enumerate(ingredients):
                session.add(
                    RecipeIngredient(
                        recipe_id=recipe_obj.id,
                        sort_order=sort_order,
                        name=ing["name"],
                        amount_raw=ing.get("amount_raw") or "",
                        amount=_to_decimal(ing.get("amount")),
                        unit=ing.get("unit"),
                    )
                )

            if idx % BATCH_SIZE == 0:
                await session.commit()
                print(f"  ... {idx}/{len(rows)} 처리")

        await session.commit()

    print("=" * 60)
    print("  Task-008: 블로그 레시피 DB 적재")
    print("=" * 60)
    print(f"[PATH] {JSONL_PATH}")
    print(f"[DB]   {DATABASE_URL}")
    print(f"[DONE] 신규 {inserted} | 갱신 {updated} | 스킵 {skipped} | 총 {len(rows)}")


async def main() -> None:
    await seed()


if __name__ == "__main__":
    asyncio.run(main())
