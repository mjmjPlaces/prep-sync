"""
Task-010: 식재료 단위 정규화 매트릭스 (소스 T, 가루 g, 육류 g, 야채 개/대 + 특수 단위).
"""

from __future__ import annotations

import re
from typing import Any

from backend.services.ingredient_cleanup import NAME_ALIASES, is_valid_ingredient

# ── 1. 파싱 노이즈 블랙리스트 ──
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
    }
)

NOISE_SUBSTR_RE = re.compile(
    r"(조리도구|조리과정|인분기준|종이컵기준|전자레인지|약불에서|"
    r"모습|저어주|뚜껑|오븐|구워진|다지기|볶기|채썰|버무려|풀어주|\[조리)",
    re.I,
)

# ── 2. 불용어 접두/접미 (생강·생크림 등 '생-'은 유지) ──
PREFIX_REGEX = re.compile(
    r"^(다진|얇게채썬|송송썬|데친|으깬|삶은|볶은|말린|건|냉동|손질)\s*",
    re.I,
)
COMPACT_PREFIX_REGEX = re.compile(
    r"^(통)(?=마늘|후추|깨|깨가)",
    re.I,
)
SUFFIX_REGEX = re.compile(r"(치즈|육수|국물|액|청)$", re.I)

# ── 3. BASE_UNITS: 재료명 → 대표 단위 (최우선) ──
BASE_UNITS: dict[str, str] = {
    # 가루 / 고체 → g
    "마늘": "g",
    "다진마늘": "g",
    "버터": "g",
    "생강": "g",
    "모짜렐라치즈": "g",
    "체다치즈": "g",
    "치즈": "g",
    "치킨스톡": "g",
    "어묵": "장",
    "부추": "g",
    "청경채": "g",
    "크러쉬드페퍼": "g",
    "녹차가루": "g",
    "스위트콘": "g",
    "노추": "g",
    "다시마": "장",
    # 액체 / 소스 → T
    "생크림": "T",
    "소주": "T",
    "청주": "T",
    "사골육수": "ml",
    "멸치육수": "ml",
    "다시육수": "ml",
    "콩나물": "g",
    "매실액": "T",
    "매실청": "T",
    "쯔유": "T",
    "맛술": "T",
    "멸치액젓": "T",
    # 장·잎
    "월계수잎": "장",
    "깻잎": "장",
    # 개수
    "스팸": "개",
    "통마늘": "개",
    "계란": "개",
    "계란노른자": "개",
    "계란흰자": "개",
    # 기존 핵심 (중복 허용)
    "간장": "T",
    "진간장": "T",
    "국간장": "T",
    "참기름": "T",
    "식용유": "T",
    "설탕": "g",
    "소금": "g",
    "고춧가루": "g",
    "된장": "g",
    "고추장": "g",
    "양파": "개",
    "감자": "개",
    "대파": "대",
    "두부": "모",
    "김치": "포기",
    "참깨": "T",
    "통깨": "T",
    "쌈장": "g",
    "케찹": "T",
    "미원": "g",
    "닭봉": "g",
    "통삼겹": "g",
    "차돌박이": "g",
    "애호박": "개",
    "홍고추": "개",
    "동태": "마리",
    "소갈비": "g",
    "명란젓": "g",
    "사각어묵": "장",
    "홍합": "g",
    "등뼈": "g",
    "등갈비": "g",
    "돼지등갈비": "g",
    "감자전분": "g",
    "딸기우유": "ml",
    "우유": "ml",
}

# Catch-All: 카테고리 미등록이어도 단위가 표준이면 그대로 통과
SAFE_UNITS: frozenset[str] = frozenset(
    {
        "g",
        "ml",
        "T",
        "t",
        "개",
        "대",
        "장",
        "L",
        "l",
        "마리",
        "모",
        "포기",
        "컵",
        "줄",
        "봉",
        "줌",
        "조각",
        "인분",
        "통",
        "톨",
        "국자",
        "병",
        "캔",
        "kg",
        "ml",
    }
)

PASTE_TO_G: frozenset[str] = frozenset({"된장", "고추장", "쌈장", "청국장", "춘장"})

