"""
재료명 정규화: 이름에 붙은 수량(양파2개), 콜론(마늘:), 수식어(크게) 분리.
"""

from __future__ import annotations

import re

# 이름 끝 수식어 (분량 아님)
NAME_MODIFIER_TAIL = re.compile(
    r"^(크게|약|총|넉넉|적당|조금|취향껏|손질|준비)$",
    re.I,
)

# 이름 끝에 붙은 수식어 (마늘크게, 다진마늘약)
TRAILING_MODIFIER_IN_NAME_RE = re.compile(
    r"(크게|약|총|넉넉|적당|조금)$",
    re.I,
)

# 삶은계란·반숙계란 → 장보기용 계란
EGG_PREP_ALIASES: dict[str, str] = {
    "삶은계란": "계란",
    "반숙계란": "계란",
    "훈제계란": "계란",
}

# 양파2개~3개, 마늘90g, 양파1/2개
EMBEDDED_AMOUNT_SUFFIX_RE = re.compile(
    r"^([가-힣A-Za-z]+)"
    r"(\d[\d./~,\-]*"
    r"(?:개|g|kg|ml|G|KG|ML|T|t|컵|대|장|줌|인분|마리|알|포기|모|봉|줄|숟가락|스푼|큰술|작은술)?"
    r".*)$"
)

# 계란 파생 — 장보기 시 흰자/노른자 분리 유지
EGG_PART_NAMES: frozenset[str] = frozenset(
    {"계란노른자", "계란흰자", "노른자", "흰자"}
)

# 요리명/조리 표현 → 계란 통합 또는 노이즈
EGG_DISH_NOISE_RE = re.compile(
    r"(후라이|지단|프라이|부어|입혀|반판|물부|물을|지단만)",
    re.I,
)

# 이름 뒤에 붙은 조사·조리 문장 (허브솔트는기호에따라)
GLUED_PARTICLE_TAIL_RE = re.compile(
    r"^(?P<base>[가-힣A-Za-z]+(?:솔트|가루|전분|후추|소스|유|즙|오일|고기|살|장|젓|육수|국물|버섯|치즈|떡|면|깨|파|미|링|추)?)"
    r"(?P<tail>(?:는|은|이|가|을|를|에|으로|에서|와|과).+)$",
)

# 통째 이름이 조리법인 경우
INSTRUCTION_ONLY_NAME_RE = re.compile(
    r"^(?:앞뒤로|위에|그위에|다시|먼저|잘|살짝|약간)?"
    r"(?:구워|굽|볶|익|데치|썰|채|넣|버무|달굽|올려|담|뒤집|튀겨|삶|찌|절|헹|불린|데친|손질|휘젓|펴|두드|자르|썰어|올리|내|펴|노릇)"
    r"[\w가-힣]*(?:주기|준다|한다|해주|하기|익혀|해준다|구워준다|볶아준다|넣어준다|버무려|해주|만들)?$",
    re.I,
)

# 괄호·태그만 있는 파싱 깨짐 (예: (180ml), <돈까스레시피>)
META_NAME_ONLY_RE = re.compile(
    r"^[\(<\[].*[\)\]>\]]$|^\(\d+.*\)$",
)

SHOPPING_PREFIX_RE = re.compile(r"^(시판|손질된|냉동|얼린|생물|통|대패)")

EXACT_NAME_ALIASES: dict[str, str] = {
    "달걀": "계란",
    "계란알": "계란",
    "계란:": "계란",
    "마늘:": "마늘",
    "양파:": "양파",
    "통깨": "참깨",
    "깨": "참깨",
    "편마늘": "마늘",
    "약마늘": "마늘",
    "간마늘": "마늘",
    "다진양파": "양파",
    "채썬양파": "양파",
    "큰양파": "양파",
    "양파반개": "양파",
    "양파가루": "양파",
    "시판허브솔트": "허브솔트",
    "허브솔트는기호에따라": "허브솔트",
}


def is_instruction_only_name(name: str) -> bool:
    n = re.sub(r"\s+", "", (name or "").strip())
    if not n or len(n) < 4:
        return False
    return bool(INSTRUCTION_ONLY_NAME_RE.match(n))


