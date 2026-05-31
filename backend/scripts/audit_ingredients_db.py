"""
recipe_ingredients 전체 스캔 → 정규화 미완·이상 패턴 자동 감사 리포트

사용법 (프로젝트 루트):
    python -m backend.scripts.audit_ingredients_db
    python -m backend.scripts.audit_ingredients_db --top 20
    python -m backend.scripts.audit_ingredients_db --json report.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from backend.database.connection import DATABASE_URL, async_session_factory
from backend.models import Recipe, RecipeIngredient
from backend.services.ingredient_normalizer import SAFE_UNITS

# 감사용 표준 단위 (SAFE_UNITS + 장보기·파서에서 쓰는 보조 단위)
AUDIT_STANDARD_UNITS: frozenset[str] = SAFE_UNITS | frozenset(
    {
        "포",
        "알",
        "컵",
        "줌",
        "봉",
        "줄",
        "조각",
        "인분",
        "통",
        "톨",
        "국자",
        "kg",
        "근",
        "모",
        "포기",
    }
)

SUSPICIOUS_NAME_CHARS_RE = re.compile(r"[\d\(\)\[\]/\+]")


@dataclass(frozen=True)
class IngredientRow:
    id: int
    recipe_id: int
    name: str
    amount: float | None
    unit: str | None
    amount_raw: str


def _to_float(value: Decimal | float | int | None) -> float | None:
    if value is None:
        return None
    return float(value)


async def _load_rows() -> tuple[list[IngredientRow], int]:
    async with async_session_factory() as session:
        recipe_count = (
            await session.execute(select(func.count()).select_from(Recipe))
        ).scalar_one()
        result = await session.execute(
            select(
                RecipeIngredient.id,
                RecipeIngredient.recipe_id,
                RecipeIngredient.name,
                RecipeIngredient.amount,
                RecipeIngredient.unit,
                RecipeIngredient.amount_raw,
            )
        )
        rows = [
            IngredientRow(
                id=r[0],
                recipe_id=r[1],
                name=(r[2] or "").strip(),
                amount=_to_float(r[3]),
                unit=(r[4] or "").strip() or None,
                amount_raw=(r[5] or "").strip(),
            )
            for r in result.all()
        ]
    return rows, int(recipe_count)


def detect_unit_fragmentation(
    rows: list[IngredientRow],
) -> list[dict[str, Any]]:
    """같은 name에 서로 다른 unit이 2개 이상."""
    by_name: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        if not row.name:
            continue
        unit_key = row.unit or "(단위없음)"
        by_name[row.name][unit_key] += 1

    findings: list[dict[str, Any]] = []
    for name, units in by_name.items():
        if len(units) < 2:
            continue
        total = sum(units.values())
        findings.append(
            {
                "name": name,
                "unit_count": len(units),
                "row_count": total,
                "units": dict(units.most_common()),
            }
        )
    # 영향 큰 재료(행 수 많음)를 먼저 — 예: 마늘 g vs T
    findings.sort(key=lambda x: (-x["row_count"], -x["unit_count"], x["name"]))
    return findings


def detect_non_standard_units(rows: list[IngredientRow]) -> list[IngredientRow]:
    bad: list[IngredientRow] = []
    for row in rows:
        u = row.unit
        if u is None:
            bad.append(row)
            continue
        if u not in AUDIT_STANDARD_UNITS:
            bad.append(row)
    return bad


def detect_suspicious_names(rows: list[IngredientRow]) -> list[dict[str, Any]]:
    by_issue: dict[str, list[IngredientRow]] = defaultdict(list)
    for row in rows:
        if not row.name:
            continue
        if len(row.name) > 10:
            by_issue["길이>10자"].append(row)
        if SUSPICIOUS_NAME_CHARS_RE.search(row.name):
            by_issue["숫자·특수기호"].append(row)

    findings: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for issue, group in by_issue.items():
        name_counter = Counter(r.name for r in group)
        for name, count in name_counter.most_common():
            if name in seen_names:
                continue
            seen_names.add(name)
            sample = next(r for r in group if r.name == name)
            findings.append(
                {
                    "name": name,
                    "issue": issue,
                    "row_count": count,
                    "sample_amount": sample.amount,
                    "sample_unit": sample.unit,
                }
            )
    findings.sort(key=lambda x: (-x["row_count"], -len(x["name"]), x["name"]))
    return findings


def detect_amount_outliers(rows: list[IngredientRow]) -> dict[str, list[IngredientRow]]:
    buckets: dict[str, list[IngredientRow]] = {
        "T>30": [],
        "개>10": [],
        "amount<=0": [],
    }
    for row in rows:
        amt = row.amount
        unit = row.unit
        if amt is not None and amt <= 0:
            buckets["amount<=0"].append(row)
        if amt is not None and unit in ("T", "t") and amt > 30:
            buckets["T>30"].append(row)
        if amt is not None and unit == "개" and amt > 10:
            buckets["개>10"].append(row)
    return buckets


def detect_singleton_ingredients(rows: list[IngredientRow]) -> list[dict[str, Any]]:
    name_counter = Counter(r.name for r in rows if r.name)
    singletons = [
        {"name": name, "row_count": 1}
        for name, count in name_counter.items()
        if count == 1
    ]
    singletons.sort(key=lambda x: (-len(x["name"]), x["name"]))
    return singletons


def _format_unit_breakdown(units: dict[str, int]) -> str:
    return ", ".join(f"{u}({c}건)" for u, c in units.items())


def _print_section_header(num: int, title: str, count: int, *, is_warning: bool = True) -> None:
    tag = "[경고]" if is_warning and count else "[OK]"
    print()
    print(f"{tag} {num}. {title} — {count:,}건")
    print("-" * 56)


def _print_examples(items: list[Any], top: int, formatter) -> None:
    if not items:
        print("  (없음)")
        return
    for i, item in enumerate(items[:top], start=1):
        print(f"  {i:2}. {formatter(item)}")


def print_report(
    rows: list[IngredientRow],
    recipe_count: int,
    *,
    top: int = 10,
) -> dict[str, Any]:
    fragmentation = detect_unit_fragmentation(rows)
    non_standard = detect_non_standard_units(rows)
    suspicious = detect_suspicious_names(rows)
    outliers = detect_amount_outliers(rows)
    singletons = detect_singleton_ingredients(rows)

    non_standard_by_unit = Counter(
        (r.unit or "(null)") for r in non_standard
    )

    print("=" * 60)
    print("  식재료 DB 자동 감사 (Task-011)")
    print("=" * 60)
    print(f"[DB]     {DATABASE_URL}")
    print(f"[REC]    레시피 {recipe_count:,}건")
    print(f"[ROWS]   recipe_ingredients {len(rows):,}행")
    print(f"[TOP]    카테고리별 상위 {top}개 예시")

    _print_section_header(
        1,
        "단위 파편화 (동일 name · 서로 다른 unit ≥2)",
        len(fragmentation),
    )
    _print_examples(
        fragmentation,
        top,
        lambda x: (
            f"'{x['name']}' — {_format_unit_breakdown(x['units'])} "
            f"(총 {x['row_count']}행)"
        ),
    )

    _print_section_header(
        2,
        "비표준 단위",
        len(non_standard),
    )
    if non_standard:
        print(f"  단위 분포: {dict(non_standard_by_unit.most_common(8))}")
    _print_examples(
        non_standard,
        top,
        lambda r: (
            f"'{r.name}' unit={r.unit!r} amount={r.amount} "
            f"(recipe_id={r.recipe_id})"
        ),
    )

    _print_section_header(
        3,
        "이상한 이름 (10자 초과 · 숫자/특수기호)",
        len(suspicious),
    )
    _print_examples(
        suspicious,
        top,
        lambda x: (
            f"'{x['name']}' [{x['issue']}] {x['row_count']}건 "
            f"(예: {x['sample_amount']}{x['sample_unit'] or ''})"
        ),
    )

    _print_section_header(4, "이상 수치", sum(len(v) for v in outliers.values()))
    for key, label in (
        ("T>30", "unit=T/t 이고 amount>30"),
        ("개>10", "unit=개 이고 amount>10"),
        ("amount<=0", "amount ≤ 0"),
    ):
        group = outliers[key]
        print(f"  · {label}: {len(group)}건")
        _print_examples(
            group,
            min(top, 5),
            lambda r: (
                f"'{r.name}' {r.amount}{r.unit or ''} "
                f"(recipe_id={r.recipe_id}, raw={r.amount_raw!r})"
            ),
        )

    _print_section_header(
        5,
        "1회성 희귀 식재료 (전체 DB에서 name 1회만 등장)",
        len(singletons),
    )
    _print_examples(
        singletons,
        top,
        lambda x: f"'{x['name']}'",
    )

    print()
    print("=" * 60)
    total_issues = (
        len(fragmentation)
        + len(non_standard)
        + len(suspicious)
        + sum(len(v) for v in outliers.values())
        + len(singletons)
    )
    if total_issues == 0:
        print("  [OK] 감사 기준에서 이상 항목이 없습니다.")
    else:
        print(
            f"  요약: 파편화 {len(fragmentation)}종 | "
            f"비표준단위 {len(non_standard)}행 | "
            f"이상이름 {len(suspicious)}종 | "
            f"이상수치 {sum(len(v) for v in outliers.values())}행 | "
            f"희귀 {len(singletons)}종"
        )
    print("=" * 60)

    return {
        "recipe_count": recipe_count,
        "row_count": len(rows),
        "unit_fragmentation": fragmentation[:top],
        "non_standard_units_count": len(non_standard),
        "suspicious_names": suspicious[:top],
        "outliers": {k: len(v) for k, v in outliers.items()},
        "singleton_count": len(singletons),
        "singleton_examples": singletons[:top],
    }


async def run_audit(*, top: int = 10, json_path: Path | None = None) -> None:
    rows, recipe_count = await _load_rows()
    summary = print_report(rows, recipe_count, top=top)
    if json_path:
        json_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n[SAVE] JSON 리포트 → {json_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="식재료 DB 이상 탐지 감사")
    parser.add_argument(
        "--top",
        type=int,
        default=10,
        help="카테고리별 상위 예시 개수 (기본 10)",
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=None,
        help="요약 JSON 저장 경로 (선택)",
    )
    args = parser.parse_args()
    asyncio.run(run_audit(top=args.top, json_path=args.json))


if __name__ == "__main__":
    main()
