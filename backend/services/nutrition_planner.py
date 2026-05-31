"""
ingredients 마스터(100g 기준 protein_g) + recipe_ingredients 분량으로
레시피·주간 식단 단백질(g) 추정 — recommendation_engine Protein Score PoC.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from backend.services.unit_converter import convert_to_canonical, normalize_unit

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"

# 개·스푼 등 → g (영양 추정용 보수적 기본값)
PIECE_TO_GRAMS: dict[str, float] = {
    "개": 100.0,
    "알": 50.0,
    "대": 100.0,
    "모": 300.0,
    "줌": 50.0,
    "포기": 500.0,
    "장": 30.0,
    "T": 15.0,
    "t": 5.0,
    "컵": 180.0,
}

NOISE_NAME_RE = re.compile(r"^[!?)]+$|^[A-Za-z]{1,3}$|^ml$|^cf$", re.I)


def load_protein_per_100g(cursor: sqlite3.Cursor) -> dict[str, float]:
    """ingredient_id → 100g당 단백질(g). NULL·노이즈 행 제외."""
    try:
        cursor.execute(
            """
            SELECT ingredient_id, name, protein_g
            FROM ingredients
            WHERE protein_g IS NOT NULL
              AND protein_g > 0;
            """
        )
    except sqlite3.OperationalError:
        return {}

    out: dict[str, float] = {}
    for iid, name, protein in cursor.fetchall():
        if not iid:
            continue
        if name and NOISE_NAME_RE.match(str(name).strip()):
            continue
        out[str(iid)] = float(protein)
    return out


def _amount_to_grams(
    amount: float,
    unit: str,
    *,
    ingredient_id: str | None,
    canonical_unit: str | None,
    standard_name: str | None,
) -> float | None:
    unit = normalize_unit(unit)
    if not unit:
        return None

    if unit == "g":
        return amount
    if unit == "kg":
        return amount * 1000.0
    if unit == "ml":
        return amount
    if unit in ("l", "L"):
        return amount * 1000.0
    if unit == "100g":
        return amount * 100.0

    if ingredient_id:
        try:
            converted, canon = convert_to_canonical(
                ingredient_id,
                amount,
                unit,
                "g",
                standard_name=standard_name or "",
            )
            if canon == "g" and converted > 0:
                return float(converted)
        except (TypeError, ValueError, KeyError):
            pass

    if unit in PIECE_TO_GRAMS:
        return amount * PIECE_TO_GRAMS[unit]

    if canonical_unit and canonical_unit in PIECE_TO_GRAMS:
        return amount * PIECE_TO_GRAMS[canonical_unit]

    return None


def estimate_recipe_protein_batch(
    cursor: sqlite3.Cursor,
    protein_per_100g: dict[str, float],
) -> dict[int, dict[str, Any]]:
    """
    recipe_id → {estimated_protein_g, protein_lines, ingredient_lines, coverage}
    """
    if not protein_per_100g:
        return {}

    cursor.execute(
        """
        SELECT
            ri.recipe_id,
            ri.ingredient_id,
            ri.name,
            ri.amount,
            ri.unit,
            m.canonical_unit,
            m.standard_name
        FROM recipe_ingredients ri
        LEFT JOIN ingredient_master m
            ON ri.ingredient_id = m.ingredient_id
        WHERE ri.ingredient_id IS NOT NULL
          AND trim(ri.ingredient_id) != '';
        """
    )

    by_recipe: dict[int, list[dict[str, Any]]] = {}
    for row in cursor.fetchall():
        rid = int(row[0])
        by_recipe.setdefault(rid, []).append(
            {
                "ingredient_id": row[1],
                "name": row[2],
                "amount": row[3],
                "unit": row[4],
                "canonical_unit": row[5],
                "standard_name": row[6],
            }
        )

    results: dict[int, dict[str, Any]] = {}
    for rid, lines in by_recipe.items():
        total_protein = 0.0
        protein_lines = 0
        for line in lines:
            iid = str(line["ingredient_id"] or "")
            p100 = protein_per_100g.get(iid)
            if p100 is None:
                continue
            amount = line["amount"]
            unit = line["unit"]
            if amount is None or not unit:
                continue
            try:
                amount_f = float(amount)
            except (TypeError, ValueError):
                continue
            grams = _amount_to_grams(
                amount_f,
                str(unit),
                ingredient_id=iid,
                canonical_unit=line.get("canonical_unit"),
                standard_name=line.get("standard_name") or line.get("name"),
            )
            if grams is None or grams <= 0:
                continue
            total_protein += (grams / 100.0) * p100
            protein_lines += 1

        line_count = len(lines)
        results[rid] = {
            "estimated_protein_g": round(total_protein, 1),
            "protein_lines": protein_lines,
            "ingredient_lines": line_count,
            "protein_coverage": (
                round(protein_lines / line_count, 3) if line_count else 0.0
            ),
        }
    return results


def attach_protein_to_recipes(
    recipes: list[dict[str, Any]],
    protein_by_recipe: dict[int, dict[str, Any]],
) -> None:
    for recipe in recipes:
        meta = protein_by_recipe.get(recipe["id"], {})
        recipe["estimated_protein_g"] = float(meta.get("estimated_protein_g") or 0.0)
        recipe["protein_coverage"] = float(meta.get("protein_coverage") or 0.0)
        recipe["protein_lines"] = int(meta.get("protein_lines") or 0)
