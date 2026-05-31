# Step 6: 식단 다양성 패널티

## 수식

```text
Score = (Reuse × 1000) − Marginal Cost − Diversity Penalty
```

| 조건 | 패널티 |
|------|--------|
| 직전 끼니와 `recipe_type` 동일 | −500 |
| 2끼 전과 `recipe_type` 동일 | −250 |
| 직전 끼니와 `protein_cluster` 동일 (돼지/소/닭/생선) | −300 |
| 2끼 전 단백질 동일 | −150 |

## 분류 (`classify_recipe_type`)

- `국/찌개` — 찌개·국·탕·칼국수 …
- `메인요리` — 볶음·구이·삼겹·불고기 …
- `한그릇` — 밥·덮밥·죽
- `면/분식` — 면·떡볶이
- `반찬` — 기타

## 실행

```powershell
python -m backend.services.recommendation_engine --budget 50000 --meals 14 --seed 42
python -m backend.services.recommendation_engine --no-diversity   # 비교용
```

API: `GET /meal-plan/budget` — 응답 `recipe_type_flow`, `recipe_type` per recipe

## 다음

프론트: 식단 **Lock / Exclude** API 스펙 (Step 7)
