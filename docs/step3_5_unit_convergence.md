# Step 3.5: 단위 수렴 레이어 (Canonical Unit)

## 목표

동일 `ingredient_id`에 여러 단위(`대`/`g`, `포기`/`T`)가 섞여도  
`ingredient_master.canonical_unit` 하나로 환산 후 **1물품 = 1라인** 집계.

## 파일

| 파일 | 역할 |
|------|------|
| `backend/scripts/migrate_canonical_unit.py` | `canonical_unit` 컬럼 추가·채움 |
| `backend/services/unit_converter.py` | ID별 환산 매트릭스 + `CONVERSION_RATES` |
| `backend/services/shopping_calculator.py` | 수렴 후 `ingredient_id` 단일 키 집계 |
| `backend/models/ingredient_master.py` | ORM 필드 |

## 실행

```powershell
python -m backend.scripts.migrate_canonical_unit
python -m backend.scripts.simulate_weekly_plan --seed 42
```

## 대표 단위 프리셋

| ingredient_id | canonical_unit | 환산 예 |
|---------------|----------------|---------|
| ING_대파 | g | 1대 → 100g |
| ING_김치 | g | 1포기 → 2000g, 1T → 15g |
| ING_양파 | 개 | 200g → 1개 |
| ING_계란 | 개 | 50g → 1개 |

## 마이그레이션 결과 (2026-05-22)

- `canonical_unit` 채움: **1326/1326**

## 다음

Step 4: `mart_products` + 패키지 단위 Ceil 예산
