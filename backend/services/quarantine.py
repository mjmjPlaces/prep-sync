"""
격리(Quarantine) 로그 기록 유틸리티.

GoldenIngredientValidator의 is_valid=False 판정을 받은 식재료를
메인 DB 대신 data/quarantine_logs.jsonl 에 Append 기록합니다.

외부에서는 write_quarantine() 하나만 사용하면 됩니다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_QUARANTINE_PATH = PROJECT_ROOT / "data" / "quarantine_logs.jsonl"


def write_quarantine(
    entries: list[dict[str, Any]],
    *,
    path: Path | None = None,
) -> int:
    """격리 항목을 JSONL 파일에 Append. 기록된 행 수를 반환.

    각 entry는 다음 키를 포함해야 합니다:
        timestamp, recipe_id, ingredient_raw, amount_raw, unit_raw,
        errors, warnings
    """
    if not entries:
        return 0

    out_path = path or DEFAULT_QUARANTINE_PATH
    out_path.parent.mkdir(parents=True, exist_ok=True)

    count = 0
    with out_path.open("a", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            count += 1

    logger.debug("quarantine: %d행 기록 → %s", count, out_path)
    return count
