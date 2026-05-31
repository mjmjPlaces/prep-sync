# Step 5: 예산 제약 식단 추천 (`recommendation_engine.py`)

## 목표

**5만 원 예산 → 잔여 식재료 돌려막기 최대화** Greedy 식단 조합.

이미 장바구니에 담긴 `ingredient_id`를 다음 레시피가 많이 쓰면 Reuse Score ↑ → 추가 지출 ↓.

## 알고리즘 (Step 5.5)

1. **첫 끼니**: 단독 Ceil 예산 ≤ `target_budget` 후보 중 무작위
2. **스코어**: `Score = (Reuse Ratio × 1000) − Marginal Cost`
3. **소프트 마진**: `step ≥ 12`(13번째 끼니 선택~)일 때 한도 `× 1.15` (57,500원)
4. 후보 풀: Reuse 1차 상위 80개만 marginal·스코어 계산 (캐시 유지)
5. `temp_budget > dynamic_limit` 후보 제외, 최고 점수 1개 추가

## 실행

```powershell
python -m backend.services.recommendation_engine
python -m backend.services.recommendation_engine --budget 50000 --meals 14 --seed 42
```

## API

```
GET /meal-plan/budget?target_budget=50000&total_meals=14&seed=42
```

## 응답

`BudgetMealPlanResponse`: `selected_recipes`, `items_to_buy`, `total_budget`, `target_budget`, `warnings`
