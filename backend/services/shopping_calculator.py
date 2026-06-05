"""
Task-009: 장바구니 통합 및 가예산 산출

목표: '이번 주에 뭘 사야 하는지' (구매 단위 중심).
ingredient_master.ingredient_id 기준 집계 (표준명·단위 파편화 방지).
기본 양념·가루는 optional_pantry, 핵심 재료는 대표 단위로 강제 통합.
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

from backend.services.ingredient_cleanup import (
    clean_ingredient_list,
    is_optional_pantry_item,
    optional_pantry_note,
)
from backend.services.unit_converter import convert_to_canonical, resolve_canonical_unit

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"
MART_FALLBACK_PRICE = 4000

VAGUE_AMOUNT_KEYWORDS: tuple[str, ...] = (
    "약간",
    "적당",
    "조금",
    "넉넉",
    "톡톡",
    "취향",
    "한 줌",
    "조금씩",
    "적량",
)

IGNORE_ITEMS: frozenset[str] = frozenset({"물", "얼음", "정수기물"})

PANTRY_ITEMS: frozenset[str] = frozenset(
    {
        "소금",
        "설탕",
        "간장",
        "진간장",
        "국간장",
        "고춧가루",
        "참기름",
        "들기름",
        "식용유",
        "후추",
        "순후추",
        "통깨",
        "깨소금",
        "맛술",
        "미림",
        "다진마늘",
        "마늘",
    }
)

PANTRY_NOTE = "집에 보통 있어요 · 없으면 추가"
EGG_CANONICAL_NAME = "계란"
EGG_CANONICAL_ID = "ING_계란"

CANONICAL_UNIT_BY_NAME: dict[str, str] = {
    "양파": "개",
    "대파": "대",
    "감자": "개",
    "당근": "개",
    "양배추": "개",
    "애호박": "개",
    "청양고추": "개",
    "두부": "모",
    "계란": "개",
}

MEAT_NAME_RE = re.compile(
    r"(고기|갈비|살|삼겹|목살|등심|안심|차돌|우삼|닭|돼지|소고기|햄|베이컨|등뼈|갈비)"
)

FRACTION_RE = re.compile(r"(\d+)\s*/\s*(\d+)")

MOCK_PRICES: dict[str, dict[str, Any]] = {
    "양파": {"price": 1000, "unit": "개"},
    "대파": {"price": 800, "unit": "대"},
    "돼지고기 앞다리살": {"price": 1500, "unit": "100g"},
    "돼지불고기앞다리살": {"price": 1200, "unit": "100g"},
    "소불고기앞다리살": {"price": 1800, "unit": "100g"},
    "불고기용고기": {"price": 1500, "unit": "100g"},
    "대패삼겹살": {"price": 1800, "unit": "100g"},
    "삼겹살": {"price": 2000, "unit": "100g"},
    "돼지삼겹살": {"price": 2000, "unit": "100g"},
    "두부": {"price": 1500, "unit": "모"},
    "계란": {"price": 300, "unit": "개"},
    "감자": {"price": 500, "unit": "개"},
    "당근": {"price": 600, "unit": "개"},
    "양배추": {"price": 2500, "unit": "개"},
    "콩나물": {"price": 1500, "unit": "g"},
    "청양고추": {"price": 500, "unit": "개"},
    "닭봉": {"price": 1200, "unit": "100g"},
    "당면": {"price": 2000, "unit": "g"},
    "돼지등갈비": {"price": 1800, "unit": "100g"},
    "등갈비": {"price": 1800, "unit": "100g"},
    "마늘": {"price": 3000, "unit": "g"},
}


def _ingredient_id_for_name(standard_name: str) -> str:
    clean = re.sub(r"\s+", "", standard_name.strip())
    clean = re.sub(r"[^\w가-힣]", "_", clean)
    return f"ING_{clean}"


MOCK_PRICES_BY_ID: dict[str, dict[str, Any]] = {
    _ingredient_id_for_name(name): info for name, info in MOCK_PRICES.items()
}

_COUNT_UNITS: frozenset[str] = frozenset(
    {"개", "대", "모", "줄", "포기", "장", "마리", "봉", "컵", "T", "t"}
)

EGG_PART_NAMES: frozenset[str] = frozenset(
    {"계란노른자", "계란흰자", "노른자", "흰자"}
)

AggKey = str  # ingredient_id 또는 name:이름|단위


def parse_fraction_from_text(text: str) -> float | None:
    if not text:
        return None
    m = FRACTION_RE.search(text.strip())
    if not m:
        return None
    denom = int(m.group(2))
    if denom == 0:
        return None
    return int(m.group(1)) / denom


def apply_fraction_to_ingredient(ing: dict[str, Any]) -> dict[str, Any]:
    raw = str(ing.get("amount_raw") or "")
    frac = parse_fraction_from_text(raw)
    if frac is None:
        return ing

    amount = ing.get("amount")
    if amount is None:
        return {**ing, "amount": frac}

    try:
        amount_f = float(amount)
    except (TypeError, ValueError):
        return {**ing, "amount": frac}

    if FRACTION_RE.search(raw) and abs(amount_f - frac) > 0.01:
        if amount_f >= 1 and frac < 1:
            return {**ing, "amount": frac}
    return ing


def _should_ignore(name: str) -> bool:
    return name in IGNORE_ITEMS


def _should_force_pantry(name: str) -> bool:
    if name in PANTRY_ITEMS:
        return True
    return is_optional_pantry_item(name)


def _display_name(ing: dict[str, Any]) -> str:
    return str(ing.get("standard_name") or ing.get("name") or "").strip()


def _canonical_unit_for(name: str) -> str | None:
    if name in CANONICAL_UNIT_BY_NAME:
        return CANONICAL_UNIT_BY_NAME[name]
    if MEAT_NAME_RE.search(name):
        return "g"
    if name in MOCK_PRICES:
        u = MOCK_PRICES[name]["unit"]
        return "g" if u == "100g" else u
    return None


def _convert_to_canonical(
    name: str, amount: float, unit: str
) -> tuple[float, str]:
    unit = str(unit).strip()
    canonical = _canonical_unit_for(name)
    if canonical is None:
        return amount, unit

    if unit == canonical:
        return amount, canonical

    if name == "양파" and unit == "g" and canonical == "개":
        return amount / 200.0, "개"
    if name == "대파" and unit == "g" and canonical == "대":
        return amount / 100.0, "대"
    if canonical == "개" and unit == "g":
        return amount / 200.0, "개"

    if canonical == "g" and MEAT_NAME_RE.search(name):
        if unit == "근":
            return amount * 600.0, "g"
        if unit == "kg":
            return amount * 1000.0, "g"
        if unit == "T":
            return amount * 15.0, "g"
        if unit == "t":
            return amount * 5.0, "g"

    if unit == "l" and canonical == "ml":
        return amount * 1000.0, "ml"
    if unit == "L" and canonical == "ml":
        return amount * 1000.0, "ml"

    if unit == "ml":
        return amount, "ml"

    return amount, unit


def round_shopping_amount(value: float) -> float:
    return round(float(value), 1)


def format_shopping_amount(value: float) -> float | int:
    rounded = round_shopping_amount(value)
    if abs(rounded - round(rounded)) < 1e-6:
        return int(round(rounded))
    return rounded


def _egg_count_for_shopping(name: str, amount: float, unit: str | None) -> float:
    is_part = name in EGG_PART_NAMES
    unit_n = str(unit or "개")

    if unit_n in ("개", "알"):
        if is_part:
            return max(1.0, round(amount)) if amount > 0 else 1.0
        return amount
    if unit_n in ("T", "t"):
        return max(1.0, round(amount)) if amount > 0 else 1.0
    if unit_n == "g":
        return max(1.0, round(amount / 50.0))
    return max(1.0, round(amount)) if amount > 0 else 1.0


def _normalize_for_shopping(ing: dict[str, Any]) -> dict[str, Any]:
    name = _display_name(ing)
    if name not in EGG_PART_NAMES and name != EGG_CANONICAL_NAME:
        return ing

    amount = ing.get("amount")
    unit = ing.get("unit")
    if amount is None or not unit:
        return {
            **ing,
            "name": EGG_CANONICAL_NAME,
            "standard_name": EGG_CANONICAL_NAME,
            "ingredient_id": EGG_CANONICAL_ID,
            "amount": 1.0,
            "unit": "개",
        }

    try:
        amount_f = float(amount)
    except (TypeError, ValueError):
        return {
            **ing,
            "name": EGG_CANONICAL_NAME,
            "standard_name": EGG_CANONICAL_NAME,
            "ingredient_id": EGG_CANONICAL_ID,
            "amount": 1.0,
            "unit": "개",
        }

    count = _egg_count_for_shopping(name, amount_f, str(unit))
    return {
        **ing,
        "name": EGG_CANONICAL_NAME,
        "standard_name": EGG_CANONICAL_NAME,
        "ingredient_id": ing.get("ingredient_id") or EGG_CANONICAL_ID,
        "amount": count,
        "unit": "개",
    }


def _is_unquantified(ing: dict[str, Any]) -> bool:
    amount = ing.get("amount")
    unit = ing.get("unit")
    if amount is None or unit is None:
        return True
    amount_raw = str(ing.get("amount_raw") or "")
    return any(keyword in amount_raw for keyword in VAGUE_AMOUNT_KEYWORDS)


def _aggregation_key(ing: dict[str, Any], canon_unit: str) -> AggKey:
    iid = ing.get("ingredient_id")
    if iid:
        return str(iid)
    name = _display_name(ing)
    return f"name:{name}|{canon_unit}"


def _fetch_ingredients_for_recipe_ids(
    recipe_ids: list[int],
) -> dict[int, list[dict[str, Any]]]:
    if not recipe_ids or not DB_PATH.exists():
        return {}

    placeholders = ",".join("?" * len(recipe_ids))
    query = f"""
        SELECT
            ri.recipe_id,
            ri.name,
            ri.amount_raw,
            ri.amount,
            ri.unit,
            ri.ingredient_id,
            m.standard_name,
            m.category,
            m.canonical_unit
        FROM recipe_ingredients ri
        LEFT JOIN ingredient_master m
            ON ri.ingredient_id = m.ingredient_id
        WHERE ri.recipe_id IN ({placeholders})
        ORDER BY ri.recipe_id, ri.sort_order, ri.id;
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cursor = conn.cursor()
        cursor.execute(query, recipe_ids)
        by_recipe: dict[int, list[dict[str, Any]]] = defaultdict(list)
        row_count = 0
        for row in cursor.fetchall():
            row_count += 1
            amount = row["amount"]
            std = (row["standard_name"] or row["name"] or "").strip()
            by_recipe[int(row["recipe_id"])].append(
                {
                    "name": std or row["name"] or "",
                    "standard_name": std,
                    "category": row["category"],
                    "canonical_unit": row["canonical_unit"],
                    "ingredient_id": row["ingredient_id"],
                    "amount_raw": row["amount_raw"] or "",
                    "amount": float(amount) if amount is not None else None,
                    "unit": row["unit"],
                }
            )
        # 디버그 로그
        if row_count == 0:
            print(f"⚠️  _fetch_ingredients_for_recipe_ids: No ingredients found for recipe_ids={recipe_ids[:5]}...")
        else:
            print(f"✓ _fetch_ingredients_for_recipe_ids: Found {row_count} ingredients for {len(by_recipe)} recipes")
        return dict(by_recipe)
    finally:
        conn.close()


