# 주간_식단표_가이드 — Gemini 갭 분석용 자료 (복붙용)

## 0. 프로젝트 한 줄 요약

Tistory 블로그 레시피 782건을 크롤링 → 규칙/Gemini 파싱 → SQLite DB → FastAPI 주간식단·장보기 API → Next.js UI.
**4개 마스터 테이블(식재료·레시피·매핑·마트상품)은 아직 없음.** 현재는 `recipes` + `recipe_ingredients` 2테이블만 존재.

---

## 1. 현재 데이터 파이프라인 (실제 구현)

```
[1] raw_data/tistory_blog/{post_id}.json     ← 크롤 원본 (782개)
         ↓  data_pipeline/tistory_blog_scraper.py
[2] data_pipeline/llm_parser.py
         blog-batch-rules (규칙) / blog-batch (Gemini)
         ↓
[3] processed_data/parsed_blog_recipes.jsonl  ← 파싱 결과 (782줄)
         ↓  backend/scripts/seed_blog_recipes.py (+ clean_ingredient_list)
[4] SQLite data/mealplan.db
         recipes (782) + recipe_ingredients (12,530)
         ↓  backend/scripts/clean_ingredients_db.py
         ↓  backend/scripts/normalize_ingredients.py
[5] Runtime
         GET /plan  →  generate_shopping_list()  →  Next.js localhost:3000
```

---

## 2. 스크립트·모듈 인벤토리

### 2-A. 데이터 수집 (data_pipeline/)

| 파일 | 역할 | 실행 예 |
|------|------|---------|
| `tistory_blog_scraper.py` | Tistory 글 크롤 → `raw_data/tistory_blog/*.json` | `python data_pipeline/tistory_blog_scraper.py` |
| `llm_parser.py` | 블로그/유튜브 → JSONL (규칙·Gemini) | `python data_pipeline/llm_parser.py blog-batch-rules` |
| `youtube_scraper.py` | 유튜브 메타·자막 (보조) | - |
| `sample_validate.py` | 샘플 검증 | - |

**llm_parser 핵심 로직 (규칙 모드):**
- `_extract_ingredient_lines(body)` — `[재료]` 섹션·`이름: 분량` 패턴 추출
- `add_pair()` → `parse_ingredient_display_name()` (이름 정리)
- `clean_ingredient_list()` (중복·노이즈 1차)
- 출력: `parsed_blog_recipes.jsonl`

### 2-B. DB·정규화 (backend/scripts/)

| 파일 | 역할 |
|------|------|
| `init_db.py` | 테이블 생성 |
| `seed_blog_recipes.py` | JSONL → DB 적재 |
| `clean_ingredients_db.py` | `ingredient_cleanup` 전체 재적용·노이즈 행 삭제 |
| `normalize_ingredients.py` | 단위 환산·BASE_UNITS 적용 |
| `audit_ingredients_db.py` | 5종 이상 탐지 리포트 |
| `analyze_unknowns.py` | normalization_errors → BASE_UNITS 제안 |
| `simulate_weekly_plan.py` | 14끼 랜덤 + Markdown 장바구니 |

### 2-C. 비즈니스 로직 (backend/services/)

| 파일 | 역할 |
|------|------|
| `ingredient_cleanup.py` | 노이즈·URL·12자 제한·괄호 제거·PANTRY/IGNORE |
| `ingredient_name_parser.py` | 콜론·분수·조리문장 이름 분리 |
| `ingredient_meat_resolver.py` | 불고기용·돼지/소 맥락 판별 |
| `ingredient_normalizer.py` | BASE_UNITS, CONVERSION_RATES, 단위 환산 |
| `ingredient_unit_policy.py` | 육수 ml, 콩나물 g, 현실 단위 보정 |
| `shopping_calculator.py` | 장바구니 합산·PANTRY·단위 통합 |

### 2-D. API·UI

| 파일 | 역할 |
|------|------|
| `backend/main.py` | FastAPI, CORS, `GET /plan` |
| `backend/routers/meal_plan.py` | `GET /meal-plan/weekly` |
| `frontend/app/page.tsx` | 주간식단·장보기 UI |

---

