# Step 4: mart_products + 패키지 Ceil 예산

## 목표

`ingredient_id`별 실물 SKU를 연결하고, 필요량을 패키지 단위로 **올림(Ceil)** 해 실제 장보기 비용을 산출합니다.

예: 대파 1360g 필요, SKU 700g/3,200원 → `ceil(1360/700)=2`팩 → **6,400원**

## 실행

```powershell
python -m backend.scripts.migrate_mart_products
python -m backend.scripts.simulate_weekly_plan --seed 42
```

## 스키마

```sql
mart_products (
  product_id TEXT PK,
  ingredient_id TEXT FK → ingredient_master,
  market_name TEXT,
  sales_price INTEGER,      -- 패키지 1개 가격
  package_qty REAL,
  package_unit TEXT         -- canonical_unit과 동일 권장
)
```

## 시드 SKU (11종)

| ingredient_id | 패키지 | 가격 |
|---------------|--------|------|
| ING_대파 | 700g | 3,200원 |
| ING_김치 | 1000g | 14,500원 |
| ING_양파 | 6개 | 3,500원 |
| ING_돼지삼겹살 | 600g | 16,800원 |
| ING_계란 | 10개 | 4,200원 |
| … | | |

SKU 없음 → 레거시 MOCK 가격 → 없으면 **4,000원** 폴백

## API 응답 필드 (추가)

`ShoppingItemOut`: `product_id`, `market_product_name`, `buy_packages`, `package_qty`, `package_unit`, `unit_price`

`estimated_cost` = 패키지 올림 적용 최종 금액
