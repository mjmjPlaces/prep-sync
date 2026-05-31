"""
식재료 정규화·노이즈 제거 (조리 문장이 재료로 들어간 케이스 등).
"""

from __future__ import annotations

import re
from typing import Any

# ingredient_normalizer와 동기화 (순환 import 방지를 위해 여기서도 정의)
NOISE_WORDS: frozenset[str] = frozenset(
    {
        "숟가락",
        "인분기준",
        "종이컵기준",
        "조리도구",
        "조리과정",
        "기준",
        "스푼",
        "적당량",
        "약간",
        "큰술",
        "작은술",
        "인분",
        "컵",
        "종이컵",
        "https",
        "http",
        "www",
        "tistory",
        "chef-choice",
        "레시피",
        "방법",
        "모습",
        "기준으로",
        "칼집",
        "칼집내기",
    }
)

# 이름에 포함되면 행 전체 Drop
NOISE_SUBSTRINGS: tuple[str, ...] = (
    "크기",
    "취향",
    "기호",
    "선택",
    "마무리",
    "용도",
    "장식",
    "토핑",
    "레시피",
    "만드는",
    "준비한다",
    "넣어준",
    "구워준",
    "볶아준",
    "썰기한",
    "잘라준",
    "버무려",
    "적당량",
    "기호에",
    "취향에",
    "크기는",
    "크기에",
    "용으로",
    "장식용",
    "마무리용",
)

MAX_INGREDIENT_NAME_LEN = 12

ALLOWED_LONG_NAMES: frozenset[str] = frozenset(
    {
        "돼지불고기앞다리살",
        "소불고기앞다리살",
        "돼지고기불고기용앞다리살",
        "불고기용고기",
        "파르미지아노레지아노치즈",
        "하이디라오마라샹궈소스",
        "미트토마토스파게티소스",
    }
)

URL_PATTERN_RE = re.compile(
    r"https?://|www\.|\.com\b|\.co\.kr\b|tistory\.com|chef-choice",
    re.I,
)

BRACKET_CONTENT_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]|<[^>]*>")

SPECIAL_SYMBOLS_RE = re.compile(r"[+\*\-@#&|\\/:;\"'`~]")

# 서술어·조사 꼬리 (반복 적용)
NARRATIVE_TAIL_RES: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(.+?)(?:해서|하여|니까|면서|라서|어서|도록|어주기|해주기|해준다|구워준다|"
        r"볶아준다|넣어준다|버무려|준다|한다|하기|게)$"
    ),
    re.compile(r"^(.+?)(?:는|은|이|가|을|를|에|에서|으로|와|과|도|만|의)$"),
)

VALID_UNITS: frozenset[str] = frozenset(
    {
        "g",
        "kg",
        "mg",
        "ml",
        "l",
        "개",
        "알",
        "대",
        "모",
        "줄",
        "포기",
        "장",
        "마리",
        "봉",
        "컵",
        "T",
        "t",
        "숟가락",
        "스푼",
        "큰술",
        "작은술",
        "tbsp",
        "tsp",
        "원어치",
    }
)

# 이름 정규화 (표기 통일) — substring 매칭 금지(다진마늘→마늘 오매칭 방지)
NAME_ALIASES: dict[str, str] = {
    "달걀": "계란",
    "계란알": "계란",
    "노른자": "계란노른자",
    "흰자": "계란흰자",
    "다진 생강": "다진생강",
    "생강즙": "다진생강",
}


def _normalize_amount_from_raw(amount_raw: str) -> tuple[float | None, str | None]:
    """amount_raw → (amount, unit) 간이 파싱."""
    s = (amount_raw or "").strip()
    if not s:
        return None, None
    vague = ("약간", "조금", "적당", "넉넉", "톡톡", "크게", "총")
    if any(v in s for v in vague) and not re.search(r"\d", s):
        return None, None

    m = re.match(r"(\d+)\s*/\s*(\d+)\s*(.*)", s)
    if m:
        val = int(m.group(1)) / int(m.group(2))
        unit = _guess_unit_suffix(m.group(3))
        return val, unit

    m = re.match(r"([\d.]+)\s*~\s*([\d.]+)\s*(.*)", s)
    if m:
        val = (float(m.group(1)) + float(m.group(2))) / 2
        return val, _guess_unit_suffix(m.group(3))

    m = re.match(r"^([\d.,]+)\s*(.*)$", s)
    if m:
        try:
            val = float(m.group(1).replace(",", ""))
        except ValueError:
            return None, None
        return val, _guess_unit_suffix(m.group(2))
    return None, None


