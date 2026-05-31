"""
Step 1: IngredientMaster 동의어 통합

규칙 프리셋 + (선택) Gemini 구조화 출력으로 ingredient_master 압축
→ recipe_ingredients.ingredient_id FK 갱신

사용법 (프로젝트 루트):
    python -m backend.scripts.merge_synonyms --rules-only
    python -m backend.scripts.merge_synonyms
    python -m backend.scripts.merge_synonyms --dry-run
    python -m backend.scripts.merge_synonyms --batch-size 50
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"
BATCH_SLEEP_SEC = 5
GEMINI_MODEL = "gemini-2.5-flash"

# 표준명 강제 매핑 (규칙 1차 — LLM 없이)
PRESET_CANONICAL: dict[str, str] = {
    "통삼겹": "돼지삼겹살",
    "삼겹살": "돼지삼겹살",
    "대패삼겹살": "돼지삼겹살",
    "다진마늘": "마늘",
    "통마늘": "마늘",
    "편마늘": "마늘",
    "약마늘": "마늘",
    "간마늘": "마늘",
    "다진소고기": "소고기",
    "국거리용소고기": "소고기",
    "수입산소고기": "소고기",
    "다진돼지고기": "돼지고기",
    "통후추": "후추",
    "순후추": "후추",
    "통깨": "참깨",
    "깨": "참깨",
    "고춧": "고춧가루",
    "굵은고춧": "고춧가루",
    "고운고춧": "고춧가루",
    "가는고춧": "고춧가루",
    "일반고춧": "고춧가루",
    "매운고춧": "고춧가루",
    "개고춧": "고춧가루",
    "청양고춧": "고춧가루",
    "진간장": "간장",
    "국간장": "간장",
    "양조간장": "간장",
}

PREFIX_STRIP_RULES: tuple[tuple[str, str], ...] = (
    ("다진", ""),
    ("통", ""),
    ("굵은", ""),
    ("고운", ""),
    ("가는", ""),
)

SYNONYM_MERGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "groups": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "canonical_name": {"type": "string"},
                    "category": {"type": "string"},
                    "storage_type": {"type": "string"},
                    "ingredient_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
                "required": [
                    "canonical_name",
                    "category",
                    "storage_type",
                    "ingredient_ids",
                ],
            },
        }
    },
    "required": ["groups"],
}


class MergeGroup(BaseModel):
    canonical_name: str
    category: str
    storage_type: str
    ingredient_ids: list[str] = Field(min_length=2)


class SynonymMergeResponse(BaseModel):
    groups: list[MergeGroup] = Field(default_factory=list)


def generate_ingredient_id(standard_name: str) -> str:
    clean = re.sub(r"\s+", "", standard_name.strip())
    clean = re.sub(r"[^\w가-힣]", "_", clean)
    return f"ING_{clean}"


def load_masters(cursor: sqlite3.Cursor) -> dict[str, dict[str, str]]:
    cursor.execute(
        """
        SELECT ingredient_id, standard_name, category, storage_type
        FROM ingredient_master;
        """
    )
    return {
        row[0]: {
            "ingredient_id": row[0],
            "standard_name": row[1],
            "category": row[2],
            "storage_type": row[3],
        }
        for row in cursor.fetchall()
    }


def rule_target_name(
    standard_name: str,
    *,
    known_names: set[str],
    name_to_id: dict[str, str],
) -> str | None:
    if standard_name in PRESET_CANONICAL:
        return PRESET_CANONICAL[standard_name]

    for prefix, _ in PREFIX_STRIP_RULES:
        if standard_name.startswith(prefix) and len(standard_name) > len(prefix) + 1:
            base = standard_name[len(prefix) :]
            if base in known_names:
                return base

    if standard_name.endswith("가루") and standard_name[:-2] in known_names:
        return standard_name[:-2]

    return None


def build_rule_merge_groups(
    masters: dict[str, dict[str, str]],
) -> list[MergeGroup]:
    known_names = {m["standard_name"] for m in masters.values()}
    name_to_id: dict[str, str] = {}
    for mid, m in masters.items():
        name_to_id.setdefault(m["standard_name"], mid)

    pending: dict[str, list[str]] = defaultdict(list)

    for mid, m in masters.items():
        target = rule_target_name(
            m["standard_name"],
            known_names=known_names,
            name_to_id=name_to_id,
        )
        if not target or target == m["standard_name"]:
            continue
        canonical_id = name_to_id.get(target) or generate_ingredient_id(target)
        pending[canonical_id].append(mid)

    groups: list[MergeGroup] = []
    for canonical_id, source_ids in pending.items():
        if len(source_ids) < 1:
            continue
        all_ids = [canonical_id, *source_ids]
        canonical = masters.get(canonical_id) or masters[source_ids[0]]
        groups.append(
            MergeGroup(
                canonical_name=canonical["standard_name"],
                category=canonical["category"],
                storage_type=canonical["storage_type"],
                ingredient_ids=list(dict.fromkeys(all_ids)),
            )
        )
    return groups


def apply_merge_group(
    cursor: sqlite3.Cursor,
    group: MergeGroup,
    masters: dict[str, dict[str, str]],
    *,
    dry_run: bool,
) -> int:
    ids = [i for i in group.ingredient_ids if i in masters]
    if len(ids) < 2:
        return 0

    canonical_id = generate_ingredient_id(group.canonical_name)
    meta = masters.get(canonical_id)
    if not meta:
        for iid in ids:
            if masters[iid]["standard_name"] == group.canonical_name:
                canonical_id = iid
                meta = masters[iid]
                break
    category = group.category or (meta or {}).get("category", "기타")
    storage = group.storage_type or (meta or {}).get("storage_type", "실온")

    if dry_run:
        return len(ids) - 1

    cursor.execute(
        """
        INSERT OR REPLACE INTO ingredient_master
        (ingredient_id, standard_name, category, storage_type)
        VALUES (?, ?, ?, ?);
        """,
        (canonical_id, group.canonical_name, category, storage),
    )

    for old_id in ids:
        if old_id == canonical_id:
            continue
        cursor.execute(
            """
            UPDATE recipe_ingredients
            SET ingredient_id = ?
            WHERE ingredient_id = ?;
            """,
            (canonical_id, old_id),
        )
        cursor.execute(
            "DELETE FROM ingredient_master WHERE ingredient_id = ?;",
            (old_id,),
        )
        masters.pop(old_id, None)

    masters[canonical_id] = {
        "ingredient_id": canonical_id,
        "standard_name": group.canonical_name,
        "category": category,
        "storage_type": storage,
    }
    return len(ids) - 1


def get_synonym_groups_llm(batch_items: list[dict[str, str]]) -> list[MergeGroup]:
    import google.generativeai as genai

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY 또는 GOOGLE_API_KEY가 필요합니다.")

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(
        model_name=GEMINI_MODEL,
        generation_config=genai.GenerationConfig(
            response_mime_type="application/json",
            response_schema=SYNONYM_MERGE_SCHEMA,
        ),
    )

    formatted = "\n".join(
        f"- {item['ingredient_id']}: {item['standard_name']} ({item['category']})"
        for item in batch_items
    )
    valid_ids = {item["ingredient_id"] for item in batch_items}

    prompt = f"""
