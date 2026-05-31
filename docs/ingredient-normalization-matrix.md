# 식재료 정규화 매트릭스 (Task-010)

## 1. 카테고리별 대표 단위 (Base Units)

| 카테고리 | 대표 단위 | 예시 |
|----------|-----------|------|
| 소스/액체류 | **T** (큰술) | 진간장, 국간장, 식용유, 참기름, 물 |
| 가루/다진 양념 | **g** | 다진마늘, 고춧가루, 설탕, 된장 |
| 정육/수산물 | **g** | 돼지고기, 닭봉, 새우 |
| 청과/야채 | **개** | 양파, 감자, 계란 |
| 대파류 | **대** | 대파, 쪽파, 미나리 |
| 두부 | **모** | 두부 |
| 김치 | **포기** | 김치, 배추김치 |
| 생선 통 | **마리** | 동태, 고등어 |

## 2. 핵심 변환 공식

### 소스류 → T

- `ml` → `/ 15`
- `t` (작은술) → `/ 3`
- `컵` → `× 12`

### 가루류 → g

- 다진마늘·설탕 `1T` = **15g**
- 고춧가루 `1T` = **10g**
- 고추장·된장 `1T` = **20g**

### 기타

- 고기 `1근` = **600g**
- 양파 `200g` = **1개**

## 3. 노이즈·단위 오염 방어

- `NOISE_WORDS`: 숟가락, 인분기준, 조리도구 등 → DB에서 **삭제**
- `sanitize_corrupted_unit`: `unit`에 양파·고춧가루 등 재료명이 들어가면 **NULL** 처리 후 `missing_unit`으로 분류

## 4. 스크립트

```powershell
python -m backend.scripts.normalize_ingredients
python -m backend.scripts.normalize_ingredients --dry-run
```

- 구현: `backend/services/ingredient_normalizer.py`
- 배치: `backend/scripts/normalize_ingredients.py`
- 변환 실패 로그: `normalization_errors.log` (탭 구분: `이름`, `amount`, `unit`, `사유`)

## 4. 예외 처리 원칙

- 변환 불가·카테고리 미매칭 → **DB 원본 유지** + 로그 기록
- `missing_amount` / `missing_unit` → 레시피에 수치가 없는 항목 (적당량 등)