def _guess_unit_suffix(rest: str) -> str | None:
    rest = (rest or "").strip()
    for key, unit in (
        ("kg", "g"),
        ("g", "g"),
        ("ml", "ml"),
        ("개", "개"),
        ("대", "대"),
        ("장", "장"),
        ("모", "모"),
        ("컵", "컵"),
        ("줌", "줌"),
        ("마리", "마리"),
        ("T", "T"),
        ("t", "t"),
    ):
        if key in rest:
            return unit
    return None

# 단위 통일 (같은 재료끼리 합산되도록)
UNIT_ALIASES: dict[str, str] = {
    "알": "개",
    "숟가락": "T",
    "스푼": "T",
    "큰술": "T",
    "작은술": "t",
    "캔의": "캔",
    "덩이": "개",
    "뿌리": "개",
}

# 집에 있다고 가정하는 소스·양념 (장보기에서 별도 표시)
SAUCE_CONDIMENTS: frozenset[str] = frozenset(
    {
        "간장",
        "진간장",
        "국간장",
        "양조간장",
        "소금",
        "설탕",
        "후추",
        "참기름",
        "들기름",
        "다진마늘",
        "식용유",
        "고춧가루",
        "고추장",
        "된장",
        "쌈장",
        "굴소스",
        "케첩",
        "케찹",
        "물엿",
        "맛술",
        "미림",
        "올리고당",
        "식초",
        "참치액",
        "액젓",
        "새우젓",
        "멸치액젓",
        "까나리액젓",
        "다시다",
        "미원",
        "마요네즈",
        "머스터드",
        "와사비",
        "머스타드",
        "핫소스",
        "데리야끼소스",
        "굴소스",
        "칠리소스",
        "바베큐소스",
        "스테이크소스",
    }
)

INSTRUCTION_NAME_RE = re.compile(
    r"(넣어|넣고|넣은|준비|한다|해주|해 줘|잘라|썰어|썰은|갈아|섞어|끓|팬에|냄비|"
    r"볶아|익혀|데치|올려|담아|완성|시작|분간|불을|줄이|키고|내려|올리고|기름에|"
    r"만들어|해 낸|해 낸|적당량|계량|노릇|구워준|볶아준|썰기한|레시피>)",
    re.I,
)

INVALID_NAME_START = re.compile(r"^[\s>]*[를을에도의<(\[]")

STEP_FRAGMENT_RE = re.compile(r"^\d+[\.\)]?\s*")

# 파싱 깨짐으로 생긴 조사·단위 조각 (예: 개, 도의, 개도)
PARTICLE_ONLY_NAME = frozenset(
    {"개", "알", "도", "의", "를", "을", "에", "과", "와", "만", "도의", "개도", "다음"}
)


def contains_url(text: str | None) -> bool:
    if not text:
        return False
    return bool(URL_PATTERN_RE.search(str(text)))


def contains_noise_substring(name: str) -> bool:
    n = re.sub(r"\s+", "", name)
    return any(sub in n for sub in NOISE_SUBSTRINGS)


def is_name_too_long(name: str) -> bool:
    n = re.sub(r"\s+", "", name)
    if len(n) <= MAX_INGREDIENT_NAME_LEN:
        return False
    return n not in ALLOWED_LONG_NAMES


def strip_brackets_and_symbols(name: str) -> str:
    """괄호·꺾쇠·특수기호 제거."""
    n = BRACKET_CONTENT_RE.sub("", name)
    n = SPECIAL_SYMBOLS_RE.sub("", n)
    return re.sub(r"\s+", "", n).strip()


def strip_narrative_suffixes(name: str, *, max_pass: int = 10) -> str:
    """닭의크기는 → 닭의크기 등 서술 꼬리 제거."""
    n = name
    for _ in range(max_pass):
        prev = n
        for pat in NARRATIVE_TAIL_RES:
            m = pat.match(n)
            if m:
                base = m.group(1).strip()
                if len(base) >= 2:
                    n = base
                    break
        if n == prev or len(n) < 2:
            break
    return n