## 3. 현재 DB 스키마 vs 목표 4마스터 테이블

### 현재 (SQLite)

```sql
-- recipes
id, post_id(UNIQUE), source, source_url, source_title, title, servings,
body_len, parse_model, created_at, updated_at

-- recipe_ingredients  (레시피별 인스턴스 — 마스터 식재료 ID 없음)
id, recipe_id(FK), sort_order, name, amount_raw, amount, unit
```

### 목표 (Gemini 설계 가정) — **미구현**

| 마스터 | 현재 대응 | 갭 |
|--------|-----------|-----|
| **식재료 master** | `recipe_ingredients.name` 문자열 직접 저장 | canonical_id 없음, 동의어·오타 분산 |
| **레시피 master** | `recipes` 테이블 | 있음 (post_id 기준) |
| **레시피↔식재료 매핑** | `recipe_ingredients` | amount/unit이 레시피 종속, master FK 없음 |
| **마트 상품** | 없음 | MOCK_PRICES 하드코딩만 |

---

## 4. 데이터 샘플

### 샘플 A — 크롤 원본 (`raw_data/tistory_blog/46.json` 요약)

```json
{
  "post_id": "46",
  "url": "https://chef-choice.tistory.com/46",
  "title": "닭꼬치 레시피, 길거리 닭꼬치 집에서 만드는 방법",
  "body_len": 1315,
  "body": "... 재료\\n2\\n인분 기준 ... 닭다리살\\n: 750g\\n허브솔트\\n: 1/3\\n숟가락 ... 허브솔트는 기호에 따라 ... 앞뒤로 구워주기 ..."
}
```

**파싱 난이도:** 줄바꿈 파편화, 조리문장이 재료로 섞임 (`허브솔트는기호에따라`, `앞뒤로구워주기`).

---

### 샘플 B — 파싱 JSONL 1줄 (`processed_data/parsed_blog_recipes.jsonl`)

```json
{
  "post_id": "10",
  "source": "tistory_blog",
  "source_url": "https://chef-choice.tistory.com/10",
  "source_title": "삼겹살 김치찜, 백종원 선생님 레시피를 응용해서 만드는 방법",
  "recipe": {
    "title": "삼겹살 김치찜, 백종원 선생님 레시피를 응용해서 만드는 방법",
    "servings": 3,
    "ingredients": [
      {"name": "통삼겹", "amount_raw": "600g(약 2줄)", "amount": 600.0, "unit": "g"},
      {"name": "통후추", "amount_raw": "조금", "amount": null, "unit": null},
      {"name": "김치", "amount_raw": "1/4 포기", "amount": 0.25, "unit": "포기"},
      {"name": "물", "amount_raw": "약 3 컵", "amount": 3.0, "unit": "컵"}
    ]
  }
}
```

---

### 샘플 C — DB 정제 후 (`recipe_ingredients` 실측)

```json
{
  "post_id": "10",
  "title": "삼겹살 김치찜, 백종원 선생님 레시피를 응용해서 만드는 방법",
  "servings": 3,
  "ingredients": [
    {"name": "돼지삼겹살", "amount_raw": "600g(약 2줄)", "amount": 600.0, "unit": "g"},
    {"name": "후추", "amount_raw": "조금", "amount": null, "unit": null},
    {"name": "김치", "amount_raw": "1/4 포기", "amount": 1.0, "unit": "포기"},
    {"name": "된장", "amount_raw": "1 숟가락", "amount": 20.0, "unit": "g"},
    {"name": "마늘", "amount_raw": "1 숟가락", "amount": 15.0, "unit": "g"}
  ]
}
```

**정제로 바뀐 점:** `통삼겹`→`돼지삼겹살`, `통후추`→`후추`, `다진마늘`→`마늘`(장보기 PANTRY), `unit=NULL` 다수.

---

### 샘플 D — 장보기 합산 출력 (shopping_calculator 규칙)

```json
{
  "items_to_buy": [
    {"name": "양파", "total_amount": 5.5, "unit": "개"},
    {"name": "돼지불고기앞다리살", "total_amount": 600, "unit": "g"}
  ],
  "optional_pantry": ["소금", "간장", "마늘", "식용유"],
  "pantry_items": ["후추", "참깨"],
  "estimated_total_budget": 42840
}
```

