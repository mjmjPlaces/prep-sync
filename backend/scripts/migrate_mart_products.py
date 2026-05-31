"""
Step 4: mart_products 테이블 신설 및 시드 SKU 적재

사용법 (프로젝트 루트):
    python -m backend.scripts.migrate_mart_products
    python -m backend.scripts.migrate_mart_products --dry-run
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"

# (product_id, ingredient_id, market_name, sales_price, package_qty, package_unit)
# 가격·패키지: 대형마트/쿠팡 로켓프레시 기준 근사치 (2025)
SEED_PRODUCTS: list[tuple[str, str, str, int, float, str]] = [
    # ── 채소·두부 ──
    ("PROD_DAEPA_01", "ING_대파", "[흙대파] 국산 1단", 3200, 700.0, "g"),
    ("PROD_DAEPA_02", "ING_대파", "[흙대파] 3단 박스 (대용량)", 8500, 2100.0, "g"),
    ("PROD_ONION_01", "ING_양파", "[국산] 양파 1망 (대, 6~8개)", 3500, 6.0, "개"),
    ("PROD_ONION_02", "ING_양파", "[국산] 양파 3개입 (소용량)", 1900, 3.0, "개"),
    ("PROD_GARLIC_01", "ING_마늘", "[깐마늘] 200g", 2800, 200.0, "g"),
    ("PROD_GARLIC_02", "ING_마늘", "[깐마늘] 500g 대용량", 5900, 500.0, "g"),
    ("PROD_POTATO_01", "ING_감자", "[국산] 감자 1.5kg (5~6개)", 2900, 5.0, "개"),
    ("PROD_CARROT_01", "ING_당근", "[국산] 당근 500g", 2500, 500.0, "g"),
    ("PROD_BEANSP_01", "ING_콩나물", "[국산] 콩나물 300g", 1200, 300.0, "g"),
    ("PROD_CABBAGE_01", "ING_배추", "[국산] 배추 1포기 (2kg급)", 4500, 1.0, "포기"),
    ("PROD_ZUCCHINI_01", "ING_애호박", "[국산] 애호박 2개", 3200, 2.0, "개"),
    ("PROD_CHILI_01", "ING_청양고추", "[국산] 청양고추 100g", 2200, 100.0, "g"),
    ("PROD_TOFU_01", "ING_두부", "[국산콩] 찌개용 두부 300g", 2100, 300.0, "g"),
    ("PROD_KIMCHI_01", "ING_김치", "[종가집] 포기김치 1kg", 14500, 1000.0, "g"),
    # ── 육류 ──
    ("PROD_PORK_BELLY_01", "ING_돼지삼겹살", "[하이포크] 냉장 삼겹살 600g", 16800, 600.0, "g"),
    ("PROD_PORK_FRONT_01", "ING_돼지앞다리살", "[하이포크] 앞다리살 600g", 8900, 600.0, "g"),
    ("PROD_PORK_NECK_01", "ING_돼지목전지", "[하이포크] 목전지 600g", 9500, 600.0, "g"),
    ("PROD_PORK_MINCE_01", "ING_돼지고기다짐육", "[하이포크] 돼지 다짐육 300g", 4500, 300.0, "g"),
    ("PROD_MINCE_01", "ING_다짐육", "[하이포크] 혼합 다짐육 500g", 6900, 500.0, "g"),
    ("PROD_BEEF_01", "ING_소고기", "[한우] 국거리용 300g", 12000, 300.0, "g"),
    ("PROD_CHICKEN_01", "ING_닭봉", "[냉장] 닭봉 500g", 8900, 500.0, "g"),
    # ── 계란·유제품 ──
    ("PROD_EGG_01", "ING_계란", "[풀무원] 신선란 10구", 4200, 10.0, "개"),
    ("PROD_EGG_02", "ING_계란", "[동물복지] 15구", 5800, 15.0, "개"),
    ("PROD_MILK_01", "ING_우유", "[서울우유] 흰우유 1L", 2800, 1000.0, "ml"),
    ("PROD_CHEESE_01", "ING_치즈", "[체다] 슬라이스 200g", 4500, 200.0, "g"),
    ("PROD_BUTTER_01", "ING_버터", "[엔터키] 버터 100g", 3800, 100.0, "g"),
    # ── 양념·조미료 ──
    ("PROD_SOY_01", "ING_간장", "[샘표] 진간장 860ml", 4500, 860.0, "ml"),
    ("PROD_DOENJANG_01", "ING_된장", "[청정원] 집된장 500g", 3800, 500.0, "g"),
    ("PROD_GOCHU_01", "ING_고추장", "[청정원] 고추장 500g", 4200, 500.0, "g"),
    ("PROD_SESAME_01", "ING_참기름", "[백세] 참기름 160ml", 8900, 160.0, "ml"),
    ("PROD_OIL_01", "ING_식용유", "[백세] 심표 900ml", 5200, 900.0, "ml"),
    ("PROD_SALT_01", "ING_소금", "[천일] 왕소금 1kg", 2800, 1000.0, "g"),
    ("PROD_SUGAR_01", "ING_설탕", "[백설] 하얀설탕 1kg", 2200, 1000.0, "g"),
    ("PROD_MIRIM_01", "ING_미림", "[롯데] 미림 500ml", 3500, 500.0, "ml"),
    ("PROD_FISHSAUCE_01", "ING_멸치액젓", "[암초] 멸치액젓 900ml", 6800, 900.0, "ml"),
    # ── 통조림·가공·곡류 ──
    ("PROD_TUNA_01", "ING_참치통조림", "[동원] 고추참치 85g×4팩", 5600, 340.0, "g"),
    ("PROD_SPAM_01", "ING_스팸", "[CJ] 스팸 클래식 200g", 3900, 200.0, "g"),
    ("PROD_CORN_01", "ING_옥수수콘", "[동원] 옥수수콘 340g", 2200, 340.0, "g"),
    ("PROD_FLOUR_01", "ING_밀가루", "[백설] 중력분 1kg", 3200, 1000.0, "g"),
    ("PROD_NOODLE_01", "ING_당면", "[오뚜기] 당면 600g", 4500, 600.0, "g"),
    ("PROD_PASTA_01", "ING_스파게티면", "[바illa] 스파게티 500g", 3900, 500.0, "g"),
    ("PROD_RAMEN_01", "ING_라면", "[농심] 신라면 5봉", 4500, 5.0, "봉"),
    ("PROD_BREAD_01", "ING_식빵", "[삼립] 식빵 1봉", 3200, 1.0, "장"),
    ("PROD_MUSH_01", "ING_팽이버섯", "[팽이버섯] 150g", 1500, 150.0, "g"),
    ("PROD_MUSH_02", "ING_느타리버섯", "[느타리버섯] 200g", 1800, 200.0, "g"),
    # ── 채소·허브 (추가) ──
    ("PROD_BUCHU_01",   "ING_부추",   "[국산] 부추 1단 (약 150g)",          1800, 150.0,  "g"),
    ("PROD_BUCHU_02",   "ING_부추",   "[국산] 부추 2단 묶음",               3000, 300.0,  "g"),
    ("PROD_KKAENNIP_01","ING_깻잎",   "[국산] 깻잎 1봉 (30장)",             1500,  30.0,  "장"),
    ("PROD_SSSANG_01",  "ING_쑥갓",   "[국산] 쑥갓 1단 (150g)",             2000, 150.0,  "g"),
    ("PROD_MINARI_01",  "ING_미나리", "[국산] 미나리 1단 (200g)",            2500, 200.0,  "g"),
    ("PROD_KCCHAE_01",  "ING_청경채", "[국산] 청경채 300g",                  2200, 300.0,  "g"),
    ("PROD_SWEETPOT_01","ING_고구마", "[국산] 고구마 1.5kg (5~6개)",         4500,   5.0,  "개"),
    ("PROD_CABBAGE2_01","ING_양배추", "[국산] 양배추 1통 (1.5kg)",           3500,   1.0,  "개"),
    ("PROD_CABBAGE2_02","ING_양배추", "[국산] 양배추 반통 (700g)",           2200, 700.0,  "g"),
    ("PROD_PEPPER_01",  "ING_피망",   "[국산] 피망 3개입",                   2500,   3.0,  "개"),
    ("PROD_PAPRIKA_01", "ING_파프리카","[국산] 파프리카 2개입",              3200,   2.0,  "개"),
    ("PROD_SHIIT_01",   "ING_표고버섯","[국산] 표고버섯 200g",               3800, 200.0,  "g"),
    # ── 해산물 (추가) ──
    ("PROD_SHRIMP_01",  "ING_새우",   "[냉동] 중하 500g",                    8900, 500.0,  "g"),
    ("PROD_SHRIMP_02",  "ING_새우",   "[냉동] 칵테일새우 300g (소용량)",     5900, 300.0,  "g"),
    ("PROD_SQUID_01",   "ING_오징어", "[국산] 오징어 2마리",                  6500,   2.0,  "마리"),
    ("PROD_CLAM_01",    "ING_바지락", "[국산] 바지락 300g",                   4500, 300.0,  "g"),
    # ── 육류 (추가) ──
    ("PROD_CHICKEN_02", "ING_닭고기", "[냉장] 닭볶음용 800g",               10900, 800.0,  "g"),
    ("PROD_SPARERIBS_01","ING_돼지갈비","[냉장] 돼지갈비 700g",              12800, 700.0,  "g"),
    ("PROD_PORK_HIND_01","ING_돼지뒷다리살","[하이포크] 뒷다리살 600g",       8200, 600.0,  "g"),
    # ── 곡류·전분 (추가) ──
    ("PROD_RICE_01",    "ING_쌀",     "[국산] 백미 5kg",                    18000,5000.0,  "g"),
    ("PROD_RICE_02",    "ING_쌀",     "[국산] 백미 10kg (대용량)",           34000,10000.0, "g"),
    ("PROD_STARCH_01",  "ING_감자전분","[백설] 감자전분 500g",                3500, 500.0,  "g"),
    ("PROD_BUCHIM_01",  "ING_부침가루","[오뚜기] 부침가루 1kg",               4200,1000.0,  "g"),
    # ── 육수·소스 (추가) ──
    ("PROD_BROTH_01",   "ING_사골육수","[동원] 사골곰탕 500ml (팩)",          4500, 500.0,  "ml"),
    ("PROD_BROTH_02",   "ING_사골육수","[청정원] 사골육수 1L (대용량팩)",     7800,1000.0,  "ml"),
    ("PROD_KETCHUP_01", "ING_케찹",   "[하인즈] 토마토케첩 500g",            4800, 500.0,  "g"),
    ("PROD_MAYO_01",    "ING_마요네즈","[오뚜기] 마요네즈 450g",              5600, 450.0,  "g"),
]


def main() -> None:
    parser = argparse.ArgumentParser(description="mart_products 마이그레이션")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not DB_PATH.exists():
        raise FileNotFoundError(f"DB 없음: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    print(f"[START]  {DB_PATH}")
    if args.dry_run:
        print(f"[DRY]    CREATE mart_products + INSERT {len(SEED_PRODUCTS)} rows")
        conn.close()
        return

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS mart_products (
            product_id TEXT PRIMARY KEY,
            ingredient_id TEXT NOT NULL,
            market_name TEXT NOT NULL,
            sales_price INTEGER NOT NULL,
            package_qty REAL NOT NULL,
            package_unit TEXT NOT NULL,
            FOREIGN KEY (ingredient_id) REFERENCES ingredient_master(ingredient_id)
        );
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_mart_products_ingredient_id
        ON mart_products (ingredient_id);
        """
    )

    cursor.executemany(
        """
        INSERT OR REPLACE INTO mart_products (
            product_id, ingredient_id, market_name,
            sales_price, package_qty, package_unit
        ) VALUES (?, ?, ?, ?, ?, ?);
        """,
        SEED_PRODUCTS,
    )
    seed_ids = {row[0] for row in SEED_PRODUCTS}
    placeholders = ",".join("?" * len(seed_ids))
    cursor.execute(
        f"DELETE FROM mart_products WHERE product_id NOT IN ({placeholders});",
        list(seed_ids),
    )
    conn.commit()

    count = cursor.execute("SELECT COUNT(*) FROM mart_products").fetchone()[0]
    print(f"[OK]     mart_products {count}개 SKU 적재")
    for row in cursor.execute(
        "SELECT ingredient_id, market_name, sales_price, package_qty, package_unit "
        "FROM mart_products ORDER BY ingredient_id"
    ).fetchall():
        print(f"         {row[0]} | {row[2]:,}원 / {row[3]}{row[4]} | {row[1][:40]}")
    conn.close()


if __name__ == "__main__":
    main()