def sanitize_ingredient_name(raw_name: str) -> str | None:
    """
    강력 정제: URL·괄호·서술 꼬리·노이즈 제거 후 유효한 명사만 반환.
    Drop 대상이면 None.
    """
    if not raw_name or contains_url(raw_name):
        return None

    compact_raw = re.sub(r"\s+", "", raw_name)
    if contains_noise_substring(compact_raw):
        return None

    name = strip_brackets_and_symbols(raw_name)
    if not name or contains_url(name):
        return None

    name = strip_narrative_suffixes(name)
    if not name or len(name) < 2:
        return None

    from backend.services.ingredient_name_parser import parse_ingredient_display_name

    parsed, _emb = parse_ingredient_display_name(name)
    if not parsed:
        return None

    name = strip_brackets_and_symbols(parsed)
    name = strip_narrative_suffixes(name)
    if not name or len(name) < 2:
        return None

    if contains_url(name):
        return None
    if contains_noise_substring(name):
        return None
    if is_noise_name(name):
        return None
    if is_name_too_long(name):
        return None
    if name in PARTICLE_ONLY_NAME:
        return None
    if INVALID_NAME_START.match(name):
        return None
    if STEP_FRAGMENT_RE.match(name):
        return None
    if INSTRUCTION_NAME_RE.search(name):
        return None

    return name


def _canonical_name(name: str) -> str:
    from backend.services.ingredient_name_parser import parse_ingredient_display_name

    parsed, _embedded = parse_ingredient_display_name(name)
    if parsed:
        return parsed
    name = re.sub(r"\s+", "", name.strip()).rstrip(":：")
    if name in NAME_ALIASES:
        return NAME_ALIASES[name]
    return name


def _canonical_unit(unit: str | None) -> str | None:
    if not unit:
        return None
    u = str(unit).strip()
    return UNIT_ALIASES.get(u, u)


def _is_valid_unit(unit: str | None) -> bool:
    if not unit:
        return False
    u = str(unit).strip()
    if u in VALID_UNITS:
        return True
    if re.match(r"^\d+g$", u):
        return True
    return len(u) <= 3 and u.isascii()


def is_noise_name(name: str | None) -> bool:
    from backend.services.ingredient_name_parser import is_instruction_only_name

    n = re.sub(r"\s+", "", (name or "").strip())
    if not n or n in NOISE_WORDS or n in ("!!", "tip"):
        return True
    if contains_url(n):
        return True
    if contains_noise_substring(n):
        return True
    if is_name_too_long(n):
        return True
    if is_instruction_only_name(n):
        return True
    if re.search(
        r"(조리도구|조리과정|인분기준|종이컵기준|모습|저어주|뚜껑|오븐|구워진|"
        r"다지기|볶기|채썰|버무려|풀어주|\[조리|앞뒤로|구워주기|볶아준다|넣어준다)",
        n,
    ):
        return True
    if re.search(r"[:/]", n) and any(k in n for k in ("조금", "넉넉", "취향")):
        return True
    return False


def is_valid_ingredient(
    name: str | None,
    amount_raw: str | None = None,
    unit: str | None = None,
) -> bool:
    """조리 문장·깨진 파싱 행을 걸러낸다."""
    if amount_raw and contains_url(amount_raw):
        return False
    if amount_raw and len(str(amount_raw)) > 80:
        return False

    sanitized = sanitize_ingredient_name((name or "").strip())
    if not sanitized:
        return False
    name = sanitized
    if is_noise_name(name):
        return False
    if name in PARTICLE_ONLY_NAME:
        return False
    if len(name) < 2:
        return False
    if INVALID_NAME_START.match(name):
        return False
    if STEP_FRAGMENT_RE.match(name):
        return False
    if INSTRUCTION_NAME_RE.search(name):
        return False
    if name.count(" ") >= 3:
        return False
    # 단위 칸에 재료명이 들어간 경우 (예: unit='청양고추')
    if unit and not _is_valid_unit(unit) and len(str(unit)) > 4:
        return False
    return True


# 소스·양념 + 가루·전분 (통/봉지 단위 구매, 레시피 몇 숟가락과 무관)
PANTRY_STAPLE_POWDERS: frozenset[str] = frozenset(
    {
        "감자전분",
        "녹말",
        "전분",
        "밀가루",
        "튀김가루",
        "빵가루",
        "카레가루",
        "고춧가루",
        "김가루",
        "계피가루",
        "베이킹파우더",
        "이스트",
        "코코아파우더",
        "마늘가루",
        "마늘분말",
        "마늘파우더",
        "들깨가루",
        "파슬리",
    }
)

PANTRY_STAPLE_NOTE_SAUCE = "집에 보통 있어요 · 없으면 추가"
PANTRY_STAPLE_NOTE_POWDER = "통·봉지(500g 등) 단위 구매 · 없으면 추가"


