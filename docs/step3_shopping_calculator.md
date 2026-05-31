# Step 3: `shopping_calculator.py` — ingredient_id 기반 집계

## 변경 요약

| 이전 | 이후 |
|------|------|
| `name` 텍스트로 합산 | **`ingredient_id` + 대표 단위** 로 합산 |
| recipe dict ingredients만 | `recipes.id` 있으면 **DB JOIN** (`ingredient_master`) 우선 |
| MOCK_PRICES 이름만 | **`MOCK_PRICES_BY_ID`** (`ING_양파` 등) 우선 조회 |

## 핵심 함수

- `generate_shopping_list(recipes)` — 기존 API 유지, 내부 ID 집계
- `generate_shopping_list_for_recipe_ids(recipe_ids)` — ID만 전달 시 stub 레시피로 DB 조회
- `_fetch_ingredients_for_recipe_ids()` — SQLite JOIN 쿼리

## 라우터 연동

`_recipe_to_calc_dict`에 `id`, `ingredient_id` 포함 (`shopping.py`, `simulate_weekly_plan.py`).

## 검증

```powershell
python -m backend.scripts.simulate_weekly_plan --seed 42
python -m uvicorn backend.main:app --reload --port 8000
```

## 응답 필드 (추가)

`ShoppingItemOut`: `ingredient_id`, `category` (optional)

## 다음 (4단계)

`mart_products` 테이블 + `MOCK_PRICES_BY_ID` 실가격 연동
