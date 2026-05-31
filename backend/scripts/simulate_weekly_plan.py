"""
실전 주간 식단 & 장바구니 시뮬레이션 (DB → Markdown 리포트)

사용법 (프로젝트 루트):
    python -m backend.scripts.simulate_weekly_plan
    python -m backend.scripts.simulate_weekly_plan --seed 42
    python -m backend.scripts.simulate_weekly_plan -o weekly_test_result.md
"""

from __future__ import annotations

import argparse
import asyncio
import random
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from backend.database.connection import DATABASE_URL, async_session_factory
from backend.models import Recipe
from backend.services.ingredient_cleanup import (
    clean_ingredient_list,
    is_optional_pantry_item,
)
from backend.services.shopping_calculator import (
    VAGUE_AMOUNT_KEYWORDS,
    _is_unquantified,
    generate_shopping_list,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUTPUT = PROJECT_ROOT / "weekly_test_result.md"
DAY_LABELS = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")


def _recipe_to_calc_dict(recipe: Recipe) -> dict[str, Any]:
    return {
        "id": recipe.id,
        "post_id": recipe.post_id,
        "title": recipe.title,
        "ingredients": [
            {
                "name": ing.name,
                "ingredient_id": ing.ingredient_id,
                "amount_raw": ing.amount_raw or "",
                "amount": float(ing.amount) if ing.amount is not None else None,
                "unit": ing.unit,
            }
            for ing in recipe.ingredients
        ],
    }


def _cart_unit_fragmentation(items: list[dict[str, Any]]) -> dict[str, list[str]]:
    """장바구니에서 동일 재료(ingredient_id 우선) · 서로 다른 unit."""
    by_key: dict[str, list[str]] = defaultdict(list)
    for item in items:
        key = item.get("ingredient_id") or item["name"]
        by_key[str(key)].append(str(item["unit"]))
    return {
        key: sorted(set(units))
        for key, units in by_key.items()
        if len(set(units)) > 1
    }


def _fmt_amount(amount: float, unit: str) -> str:
    if abs(amount - round(amount)) < 1e-6:
        return f"{int(round(amount))}{unit}"
    return f"{amount:g}{unit}"


def _collect_suspicious(recipes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """합산에서 빠지거나 단위·수량이 비어 있는 찌꺼기."""
    rows: list[dict[str, Any]] = []
    for recipe in recipes:
        title = str(recipe.get("title") or "")
        post_id = recipe.get("post_id", "")
        for raw in recipe.get("ingredients") or []:
            name_raw = str(raw.get("name") or "").strip()
            amount_raw = str(raw.get("amount_raw") or "")
            unit_raw = raw.get("unit")
            amount_raw_val = raw.get("amount")

            cleaned = clean_ingredient_list(
                [raw],
                recipe_title=title,
            )
            if not cleaned:
                rows.append(
                    {
                        "recipe": title,
                        "post_id": post_id,
                        "name": name_raw,
                        "amount_raw": amount_raw,
                        "amount": amount_raw_val,
                        "unit": unit_raw,
                        "reason": "cleanup_제거됨(노이즈·유효하지않음)",
                    }
                )
                continue

            ing = cleaned[0]
            name = ing["name"]

            if is_optional_pantry_item(name):
                continue

            if _is_unquantified(ing):
                reason = "적당량·분량없음"
                if amount_raw_val is None and unit_raw is None:
                    reason = "unit=NULL · amount=NULL"
                elif unit_raw is None:
                    reason = "unit=NULL"
                elif any(k in amount_raw for k in VAGUE_AMOUNT_KEYWORDS):
                    reason = "적당량 키워드"
                rows.append(
                    {
                        "recipe": title,
                        "post_id": post_id,
                        "name": name,
                        "amount_raw": amount_raw,
                        "amount": ing.get("amount"),
                        "unit": ing.get("unit"),
                        "reason": reason,
                    }
                )
                continue

            amount = ing.get("amount")
            unit = ing.get("unit")
            if amount is None or not unit:
                rows.append(
                    {
                        "recipe": title,
                        "post_id": post_id,
                        "name": name,
                        "amount_raw": amount_raw,
                        "amount": amount,
                        "unit": unit,
                        "reason": "합산불가(수량·단위누락)",
                    }
                )

    rows.sort(key=lambda x: (x["reason"], x["name"], x["recipe"]))
    return rows


def _build_markdown(
    *,
    week_label: str,
    plan_rows: list[dict[str, str]],
    shopping: dict[str, Any],
    suspicious: list[dict[str, Any]],
    recipe_titles: list[str],
) -> str:
    lines: list[str] = []
    lines.append(f"# 🗓️ 주간 식단 & 장바구니 시뮬레이션")
    lines.append("")
    lines.append(f"- **생성 시각**: {datetime.now().isoformat(timespec='seconds')}")
    lines.append(f"- **DB**: `{DATABASE_URL}`")
    lines.append(f"- **주차**: {week_label}")
    lines.append(f"- **DB 레시피 수**: {len(recipe_titles)}끼 (7일 × 아침·저녁)")
    lines.append("")

    lines.append("## 🗓️ 주간 식단표")
    lines.append("")
    lines.append("| 요일 | 아침 | 저녁 |")
    lines.append("|------|------|------|")
    for row in plan_rows:
        lines.append(f"| {row['day']} | {row['breakfast']} | {row['dinner']} |")
    lines.append("")

    lines.append("<details>")
    lines.append("<summary>선정된 레시피 목록 (14개)</summary>")
    lines.append("")
    for i, title in enumerate(recipe_titles, 1):
        lines.append(f"{i}. {title}")
    lines.append("")
    lines.append("</details>")
    lines.append("")

    lines.append("## 🛒 이번 주 장바구니 (합산 완료)")
    lines.append("")
    items = shopping.get("items_to_buy") or []
    if not items:
        lines.append("_합산된 구매 항목이 없습니다._")
    else:
        lines.append("| 재료 | 총량 | 구매 | 가예산(원) |")
        lines.append("|------|------|------|------------|")
        for item in items:
            amt = item["total_amount"]
            unit = item["unit"]
            cost = item.get("estimated_cost", 0)
            packs = item.get("buy_packages")
            pack_note = ""
            if packs and packs > 1:
                pack_note = f" ×{packs}팩"
            elif item.get("market_product_name"):
                pack_note = " ×1팩"
            lines.append(
                f"| {item['name']} | {_fmt_amount(float(amt), unit)} |"
                f"{pack_note or ' —'} | {cost:,} |"
            )
        budget = shopping.get("estimated_total_budget", 0)
        lines.append("")
        lines.append(f"**가예산 합계**: {budget:,}원")

        fragmented = _cart_unit_fragmentation(items)
        if fragmented:
            lines.append("")
            lines.append("### ⚡ 장바구니 내 단위 파편화 (합산 분리됨)")
            lines.append("")
            for name, units in sorted(fragmented.items()):
                parts = ", ".join(units)
                lines.append(f"- **{name}**: {parts}")
    lines.append("")

    lines.append("## 🧂 집에 있는 양념 / 부재료 (Optional Pantry)")
    lines.append("")
    optional = shopping.get("optional_pantry") or []
    pantry = shopping.get("pantry_items") or []

    if optional:
        lines.append("### 소스·가루 (합산 제외)")
        lines.append("")
        for entry in optional:
            note = entry.get("note", "")
            lines.append(f"- **{entry['name']}** — {note}")
        lines.append("")

    if pantry:
        lines.append("### 적당량·분량 미기재 (pantry_items)")
        lines.append("")
        for name in pantry:
            lines.append(f"- {name}")
        lines.append("")

    if not optional and not pantry:
        lines.append("_없음_")
        lines.append("")

    lines.append("## ⚠️ 정규화 의심 항목 (디버깅)")
    lines.append("")
    if not suspicious:
        lines.append("_의심 항목 없음 (모두 합산·팬트리·소스로 분류됨)._")
    else:
        lines.append(f"총 **{len(suspicious)}**건")
        lines.append("")
        lines.append("| 재료 | 사유 | 수량(raw) | 레시피 |")
        lines.append("|------|------|-----------|--------|")
        for row in suspicious[:50]:
            amt = row.get("amount")
            unit = row.get("unit")
            qty = row.get("amount_raw") or ""
            if amt is not None and unit:
                qty = f"{_fmt_amount(float(amt), str(unit))} ({qty})"
            lines.append(
                f"| {row['name']} | {row['reason']} | {qty} | {row['recipe']} |"
            )
        if len(suspicious) > 50:
            lines.append("")
            lines.append(f"_… 외 {len(suspicious) - 50}건 생략_")
    lines.append("")

    return "\n".join(lines)


async def simulate(
    *,
    seed: int | None = None,
    output_path: Path | None = None,
) -> str:
    if seed is not None:
        random.seed(seed)

    async with async_session_factory() as session:
        result = await session.execute(
            select(Recipe)
            .options(selectinload(Recipe.ingredients))
            .order_by(func.random())
            .limit(14)
        )
        picked = list(result.scalars().all())

    if len(picked) < 14:
        raise RuntimeError(
            f"레시피가 부족합니다 ({len(picked)}/14). seed_blog_recipes를 먼저 실행하세요."
        )

    # 14개 중복 제거 (post_id 기준)
    seen: set[str] = set()
    unique: list[Recipe] = []
    for r in picked:
        if r.post_id in seen:
            continue
        seen.add(r.post_id)
        unique.append(r)
        if len(unique) >= 14:
            break

    if len(unique) < 14:
        # 부족하면 추가 로드
        async with async_session_factory() as session:
            more = await session.execute(
                select(Recipe)
                .options(selectinload(Recipe.ingredients))
                .order_by(func.random())
                .limit(30)
            )
            for r in more.scalars().all():
                if r.post_id not in seen:
                    seen.add(r.post_id)
                    unique.append(r)
                if len(unique) >= 14:
                    break

    recipes = unique[:14]
    breakfasts = recipes[:7]
    dinners = recipes[7:14]

    plan_rows: list[dict[str, str]] = []
    for day_label, bf, dn in zip(DAY_LABELS, breakfasts, dinners):
        plan_rows.append(
            {
                "day": day_label,
                "breakfast": bf.title,
                "dinner": dn.title,
            }
        )

    calc_input = [_recipe_to_calc_dict(r) for r in recipes]
    shopping = generate_shopping_list(calc_input)
    suspicious = _collect_suspicious(calc_input)

    now = datetime.now()
    week_label = f"{now.year}년 {now.month}월 {now.isocalendar()[1]}주차"
    md = _build_markdown(
        week_label=week_label,
        plan_rows=plan_rows,
        shopping=shopping,
        suspicious=suspicious,
        recipe_titles=[r.title for r in recipes],
    )

    print(md)

    if output_path:
        output_path.write_text(md, encoding="utf-8")
        print()
        print(f"[SAVE] {output_path.resolve()}")

    return md


def main() -> None:
    parser = argparse.ArgumentParser(description="주간 식단·장바구니 시뮬레이션")
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="랜덤 시드 (재현용)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Markdown 저장 경로 (기본: {DEFAULT_OUTPUT.name})",
    )
    parser.add_argument(
        "--no-file",
        action="store_true",
        help="파일 저장 없이 콘솔만 출력",
    )
    args = parser.parse_args()
    out = None if args.no_file else args.output
    asyncio.run(simulate(seed=args.seed, output_path=out))


if __name__ == "__main__":
    main()