def is_sauce_or_condiment(name: str) -> bool:
    canonical = _canonical_name(name)
    if canonical in SAUCE_CONDIMENTS:
        return True
    for sauce in SAUCE_CONDIMENTS:
        if len(sauce) >= 2 and sauce in canonical:
            return True
    return False


def is_pantry_staple_powder(name: str) -> bool:
    """전분·가루류 — 장보기 시 통째로 사는 재료."""
    canonical = _canonical_name(name)
    if canonical in PANTRY_STAPLE_POWDERS:
        return True
    if canonical.endswith("전분") or canonical.endswith("가루"):
        return True
    return False


def is_optional_pantry_item(name: str) -> bool:
    return is_sauce_or_condiment(name) or is_pantry_staple_powder(name)


def optional_pantry_note(name: str) -> str:
    if is_pantry_staple_powder(name):
        return PANTRY_STAPLE_NOTE_POWDER
    return PANTRY_STAPLE_NOTE_SAUCE


def normalize_ingredient(
    ing: dict[str, Any],
    *,
    recipe_title: str = "",
    recipe_hint: str = "",
) -> dict[str, Any] | None:
    """유효한 재료만 정규화해 반환. 무효면 None."""
    from backend.services.ingredient_name_parser import merge_embedded_into_row

    row = merge_embedded_into_row(
        dict(ing),
        recipe_title=recipe_title,
        recipe_hint=recipe_hint,
    )
    amount_raw = str(row.get("amount_raw") or "").strip()
    unit = row.get("unit")
    amount = row.get("amount")

    raw_name = sanitize_ingredient_name(str(row.get("name") or "").strip())
    if not raw_name or not is_valid_ingredient(raw_name, amount_raw, unit):
        return None

    name = _canonical_name(raw_name)
    if not name or sanitize_ingredient_name(name) is None:
        return None
    unit_c = _canonical_unit(unit)

    # 이름에 조리 문장이 섞인 긴 amount_raw 스킵
    if amount_raw and INSTRUCTION_NAME_RE.search(amount_raw) and len(amount_raw) > 30:
        return None

    out: dict[str, Any] = {
        "name": name,
        "amount_raw": amount_raw or "",
        "amount": amount,
        "unit": unit_c,
    }
    for key in ("ingredient_id", "standard_name", "category"):
        val = row.get(key)
        if val:
            out[key] = val
    if not out.get("standard_name"):
        out["standard_name"] = name

    if amount is not None:
        try:
            out["amount"] = float(amount)
        except (TypeError, ValueError):
            out["amount"] = None

    return out


def _sibling_meat_hint(ingredients: list[dict[str, Any]]) -> str:
    """같은 레시피 재료 목록에서 돼지/소 등 육류 단서 수집."""
    parts: list[str] = []
    for ing in ingredients:
        n = re.sub(r"\s+", "", str(ing.get("name") or ""))
        if not n:
            continue
        if any(
            k in n
            for k in (
                "돼지",
                "소고기",
                "삼겹",
                "제육",
                "한우",
                "닭",
                "불고기용소",
                "불고기용돼지",
            )
        ):
            parts.append(n)
    return " ".join(parts)