**규칙:** IGNORE(물), PANTRY(소금·간장·…), g→개 환산(양파/200), 고기→g, 분수 파싱.

---

### 샘플 E — CSV 형태 (식재료 행 flat, DB 일부)

```csv
post_id,recipe_title,ingredient_name,amount_raw,amount,unit
10,삼겹살 김치찜...,돼지삼겹살,600g(약 2줄),600,g
10,삼겹살 김치찜...,후추,조금,,
46,닭꼬치...,닭다리살,750g,750,g
46,닭꼬치...,허브솔트,1/3 숟가락,0.33,T
```

---

## 5. 통계 (2026-05 기준)

| 항목 | 수량 |
|------|------|
| 크롤 원본 | 782 JSON |
| 파싱 JSONL | 782 줄 |
| DB recipes | 782 |
| DB recipe_ingredients | 12,530 |
| normalization_errors.log | 0줄 |
| audit: unit=NULL | ~4,500행 (조금·적당량) |
| audit: 단위 파편화 | ~425 종 |

---

## 6. Gemini 갭 분석 시 질문 포인트

1. `ingredients_master(id, canonical_name, default_unit, category)` 도입 시 기존 `recipe_ingredients.name` 마이그레이션 전략?
2. `recipe_ingredient_lines(recipe_id, ingredient_id, amount, unit)` vs 현재 wide 테이블?
3. `mart_products(ingredient_id, sku, price, pack_size)` — MOCK_PRICES 대체 경로?
4. 파서(`llm_parser`) vs 정제(`ingredient_cleanup`) 경계 — 어디까지 원천 수정 vs 런타임만?
5. LLM 재파싱 필요 범위: blog-batch-fill만 vs 전체 재시드?

---

## 7. 주요 실행 명령 (재현)

```powershell
# 파싱 (규칙)
python data_pipeline/llm_parser.py blog-batch-rules

# DB
python -m backend.scripts.init_db
python -m backend.scripts.seed_blog_recipes
python -m backend.scripts.clean_ingredients_db
python -m backend.scripts.normalize_ingredients

# Step 1: 동의어 통합 (ingredient_master 압축)
python -m backend.scripts.merge_synonyms --rules-only          # API 없이 규칙만
python -m backend.scripts.merge_synonyms --dry-run             # LLM+규칙 시뮬
python -m backend.scripts.merge_synonyms                       # 규칙 + Gemini

# Step 2: 모호한 분량·단위 정량화
python -m backend.scripts.quantize_units --rules-only
python -m backend.scripts.quantize_units --dry-run
python -m backend.scripts.quantize_units

# Step 3: 장보기 — ingredient_id 집계
python -m backend.scripts.simulate_weekly_plan --seed 42

# Step 3.5: canonical_unit 단위 수렴
python -m backend.scripts.migrate_canonical_unit

# Step 4: mart_products + Ceil 예산
python -m backend.scripts.migrate_mart_products

# Step 5~6: 예산 역추적 + 다양성 패널티
python -m backend.services.recommendation_engine --budget 50000 --meals 14 --seed 42

# Step 7: Lock / Exclude
# POST /meal-plan/budget  (body: BudgetPlanRequest)

# Step 8~9: 프론트 (예산 맞춤 · 스켈레톤 로딩)
cd frontend && npm run dev

# 검증
python -m backend.scripts.audit_ingredients_db
python -m backend.scripts.simulate_weekly_plan --seed 42

# 서버
python -m uvicorn backend.main:app --reload --port 8000
cd frontend && npm run dev
```

---

## 8. 파일 경로 체크리스트 (공유 시 첨부 권장)

```
data_pipeline/llm_parser.py          # ~1386 lines, 파서 핵심
backend/services/ingredient_cleanup.py
backend/services/ingredient_normalizer.py
backend/services/shopping_calculator.py
backend/scripts/seed_blog_recipes.py
backend/models/recipe.py
processed_data/parsed_blog_recipes.jsonl   # 782 lines
raw_data/tistory_blog/46.json              # 노이즈 사례
```
