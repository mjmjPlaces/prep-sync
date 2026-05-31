"""
normalization_errors.log 에서 unknown_category 재료 Top N 추출

사용법 (프로젝트 루트):
    python -m backend.scripts.analyze_unknowns
    python -m backend.scripts.analyze_unknowns --top 30
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

from backend.services.ingredient_normalizer import get_inferred_base_unit

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_LOG = PROJECT_ROOT / "normalization_errors.log"


def _parse_log_line(line: str) -> tuple[str, str, str, str] | None:
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    # name='foo' 형식 (레거시)
    m = re.search(
        r"name='([^']+)'.*amount=([^ \t]+).*unit=([^ \t]+).*err=(\S+)",
        line,
    )
    if m:
        return m.group(1), m.group(2), m.group(3), m.group(4)
    parts = line.split("\t")
    if len(parts) >= 4:
        return parts[0], parts[1], parts[2], parts[3]
    return None


def extract_top_unknowns(
    log_path: Path,
    *,
    top: int = 20,
) -> Counter[str]:
    counter: Counter[str] = Counter()
    with log_path.open(encoding="utf-8") as f:
        for line in f:
            parsed = _parse_log_line(line)
            if not parsed:
                continue
            name, _amount, _unit, err = parsed
            if err == "unknown_category":
                counter[name] += 1
    return counter


def suggest_unit(name: str) -> str:
    inferred = get_inferred_base_unit(name)
    if inferred:
        return inferred
    return "?"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--log",
        type=Path,
        default=DEFAULT_LOG,
        help="에러 로그 경로",
    )
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args()

    if not args.log.exists():
        raise FileNotFoundError(f"로그 없음: {args.log}")

    counter = extract_top_unknowns(args.log, top=args.top)
    if not counter:
        print("[OK] unknown_category 항목이 없습니다.")
        return

    print("-" * 50)
    print(f"복붙용 BASE_UNITS 추가 코드 (Top {args.top})")
    print(f"출처: {args.log}")
    print("-" * 50)
    print("BASE_UNITS.update({")
    for name, count in counter.most_common(args.top):
        unit = suggest_unit(name)
        print(f'    "{name}": "{unit}",  # {count}건')
    print("})")
    print("-" * 50)
    print(f"총 unknown_category 종류: {len(counter)} | 합계: {sum(counter.values())}건")


if __name__ == "__main__":
    main()
