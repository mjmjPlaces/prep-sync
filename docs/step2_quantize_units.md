# Step 2: 모호한 단위 정량화 (`quantize_units.py`)

## 목적

`recipe_ingredients` 약 4,500행의 `unit=NULL`, `적당량`, `조금` 등을  
장보기 합산 가능한 `(amount, unit)`으로 보정합니다.

## 프로젝트 반영 (Gemini 초안 대비)

| Gemini 초안 | 이 프로젝트 |
|-------------|-------------|
| `g, ml, ea` 만 | `g, ml, 개, T, t, 대, 장` … (`SAFE_UNITS` 기반) |
| `ea` | **`개`** 로 정규화 |
| 이름만 | `ingredient_master` **조인** (표준명·카테고리) |
| API만 | **규칙 1차** (`_normalize_amount_from_raw`, BASE_UNITS, vague 프리셋) + LLM 2차 |

## 실행

```powershell
cd "c:\Users\cocak\OneDrive\Vibe_Projects\주간_식단표_가이드"

python -m backend.scripts.quantize_units --rules-only --dry-run
python -m backend.scripts.quantize_units --rules-only
python -m backend.scripts.quantize_units --limit 100          # 샘플
python -m backend.scripts.quantize_units                      # 규칙 + Gemini
```

`.env`: `GEMINI_API_KEY` (LLM 실행 시)

## 규칙 1차 요약

| 패턴 | 처리 |
|------|------|
| `적당량`, `조금`, `약간` … | 재료별 기본 단위 (양념 5g / 1T, 채소 50g, 개수재료 1개 …) |
| `1L`, `500ml`, `1kg` in raw | ml / g 환산 |
| 숫자만 (`2`, `0.5`) | `BASE_UNITS`로 단위 추론 |
| `1/3숟가락` 등 | `_normalize_amount_from_raw` 파싱 |

## 적용 결과 (2026-05-22, rules-only)

| 항목 | 값 |
|------|-----|
| 정량화 타겟 | 4,482행 |
| 규칙 적용 | **4,237행** |
| LLM 대기 | **245행** |
| `적당량`·`조금` + unit NULL | **0행** |
| amount/unit 누락 잔여 | 245행 |

## 다음 단계

- **Step 3**: `shopping_calculator.py` — `ingredient_id` + `ingredient_master` 조인 집계
- 최종 검증: `merge_synonyms` LLM + `quantize_units` LLM 일괄 실행 (선택)