def _ingredients_for_recipe(
    recipe: dict[str, Any],
    db_by_recipe: dict[int, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    rid = recipe.get("id")
    if rid is not None and int(rid) in db_by_recipe:
        return db_by_recipe[int(rid)]
    return list(recipe.get("ingredients") or [])


def _find_mock_price(
    name: str,
    unit: str,
    *,
    ingredient_id: str | None = None,
) -> dict[str, Any] | None:
    if ingredient_id and ingredient_id in MOCK_PRICES_BY_ID:
        info = MOCK_PRICES_BY_ID[ingredient_id]
        if info["unit"] == unit or (info["unit"] == "100g" and unit == "g"):
            return info

    if name in MOCK_PRICES and MOCK_PRICES[name]["unit"] == unit:
        return MOCK_PRICES[name]
    for key, price_info in MOCK_PRICES.items():
        if price_info["unit"] != unit:
            continue
        if key in name or name in key:
            return price_info
    return None


def _load_mart_products() -> dict[str, list[dict[str, Any]]]:
    """ingredient_id → mart_products 행 목록 (동일 재료 다중 SKU 지원)."""
    if not DB_PATH.exists():
        return {}
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cursor = conn.execute(
            """
            SELECT product_id, ingredient_id, market_name,
                   sales_price, package_qty, package_unit
            FROM mart_products
            ORDER BY ingredient_id, sales_price;
            """
        )
        by_ingredient: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in cursor.fetchall():
            by_ingredient[str(row["ingredient_id"])].append(dict(row))
        return dict(by_ingredient)
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.close()


def _mart_purchase_cost(
    product: dict[str, Any],
    *,
    ingredient_id: str | None,
    name: str,
    total_amount: float,
    unit: str,
) -> dict[str, Any] | None:
    """단일 SKU로 필요 수량을 충족할 때의 최소 구매 비용 계산.

    구매 패키지 수 = max(1, ceil(필요량 / 패키지용량))
    구매 비용      = 패키지 수 × 단위 판매가

    단위가 다를 경우 convert_to_canonical()로 변환 후 계산합니다.
    """
    package_qty = float(product["package_qty"])
    package_unit = str(product["package_unit"])
    sales_price = int(product["sales_price"])
    if package_qty <= 0:
        return None

    needed = float(total_amount)
    resolved_unit = unit
    if package_unit != unit and ingredient_id:
        needed, resolved_unit = convert_to_canonical(
            ingredient_id,
            needed,
            unit,
            package_unit,
            standard_name=name,
        )

    buy_packages = max(1, math.ceil(needed / package_qty))
    calculated_price = buy_packages * sales_price
    unit_cost = sales_price / package_qty if package_qty > 0 else float(sales_price)

    return {
        "estimated_cost": calculated_price,
        "product_id": product["product_id"],
        "market_product_name": product["market_name"],
        "package_qty": package_qty,
        "package_unit": package_unit,
        "buy_packages": buy_packages,
        "unit_price": sales_price,
        "unit_cost_per_base": unit_cost,
        "needed_in_package_unit": needed,
        "resolved_unit": resolved_unit,
    }


def _pricing_with_mart_product(
    *,
    ingredient_id: str | None,
    name: str,
    total_amount: float,
    unit: str,
    mart_by_ingredient: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """동일 ingredient_id의 복수 SKU 중 구매 비용(ceil 기준)이 최소인 SKU 선택.

    선택 기준:
      1차: min(ceil(필요량/패키지) × 단가) — 실제 지출 최소화
      2차: 동점 시 unit_cost_per_base(기본단위당 가격) 더 낮은 SKU 우선

    mart_products에 등록된 SKU가 없으면 MART_FALLBACK_PRICE로 폴백합니다.
    """
    products = mart_by_ingredient.get(ingredient_id or "")
    if products:
        best: dict[str, Any] | None = None
        for product in products:
            quote = _mart_purchase_cost(
                product,
                ingredient_id=ingredient_id,
                name=name,
                total_amount=total_amount,
                unit=unit,
            )
            if quote is None:
                continue
            if best is None:
                best = quote
                continue
            if quote["estimated_cost"] < best["estimated_cost"]:
                best = quote
            elif (
                quote["estimated_cost"] == best["estimated_cost"]
                and quote["unit_cost_per_base"] < best["unit_cost_per_base"]
            ):
                best = quote
        if best is not None:
            return {
                k: best[k]
                for k in (
                    "estimated_cost",
                    "product_id",
                    "market_product_name",
                    "package_qty",
                    "package_unit",
                    "buy_packages",
                    "unit_price",
                )
            }

    return {
        "estimated_cost": MART_FALLBACK_PRICE,
        "buy_packages": 1,
        "market_product_name": f"{name} (일반 마트 상품)",
    }


def _estimate_item_cost_legacy(
    name: str,
    unit: str,
    total_amount: float,
    *,
    ingredient_id: str | None = None,
) -> int:
    price_info = _find_mock_price(name, unit, ingredient_id=ingredient_id)
    if not price_info:
        if unit == "g" and MEAT_NAME_RE.search(name):
            for key, info in MOCK_PRICES.items():
                if info["unit"] == "100g" and (key in name or name in key):
                    return int((total_amount / 100) * float(info["price"]))
        return 0
    price = float(price_info["price"])
    price_unit = price_info["unit"]
    if price_unit == unit:
        if unit == "100g":
            return int((total_amount / 100) * price)
        if unit in _COUNT_UNITS or unit in ("g", "ml", "kg", "l"):
            return int(total_amount * price)
        return int(total_amount * price)
    if price_unit == "100g" and unit == "g":
        return int((total_amount / 100) * price)
    return 0


def _process_ingredients_into_buckets(
    recipes: list[dict[str, Any]],
    db_by_recipe: dict[int, list[dict[str, Any]]],
) -> tuple[
    dict[AggKey, float],
    dict[AggKey, dict[str, Any]],
    set[str],
    dict[str, str],
]:
    aggregated: dict[AggKey, float] = defaultdict(float)
    aggregated_meta: dict[AggKey, dict[str, Any]] = {}
    pantry_items: set[str] = set()
    optional_pantry: dict[str, str] = {}

    for recipe in recipes:
        title = str(recipe.get("title") or recipe.get("source_title") or "")
        raw_ings = _ingredients_for_recipe(recipe, db_by_recipe)
        for ing in clean_ingredient_list(raw_ings, recipe_title=title):
            ing = apply_fraction_to_ingredient(ing)
            display = _display_name(ing)
            if not display:
                continue

            if _should_ignore(display):
                continue

            if _should_force_pantry(display):
                note = (
                    PANTRY_NOTE
                    if display in PANTRY_ITEMS
                    else optional_pantry_note(display)
                )
                optional_pantry[display] = note
                continue

            if _is_unquantified(ing) and display in EGG_PART_NAMES:
                key = EGG_CANONICAL_ID
                aggregated[key] += 1.0
                aggregated_meta[key] = {
                    "ingredient_id": EGG_CANONICAL_ID,
                    "name": EGG_CANONICAL_NAME,
                    "category": ing.get("category"),
                    "unit": "개",
                }
                continue

            if _is_unquantified(ing):
                pantry_items.add(display)
                continue

            shop_ing = _normalize_for_shopping(ing)
            display = _display_name(shop_ing)
            amount = shop_ing.get("amount")
            unit = shop_ing.get("unit")
            if amount is None or not unit:
                pantry_items.add(display)
                continue

            try:
                amount_f = float(amount)
            except (TypeError, ValueError):
                pantry_items.add(display)
                continue

            iid = shop_ing.get("ingredient_id")
            master_canon = resolve_canonical_unit(
                ingredient_id=iid,
                standard_name=shop_ing.get("standard_name") or display,
                category=shop_ing.get("category"),
                canonical_unit=shop_ing.get("canonical_unit"),
            )

            if iid and master_canon:
                converged_amount, converged_unit = convert_to_canonical(
                    iid,
                    amount_f,
                    str(unit),
                    master_canon,
                    standard_name=display,
                )
                key = str(iid)
                aggregated[key] += converged_amount
                if key not in aggregated_meta:
                    aggregated_meta[key] = {
                        "ingredient_id": iid,
                        "name": display,
                        "category": shop_ing.get("category"),
                        "unit": converged_unit,
                    }
                continue

            canon_amount, canon_unit = _convert_to_canonical(
                display, amount_f, str(unit)
            )
            key = _aggregation_key(shop_ing, canon_unit)
            aggregated[key] += canon_amount
            if key not in aggregated_meta:
                aggregated_meta[key] = {
                    "ingredient_id": iid,
                    "name": display,
                    "category": shop_ing.get("category"),
                    "unit": canon_unit,
                }

    return aggregated, aggregated_meta, pantry_items, optional_pantry


# backend.schemas.shopping.ShoppingItemOut 필드와 동기화
SHOPPING_ITEM_PRICING_KEYS: frozenset[str] = frozenset(
    {
        "product_id",
        "market_product_name",
        "package_qty",
        "package_unit",
        "buy_packages",
        "unit_price",
    }
)


def build_shopping_item_payload(
    *,
    ingredient_id: str | None,
    name: str,
    total_amount: float | int,
    unit: str,
    category: str | None,
    pricing: dict[str, Any],
) -> dict[str, Any]:
    """
    _pricing_with_mart_product 결과를 ShoppingItemOut 호환 dict로 변환.

    stats API의 mart_fallback_price_per_line(MART_FALLBACK_PRICE)과
    pricing["estimated_cost"] 폴백이 동일 규칙을 따른다.
    """
    item_cost = int(pricing["estimated_cost"])
    payload: dict[str, Any] = {
        "ingredient_id": ingredient_id,
        "name": name,
        "total_amount": total_amount,
        "unit": unit,
        "category": category,
        "estimated_cost": item_cost,
    }
    for key in SHOPPING_ITEM_PRICING_KEYS:
        if key in pricing:
            payload[key] = pricing[key]
    return payload


def _build_items_to_buy(
    aggregated: dict[AggKey, float],
    aggregated_meta: dict[AggKey, dict[str, Any]],
    *,
    mart_by_ingredient: dict[str, list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    items_to_buy: list[dict[str, Any]] = []
    estimated_total_budget = 0
    mart_map = mart_by_ingredient if mart_by_ingredient is not None else _load_mart_products()

    for key, total_raw in aggregated.items():
        meta = aggregated_meta.get(key, {})
        name = str(meta.get("name") or key.replace("name:", "").split("|")[0])
        unit = str(meta.get("unit") or "g")
        ingredient_id = meta.get("ingredient_id") or (
            key if key.startswith("ING_") else None
        )

        total_amount = format_shopping_amount(total_raw)
        display_amount = (
            float(total_amount)
            if not isinstance(total_amount, int)
            else float(total_amount)
        )
        pricing = _pricing_with_mart_product(
            ingredient_id=ingredient_id,
            name=name,
            total_amount=display_amount,
            unit=unit,
            mart_by_ingredient=mart_map,
        )
        item_cost = int(pricing["estimated_cost"])
        estimated_total_budget += item_cost
        items_to_buy.append(
            build_shopping_item_payload(
                ingredient_id=ingredient_id,
                name=name,
                total_amount=total_amount,
                unit=unit,
                category=meta.get("category"),
                pricing=pricing,
            )
        )

    items_to_buy.sort(key=lambda x: (x.get("category") or "", x["name"]))
    return items_to_buy, estimated_total_budget


def generate_shopping_list(recipes: list[dict[str, Any]]) -> dict[str, Any]:
    """
    정제된 레시피 목록으로 장바구니·팬트리·가예산을 반환한다.

    recipe dict에 ``id``(recipes.id)가 있으면 DB에서 ingredient_master 조인 데이터를
    우선 사용한다. ``canonical_unit`` 기준으로 단위 수렴 후 ``ingredient_id``당 1라인 집계.
    """
    if not recipes:
        print("⚠️  generate_shopping_list: No recipes provided")
        return {
            "items_to_buy": [],
            "pantry_items": [],
            "optional_pantry": [],
            "estimated_total_budget": 0,
        }

    recipe_ids = [int(r["id"]) for r in recipes if r.get("id") is not None]
    print(f"📋 generate_shopping_list: Processing {len(recipes)} recipes, {len(recipe_ids)} with IDs")
    
    db_by_recipe = _fetch_ingredients_for_recipe_ids(recipe_ids)

    aggregated, aggregated_meta, pantry_items, optional_pantry = (
        _process_ingredients_into_buckets(recipes, db_by_recipe)
    )
    
    print(f"📦 Aggregated {len(aggregated)} unique ingredients")
    
    items_to_buy, estimated_total_budget = _build_items_to_buy(
        aggregated, aggregated_meta
    )

    print(f"💰 Total budget: {estimated_total_budget}원, {len(items_to_buy)} items to buy")

    return {
        "items_to_buy": items_to_buy,
        "pantry_items": sorted(pantry_items),
        "optional_pantry": [
            {"name": n, "note": optional_pantry[n]}
            for n in sorted(optional_pantry)
        ],
        "estimated_total_budget": int(estimated_total_budget),
    }


def generate_shopping_list_for_recipe_ids(
    recipe_ids: list[int],
    *,
    recipes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """recipe_id만으로 장보기 목록 생성 (API/스크립트용)."""
    if recipes:
        return generate_shopping_list(recipes)

    if not recipe_ids:
        return generate_shopping_list([])

    stub = [{"id": rid, "title": "", "ingredients": []} for rid in recipe_ids]
    return generate_shopping_list(stub)
