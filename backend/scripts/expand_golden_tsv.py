"""
골든 미매칭 Top-N 식재료를 Gemini로 자동 보완 → golden_ingredients.tsv 확장.

사용법 (프로젝트 루트):
    python -m backend.scripts.expand_golden_tsv
    python -m backend.scripts.expand_golden_tsv --dry-run
    python -m backend.scripts.expand_golden_tsv --limit 30
    python -m backend.scripts.expand_golden_tsv --limit 50 --batch-size 10
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

UNKNOWN_TSV   = PROJECT_ROOT / "golden" / "unknown_names.tsv"
GOLDEN_TSV    = PROJECT_ROOT / "golden" / "golden_ingredients.tsv"
GEMINI_MODEL  = "gemini-2.5-flash"
BATCH_SLEEP_S = 13.0   # Gemini free-tier ~5 RPM

# 이미 골든 TSV에 등록된 이름(정식+별칭)을 추가 로딩해 중복 방지
def _load_known_names(tsv: Path) -> set[str]:
    known: set[str] = set()
    if not tsv.exists():
        return known
    for line in tsv.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        known.add(parts[0].strip().lower())
        for alias in parts[1].split("|"):
            alias = alias.strip()
            if alias:
                known.add(alias.lower())
    return known


def load_top_unknown(limit: int) -> list[tuple[str, int]]:
    """unknown_names.tsv 에서 count 내림차순 Top-N 반환 (헤더 스킵)."""
    if not UNKNOWN_TSV.exists():
        raise FileNotFoundError(f"미매칭 목록 없음: {UNKNOWN_TSV}\n"
                                "먼저 validate_golden_ingredients 를 실행하세요.")
    rows: list[tuple[str, int]] = []
    known = _load_known_names(GOLDEN_TSV)
    for line in UNKNOWN_TSV.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("name"):   # 헤더
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        name  = parts[0].strip()
        try:
            count = int(parts[1])
        except ValueError:
            continue
        if name.lower() in known:       # 이미 골든에 있으면 스킵
            continue
        rows.append((name, count))
    rows.sort(key=lambda x: -x[1])
    return rows[:limit]


# ─── Gemini 호출 ─────────────────────────────────────────────────────────────

TSV_SCHEMA_EXAMPLE = """\
이름\t별칭(|로 구분)\t카테고리\t허용단위(|로 구분)\t최소량\t최대량\t기준단위\t비고
미원\t맛나|MSG\t조미료\tg|작은술\t1.0\t20.0\tg\tMSG 계열 조미료
부추\t정구지|leek\t채소_잎\tg|줌|단\t20.0\t200.0\tg\t3~4인 한 단≈100g"""

TSV_COLUMN_RULES = """\
- 이름: 한국어 표준명 (공백 없이)
- 별칭: 오기·동의어 (|로 구분), 없으면 빈 문자열
- 카테고리: 육류|해산물|채소_구근|채소_잎|채소_과채|채소_버섯|두부_콩|
             달걀_유제품|곡물|곡물_면|곡물_떡|조미료|조미료_파우더|조미료_허브|
             발효|견과|과일|가공|가공_냉동|가공_캔|육수|음료 중 하나
- 허용단위: g|kg|ml|L|개|마리|장|봉지|팩|캔|인분|줌|단|대|컵|큰술|작은술|
            꼬집|cm|토막|송이|포기|모 중 해당 단위를 |로 구분
- 최소량·최대량: 3~4인 레시피 합리적 범위, ref_unit 기준 float
- 기준단위: 최소·최대 기준 단위 (보통 g 또는 ml 또는 개)
- 비고: 환산 힌트 또는 "" (빈 문자열)"""


def call_gemini(names: list[str]) -> str:
    """이름 목록 → TSV 행 문자열 반환 (헤더 포함 안 함)."""
    import google.generativeai as genai          # lazy import – 선택적 의존

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY 또는 GOOGLE_API_KEY 환경변수가 없습니다.")

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(model_name=GEMINI_MODEL)

    name_list = "\n".join(f"- {n}" for n in names)
    prompt = f"""\
당신은 한국 가정식 레시피 식재료 데이터베이스 전문가입니다.
아래 식재료 이름 목록 각각에 대해 TSV 한 줄을 생성하세요.

[TSV 포맷]
{TSV_SCHEMA_EXAMPLE}

[컬럼 규칙]
{TSV_COLUMN_RULES}

[중요]
- 줄바꿈(\n)으로만 구분하세요. 마크다운 코드블록·헤더·설명문 없이 데이터 행만 출력하세요.
- 각 행은 반드시 탭 8개로 구분된 8열이어야 합니다.
- 출력 순서는 아래 입력 순서와 동일하게 하세요.

