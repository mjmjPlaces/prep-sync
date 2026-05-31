"""
Task-010: DB recipe_ingredients 단위 정규화 배치

사용법 (프로젝트 루트):
    python -m backend.scripts.normalize_ingredients
    python -m backend.scripts.normalize_ingredients --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import selectinload

from backend.database.connection import DATABASE_URL, async_session_factory
from backend.models import Recipe, RecipeIngredient
from backend.services.ingredient_cleanup import clean_ingredient_list_validated
from backend.services.ingredient_normalizer import normalize_ingredient_units
from backend.services.quarantine import write_quarantine

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
ERROR_LOG_PATH = PROJECT_ROOT / "normalization_errors.log"


def _to_decimal(value: float | int | None) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


def _log_errors(lines: list[str]) -> None:
    if not lines:
        ERROR_LOG_PATH.write_text("", encoding="utf-8")
        return
    header = f"# normalization_errors.log — {datetime.now().isoformat(timespec='seconds')}\n"
    ERROR_LOG_PATH.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


async def normalize_all(*, dry_run: bool = False) -> None:
    updated_recipes = 0
    updated_rows = 0
    error_lines: list[str] = []
    skipped_rows = 0
    deleted_noise = 0
    all_quarantine: list[dict] = []

    async with async_session_factory() as session:
        result = await session.execute(
            select(Recipe).options(selectinload(Recipe.ingredients))
        )
        recipes = list(result.scalars().all())

        for recipe in recipes:
            raw = [
                {
                    "name": ing.name,
                    "amount_raw": ing.amount_raw,
                    "amount": float(ing.amount) if ing.amount is not None else None,
                    "unit": ing.unit,
                }
                for ing in sorted(recipe.ingredients, key=lambda x: x.sort_order)
            ]
            cleaned, quarantine_items = clean_ingredient_list_validated(
                raw,
                recipe_title=recipe.title or recipe.source_title or "",
                recipe_id=recipe.id,
            )
            all_quarantine.extend(quarantine_items)

            normalized_rows: list[dict] = []
            recipe_changed = False

            for ing in cleaned:
                norm, err = normalize_ingredient_units(ing)
                if err in ("noise_filtered", "invalid_ingredient"):
                    deleted_noise += 1
                    recipe_changed = True
                    continue
                if err:
                    skipped_rows += 1
                    if err not in ("missing_amount", "missing_unit"):
                        error_lines.append(
                            f"{ing.get('name')}\t{ing.get('amount')}\t{ing.get('unit')}\t{err}"
                        )
                    normalized_rows.append(ing)
                    continue

                if (
                    ing.get("name") != norm["name"]
                    or ing.get("unit") != norm["unit"]
                    or float(ing.get("amount") or 0) != float(norm["amount"])
                ):
                    recipe_changed = True
                normalized_rows.append(norm)

            merged: dict[tuple[str, str], dict] = {}
            for row in normalized_rows:
                key = (row["name"], str(row.get("unit") or ""))
                if key not in merged:
                    merged[key] = row
                    continue
                prev = merged[key]
                if row.get("amount") is not None and prev.get("amount") is not None:
                    prev["amount"] = round(float(prev["amount"]) + float(row["amount"]), 4)

            final_rows = list(merged.values())
            if len(final_rows) != len(recipe.ingredients) or recipe_changed:
                updated_recipes += 1

            if dry_run:
                updated_rows += sum(
                    1
                    for a, b in zip(
                        sorted(recipe.ingredients, key=lambda x: x.sort_order),
                        final_rows,
                        strict=False,
                    )
                    if a.name != b.get("name")
                    or (a.unit or "") != (b.get("unit") or "")
                    or float(a.amount or 0) != float(b.get("amount") or 0)
                )
                continue

            await session.execute(
                delete(RecipeIngredient).where(RecipeIngredient.recipe_id == recipe.id)
            )
            for sort_order, ing in enumerate(final_rows):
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
            updated_rows += len(final_rows)

        if not dry_run:
            await session.commit()

        count_result = await session.execute(
            select(func.count()).select_from(RecipeIngredient)
        )
        total_ing = count_result.scalar_one()

    _log_errors(error_lines)

    # 격리 항목 기록
    quarantine_written = 0
    if not dry_run and all_quarantine:
        quarantine_written = write_quarantine(all_quarantine)

    print("=" * 60)
    print("  Task-010: 식재료 단위 정규화")
    print("=" * 60)
    print(f"[DB]    {DATABASE_URL}")
    print(f"[MODE]  {'dry-run' if dry_run else '적용'}")
    print(f"[REC]   레시피 {updated_recipes}건 갱신")
    print(f"[ROW]   재료 행 {updated_rows if not dry_run else '(dry-run)'}")
    print(f"[SKIP]  변환 실패(원본 유지) {skipped_rows}건")
    print(f"[DEL]   노이즈 삭제 {deleted_noise}건")
    print(f"[QUAR]  골든 검증 실패 → 격리 {len(all_quarantine)}건"
          + (f" (기록 완료: {quarantine_written})" if not dry_run else " (dry-run 스킵)"))
    print(
        f"[LOG]   {ERROR_LOG_PATH} ({len(error_lines)}줄, "
        "missing_amount·missing_unit·노이즈 제외)"
    )
    if not dry_run:
        print(f"[TOTAL] recipe_ingredients {total_ing}행")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(normalize_all(dry_run=args.dry_run))


if __name__ == "__main__":
    main()
