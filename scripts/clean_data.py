"""
ingredients 테이블 NULL 영양 성분(탄수화물·단백질·지방) 정제

ingredient_master에서 ingredients 행을 시드한 뒤, Gemini로 100g 기준 g 값을 추론·UPDATE.

사용법 (프로젝트 루트):
    python scripts/clean_data.py --dry-run
    python scripts/clean_data.py --seed-only
    python scripts/clean_data.py --rules-only   # API 없이 (조회·시드만)
    python scripts/clean_data.py
    python scripts/clean_data.py --limit 245 --batch-size 25
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import create_engine, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env")

from backend.database.connection import DATABASE_URL  # noqa: E402
from backend.models import Base, Ingredient, IngredientMaster  # noqa: E402

logger = logging.getLogger(__name__)

DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"
BATCH_SLEEP_SEC = 13.0  # Gemini free tier: 5 RPM (gemini-2.5-flash)
GEMINI_MODEL = "gemini-2.5-flash"

# gemini-2.5-flash 대략 단가 (USD / 1M tokens, 2025 기준 공개 요금)
INPUT_USD_PER_1M = 0.075
OUTPUT_USD_PER_1M = 0.30

NUTRITION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "ingredient_id": {"type": "string"},
                    "carbs_g": {"type": "number"},
                    "protein_g": {"type": "number"},
                    "fat_g": {"type": "number"},
                },
                "required": ["ingredient_id", "carbs_g", "protein_g", "fat_g"],
            },
        }
    },
    "required": ["items"],
}


class NutritionLine(BaseModel):
    ingredient_id: str
    carbs_g: float = Field(ge=0, le=100)
    protein_g: float = Field(ge=0, le=100)
    fat_g: float = Field(ge=0, le=100)

    @field_validator("carbs_g", "protein_g", "fat_g")
    @classmethod
    def round_macros(cls, v: float) -> float:
        return round(float(v), 2)


class NutritionBatchResponse(BaseModel):
    items: list[NutritionLine] = Field(default_factory=list)


@dataclass
class ApiUsageTracker:
    api_calls: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    failed_batches: int = 0
    skipped_rows: int = 0

    def add_response(self, response: Any) -> None:
        self.api_calls += 1
        meta = getattr(response, "usage_metadata", None)
        if meta is None:
            return
        self.prompt_tokens += int(getattr(meta, "prompt_token_count", 0) or 0)
        self.output_tokens += int(getattr(meta, "candidates_token_count", 0) or 0)
        self.total_tokens += int(getattr(meta, "total_token_count", 0) or 0)

    @property
    def estimated_cost_usd(self) -> float:
        return (
            self.prompt_tokens / 1_000_000 * INPUT_USD_PER_1M
            + self.output_tokens / 1_000_000 * OUTPUT_USD_PER_1M
        )


def sync_database_url() -> str:
    url = DATABASE_URL.strip()
    if url.startswith("sqlite+aiosqlite"):
        return url.replace("sqlite+aiosqlite", "sqlite", 1)
    if url.startswith("postgresql+asyncpg"):
        return url.replace("postgresql+asyncpg", "postgresql+psycopg2", 1)
    return url or f"sqlite:///{DB_PATH.as_posix()}"


def create_session_factory() -> sessionmaker[Session]:
    engine = create_engine(sync_database_url(), echo=False)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def seed_ingredients_from_master(session: Session, *, dry_run: bool) -> int:
    """ingredient_master → ingredients (영양 NULL) 시드."""
    existing = {
        row[0]
        for row in session.execute(select(Ingredient.ingredient_id)).all()
    }
    masters = session.execute(
        select(
            IngredientMaster.ingredient_id,
            IngredientMaster.standard_name,
            IngredientMaster.category,
        )
    ).all()

    to_insert: list[Ingredient] = []
    for ingredient_id, standard_name, category in masters:
        if ingredient_id in existing:
            continue
        to_insert.append(
            Ingredient(
                ingredient_id=ingredient_id,
                name=standard_name,
                category=category,
                carbs_g=None,
                protein_g=None,
                fat_g=None,
            )
        )

    if dry_run:
        logger.info("[SEED] dry-run: would insert %s rows", len(to_insert))
        return len(to_insert)

    if to_insert:
        session.add_all(to_insert)
        session.commit()
    logger.info("[SEED] inserted %s rows from ingredient_master", len(to_insert))
    return len(to_insert)


def count_null_nutrition(session: Session) -> dict[str, int]:
    null_filter = or_(
        Ingredient.carbs_g.is_(None),
        Ingredient.protein_g.is_(None),
        Ingredient.fat_g.is_(None),
    )
    total = session.scalar(select(func.count()).select_from(Ingredient)) or 0
    missing = session.scalar(
        select(func.count()).select_from(Ingredient).where(null_filter)
    ) or 0
    complete = total - missing
    return {"total": int(total), "missing": int(missing), "complete": int(complete)}


def fetch_null_rows(
    session: Session,
    *,
    limit: int | None = None,
) -> list[Ingredient]:
    null_filter = or_(
        Ingredient.carbs_g.is_(None),
        Ingredient.protein_g.is_(None),
        Ingredient.fat_g.is_(None),
    )
    stmt = (
        select(Ingredient)
        .where(null_filter)
        .order_by(Ingredient.name)
    )
    if limit:
        stmt = stmt.limit(limit)
    return list(session.scalars(stmt).all())


def infer_nutrition_via_gemini(
    batch: list[Ingredient],
    usage: ApiUsageTracker,
    *,
    max_retries: int = 6,
) -> list[NutritionLine]:
    import google.generativeai as genai
    from google.api_core import exceptions as google_exceptions

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY 또는 GOOGLE_API_KEY가 필요합니다.")

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(
        model_name=GEMINI_MODEL,
        generation_config=genai.GenerationConfig(
            response_mime_type="application/json",
            response_schema=NUTRITION_SCHEMA,
        ),
    )

    valid_ids = {row.ingredient_id for row in batch}
    formatted = "\n".join(
        f"- {row.ingredient_id}: {row.name} (카테고리: {row.category or '기타'})"
        for row in batch
    )

    prompt = f"""