# ── 4. CONVERSION_RATES: (현재단위, 목표단위) → 곱할 값 ──
CONVERSION_RATES: dict[tuple[str, str], float] = {
    # → g
    ("줌", "g"): 50.0,
    ("장", "g"): 40.0,
    ("줄", "g"): 30.0,
    ("봉", "g"): 150.0,
    ("인분", "g"): 150.0,
    ("조각", "g"): 15.0,
    ("통", "g"): 50.0,
    ("톨", "g"): 5.0,
    ("개", "g"): 200.0,
    ("알", "g"): 50.0,
    ("kg", "g"): 1000.0,
    ("kg", "대"): 20.0,
    ("kg", "개"): 5.0,
    ("근", "g"): 600.0,
    ("컵", "g"): 180.0,
    ("ml", "g"): 1.0,
    ("T", "g"): 15.0,
    ("t", "g"): 5.0,
    # → T
    ("ml", "T"): 1.0 / 15.0,
    ("t", "T"): 1.0 / 3.0,
    ("컵", "T"): 12.0,
    ("국자", "T"): 4.0,
    ("병", "T"): 24.0,
    ("캔", "T"): 16.0,
    ("g", "T"): 1.0 / 15.0,
    ("l", "T"): 1000.0 / 15.0,
    # → 개
    ("통", "개"): 1.0,
    ("톨", "개"): 0.1,
    ("g", "개"): 1.0 / 200.0,
    ("알", "개"): 1.0,
    # → 장
    ("조각", "장"): 1.0,
    ("g", "장"): 1.0 / 40.0,
    # → 대
    ("g", "대"): 1.0 / 50.0,
    # → 모 / 포기 / 마리
    ("g", "모"): 1.0 / 300.0,
    ("g", "포기"): 1.0 / 2000.0,
    ("g", "마리"): 1.0 / 400.0,
}

# 가루·장류 T→g 개별 계수
POWDER_T_TO_G: dict[str, float] = {
    "다진마늘": 15.0,
    "설탕": 15.0,
    "고춧가루": 10.0,
    "고추장": 20.0,
    "된장": 20.0,
    "쌈장": 20.0,
    "마늘": 15.0,
}
DEFAULT_POWDER_T_TO_G = 12.0

UNIT_ALIASES: dict[str, str] = {
    "알": "개",
    "큰술": "T",
    "작은술": "t",
    "숟가락": "T",
    "스푼": "T",
    "tbsp": "T",
    "tsp": "t",
    "종이컵": "컵",
    "송이": "개",
    "미": "마리",
}

# 환산표·대표단위에 쓰이는 단위 + 표준 단위
KNOWN_UNITS: frozenset[str] = frozenset(
    {u for pair in CONVERSION_RATES for u in pair}
    | set(BASE_UNITS.values())
    | {"g", "T", "t", "개", "대", "ml", "kg", "l", "모", "포기", "마리", "컵", "장"}
)

# 카테고리 폴백 (BASE_UNITS·접미 규칙에 없을 때)
LIQUID_TO_T: frozenset[str] = frozenset(
    {
        "간장",
        "진간장",
        "국간장",
        "양조간장",
        "참기름",
        "들기름",
        "식용유",
        "물",
        "미림",
        "식초",
        "액젓",
        "굴소스",
        "올리고당",
        "물엿",
        "마요네즈",
        "케첩",
        "참치액",
        "새우젓",
        "핫소스",
    }
)
POWDER_TO_G: frozenset[str] = frozenset(
    {
        "후추",
        "통후추",
        "밀가루",
        "전분",
        "녹말",
        "감자전분",
        "빵가루",
        "김가루",
        "파슬리",
    }
)
MEAT_TO_G: frozenset[str] = frozenset(
    {
        "돼지고기",
        "소고기",
        "닭고기",
        "삼겹살",
        "목살",
        "불고기",
        "새우",
        "오징어",
        "베이컨",
        "햄",
    }
)
VEG_TO_EACH: frozenset[str] = frozenset(
    {"당근", "무", "오이", "가지", "토마토", "배추", "양배추", "청양고추", "버섯"}
)
VEG_TO_STALK: frozenset[str] = frozenset({"쪽파", "실파", "미나리", "쑥갓"})
NODDLE_TO_G: frozenset[str] = frozenset({"당면", "소면", "파스타", "라면", "우동면"})
BEAN_SPROUT_TO_G: frozenset[str] = frozenset({"콩나물", "숙주"})

EXTRA_NAME_ALIASES: dict[str, str] = {
    "통깨": "참깨",
    "깨": "참깨",
    "들깨": "들깨",
    "달걀": "계란",
}


def is_noise_name(name: str) -> bool:
    n = re.sub(r"\s+", "", name.strip())
    if not n or n in NOISE_WORDS or n in ("!!", "tip"):
        return True
    if NOISE_SUBSTR_RE.search(n):
        return True
    if len(n) > 20 and any(k in n for k in ("조리", "기준", "준비물")):
        return True
    if re.search(r"[:/]", n) and any(k in n for k in ("조금", "넉넉", "취향")):
        return True
    return False


