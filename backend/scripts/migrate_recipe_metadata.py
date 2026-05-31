#!/usr/bin/env python3
"""
레시피 메타데이터 컬럼 추가 마이그레이션 스크립트

기존 recipes 테이블에 다음 컬럼을 추가:
- meal_time (String): '아침', '점심', '저녁', '무관'
- is_spicy (Boolean): 매운지 여부
- prep_time_mins (Integer): 예상 조리 시간(분)
"""

import sqlite3
from pathlib import Path


def migrate_recipe_metadata():
    """recipes 테이블에 메타데이터 컬럼 추가"""
    db_path = Path(__file__).parent.parent.parent / "data" / "mealplan.db"
    
    if not db_path.exists():
        print(f"[ERROR] Database not found: {db_path}")
        return False
    
    conn = sqlite3.connect(str(db_path))
    cursor = conn.cursor()
    
    print("[INFO] Checking existing schema...")
    cursor.execute("PRAGMA table_info(recipes)")
    existing_columns = {row[1] for row in cursor.fetchall()}
    
    # Add columns if they don't exist
    columns_to_add = [
        ("meal_time", "TEXT"),
        ("is_spicy", "INTEGER"),  # SQLite stores boolean as 0/1
        ("prep_time_mins", "INTEGER"),
    ]
    
    added_count = 0
    for col_name, col_type in columns_to_add:
        if col_name not in existing_columns:
            print(f"[ADD] Adding column: {col_name} ({col_type})")
            try:
                cursor.execute(f"ALTER TABLE recipes ADD COLUMN {col_name} {col_type}")
                added_count += 1
            except sqlite3.Error as e:
                print(f"[WARN] Error adding {col_name}: {e}")
        else:
            print(f"[OK] Column already exists: {col_name}")
    
    conn.commit()
    conn.close()
    
    print(f"\n[DONE] Migration complete! Added {added_count} new columns.")
    return True


if __name__ == "__main__":
    migrate_recipe_metadata()