def strip_glued_instruction_tail(name: str) -> str:
    """허브솔트는기호에따라 → 허브솔트."""
    compact = re.sub(r"\s+", "", name)
    if compact in EXACT_NAME_ALIASES:
        return EXACT_NAME_ALIASES[compact]

    m = GLUED_PARTICLE_TAIL_RE.match(compact)
    if m:
        base = m.group("base")
        if len(base) >= 2:
            return base

    return compact


def parse_embedded_amount_in_name(name: str) -> tuple[str, str | None]:
    """'양파2개~3개' → ('양파', '2개~3개')."""
    compact = re.sub(r"\s+", "", name)
    m = EMBEDDED_AMOUNT_SUFFIX_RE.match(compact)
    if not m:
        return name, None
    base, suffix = m.group(1), m.group(2)
    if len(base) < 2 or not suffix:
        return name, None
    return base, suffix


def split_name_colon_modifiers(name: str) -> tuple[str, str | None]:
    """
    '마늘:크게' / '마늘:' → ('마늘', None 또는 수식어).
    콜론 뒤가 수식어면 버리고, 숫자가 있으면 amount 쪽으로 넘길 hint 반환.
    """
    raw = name.strip().rstrip(":：")
    if ":" not in name and "：" not in name:
        return raw, None

    parts = re.split(r"[:：]", name, maxsplit=1)
    base = parts[0].strip()
    tail = parts[1].strip() if len(parts) > 1 else ""
    if not tail:
        return base, None
    if NAME_MODIFIER_TAIL.match(tail) or tail in ("약", "크게", "총"):
        return base, None
    if re.search(r"\d", tail):
        return base, tail
    return base, None


def parse_ingredient_display_name(
    raw_name: str,
    *,
    recipe_title: str = "",
    recipe_hint: str = "",
) -> tuple[str, str | None]:
    """
    표시/DB용 재료명 정리.
    Returns: (canonical_name, embedded_amount_raw or None)
    """
    name = re.sub(r"\s+", "", (raw_name or "").strip())
    if not name:
        return "", None

    if is_instruction_only_name(name):
        return "", None

    if META_NAME_ONLY_RE.match(name) or name.startswith("<"):
        return "", None

    name = strip_glued_instruction_tail(name)
    name = SHOPPING_PREFIX_RE.sub("", name)

    name, _colon_tail = split_name_colon_modifiers(name)
    name = name.rstrip(":：")
    name = TRAILING_MODIFIER_IN_NAME_RE.sub("", name)

    if name in EGG_PREP_ALIASES:
        return EGG_PREP_ALIASES[name], None

    embedded: str | None = None
    base, emb = parse_embedded_amount_in_name(name)
    if emb:
        name = base
        embedded = emb

    if name in EXACT_NAME_ALIASES:
        name = EXACT_NAME_ALIASES[name]
    elif name in ("노른자",):
        name = "계란노른자"
    elif name in ("흰자",):
        name = "계란흰자"
    elif name.startswith("계란") and EGG_DISH_NOISE_RE.search(name):
        return "", None
    elif name.startswith("계란") and name not in ("계란", "계란노른자", "계란흰자"):
        if name in ("계란물",):
            name = "계란"
        else:
            return "", None

    from backend.services.ingredient_meat_resolver import resolve_meat_name

    if any(k in name for k in ("고기", "살", "갈비", "불고기용", "등심", "목살", "삼겹", "앞다리")):
        name = resolve_meat_name(
            name, recipe_title=recipe_title, recipe_hint=recipe_hint
        )

    return name, embedded


def merge_embedded_into_row(
    row: dict,
    *,
    recipe_title: str = "",
    recipe_hint: str = "",
) -> dict:
    """이름에 박힌 분량을 amount_raw/amount/unit으로 옮긴다."""
    from backend.services.ingredient_cleanup import _normalize_amount_from_raw

    name, embedded = parse_ingredient_display_name(
        str(row.get("name") or ""),
        recipe_title=recipe_title,
        recipe_hint=recipe_hint,
    )
    if not name:
        return {**row, "name": ""}
    out = {**row, "name": name}
    if not embedded:
        return out

    if not str(out.get("amount_raw") or "").strip():
        out["amount_raw"] = embedded
    if out.get("amount") is None or out.get("unit") is None:
        amt, unit = _normalize_amount_from_raw(embedded)
        if amt is not None:
            out["amount"] = amt
        if unit and not out.get("unit"):
            out["unit"] = unit
    return out
