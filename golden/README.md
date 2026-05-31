# 골든 레퍼런스 (Golden Reference)

크롤링·파싱된 식재료가 합리적인지 검증하는 **정답지**입니다.

## 파일

| 파일 | 역할 |
|------|------|
| `golden_ingredients.tsv` | 식재료명·별칭·허용단위·3~4인 계량 범위 |
| `ingredient_validator.py` | TSV 로드 + name/unit/qty 검증 |
| `unknown_names.tsv` | 검증 후 생성 — TSV 보완 후보 |

## DB 전체 검증

```powershell
python -m backend.scripts.validate_golden_ingredients
python -m backend.scripts.validate_golden_ingredients --export-unknown golden/unknown_names.tsv
python -m backend.scripts.validate_golden_ingredients --quarantine golden/quarantine.jsonl
```

## TSV 보완 루프

1. 검증 실행 → `unknown_names.tsv` 확인
2. 자주 나오는 미등록명을 `golden_ingredients.tsv`에 추가
3. 재검증 → 이름 매칭률 상승 확인

## 파이프라인 연동 (향후)

`clean_ingredient_list()` 직후 또는 DB INSERT 전:

```python
from golden.ingredient_validator import GoldenIngredientValidator

validator = GoldenIngredientValidator()
result = validator.validate(name, str(amount or ""), unit or "")
if not result.is_valid:
    # quarantine / LLM 2차 보정
    ...
```

## 자가 테스트

```powershell
python golden/ingredient_validator.py
```
