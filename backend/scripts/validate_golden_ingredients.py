"""
골든 레퍼런스(golden/golden_ingredients.tsv)로 DB recipe_ingredients 검증.

사용법 (프로젝트 루트):
    python -m backend.scripts.validate_golden_ingredients
    python -m backend.scripts.validate_golden_ingredients --limit 500
    python -m backend.scripts.validate_golden_ingredients --export-unknown golden/unknown_names.tsv
    python -m backend.scripts.validate_golden_ingredients --quarantine golden/quarantine.jsonl
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from golden.ingredient_validator import GoldenIngredientValidator, ValidationResult

DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"
GOLDEN_TSV = PROJECT_ROOT / "golden" / "golden_ingredients.tsv"


def load_db_rows(*, limit: int | None = None) -> list[dict]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    sql = """
        SELECT id, recipe_id, name, amount, unit, amount_raw
        FROM recipe_ingredients
        ORDER BY id
    """
    if limit:
        sql += f" LIMIT {int(limit)}"
    rows = [dict(r) for r in conn.execute(sql).fetchall()]
    conn.close()
    return rows


def summarize(results: list[ValidationResult]) -> dict[str, int | float]:
    total = len(results)
    name_ok = sum(1 for r in results if r.name_ok)
    unit_ok = sum(1 for r in results if r.unit_ok)
    fully_ok = sum(1 for r in results if r.is_valid)
    qty_warn = sum(1 for r in results if r.warnings)
    return {
        "total": total,
        "name_ok": name_ok,
        "unit_ok": unit_ok,
        "fully_valid": fully_ok,
        "name_ok_pct": round(100 * name_ok / total, 1) if total else 0,
        "fully_valid_pct": round(100 * fully_ok / total, 1) if total else 0,
        "qty_warnings": qty_warn,
    }


def export_unknown_names(results: list[ValidationResult], path: Path) -> int:
    unknown = Counter(
        r.ingredient_raw
        for r in results
        if not r.name_ok
    )
    lines = ["name\tcount\tsuggested_action"]
    for name, count in unknown.most_common():
        lines.append(f"{name}\t{count}\tgolden_ingredients.tsv에 추가 검토")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(unknown)


def export_quarantine(results: list[ValidationResult], path: Path) -> int:
    bad = [r.to_dict() for r in results if not r.is_valid]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in bad:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(bad)


def main() -> None:
    parser = argparse.ArgumentParser(description="골든 레퍼런스 DB 검증")
    parser.add_argument("--limit", type=int, default=None, help="검증 행 상한")
    parser.add_argument(
        "--export-unknown",
        type=Path,
        default=None,
        help="미매칭 식재료명 TSV 출력",
    )
    parser.add_argument(
        "--quarantine",
        type=Path,
        default=None,
        help="검증 실패 행 JSONL 출력",
    )
    parser.add_argument("--top", type=int, default=15, help="상위 N 미매칭 출력")
    args = parser.parse_args()

    if not DB_PATH.exists():
        raise FileNotFoundError(f"DB 없음: {DB_PATH}")

    validator = GoldenIngredientValidator(GOLDEN_TSV)
    rows = load_db_rows(limit=args.limit)
    results = validator.validate_recipe(rows)
    stats = summarize(results)

    print("=" * 60)
    print("[GOLDEN] recipe_ingredients 검증")
    print(f"[TSV]    {GOLDEN_TSV} ({validator.spec_count}종)")
    print(f"[ROWS]   {stats['total']:,}행 검증")
    print("-" * 60)
    print(f"  이름 매칭 OK : {stats['name_ok']:,} ({stats['name_ok_pct']}%)")
    print(f"  단위 OK      : {stats['unit_ok']:,}")
    print(f"  전체 통과    : {stats['fully_valid']:,} ({stats['fully_valid_pct']}%)")
    print(f"  계량 경고    : {stats['qty_warnings']:,}")
    print("-" * 60)

    unknown = Counter(r.ingredient_raw for r in results if not r.name_ok)
    if unknown:
        print(f"[UNKNOWN] 골든 미등록 Top {args.top}")
        for name, count in unknown.most_common(args.top):
            print(f"  {count:5}x  {name}")

    unit_errors = Counter(
        r.ingredient_raw for r in results if r.name_ok and not r.unit_ok
    )
    if unit_errors:
        print(f"[UNIT] 허용 단위 위반 Top {min(args.top, 10)}")
        for name, count in unit_errors.most_common(min(args.top, 10)):
            print(f"  {count:5}x  {name}")

    if args.export_unknown:
        n = export_unknown_names(results, args.export_unknown)
        print(f"[OUT]    unknown → {args.export_unknown} ({n}종)")

    if args.quarantine:
        n = export_quarantine(results, args.quarantine)
        print(f"[OUT]    quarantine → {args.quarantine} ({n}행)")

    print("=" * 60)


if __name__ == "__main__":
    main()