def is_garbage_unit(unit: str | None) -> bool:
    """단위 칸에 조사·조리문장이 들어간 경우."""
    if unit is None or str(unit).strip() in ("", "None"):
        return False
    u = str(unit).strip()
    if u in SAFE_UNITS or u in KNOWN_UNITS:
        return False
    if u in UNIT_ALIASES:
        return False
    if resolve_base_unit(u) is not None:
        return True
    if re.search(r"(를|에서|으로|까지|모습|덮고)", u):
        return True
    return len(u) > 3 and not re.match(r"^[\d./a-zA-Z]+$", u)


def strip_name_prefix(name: str) -> str:
    current = name.strip()
    for _ in range(5):
        prev = current
        current = PREFIX_REGEX.sub("", current).strip()
        current = COMPACT_PREFIX_REGEX.sub("", current)
        if prev == current:
            break
    return re.sub(r"\s+", "", current)


def canonical_name(name: str) -> str:
    from backend.services.ingredient_name_parser import parse_ingredient_display_name

    parsed, _ = parse_ingredient_display_name(name)
    if not parsed:
        return ""
    name = strip_name_prefix(parsed)
    merged_aliases = {**NAME_ALIASES, **EXTRA_NAME_ALIASES}
    if name in merged_aliases:
        return merged_aliases[name]
    if name in BASE_UNITS:
        return name
    if SUFFIX_REGEX.search(name) and name not in BASE_UNITS:
        for key in sorted(BASE_UNITS, key=len, reverse=True):
            if len(key) >= 2 and name.endswith(key):
                return key
    return name


def canonical_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    u = str(unit).strip()
    return UNIT_ALIASES.get(u, u)


def sanitize_corrupted_unit(unit: str | None, ingredient_name: str) -> str | None:
    """
    unit 칸에 재료명이 들어간 파서 버그 방어.
    KNOWN_UNITS·환산 키에 없고, 그 문자열이 식재료로 해석되면 NULL.
    """
    unit_c = canonical_unit(unit)
    if unit_c is None:
        return None
    if unit_c in KNOWN_UNITS:
        return unit_c
    if resolve_base_unit(unit_c) is not None and unit_c != ingredient_name:
        return None
    return None


def get_inferred_base_unit(name: str) -> str | None:
    """접미사 기반 대표 단위 추론 (BASE_UNITS 미등록 재료용)."""
    from backend.services.ingredient_unit_policy import (
        is_dairy_drink,
        is_meat,
        is_starch_or_powder,
    )

    if is_starch_or_powder(name) or "전분" in name:
        return "g"
    if is_dairy_drink(name):
        return "ml"
    if is_meat(name):
        return "g"
    if name in PASTE_TO_G:
        return "g"
    if name.endswith(("가루", "치즈", "버섯", "면")) or name.endswith(("고기", "살")):
        return "g"
    if name.endswith("젓"):
        return "g"
    if name.endswith("어묵") or (
        name.endswith("김") and not name.endswith("김치") and "김치" not in name
    ):
        return "장"
    if name in BEAN_SPROUT_TO_G:
        return "g"
    if name.endswith(("국물", "육수", "탕")) or "육수" in name:
        return "ml"
    if name.endswith(("소스", "액", "청", "기름")):
        return "T"
    if name == "물":
        return "ml"
    # 양념 '장'(고추장·된장) vs 낱장 단위
    if name.endswith("장") and name not in PASTE_TO_G:
        if name in ("월계수잎", "다시마", "깻잎", "알배추") or name.endswith("잎"):
            return "장"
        return "T"
    if name.endswith("잎"):
        return "장"
    return None


def is_safe_unit(unit: str | None) -> bool:
    unit_c = canonical_unit(unit)
    if unit_c is None:
        return False
    if unit_c in SAFE_UNITS:
        return True
    return unit_c.lower() in {u.lower() for u in SAFE_UNITS}


def _match_in_set(name: str, items: frozenset[str]) -> bool:
    if name in items:
        return True
    for key in sorted(items, key=len, reverse=True):
        if len(key) >= 2 and key in name:
            return True
    return False


