"""
재료별 현실적인 단위·수량 보정 (장보기/DB 표시용).
"""

from __future__ import annotations

import re
from typing import Any

# 자연수로 쓰는 단위 (1, 2, 3장 …)
INTEGER_COUNT_UNITS: frozenset[str] = frozenset(
    {"개", "장", "대", "마리", "모", "포기", "통", "줄", "봉", "조각", "팩"}
)

MEAT_NAME_RE = re.compile(r"(고기|갈비|살|등뼈|갈비|삼겹|목살|안심|등심|사태|차돌|오겹|닭|돼지|소고기|햄|베이컨)")
STARCH_POWDER_RE = re.compile(r"(전분|분말|튀김가루|베이킹파우더)")
DAIRY_DRINK_RE = re.compile(r"우유$|우유[^가-힣]|밀크$", re.I)
LEAF_SHEET_NAMES: frozenset[str] = frozenset(
    {"월계수잎", "깻잎", "다시마", "알배추", "김밥용김", "김"}
)

BROTH_STOCK_RE = re.compile(r"(육수|국물|탕)$|육수")


def is_meat(name: str) -> bool:
    return bool(MEAT_NAME_RE.search(name))


def is_starch_or_powder(name: str) -> bool:
    if name in ("설탕", "소금", "고춧가루", "다진마늘", "밀가루"):
        return True
    return bool(STARCH_POWDER_RE.search(name))


def is_dairy_drink(name: str) -> bool:
    return bool(DAIRY_DRINK_RE.search(name)) or name.endswith("우유")


def is_leaf_or_sheet(name: str) -> bool:
    return name in LEAF_SHEET_NAMES or name.endswith("잎")


def is_broth_or_stock(name: str) -> bool:
    return bool(BROTH_STOCK_RE.search(name))


def repair_amount_from_raw(
    name: str,
    amount: float | None,
    unit: str | None,
    amount_raw: str,
) -> tuple[float | None, str | None]:
    """amount_raw에 kg/ml이 있는데 amount가 틀린 경우 복구."""
    raw = (amount_raw or "").strip()
    if not raw:
        return amount, unit

    unit_c = unit

    # raw에 ml/L이 있으면 T·개 오환산보다 우선 (식용유 500ml → 33T 등)
    m_ml = re.search(r"([\d.,]+)\s*ml", raw, re.I)
    if m_ml:
        ml_val = float(m_ml.group(1).replace(",", ""))
        if unit_c in (None, "T", "t", "개") or amount is None:
            return ml_val, "ml"
        if unit_c == "T" and amount is not None and float(amount) > 8:
            return ml_val, "ml"
    m_l = re.search(r"([\d.,]+)\s*l\b", raw, re.I)
    if m_l:
        ml_val = float(m_l.group(1).replace(",", "")) * 1000.0
        if unit_c in (None, "T", "t") or (unit_c == "T" and amount and float(amount) > 8):
            return ml_val, "ml"

    # 육류: raw에 1kg인데 amount=3g 같은 오류
    if is_meat(name):
        m = re.search(r"([\d.,]+)\s*kg", raw, re.I)
        if m:
            kg = float(m.group(1).replace(",", ""))
            grams = kg * 1000.0
            if amount is None or (unit_c == "g" and float(amount) < grams * 0.1):
                return grams, "g"
        m = re.search(r"([\d.,]+)\s*g", raw, re.I)
        if m and (amount is None or float(amount) < 10):
            return float(m.group(1).replace(",", "")), "g"

    # 육수·국물: ml 우선 (500ml → T 33개 오류 방지)
    if is_broth_or_stock(name):
        m = re.search(r"([\d.,]+)\s*ml", raw, re.I)
        if m:
            return float(m.group(1).replace(",", "")), "ml"
        m = re.search(r"([\d.,]+)\s*l", raw, re.I)
        if m:
            return float(m.group(1).replace(",", "")) * 1000.0, "ml"
        m = re.search(r"([\d.,]+)\s*컵", raw)
        if m:
            return float(m.group(1).replace(",", "")) * 180.0, "ml"

    # 우유·음료: ml 우선
    if is_dairy_drink(name):
        m = re.search(r"([\d.,]+)\s*ml", raw, re.I)
        if m:
            return float(m.group(1).replace(",", "")), "ml"
        m = re.search(r"([\d.,]+)\s*l", raw, re.I)
        if m:
            return float(m.group(1).replace(",", "")) * 1000.0, "ml"

    # 전분류: T/개 오류 시 raw에서 g·숟가락 재해석
    if is_starch_or_powder(name):
        m = re.search(r"([\d.,]+)\s*g", raw, re.I)
        if m:
            return float(m.group(1).replace(",", "")), "g"
        m = re.search(r"([\d.,]+)\s*(?:숟가락|스푼|큰술|T|t)", raw)
        if m:
            spoons = float(m.group(1).replace(",", ""))
            return spoons * 12.0, "g"

    return amount, unit_c


def finalize_amount_unit(
    name: str,
    amount: float,
    unit: str,
) -> tuple[float, str]:
    """표시·합산에 맞게 수량 다듬기."""
    if unit == "T" and is_dairy_drink(name) and amount > 8:
        return round(amount * 15.0, 0), "ml"

    if unit == "T" and is_broth_or_stock(name) and amount > 5:
        return round(amount * 15.0, 0), "ml"

    if unit == "개" and is_starch_or_powder(name):
        if amount < 1:
            return max(12.0, round(amount * 100)), "g"
        return amount * 15.0, "g"

    if unit in INTEGER_COUNT_UNITS:
        if amount <= 0:
            return amount, unit
        rounded = round(amount)
        if rounded < 1:
            rounded = 1
        return float(rounded), unit

    if unit == "g":
        if is_meat(name) and amount < 30:
            return amount, unit
        if is_starch_or_powder(name):
            return round(amount, 1) if amount < 100 else round(amount), unit
        return round(amount, 1) if amount < 1000 else round(amount), unit

    if unit == "ml":
        return round(amount), unit

    if unit == "T":
        return round(amount, 2), unit

    return round(amount, 4), unit


def apply_unit_policy(row: dict[str, Any]) -> dict[str, Any]:
    name = str(row.get("name") or "")
    amount = row.get("amount")
    unit = row.get("unit")
    amount_raw = str(row.get("amount_raw") or "")

    if amount is None or unit is None:
        return row

    try:
        amount_f = float(amount)
    except (TypeError, ValueError):
        return row

    repaired_a, repaired_u = repair_amount_from_raw(
        name, amount_f, str(unit), amount_raw
    )
    if repaired_a is not None:
        amount_f = float(repaired_a)
    unit_s = str(repaired_u or unit)

    final_a, final_u = finalize_amount_unit(name, amount_f, unit_s)
    out = {**row, "amount": final_a, "unit": final_u}
    out["amount_raw"] = amount_raw or f"{final_a:g}{final_u}"
    return out
