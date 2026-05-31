"""
Step 2: 모호한 분량·단위 정량화

recipe_ingredients 중 amount/unit 누락·적당량·조금 등을
규칙 1차 + (선택) Gemini 구조화 출력으로 g/ml/개·T 등 표준 단위로 보정.

사용법 (프로젝트 루트):
    python -m backend.scripts.quantize_units --rules-only
    python -m backend.scripts.quantize_units --dry-run
    python -m backend.scripts.quantize_units
    python -m backend.scripts.quantize_units --limit 200
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator

from backend.services.ingredient_cleanup import (
    UNIT_ALIASES,
    _normalize_amount_from_raw,
)
from backend.services.ingredient_normalizer import BASE_UNITS, SAFE_UNITS
from backend.services.ingredient_unit_policy import (
    is_broth_or_stock,
    is_dairy_drink,
    is_leaf_or_sheet,
    is_meat,
    is_starch_or_powder,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"
BATCH_SLEEP_SEC = 13.0  # Gemini free tier ~5 RPM
GEMINI_MODEL = "gemini-2.5-flash"

# LLM·규칙 출력 허용 단위 (프로젝트 SAFE_UNITS 기반)
QUANTIZE_UNITS: frozenset[str] = SAFE_UNITS | frozenset({"장", "포기", "줌", "조각"})

VAGUE_RAW_EXACT: frozenset[str] = frozenset(
    {
        "조금",
        "적당량",
        "적당히",
        "약간",
        "넉넉히",
        "취향껏",
        "크게",
        "약",
        "적량",
        "한 줌",
        "조금씩",
    }
)

VAGUE_SUBSTR: tuple[str, ...] = (
    "조금",
    "적당",
    "약간",
    "넉넉",
    "취향",
    "톡톡",
    "한 줌",
)

LIQUID_SEASONING_RE = re.compile(
    r"(간장|진간장|국간장|참기름|들기름|식용유|식초|맛술|미림|액젓|케첩|소스|우유|육수|국물|물엿|올리고당)"
)
NUMERIC_ONLY_RAW_RE = re.compile(r"^[\d.,]+$")
RAW_WITH_L_RE = re.compile(r"([\d.,]+)\s*l\b", re.I)
RAW_WITH_ML_RE = re.compile(r"([\d.,]+)\s*ml", re.I)
RAW_WITH_KG_RE = re.compile(r"([\d.,]+)\s*kg", re.I)

QUANTIZE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "quantized_lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "row_id": {"type": "integer"},
                    "amount": {"type": "number"},
                    "unit": {"type": "string"},
                },
                "required": ["row_id", "amount", "unit"],
            },
        }
    },
    "required": ["quantized_lines"],
}


class QuantizedLine(BaseModel):
    row_id: int
    amount: float = Field(gt=0)
    unit: str

    @field_validator("unit")
    @classmethod
    def unit_must_be_allowed(cls, v: str) -> str:
        u = normalize_unit(v)
        if u not in QUANTIZE_UNITS:
            raise ValueError(f"unsupported unit: {v}")
        return u


class QuantizeBatchResponse(BaseModel):
    quantized_lines: list[QuantizedLine] = Field(default_factory=list)


def normalize_unit(unit: str) -> str:
    u = (unit or "").strip()
    aliases = {
        **UNIT_ALIASES,
        "ea": "개",
        "EA": "개",
        "gram": "g",
        "grams": "g",
        "mls": "ml",
        "tablespoon": "T",
        "teaspoon": "t",
        "큰술": "T",
        "작은술": "t",
        "스푼": "T",
        "숟가락": "T",
    }
    return aliases.get(u, aliases.get(u.lower(), u))


def is_quantize_target(
    *,
    amount: float | None,
    unit: str | None,
    amount_raw: str,
) -> bool:
    raw = (amount_raw or "").strip()
    unit_c = (unit or "").strip()
    if amount is None or not unit_c:
        return True
    if raw.lower() in VAGUE_RAW_EXACT:
        return True
    if any(k in raw for k in VAGUE_SUBSTR) and not re.search(r"\d", raw):
        return True
    if NUMERIC_ONLY_RAW_RE.match(raw) and amount is not None and not unit_c:
        return True
    return False


def lookup_base_unit(standard_name: str | None, name: str) -> str | None:
    for key in (standard_name, name):
        if not key:
            continue
        k = key.strip()
        if k in BASE_UNITS:
            return BASE_UNITS[k]
    return None


def vague_amount_for_ingredient(
    standard_name: str | None,
    name: str,
    category: str | None,
) -> tuple[float, str]:
    """장보기 합산용 보수적 기본값 (pantry·양념 포함)."""
    label = (standard_name or name or "").strip()
    base = lookup_base_unit(standard_name, name)

    if base in ("T", "t") or (
        category == "양념/소스" and LIQUID_SEASONING_RE.search(label)
    ):
        return 1.0, base or "T"
    if base == "ml" or is_broth_or_stock(label) or is_dairy_drink(label):
        return 30.0, "ml"
    if base in ("개", "대", "모", "마리", "통", "포기", "장", "줄", "봉"):
        if "반" in name or "½" in name:
            return 0.5, base
        return 1.0, base
    if (
        is_starch_or_powder(label)
        or label in ("소금", "후추", "설탕", "고춧가루", "다진마늘", "마늘")
        or (category == "양념/소스" and base != "T")
    ):
        return 5.0, "g"
    if is_meat(label) or category == "육류":
        return 100.0, "g"
    if category == "채소류":
        return 50.0, "g"
    if is_leaf_or_sheet(label):
        return 2.0, "장"
    if base == "g":
        return 5.0, "g"
    return 5.0, "g"


def parse_raw_overrides(amount_raw: str) -> tuple[float, str] | None:
    raw = (amount_raw or "").strip()
    if not raw:
        return None

    m = RAW_WITH_ML_RE.search(raw)
    if m:
        return float(m.group(1).replace(",", "")), "ml"
    m = RAW_WITH_L_RE.search(raw)
    if m:
        return float(m.group(1).replace(",", "")) * 1000.0, "ml"
    m = RAW_WITH_KG_RE.search(raw)
    if m:
        return float(m.group(1).replace(",", "")) * 1000.0, "g"

    if NUMERIC_ONLY_RAW_RE.match(raw):
        try:
            val = float(raw.replace(",", ""))
        except ValueError:
            return None
        return val, ""

    return None


def is_vague_raw(amount_raw: str) -> bool:
    raw = (amount_raw or "").strip()
    if not raw:
        return True
    if raw in VAGUE_RAW_EXACT or raw.lower() in VAGUE_RAW_EXACT:
        return True
    return any(k in raw for k in VAGUE_SUBSTR) and not re.search(r"\d", raw)


def rule_quantize_row(row: dict[str, Any]) -> QuantizedLine | None:
    row_id = row["id"]
    name = row["name"]
    standard_name = row.get("standard_name")
    category = row.get("category")
    amount_raw = row.get("amount_raw") or ""

    parsed_amount, parsed_unit = _normalize_amount_from_raw(amount_raw)
    if parsed_amount is not None and parsed_unit:
        return QuantizedLine(
            row_id=row_id,
            amount=float(parsed_amount),
            unit=normalize_unit(parsed_unit),
        )

    override = parse_raw_overrides(amount_raw)
    if override:
        val, hint_unit = override
        unit = hint_unit or lookup_base_unit(standard_name, name)
        if unit:
            return QuantizedLine(row_id=row_id, amount=val, unit=normalize_unit(unit))

    if NUMERIC_ONLY_RAW_RE.match(amount_raw.strip()):
        try:
            val = float(amount_raw.strip().replace(",", ""))
        except ValueError:
            val = None
        if val is not None:
            unit = lookup_base_unit(standard_name, name)
            if unit:
                return QuantizedLine(
                    row_id=row_id, amount=val, unit=normalize_unit(unit)
                )

    if is_vague_raw(amount_raw):
        amt, unit = vague_amount_for_ingredient(standard_name, name, category)
        return QuantizedLine(row_id=row_id, amount=amt, unit=unit)

    if row.get("amount") is not None and not (row.get("unit") or "").strip():
        unit = lookup_base_unit(standard_name, name)
        if unit:
            return QuantizedLine(
                row_id=row_id,
                amount=float(row["amount"]),
                unit=normalize_unit(unit),
            )

    return None


def load_target_rows(
    cursor: sqlite3.Cursor,
    *,
    limit: int | None,
    llm_only: bool = False,
) -> list[dict[str, Any]]:
    """결측·모호 분량 행만 SQL 1차 필터 후 Python 검증."""
    sql = """
        SELECT
            ri.id,
            ri.name,
            ri.amount_raw,
            ri.amount,
            ri.unit,
            m.standard_name,
            m.category
        FROM recipe_ingredients ri
        LEFT JOIN ingredient_master m ON ri.ingredient_id = m.ingredient_id
        WHERE (
            ri.amount IS NULL
            OR ri.unit IS NULL
            OR trim(COALESCE(ri.unit, '')) = ''
        )
        ORDER BY ri.id
    """ if llm_only else """
        SELECT
            ri.id,
            ri.name,
            ri.amount_raw,
            ri.amount,
            ri.unit,
            m.standard_name,
            m.category
        FROM recipe_ingredients ri
        LEFT JOIN ingredient_master m ON ri.ingredient_id = m.ingredient_id
        WHERE (
            ri.amount IS NULL
            OR ri.unit IS NULL
            OR trim(COALESCE(ri.unit, '')) = ''
            OR lower(trim(ri.amount_raw)) IN (
                '조금','적당량','적당히','약간','넉넉히','취향껏','적량','한 줌','조금씩'
            )
        )
        ORDER BY ri.id
    """
    if limit:
        sql += f" LIMIT {int(limit * 2 if llm_only else limit * 3)}"

    cursor.execute(sql)
    rows: list[dict[str, Any]] = []
    for r in cursor.fetchall():
        item = {
            "id": r[0],
            "name": r[1] or "",
            "amount_raw": r[2] or "",
            "amount": r[3],
            "unit": r[4],
            "standard_name": r[5],
            "category": r[6],
        }
        if llm_only:
            missing = (
                item["amount"] is None
                or item["unit"] is None
                or not str(item["unit"] or "").strip()
            )
            if missing:
                rows.append(item)
        elif is_quantize_target(
            amount=item["amount"],
            unit=item["unit"],
            amount_raw=item["amount_raw"],
        ):
            rows.append(item)
        if limit and len(rows) >= limit:
            break
    return rows


def apply_updates(
    cursor: sqlite3.Cursor,
    lines: list[QuantizedLine],
    *,
    dry_run: bool,
) -> int:
    n = 0
    for line in lines:
        if dry_run:
            n += 1
            continue
        cursor.execute(
            """
            UPDATE recipe_ingredients
            SET amount = ?, unit = ?
            WHERE id = ?;
            """,
            (line.amount, line.unit, line.row_id),
        )
        n += 1
    return n


def quantize_via_llm(
    batch_rows: list[dict[str, Any]],
    *,
    max_retries: int = 6,
) -> list[QuantizedLine]:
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
            response_schema=QUANTIZE_SCHEMA,
        ),
    )

    valid_ids = {r["id"] for r in batch_rows}
    formatted = "\n".join(
        f"- RowID: {r['id']}, 재료: {r.get('standard_name') or r['name']}, "
        f"카테고리: {r.get('category') or '기타'}, 원본분량: {r['amount_raw']!r}"
        for r in batch_rows
    )
    allowed = ", ".join(sorted(QUANTIZE_UNITS))

    prompt = f"""
