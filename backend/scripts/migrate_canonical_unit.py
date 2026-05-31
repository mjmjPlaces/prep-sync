"""
Step 3.5: ingredient_master.canonical_unit 컬럼 추가 및 기본값 채우기

사용법 (프로젝트 루트):
    python -m backend.scripts.migrate_canonical_unit
    python -m backend.scripts.migrate_canonical_unit --dry-run
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from backend.services.ingredient_normalizer import BASE_UNITS
from backend.services.unit_converter import (
    CANONICAL_UNIT_BY_ID,
    CATEGORY_DEFAULT_CANONICAL,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"


def _ensure_column(cursor: sqlite3.Cursor, *, dry_run: bool) -> None:
    cursor.execute("PRAGMA table_info(ingredient_master)")
    cols = {row[1] for row in cursor.fetchall()}
    if "canonical_unit" in cols:
        print("[INFO]   canonical_unit 컬럼 이미 존재")
        return
    if dry_run:
        print("[DRY]    ALTER TABLE ingredient_master ADD COLUMN canonical_unit TEXT")
        return
    cursor.execute(
        "ALTER TABLE ingredient_master ADD COLUMN canonical_unit TEXT;"
    )
    print("[OK]     canonical_unit 컬럼 추가")


def _apply_updates(cursor: sqlite3.Cursor, *, dry_run: bool) -> None:
    updated = 0

    for standard_name, unit in BASE_UNITS.items():
        if dry_run:
            continue
        cursor.execute(
            """
            UPDATE ingredient_master
            SET canonical_unit = ?
            WHERE standard_name = ?
              AND (canonical_unit IS NULL OR trim(canonical_unit) = '');
            """,
            (unit, standard_name),
        )
        updated += cursor.rowcount

    for category, unit in CATEGORY_DEFAULT_CANONICAL.items():
        if dry_run:
            continue
        cursor.execute(
            """
            UPDATE ingredient_master
            SET canonical_unit = ?
            WHERE category = ?
              AND (canonical_unit IS NULL OR trim(canonical_unit) = '');
            """,
            (unit, category),
        )
        updated += cursor.rowcount

    for ingredient_id, unit in CANONICAL_UNIT_BY_ID.items():
        if dry_run:
            continue
        cursor.execute(
            """
            UPDATE ingredient_master
            SET canonical_unit = ?
            WHERE ingredient_id = ?;
            """,
            (unit, ingredient_id),
        )
        updated += cursor.rowcount

    if not dry_run:
        cursor.execute(
            """
            UPDATE ingredient_master
            SET canonical_unit = 'g'
            WHERE canonical_unit IS NULL OR trim(canonical_unit) = '';
            """
        )
        updated += cursor.rowcount

    print(f"[OK]     canonical_unit 갱신 행(누적): {updated if not dry_run else '(dry-run)'}")


def _print_stats(cursor: sqlite3.Cursor) -> None:
    total = cursor.execute("SELECT COUNT(*) FROM ingredient_master").fetchone()[0]
    filled = cursor.execute(
        """
        SELECT COUNT(*) FROM ingredient_master
        WHERE canonical_unit IS NOT NULL AND trim(canonical_unit) != '';
        """
    ).fetchone()[0]
    sample = cursor.execute(
        """
        SELECT ingredient_id, standard_name, category, canonical_unit
        FROM ingredient_master
        WHERE ingredient_id IN ('ING_대파', 'ING_김치', 'ING_양파', 'ING_계란')
        ORDER BY standard_name;
        """
    ).fetchall()
    print("=" * 60)
    print(f"[STATS]  canonical_unit 채움: {filled}/{total}")
    for row in sample:
        print(f"         {row[0]} | {row[1]} | {row[2]} -> {row[3]}")
    print("=" * 60)


def main() -> None:
    parser = argparse.ArgumentParser(description="canonical_unit 마이그레이션")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not DB_PATH.exists():
        raise FileNotFoundError(f"DB 없음: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    print(f"[START]  {DB_PATH}")
    _ensure_column(cursor, dry_run=args.dry_run)
    _apply_updates(cursor, dry_run=args.dry_run)
    if not args.dry_run:
        conn.commit()
    _print_stats(cursor)
    conn.close()


if __name__ == "__main__":
    main()
