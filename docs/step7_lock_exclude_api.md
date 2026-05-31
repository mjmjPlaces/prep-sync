# Step 7: Lock / Exclude API

## 엔드포인트

```
POST /meal-plan/budget
Content-Type: application/json
```

`GET /meal-plan/budget` — Lock/Exclude 없이 쿼리만 (하위 호환)

## Request (`BudgetPlanRequest`)

```json
{
  "target_budget": 50000,
  "total_meals": 14,
  "seed": 42,
  "locked_recipe_ids": [782, 254],
  "excluded_recipe_ids": [100, 200],
  "excluded_keywords": ["매운", "마라"]
}
```

| 필드 | 설명 |
|------|------|
| `locked_recipe_ids` | 반드시 포함 (순서 유지, 장바구니 기선점) |
| `excluded_recipe_ids` | 후보에서 제거 |
| `excluded_keywords` | 제목 부분 문자열 매칭 시 제거 |

## Response 추가 필드

- `locked_recipe_ids_applied` — 실제 반영된 Lock ID
- `candidate_pool_size` — 필터 후 Greedy 후보 수
- `warnings` — Lock 충돌·예산 초과·조기 종료 등

## 엔진 흐름

1. DB 로드 → **Exclude** 필터 → `filtered_recipes`
2. **Lock** 선점 → `selected_ids` + recent 큐 + 기선 장바구니
3. Lock 없으면 기존처럼 1끼 무작위 시드
4. Greedy 루프 (`filtered_recipes`만 탐색)

## 예시 (curl)

```bash
curl -X POST http://127.0.0.1:8000/meal-plan/budget \
  -H "Content-Type: application/json" \
  -d "{\"target_budget\":50000,\"total_meals\":14,\"seed\":42,\"locked_recipe_ids\":[782],\"excluded_keywords\":[\"매운\"]}"
```

## 프론트 연동 (다음)

- Lock: 레시피 카드 고정 핀
- Exclude: 제외 목록 state → POST body