당신은 가성비 주간 식단 서비스의 레시피 계량 분석가입니다.
아래 recipe_ingredients 행의 모호한 분량을 장보기 합산 가능한 실수·단위로 환산하세요.

[단위 규칙]
- 반드시 다음 중 하나: {allowed}
- ea 사용 금지 → 개 사용
- 양념 액체(간장·참기름·식용유): 보통 1 T 또는 15 ml
- 가루·소금·고춧가루 '조금'·'적당량': 5 g
- 마늘 '조금': 5 g, 양파 '반 개': 0.5 개
- 1/3 숟가락: 5 g, 1컵: 180 ml

[대상]
{formatted}

row_id는 입력 RowID만 사용하세요. 해석 불가한 행은 quantized_lines에서 제외합니다.
"""
    last_error: Exception | None = None
    for attempt in range(max_retries):
        try:
            response = model.generate_content(prompt)
            parsed = QuantizeBatchResponse.model_validate_json(
                (response.text or "").strip()
            )
            out: list[QuantizedLine] = []
            for line in parsed.quantized_lines:
                if line.row_id in valid_ids:
                    out.append(line)
            return out
        except google_exceptions.ResourceExhausted as exc:
            last_error = exc
            wait = BATCH_SLEEP_SEC * (attempt + 1)
            print(f"         [RATE] quota — retry in {wait:.0f}s ({attempt + 1}/{max_retries})")
            time.sleep(wait)
        except Exception as exc:
            last_error = exc
            if attempt + 1 < max_retries:
                wait = BATCH_SLEEP_SEC
                print(f"         [RETRY] {exc} — {wait:.0f}s 후 재시도")
                time.sleep(wait)
            else:
                raise

    assert last_error is not None
    raise last_error


def run_rules_pass(
    rows: list[dict[str, Any]],
    cursor: sqlite3.Cursor,
    *,
    dry_run: bool,
) -> tuple[int, list[dict[str, Any]]]:
    resolved: list[QuantizedLine] = []
    remaining: list[dict[str, Any]] = []

    for row in rows:
        hit = rule_quantize_row(row)
        if hit:
            resolved.append(hit)
        else:
            remaining.append(row)

    applied = apply_updates(cursor, resolved, dry_run=dry_run)
    return applied, remaining


def run_llm_pass(
    rows: list[dict[str, Any]],
    cursor: sqlite3.Cursor,
    *,
    dry_run: bool,
    batch_size: int,
    sleep_sec: float,
) -> int:
    total = 0
    for i in range(0, len(rows), batch_size):
        batch = rows[i : i + batch_size]
        print(
            f"[LLM]    배치 {i + 1}~{min(i + batch_size, len(rows))} / {len(rows)}"
        )
        try:
            lines = quantize_via_llm(batch)
        except Exception as e:
            err = str(e)
            print(f"         [WARN] LLM 실패: {err[:200]}")
            if "ResourceExhausted" in err or "quota" in err.lower():
                print("         [STOP]   일일/분당 API 한도 — 내일 재시도 또는 --limit 축소")
                break
            continue

        total += apply_updates(cursor, lines, dry_run=dry_run)
        if not dry_run:
            cursor.connection.commit()

        if i + batch_size < len(rows):
            time.sleep(sleep_sec)
    return total


def print_stats(cursor: sqlite3.Cursor) -> None:
    remaining = cursor.execute(
        """
        SELECT COUNT(*) FROM recipe_ingredients
        WHERE amount IS NULL OR unit IS NULL OR trim(COALESCE(unit,'')) = '';
        """
    ).fetchone()[0]
    vague = cursor.execute(
        """
        SELECT COUNT(*) FROM recipe_ingredients
        WHERE lower(trim(amount_raw)) IN ('조금','적당량','적당히','약간')
          AND (unit IS NULL OR trim(COALESCE(unit,'')) = '');
        """
    ).fetchone()[0]
    total = cursor.execute("SELECT COUNT(*) FROM recipe_ingredients").fetchone()[0]
    print("=" * 60)
    print(f"[STATS]  recipe_ingredients 전체: {total}행")
    print(f"[STATS]  amount/unit 누락 잔여: {remaining}행")
    print(f"[STATS]  적당량·조금 + unit NULL: {vague}행")
    print("=" * 60)


def main() -> None:
    parser = argparse.ArgumentParser(description="모호한 분량·단위 정량화")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--rules-only",
        action="store_true",
        help="규칙만 적용 (API 불필요)",
    )
    parser.add_argument(
        "--llm-only",
        action="store_true",
        help="amount/unit NULL 행만 Gemini 처리 (잔여 결측치용)",
    )
    parser.add_argument("--batch-size", type=int, default=25)
    parser.add_argument("--sleep", type=float, default=BATCH_SLEEP_SEC)
    parser.add_argument("--limit", type=int, default=None, help="처리 행 상한 (예: 50)")
    args = parser.parse_args()

    if not DB_PATH.exists():
        raise FileNotFoundError(f"DB 없음: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    targets = load_target_rows(
        cursor,
        limit=args.limit,
        llm_only=args.llm_only,
    )
    print(f"[START]  정량화 대상: {len(targets)}행")
    print(
        f"[MODE]   {'dry-run' if args.dry_run else 'apply'} | "
        f"rules={'off' if args.llm_only else 'on'} | llm={'off' if args.rules_only else 'on'}"
    )

    if not targets:
        print("[DONE]   정량화 대상 없음")
        print_stats(cursor)
        conn.close()
        return

    if args.llm_only:
        remaining = targets
        rule_applied = 0
    else:
        rule_applied, remaining = run_rules_pass(
            targets, cursor, dry_run=args.dry_run
        )
        if not args.dry_run:
            conn.commit()
    print(f"[RULE]   {rule_applied}행 규칙 적용 | LLM 대기 {len(remaining)}행")

    if not args.rules_only and remaining:
        llm_applied = run_llm_pass(
            remaining,
            cursor,
            dry_run=args.dry_run,
            batch_size=max(10, args.batch_size),
            sleep_sec=args.sleep,
        )
        print(f"[LLM]    {llm_applied}행 추가 적용")

    print_stats(cursor)
    conn.close()


if __name__ == "__main__":
    main()