당신은 식재료 마스터 데이터 동의어 통합 전문가입니다.
아래 ingredient_id 목록에서 **같은 식재료인데 이름만 다른 항목**만 골라 2개 이상의 ID를 한 그룹으로 묶어 주세요.

[통합 예시]
- ING_다진마늘 + ING_마늘 → canonical_name: "마늘"
- ING_국거리용소고기 + ING_소고기 → canonical_name: "소고기"
- ING_고춧 + ING_고운고춧 → canonical_name: "고춧가루"

[주의]
- ingredient_ids는 반드시 아래 목록에 있는 ID만 사용
- 통합할 필요 없는 항목은 groups에 넣지 않음
- 소고기다시다, 멸치액젓 등 가공품은 소고기/생선과 별도 유지

[대상 목록]
{formatted}
"""
    response = model.generate_content(prompt)
    parsed = SynonymMergeResponse.model_validate_json((response.text or "").strip())

    groups: list[MergeGroup] = []
    for g in parsed.groups:
        ids = [i for i in g.ingredient_ids if i in valid_ids]
        if len(ids) >= 2:
            groups.append(g.model_copy(update={"ingredient_ids": ids}))
    return groups


def run_llm_pass(
    cursor: sqlite3.Cursor,
    masters: dict[str, dict[str, str]],
    *,
    dry_run: bool,
    batch_size: int,
    sleep_sec: float,
) -> int:
    by_category: dict[str, list[dict[str, str]]] = defaultdict(list)
    for m in masters.values():
        by_category[m["category"]].append(m)

    merged_rows = 0
    for category, items in sorted(by_category.items()):
        print(f"[LLM]    카테고리: {category} ({len(items)}종)")
        for i in range(0, len(items), batch_size):
            batch = items[i : i + batch_size]
            print(
                f"         배치 {i + 1}~{min(i + batch_size, len(items))} / {len(items)}"
            )
            try:
                groups = get_synonym_groups_llm(batch)
            except Exception as e:
                print(f"         [WARN] LLM 실패: {e}")
                continue

            for group in groups:
                merged_rows += apply_merge_group(
                    cursor, group, masters, dry_run=dry_run
                )
            if not dry_run:
                cursor.connection.commit()

            if i + batch_size < len(items):
                time.sleep(sleep_sec)
    return merged_rows


def print_stats(cursor: sqlite3.Cursor, before: int) -> None:
    after = cursor.execute("SELECT COUNT(*) FROM ingredient_master").fetchone()[0]
    linked = cursor.execute(
        "SELECT COUNT(*) FROM recipe_ingredients WHERE ingredient_id IS NOT NULL"
    ).fetchone()[0]
    total = cursor.execute("SELECT COUNT(*) FROM recipe_ingredients").fetchone()[0]
    print("=" * 60)
    print(f"[DONE]   ingredient_master: {before} → {after}종")
    print(f"[LINK]   recipe_ingredients: {linked}/{total}행 FK 연결")
    print("=" * 60)


def main() -> None:
    parser = argparse.ArgumentParser(description="IngredientMaster 동의어 통합")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--rules-only",
        action="store_true",
        help="규칙 프리셋만 적용 (API 불필요)",
    )
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--sleep", type=float, default=BATCH_SLEEP_SEC)
    args = parser.parse_args()

    if not DB_PATH.exists():
        raise FileNotFoundError(f"DB 없음: {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    masters = load_masters(cursor)
    before_count = len(masters)
    print(f"[START]  ingredient_master {before_count}종")
    print(
        f"[MODE]   {'dry-run' if args.dry_run else 'apply'} | "
        f"rules=on | llm={'off' if args.rules_only else 'on'}"
    )

    rule_groups = build_rule_merge_groups(masters)
    print(f"[RULE]   병합 그룹 {len(rule_groups)}개")
    rule_merged = 0
    for group in rule_groups:
        rule_merged += apply_merge_group(
            cursor, group, masters, dry_run=args.dry_run
        )
    if not args.dry_run:
        conn.commit()
    print(f"[RULE]   {rule_merged}개 ID 병합됨 (잔여 {len(masters)}종)")

    if not args.rules_only:
        llm_merged = run_llm_pass(
            cursor,
            masters,
            dry_run=args.dry_run,
            batch_size=max(10, args.batch_size),
            sleep_sec=args.sleep,
        )
        print(f"[LLM]    {llm_merged}개 ID 추가 병합")

    print_stats(cursor, before_count)
    conn.close()


if __name__ == "__main__":
    main()
