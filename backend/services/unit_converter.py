"""
ingredient_master.canonical_unit 기준 단위 수렴 (Step 3.5).

ingredient_id별 환산 매트릭스 + ingredient_normalizer.CONVERSION_RATES 공통 계수.
"""

from __future__ import annotations

from backend.services.ingredient_cleanup import UNIT_ALIASES
from backend.services.ingredient_normalizer import BASE_UNITS, CONVERSION_RATES

# [ingredient_id][원단위] -> (곱할 계수, 중간/목표 단위)
INGREDIENT_CONVERSION_MATRIX: dict[str, dict[str, tuple[float, str]]] = {
    "ING_대파": {
        "대": (100.0, "g"),
        "개": (100.0, "g"),
        "줌": (50.0, "g"),
        "뿌리": (80.0, "g"),
        "컵": (180.0, "g"),
        "g": (1.0, "g"),
    },
    "ING_김치": {
        "포기": (2000.0, "g"),
        "쪽": (500.0, "g"),
        "T": (15.0, "g"),
        "t": (5.0, "g"),
        "ml": (1.0, "g"),
        "g": (1.0, "g"),
    },
    "ING_양파": {
        "g": (1.0 / 200.0, "개"),
        "개": (1.0, "개"),
        "알": (1.0, "개"),
    },
    "ING_계란": {
        "g": (1.0 / 50.0, "개"),
        "T": (1.0, "개"),
        "t": (1.0, "개"),
        "개": (1.0, "개"),
        "알": (1.0, "개"),
    },
    "ING_두부": {
        "g": (1.0 / 300.0, "모"),
        "모": (1.0, "모"),
        "개": (1.0, "모"),
    },
}

# standard_name 기반 매트릭스 (ingredient_id 없을 때)
NAME_CONVERSION_MATRIX: dict[str, dict[str, tuple[float, str]]] = {
    name: INGREDIENT_CONVERSION_MATRIX[f"ING_{name}"]
    for name in ("대파", "김치", "양파", "계란", "두부")
    if f"ING_{name}" in INGREDIENT_CONVERSION_MATRIX
}

CATEGORY_DEFAULT_CANONICAL: dict[str, str] = {
    "육류": "g",
    "수산물": "g",
    "곡류/가공품": "g",
    "채소류": "g",
    "양념/소스": "T",
    "유제품": "ml",
    "기타": "g",
}

CANONICAL_UNIT_BY_ID: dict[str, str] = {
    "ING_대파": "g",
    "ING_김치": "g",
    "ING_양파": "개",
    "ING_계란": "개",
    "ING_두부": "모",
}


def normalize_unit(unit: str | None) -> str:
    u = (unit or "").strip()
    if not u:
        return ""
    return UNIT_ALIASES.get(u, UNIT_ALIASES.get(u.lower(), u))


def resolve_canonical_unit(
    *,
    ingredient_id: str | None,
    standard_name: str | None,
    category: str | None,
    canonical_unit: str | None = None,
) -> str | None:
    """마스터·프리셋·카테고리 순으로 대표 단위 결정."""
    if canonical_unit:
        return normalize_unit(canonical_unit)
    if ingredient_id and ingredient_id in CANONICAL_UNIT_BY_ID:
        return CANONICAL_UNIT_BY_ID[ingredient_id]
    name = (standard_name or "").strip()
    if name in BASE_UNITS:
        return BASE_UNITS[name]
    if category and category in CATEGORY_DEFAULT_CANONICAL:
        return CATEGORY_DEFAULT_CANONICAL[category]
    return None


def convert_to_canonical(
    ingredient_id: str | None,
    current_amount: float,
    current_unit: str,
    canonical_unit: str,
    *,
    standard_name: str | None = None,
) -> tuple[float, str]:
    """
    현재 (amount, unit)을 canonical_unit으로 환산한 (amount, unit) 반환.
    규칙이 없으면 원값 유지.
    """
    unit = normalize_unit(current_unit)
    target = normalize_unit(canonical_unit)
    if not unit or not target:
        return current_amount, unit or target
    if unit == target:
        return current_amount, target

    matrix: dict[str, tuple[float, str]] | None = None
    if ingredient_id and ingredient_id in INGREDIENT_CONVERSION_MATRIX:
        matrix = INGREDIENT_CONVERSION_MATRIX[ingredient_id]
    elif standard_name and standard_name in NAME_CONVERSION_MATRIX:
        matrix = NAME_CONVERSION_MATRIX[standard_name]

    if matrix and unit in matrix:
        factor, mid_unit = matrix[unit]
        converted = current_amount * factor
        if mid_unit == target:
            return converted, target
        rate = CONVERSION_RATES.get((mid_unit, target))
        if rate is not None:
            return converted * rate, target

    rate = CONVERSION_RATES.get((unit, target))
    if rate is not None:
        return current_amount * rate, target

    return current_amount, unit