[대상 식재료 목록]
{name_list}
"""
    resp = model.generate_content(prompt)
    return (resp.text or "").strip()


def parse_tsv_response(raw: str, expected_names: list[str]) -> list[str]:
    """Gemini 응답에서 유효한 TSV 행만 추출하고 형식 검증.

    이름 매칭은 '완전 일치 OR 기대 이름이 생성 이름의 접두사' 방식으로
    완화하여, Gemini가 약어를 풀네임으로 확장한 경우도 허용합니다.
    예) 기대: "고운고춧" → 생성: "고운고춧가루" ✓
        기대: "스테"    → 생성: "스테이크"     ✓
    """
    valid: list[str] = []
    seen: set[str] = set()
    expected_set = {n.lower() for n in expected_names}

    def _is_accepted(gen_name: str) -> bool:
        gn = gen_name.lower()
        if gn in expected_set:
            return True
        # Gemini가 약어를 풀네임으로 확장한 경우 허용
        for exp in expected_set:
            if gn.startswith(exp) or exp.startswith(gn):
                return True
        return False

    for line in raw.splitlines():
        line = line.strip()
        # 마크다운 코드펜스·주석·빈줄 제거
        if not line or line.startswith("#") or line.startswith("```"):
            continue
        # 헤더 행 제거
        if line.startswith("이름\t") or line.startswith("name\t"):
            continue

        parts = line.split("\t")
        if len(parts) < 7:          # 최소 7열 (notes 생략 허용)
            continue

        name = parts[0].strip()
        if not name or not _is_accepted(name):
            continue
        if name.lower() in seen:    # 중복 행 제거
            continue

        # 최소량·최대량 숫자 검증
        try:
            float(parts[4])
            float(parts[5])
        except (ValueError, IndexError):
            continue

        # 8열 미만이면 빈 notes 패딩
        while len(parts) < 8:
            parts.append("")
        valid.append("\t".join(parts[:8]))
        seen.add(name.lower())

    return valid


def append_to_golden(rows: list[str], *, section_header: str = "") -> None:
    with GOLDEN_TSV.open("a", encoding="utf-8") as f:
        f.write("\n")
        if section_header:
            f.write(f"# {section_header}\n")
        for row in rows:
            f.write(row + "\n")


# ─── 메인 ─────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="골든 TSV 자동 확장 (Gemini)")
    parser.add_argument(
        "--limit", type=int, default=50,
        help="추출할 미매칭 식재료 수 (기본 50)",
    )
    parser.add_argument(
        "--batch-size", type=int, default=10,
        help="Gemini 1회 호출당 행 수 (기본 10, free tier 권장)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="TSV 기록 없이 콘솔에서 결과 확인",
    )
    parser.add_argument(
        "--sleep", type=float, default=BATCH_SLEEP_S,
        help=f"배치 간 대기 초 (기본 {BATCH_SLEEP_S}s, free tier RPM 대응)",
    )
    args = parser.parse_args()

    # 1) 미매칭 Top-N 로드
    candidates = load_top_unknown(args.limit)
    if not candidates:
        print("[DONE] 추가할 미매칭 식재료 없음 (이미 전부 등록됨).")
        return

    print(f"[TARGET] 미매칭 {len(candidates)}종 처리 시작")
    for name, cnt in candidates[:5]:
        print(f"         {cnt:5}x  {name}")
    if len(candidates) > 5:
        print(f"         ... 외 {len(candidates)-5}종")
    print()

    names = [n for n, _ in candidates]

    # 2) Gemini 배치 호출
    all_rows: list[str] = []
    batch_size = max(1, args.batch_size)
    batches = [names[i:i+batch_size] for i in range(0, len(names), batch_size)]
    total_batches = len(batches)

    for bi, batch in enumerate(batches, 1):
        print(f"[LLM] 배치 {bi}/{total_batches} ({len(batch)}종) ...", end=" ", flush=True)
        try:
            raw = call_gemini(batch)
            rows = parse_tsv_response(raw, batch)
            print(f"{len(rows)}행 생성")
            all_rows.extend(rows)
        except Exception as exc:
            err = str(exc)
            if "ResourceExhausted" in err or "quota" in err.lower():
                print(f"QUOTA 초과 — 여기서 중단 ({len(all_rows)}행 수집 완료)")
                break
            print(f"FAIL: {exc}")

        if bi < total_batches:
            time.sleep(args.sleep)

    print()

    if not all_rows:
        print("[결과] 생성된 행 없음. API 한도 초과 여부를 확인하세요.")
        return

    # 3) 결과 출력 / 기록
    print(f"[결과] 총 {len(all_rows)}행 생성됨")
    print("-" * 60)
    for row in all_rows:
        print(row)
    print("-" * 60)

    if args.dry_run:
        print("[DRY-RUN] TSV 파일에 기록하지 않았습니다.")
        return

    # 중복 방지: 이미 골든에 있는 이름은 제외
    known = _load_known_names(GOLDEN_TSV)
    to_write = [r for r in all_rows if r.split("\t")[0].strip().lower() not in known]
    skipped  = len(all_rows) - len(to_write)

    if skipped:
        print(f"[SKIP] {skipped}행 — 골든 TSV에 이미 존재하는 이름 제외")

    if not to_write:
        print("[DONE] 새로 추가할 행 없음.")
        return

    append_to_golden(
        to_write,
        section_header=f"Auto-expanded (expand_golden_tsv, {len(to_write)}종)",
    )
    print(f"[SAVED] golden_ingredients.tsv 에 {len(to_write)}행 추가 완료")
    print(f"[PATH]  {GOLDEN_TSV}")


if __name__ == "__main__":
    main()
