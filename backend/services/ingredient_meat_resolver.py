"""레시피 맥락(제목·본문)으로 돼지/소 등 육류 이름 보정."""

from __future__ import annotations

import re

PORK_HINTS: tuple[str, ...] = (
    "돼지",
    "제육",
    "삼겹",
    "목살",
    "오삼",
    "두루치기",
    "돈까스",
    "돈가스",
    "매운탕",
)

BEEF_HINTS: tuple[str, ...] = (
    "소고기",
    "소갈비",
    "한우",
    "차돌",
    "우삼",
    "불고기용소",
    "소불고기",
    "미역국",
    "육회",
)

CHICKEN_HINTS: tuple[str, ...] = ("닭", "치킨", "닭다리", "닭봉", "닭가슴")

CUT_PARTS: tuple[tuple[str, str], ...] = (
    ("앞다리살", "앞다리살"),
    ("앞다리", "앞다리살"),
    ("등심", "등심"),
    ("목살", "목살"),
    ("삼겹살", "삼겹살"),
    ("삼겹", "삼겹살"),
    ("갈비", "갈비"),
    ("안심", "안심"),
    ("사태", "사태"),
    ("우삼겹", "우삼겹"),
    ("차돌박이", "차돌박이"),
    ("차돌", "차돌박이"),
    ("닭다리", "닭다리살"),
    ("닭봉", "닭봉"),
)


def _recipe_text(recipe_title: str = "", extra: str = "") -> str:
    return re.sub(r"\s+", "", f"{recipe_title} {extra}")


def _detect_animal(text: str, name: str) -> str | None:
    combined = text + name
    pork = any(h in combined for h in PORK_HINTS)
    beef = any(h in combined for h in BEEF_HINTS)
    chicken = any(h in combined for h in CHICKEN_HINTS)

    if pork and not beef and not chicken:
        return "돼지"
    if beef and not pork and not chicken:
        return "소"
    if chicken and not pork and not beef:
        return "닭"

    if name.startswith("돼지"):
        return "돼지"
    if name.startswith("소") or "한우" in name:
        return "소"
    if name.startswith("닭"):
        return "닭"
    return None


def _extract_cut(name: str) -> str | None:
    for key, canonical in CUT_PARTS:
        if key in name:
            return canonical
    if name.endswith("살") and len(name) <= 8:
        return name
    return None


def resolve_meat_name(
    name: str,
    *,
    recipe_title: str = "",
    recipe_hint: str = "",
) -> str:
    """
    '불고기용앞다리살', '돼지고기불고기용앞다리살' 등을 맥락에 맞게 정리.
    """
    compact = re.sub(r"\s+", "", name)
    if not compact:
        return name

    text = _recipe_text(recipe_title, recipe_hint)
    animal = _detect_animal(text, compact)
    cut = _extract_cut(compact)
    is_bulgogi_cut = "불고기용" in compact or compact == "불고기용"
    has_bulgogi_word = "불고기" in compact

    if animal and cut:
        if has_bulgogi_word:
            return compact
        if is_bulgogi_cut:
            return f"{animal}불고기{cut}"
        return f"{animal}{cut}"

    if animal and is_bulgogi_cut:
        return f"{animal}불고기"

    if is_bulgogi_cut and cut:
        if animal:
            return f"{animal}불고기{cut}"
        return f"불고기{cut}"

    if is_bulgogi_cut and animal:
        return f"{animal}불고기"

    if is_bulgogi_cut:
        if any(h in text for h in PORK_HINTS):
            return "돼지불고기"
        if any(h in text for h in BEEF_HINTS):
            return "소불고기"
        return "불고기용고기"

    return compact