def resolve_base_unit(name: str) -> str | None:
    if name in BEAN_SPROUT_TO_G:
        return "g"
    if name.endswith(("국물", "육수", "탕")) or "육수" in name:
        return "ml"
    if name in BASE_UNITS:
        return BASE_UNITS[name]
    for key in sorted(BASE_UNITS, key=len, reverse=True):
        if len(key) >= 2 and key in name:
            return BASE_UNITS[key]

    inferred = get_inferred_base_unit(name)
    if inferred is not None:
        return inferred

    rules: list[tuple[frozenset[str], str]] = [
        (frozenset({"두부"}), "모"),
        (frozenset({"김치", "배추김치"}), "포기"),
        (VEG_TO_STALK, "대"),
        (POWDER_TO_G, "g"),
        (NODDLE_TO_G, "g"),
        (BEAN_SPROUT_TO_G, "g"),
        (LIQUID_TO_T, "T"),
        (MEAT_TO_G, "g"),
        (VEG_TO_EACH, "개"),
    ]
    for category, base in rules:
        if _match_in_set(name, category):
            return base

    return None


def _pass_through(
    name: str,
    amount: float,
    unit: str,
    amount_raw: str,
) -> dict[str, Any]:
    """Catch-All: 안전 단위 그대로 저장 + 현실성 보정."""
    from backend.services.ingredient_unit_policy import apply_unit_policy

    row = apply_unit_policy(
        {
            "name": name,
            "amount": amount,
            "unit": unit,
            "amount_raw": amount_raw,
        }
    )
    return row


def convert_amount(
    amount: float,
    unit: str | None,
    name: str,
    base_unit: str,
) -> float | None:
    unit_c = canonical_unit(unit)
    if unit_c is None:
        return None
    if unit_c == base_unit:
        return amount

    from backend.services.ingredient_unit_policy import is_starch_or_powder

    if base_unit == "개" and unit_c == "g" and is_starch_or_powder(name):
        return None

    rate = CONVERSION_RATES.get((unit_c, base_unit))
    if rate is not None:
        return amount * rate

    if unit_c == "T" and base_unit == "g":
        factor = POWDER_T_TO_G.get(name, DEFAULT_POWDER_T_TO_G)
        return amount * factor
    if unit_c == "t" and base_unit == "g":
        factor = POWDER_T_TO_G.get(name, DEFAULT_POWDER_T_TO_G)
        return (amount / 3.0) * factor

    return None


def normalize_ingredient_units(ing: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    raw_name = str(ing.get("name") or "").strip()
    amount_raw = str(ing.get("amount_raw") or "").strip()
    unit = ing.get("unit")
    amount = ing.get("amount")

    if is_noise_name(raw_name):
        return None, "noise_filtered"
    if is_garbage_unit(unit):
        return None, "noise_filtered"

    if not is_valid_ingredient(raw_name, amount_raw, unit):
        return None, "invalid_ingredient"

    name = canonical_name(raw_name)
    if is_noise_name(name):
        return None, "noise_filtered"

    from backend.services.ingredient_cleanup import _normalize_amount_from_raw

    if amount is None and amount_raw:
        inferred_a, inferred_u = _normalize_amount_from_raw(amount_raw)
        if inferred_a is not None:
            amount = inferred_a
        if inferred_u and not unit:
            unit = inferred_u

    if amount is None:
        return None, "missing_amount"
    try:
        amount_f = float(amount)
    except (TypeError, ValueError):
        return None, "invalid_amount"

    unit_c = sanitize_corrupted_unit(unit, name)
    if unit_c is None and amount_raw:
        _, inferred_u = _normalize_amount_from_raw(amount_raw)
        unit_c = canonical_unit(inferred_u)
    if unit_c is None:
        return None, "missing_unit"

    base_unit = resolve_base_unit(name)

    # Catch-All: 카테고리 없어도 안전 단위면 통과
    if base_unit is None and is_safe_unit(unit_c):
        return _pass_through(name, amount_f, unit_c, amount_raw), None

    if base_unit is None:
        return None, "unknown_category"

    if unit_c == base_unit:
        return _pass_through(name, amount_f, base_unit, amount_raw), None

    from backend.services.ingredient_unit_policy import repair_amount_from_raw

    repaired_a, repaired_u = repair_amount_from_raw(
        name, amount_f, unit_c, amount_raw
    )
    if repaired_a is not None and repaired_u:
        if repaired_u == base_unit:
            return _pass_through(name, float(repaired_a), base_unit, amount_raw), None
        amount_f = float(repaired_a)
        unit_c = repaired_u

    converted = convert_amount(amount_f, unit_c, name, base_unit)
    if converted is None:
        if is_safe_unit(unit_c):
            return _pass_through(name, amount_f, unit_c, amount_raw), None
        return None, f"unconvertible:{unit_c}->{base_unit}"

    return _pass_through(name, converted, base_unit, amount_raw), None