당신은 한국 식품 영양 데이터 분석가입니다.
아래 식재료 각각에 대해 **可食部 100g 기준** 탄수화물·단백질·지방(g)을 추정하세요.

[규칙]
- ingredient_id는 입력 목록의 ID만 사용
- 값은 0 이상, 소수 둘째 자리까지 (g)
- 양념·조미료(소금·간장·식용유 등): 100g 기준 대표값 (물/액체는 100ml≈100g)
- 가공·혼합재료는 한국 가정식·마트 일반 품목 기준 보수적 추정
- 확신이 낮아도 합리적 중간값을 제시 (items에서 제외하지 말 것)

[대상]
{formatted}
"""
    last_error: Exception | None = None
    for attempt in range(max_retries):
        try:
            response = model.generate_content(prompt)
            usage.add_response(response)
            parsed = NutritionBatchResponse.model_validate_json(
                (response.text or "").strip()
            )
            return [line for line in parsed.items if line.ingredient_id in valid_ids]
        except google_exceptions.ResourceExhausted as exc:
            last_error = exc
            wait = BATCH_SLEEP_SEC * (attempt + 1)
            logger.warning(
                "[LLM] rate limit (attempt %s/%s), retry in %.0fs",
                attempt + 1,
                max_retries,
                wait,
            )
            time.sleep(wait)
        except Exception as exc:
            last_error = exc
            if attempt + 1 < max_retries:
                wait = BATCH_SLEEP_SEC
                logger.warning(
                    "[LLM] error (attempt %s/%s): %s — retry in %.0fs",
                    attempt + 1,
                    max_retries,
                    exc,
                    wait,
                )
                time.sleep(wait)
            else:
                raise

    assert last_error is not None
    raise last_error


def apply_nutrition_updates(
    session: Session,
    lines: list[NutritionLine],
    *,
    dry_run: bool,
) -> int:
    updated = 0
    for line in lines:
        row = session.get(Ingredient, line.ingredient_id)
        if row is None:
            usage_note = f"unknown ingredient_id {line.ingredient_id}"
            logger.warning("[UPDATE] skip: %s", usage_note)
            continue

        if dry_run:
            updated += 1
            continue

        row.carbs_g = line.carbs_g
        row.protein_g = line.protein_g
        row.fat_g = line.fat_g
        row.updated_at = datetime.now(timezone.utc)
        updated += 1

    if not dry_run and updated:
        session.commit()
    return updated


def run_llm_pass(
    session: Session,
    rows: list[Ingredient],
    *,
    dry_run: bool,
    batch_size: int,
    sleep_sec: float,
    usage: ApiUsageTracker,
) -> int:
    total_updated = 0
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        batch_no = i // batch_size + 1
        batch_total = (len(rows) + batch_size - 1) // batch_size
        logger.info(
            "[LLM] batch %s/%s (rows %s~%s)",
            batch_no,
            batch_total,
            i + 1,
            min(i + batch_size, len(rows)),
        )
        try:
            lines = infer_nutrition_via_gemini(batch, usage)
        except Exception:
            usage.failed_batches += 1
            logger.exception("[LLM] batch %s failed", batch_no)
            session.rollback()
            continue

        if not lines:
            usage.skipped_rows += len(batch)
            logger.warning("[LLM] batch %s returned 0 items", batch_no)
            continue

        try:
            n = apply_nutrition_updates(session, lines, dry_run=dry_run)
            total_updated += n
            logger.info("[LLM] batch %s updated %s rows", batch_no, n)
        except SQLAlchemyError:
            session.rollback()
            logger.exception("[UPDATE] batch %s DB error", batch_no)
            raise

        if i + batch_size < len(rows):
            time.sleep(sleep_sec)

    return total_updated


def print_summary(
    *,
    before: dict[str, int],
    after: dict[str, int],
    seeded: int,
    updated: int,
    usage: ApiUsageTracker,
    dry_run: bool,
) -> None:
    print("=" * 60)
    print("[SUMMARY] ingredients 영양 성분 정제")
    print(f"  mode              : {'dry-run' if dry_run else 'apply'}")
    print(f"  seeded rows       : {seeded}")
    print(f"  updated rows      : {updated}")
    print(f"  before (total)    : {before['total']}")
    print(f"  before (missing)  : {before['missing']}")
    print(f"  after  (total)    : {after['total']}")
    print(f"  after  (missing)  : {after['missing']}")
    print(f"  after  (complete) : {after['complete']}")
    print("-" * 60)
    print("[API]")
    print(f"  model             : {GEMINI_MODEL}")
    print(f"  api_calls         : {usage.api_calls}")
    print(f"  failed_batches    : {usage.failed_batches}")
    print(f"  prompt_tokens     : {usage.prompt_tokens:,}")
    print(f"  output_tokens     : {usage.output_tokens:,}")
    print(f"  total_tokens      : {usage.total_tokens:,}")
    print(f"  est. cost (USD)   : ${usage.estimated_cost_usd:.4f}")
    print(f"  est. cost (KRW)   : ₩{usage.estimated_cost_usd * 1400:,.0f} (@1400)")
    print("=" * 60)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ingredients 테이블 NULL 영양 성분 Gemini 정제",
    )
    parser.add_argument("--dry-run", action="store_true", help="UPDATE 없이 시뮬레이션")
    parser.add_argument(
        "--seed-only",
        action="store_true",
        help="ingredient_master 시드만 수행",
    )
    parser.add_argument(
        "--rules-only",
        action="store_true",
        help="LLM 호출 없이 NULL 조회·시드만",
    )
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--sleep", type=float, default=BATCH_SLEEP_SEC)
    parser.add_argument("--limit", type=int, default=None, help="처리 행 상한")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(message)s",
    )

    if not DB_PATH.exists() and sync_database_url().startswith("sqlite"):
        raise FileNotFoundError(f"DB 없음: {DB_PATH}")

    SessionLocal = create_session_factory()
    usage = ApiUsageTracker()
    updated = 0

    with SessionLocal() as session:
        try:
            before = count_null_nutrition(session)
            logger.info(
                "[START] ingredients total=%s missing=%s",
                before["total"],
                before["missing"],
            )

            seeded = seed_ingredients_from_master(session, dry_run=args.dry_run)
            after_seed = count_null_nutrition(session)

            if args.seed_only or args.rules_only:
                print_summary(
                    before=before,
                    after=after_seed,
                    seeded=seeded,
                    updated=0,
                    usage=usage,
                    dry_run=args.dry_run,
                )
                return

            targets = fetch_null_rows(session, limit=args.limit)
            logger.info("[TARGET] NULL 영양 행 %s건", len(targets))

            if not targets:
                print_summary(
                    before=before,
                    after=after_seed,
                    seeded=seeded,
                    updated=0,
                    usage=usage,
                    dry_run=args.dry_run,
                )
                return

            updated = run_llm_pass(
                session,
                targets,
                dry_run=args.dry_run,
                batch_size=args.batch_size,
                sleep_sec=args.sleep,
                usage=usage,
            )
            after = count_null_nutrition(session)
        except Exception:
            session.rollback()
            raise

        print_summary(
            before=before,
            after=after,
            seeded=seeded,
            updated=updated,
            usage=usage,
            dry_run=args.dry_run,
        )


if __name__ == "__main__":
    main()
