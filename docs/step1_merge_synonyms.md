# Step 1: LLM 기반 동의어 통합 (`merge_synonyms.py`)

## 목적

`ingredient_master`의 중복 표준명(다진마늘/마늘, 고춧/고운고춧 등)을 하나의 `ingredient_id`로 묶고, `recipe_ingredients.ingredient_id` FK를 자동 갱신합니다.

## 프로젝트 반영 사항 (Gemini 초안 대비)

| Gemini 초안 | 이 프로젝트 |
|-------------|-------------|
| `IngredientMaster` | `ingredient_master` (snake_case) |
| `google.genai` | `google.generativeai` (`migrate_ingredients_master.py`와 동일) |
| `current_id` 1:1 매핑 | **그룹 단위** `ingredient_ids[]` (2개 이상만 병합) |
| 배치 40개 이름만 | **카테고리별** 배치 + 규칙 프리셋 1차 |

## 실행 순서

```powershell
# 프로젝트 루트
cd "c:\Users\cocak\OneDrive\Vibe_Projects\주간_식단표_가이드"

# 1) 규칙만 (API 키 불필요) — 권장 1차
python -m backend.scripts.merge_synonyms --rules-only

# 2) 결과 확인 (dry-run)
python -m backend.scripts.merge_synonyms --dry-run

# 3) Gemini 추가 병합 (.env에 GEMINI_API_KEY)
python -m backend.scripts.merge_synonyms

# 옵션
python -m backend.scripts.merge_synonyms --batch-size 50 --sleep 5
```

## 규칙 프리셋 예시

- `다진마늘`, `통마늘`, `편마늘` → `마늘`
- `국거리용소고기`, `다진소고기` → `소고기`
- `고춧`, `고운고춧`, `굵은고춧` … → `고춧가루`
- `진간장`, `국간장` → `간장`
- 접두사 `다진`/`통`/`굵은` 제거 후 기존 표준명이 있으면 병합

## 적용 결과 (2026-05-22, rules-only)

| 항목 | 값 |
|------|-----|
| 병합 전 | 1,361종 |
| 병합 후 | **1,326종** (−35) |
| FK 연결 | 12,530 / 12,530 |

LLM 2차 실행 시 추가 압축 가능 (카테고리별 배치, 배치 간 5초 sleep).

## 다음 단계

- **Step 2**: `quantize_units.py` — `unit IS NULL` / 조금·적당량 정량화
- **Step 3**: `shopping_calculator.py` — `ingredient_id` + `ingredient_master` 조인 집계