def clean_ingredient_list(
    ingredients: list[dict[str, Any]],
    *,
    apply_unit_matrix: bool = False,
    recipe_title: str = "",
    recipe_hint: str = "",
) -> list[dict[str, Any]]:
    """정규화 후 (이름, 단위) 기준으로 합친다."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    sibling_hint = _sibling_meat_hint(ingredients)
    combined_hint = f"{recipe_hint} {sibling_hint}".strip()
    for ing in ingredients:
        norm = normalize_ingredient(
            ing,
            recipe_title=recipe_title,
            recipe_hint=combined_hint,
        )
        if not norm:
            continue
        if apply_unit_matrix:
            from backend.services.ingredient_normalizer import normalize_ingredient_units

            unit_norm, _err = normalize_ingredient_units(norm)
            if unit_norm:
                norm = unit_norm
        key = (norm["name"], str(norm.get("unit") or ""))
        if key not in merged:
            merged[key] = norm
            continue
        prev = merged[key]
        if not prev.get("ingredient_id") and norm.get("ingredient_id"):
            prev["ingredient_id"] = norm["ingredient_id"]
        if not prev.get("category") and norm.get("category"):
            prev["category"] = norm["category"]
        if norm.get("amount") is not None and prev.get("amount") is not None:
            prev["amount"] = round(float(prev["amount"]) + float(norm["amount"]), 4)
        elif norm.get("amount") is not None:
            prev["amount"] = norm["amount"]
        raw_parts = [p for p in (prev.get("amount_raw"), norm.get("amount_raw")) if p]
        if len(raw_parts) > 1:
            prev["amount_raw"] = " + ".join(dict.fromkeys(str(p) for p in raw_parts))
    return list(merged.values())


# ── Golden Validator 통합 레이어 ──────────────────────────────────────────────

_GOLDEN_VALIDATOR: Any = None  # lazy singleton


def _get_golden_validator() -> Any:
    """GoldenIngredientValidator 싱글턴 (첫 호출 시 로딩)."""
    global _GOLDEN_VALIDATOR
    if _GOLDEN_VALIDATOR is None:
        from golden.ingredient_validator import GoldenIngredientValidator

        _GOLDEN_VALIDATOR = GoldenIngredientValidator()
    return _GOLDEN_VALIDATOR


def normalize_ingredient_with_golden(
    ing: dict[str, Any],
    *,
    recipe_title: str = "",
    recipe_hint: str = "",
    recipe_id: int | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """normalize_ingredient() 후 골든 검증 수행.

    반환 튜플:
        (valid_row, None)       — is_valid=True: DB 적재 허용.
                                  matched_name·normalized_unit 을 row에 반영.
        (None, quarantine_dict) — is_valid=False: DB 차단, 격리 기록 요청.
        (None, None)            — normalize 자체 실패 (노이즈·URL 등).
    """
    from datetime import datetime, timezone

    row = normalize_ingredient(ing, recipe_title=recipe_title, recipe_hint=recipe_hint)
    if row is None:
        return None, None

    validator = _get_golden_validator()
    name = row.get("name") or ""
    unit = str(row.get("unit") or "")
    qty = str(row.get("amount") if row.get("amount") is not None else row.get("amount_raw") or "")

    result = validator.validate(name, qty, unit, recipe_id=recipe_id)

    if result.is_valid:
        # 검증기가 반환한 표준명·단위를 최우선 적용
        if result.matched_name:
            row["name"] = result.matched_name
            row.setdefault("standard_name", result.matched_name)
        if result.normalized_unit:
            row["unit"] = result.normalized_unit
        return row, None

    quarantine: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "recipe_id": recipe_id,
        "ingredient_raw": str(ing.get("name") or ""),
        "amount_raw": str(ing.get("amount_raw") or ""),
        "unit_raw": str(ing.get("unit") or ""),
        "normalized_name": name,
        "errors": result.errors,
        "warnings": result.warnings,
    }
    return None, quarantine


def clean_ingredient_list_validated(
    ingredients: list[dict[str, Any]],
    *,
    apply_unit_matrix: bool = False,
    recipe_title: str = "",
    recipe_hint: str = "",
    recipe_id: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """골든 검증 포함 정규화 파이프라인.

    Returns:
        (valid_items, quarantine_items)
        - valid_items   : is_valid=True 통과 · DB 적재 대상
        - quarantine_items : is_valid=False 차단 · write_quarantine() 에 넘길 raw dict 목록
    """
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    quarantine_items: list[dict[str, Any]] = []
    sibling_hint = _sibling_meat_hint(ingredients)
    combined_hint = f"{recipe_hint} {sibling_hint}".strip()

    for ing in ingredients:
        row, quarantine = normalize_ingredient_with_golden(
            ing,
            recipe_title=recipe_title,
            recipe_hint=combined_hint,
            recipe_id=recipe_id,
        )
        if quarantine:
            quarantine_items.append(quarantine)
        if row is None:
            continue

        if apply_unit_matrix:
            from backend.services.ingredient_normalizer import normalize_ingredient_units

            unit_norm, _err = normalize_ingredient_units(row)
            if unit_norm:
                row = unit_norm

        key = (row["name"], str(row.get("unit") or ""))
        if key not in merged:
            merged[key] = row
            continue
        prev = merged[key]
        if not prev.get("ingredient_id") and row.get("ingredient_id"):
            prev["ingredient_id"] = row["ingredient_id"]
        if not prev.get("category") and row.get("category"):
            prev["category"] = row["category"]
        if row.get("amount") is not None and prev.get("amount") is not None:
            prev["amount"] = round(float(prev["amount"]) + float(row["amount"]), 4)
        elif row.get("amount") is not None:
            prev["amount"] = row["amount"]
        raw_parts = [p for p in (prev.get("amount_raw"), row.get("amount_raw")) if p]
        if len(raw_parts) > 1:
            prev["amount_raw"] = " + ".join(dict.fromkeys(str(p) for p in raw_parts))

    return list(merged.values()), quarantine_items
