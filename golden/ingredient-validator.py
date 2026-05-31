"""
ingredient_validator.py

golden_ingredients.tsv를 로드해서 크롤링된 레시피 식재료를 검증.

검증 항목:
  1. name_check    — 골든 리스트에 존재하는 식재료명인지 (aliases 포함)
  2. unit_check    — 해당 식재료에 허용된 단위인지
  3. qty_check     — 계량 범위가 합리적인지 (ref_unit 기준 min~max)
  4. unit_norm     — 단위를 표준 단위로 정규화 (큰술→tbsp 등)
"""

import csv, re, json
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional


# ──────────────────────────────────────────
# 단위 정규화 맵  (크롤링 결과 → 표준 표현)
# ──────────────────────────────────────────
UNIT_NORMALIZE = {
    # 큰술 계열
    "큰술": "큰술", "큰 술": "큰술", "테이블스푼": "큰술", "tbsp": "큰술",
    "T": "큰술", "Ts": "큰술", "tablespoon": "큰술",
    # 작은술 계열
    "작은술": "작은술", "작은 술": "작은술", "티스푼": "작은술", "tsp": "작은술",
    "t": "작은술", "teaspoon": "작은술",
    # 그램 계열
    "g": "g", "그램": "g", "gram": "g", "grams": "g",
    "kg": "kg", "킬로그램": "kg",
    # 밀리리터 계열
    "ml": "ml", "mL": "ml", "밀리리터": "ml", "cc": "ml",
    "l": "L", "L": "L", "리터": "L",
    # 개수 계열
    "개": "개", "ea": "개", "알": "개", "마리": "마리",
    "장": "장", "쪽": "쪽", "통": "통", "줄": "줄",
    "봉": "봉지", "봉지": "봉지", "팩": "팩", "캔": "캔",
    "인분": "인분", "줌": "줌", "단": "단", "대": "대",
    "컵": "컵", "cup": "컵",
    # 기타
    "꼬집": "꼬집", "방울": "방울", "슬라이스": "슬라이스",
    "cm": "cm", "토막": "토막", "송이": "송이", "포기": "포기",
}

# ref_unit 기준으로 다른 단위 → g/ml 로 환산하는 근사 변환표
UNIT_TO_G_ML = {
    "g": 1.0, "kg": 1000.0,
    "ml": 1.0, "L": 1000.0,
    "큰술": 15.0,   # 15g 또는 15ml
    "작은술": 5.0,  # 5g 또는 5ml
    "컵": 200.0,
    "줌": 30.0,
    "꼬집": 1.0,
    # 개수 계열은 식재료마다 다르므로 별도 처리
}


@dataclass
class IngredientSpec:
    name: str
    aliases: list[str]
    category: str
    allowed_units: list[str]
    min_qty: float
    max_qty: float
    ref_unit: str
    notes: str


@dataclass
class ValidationResult:
    ingredient_raw: str      # 원본 입력 식재료명
    quantity_raw: str        # 원본 입력 수량
    unit_raw: str            # 원본 입력 단위
    matched_name: Optional[str] = None
    normalized_unit: Optional[str] = None
    name_ok: bool = False
    unit_ok: bool = False
    qty_ok: bool = False
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def is_valid(self):
        return self.name_ok and not self.errors


class GoldenIngredientValidator:
    def __init__(self, tsv_path: str = "golden_ingredients.tsv"):
        self.specs: dict[str, IngredientSpec] = {}   # name → spec
        self.alias_map: dict[str, str] = {}           # alias → canonical name
        self._load(tsv_path)

    def _load(self, path: str):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) < 8:
                    continue
                name, aliases_raw, category, units_raw, \
                    min_q, max_q, ref_unit, notes = parts[:8]

                aliases = [a.strip() for a in aliases_raw.split("|") if a.strip()]
                allowed = [u.strip() for u in units_raw.split("|") if u.strip()]

                spec = IngredientSpec(
                    name=name.strip(),
                    aliases=aliases,
                    category=category.strip(),
                    allowed_units=allowed,
                    min_qty=float(min_q),
                    max_qty=float(max_q),
                    ref_unit=ref_unit.strip(),
                    notes=notes.strip(),
                )
                canon = name.strip()
                self.specs[canon] = spec
                self.alias_map[canon.lower()] = canon
                for a in aliases:
                    self.alias_map[a.lower()] = canon

    # ── 식재료명 매칭 ──────────────────────────────
    def resolve_name(self, raw: str) -> Optional[str]:
        """원본 이름 → canonical name (골든 리스트 기준)"""
        key = raw.strip().lower()
        if key in self.alias_map:
            return self.alias_map[key]
        # 부분 매칭 (포함 여부)
        for alias, canon in self.alias_map.items():
            if alias in key or key in alias:
                return canon
        return None

    # ── 단위 정규화 ───────────────────────────────
    def normalize_unit(self, raw_unit: str) -> Optional[str]:
        u = raw_unit.strip()
        return UNIT_NORMALIZE.get(u) or UNIT_NORMALIZE.get(u.lower())

    # ── 계량 범위 검증 ─────────────────────────────
    def _qty_in_range(self, spec: IngredientSpec,
                      qty: float, unit: str) -> tuple[bool, str]:
        ref = spec.ref_unit
        conv_qty = qty

        if unit != ref:
            factor = UNIT_TO_G_ML.get(unit)
            ref_factor = UNIT_TO_G_ML.get(ref, 1.0)
            if factor:
                conv_qty = qty * factor / ref_factor
            else:
                # 개수 단위(개, 마리 등)는 범위 체크 스킵
                return True, "개수 단위 범위 체크 스킵"

        if conv_qty < spec.min_qty:
            return False, f"너무 적음: {conv_qty:.1f}{ref} (최소 {spec.min_qty}{ref})"
        if conv_qty > spec.max_qty:
            return False, f"너무 많음: {conv_qty:.1f}{ref} (최대 {spec.max_qty}{ref})"
        return True, "OK"

    # ── 메인 검증 ──────────────────────────────────
    def validate(self, ingredient: str, quantity: str, unit: str) -> ValidationResult:
        result = ValidationResult(
            ingredient_raw=ingredient,
            quantity_raw=quantity,
            unit_raw=unit,
        )

        # 1) 이름 검증
        canon = self.resolve_name(ingredient)
        if canon is None:
            result.errors.append(f"'{ingredient}' — 골든 리스트에 없는 식재료명")
            return result
        result.matched_name = canon
        result.name_ok = True
        spec = self.specs[canon]

        # 2) 단위 정규화 + 검증
        norm_unit = self.normalize_unit(unit)
        if norm_unit is None:
            result.errors.append(f"'{unit}' — 알 수 없는 단위")
            return result
        result.normalized_unit = norm_unit

        if norm_unit not in spec.allowed_units:
            result.errors.append(
                f"'{norm_unit}' — '{canon}'에 허용되지 않는 단위 "
                f"(허용: {', '.join(spec.allowed_units)})"
            )
        else:
            result.unit_ok = True

        # 3) 수량 범위 검증
        try:
            qty_val = float(re.sub(r"[^\d.]", "", quantity))
        except ValueError:
            result.warnings.append(f"수량 파싱 불가: '{quantity}'")
            return result

        in_range, msg = self._qty_in_range(spec, qty_val, norm_unit)
        if in_range:
            result.qty_ok = True
        else:
            result.warnings.append(f"계량 범위 이상: {msg}")

        return result

    # ── 레시피 전체 배치 검증 ─────────────────────
    def validate_recipe(self, recipe_ingredients: list[dict]) -> list[ValidationResult]:
        """
        recipe_ingredients: [{"name": ..., "qty": ..., "unit": ...}, ...]
        """
        return [
            self.validate(r["name"], str(r.get("qty", "")), r.get("unit", ""))
            for r in recipe_ingredients
        ]

    # ── 검증 리포트 출력 ──────────────────────────
    def report(self, results: list[ValidationResult]) -> str:
        lines = []
        ok = sum(1 for r in results if r.is_valid)
        lines.append(f"검증 결과: {ok}/{len(results)} 통과\n")
        for r in results:
            status = "✅" if r.is_valid else "❌"
            warn = "⚠️" if r.warnings else ""
            lines.append(
                f"{status}{warn} {r.ingredient_raw} "
                f"({r.quantity_raw} {r.unit_raw})"
            )
            if r.matched_name and r.matched_name != r.ingredient_raw:
                lines.append(f"     → 매칭: {r.matched_name}")
            if r.normalized_unit and r.normalized_unit != r.unit_raw:
                lines.append(f"     → 단위 정규화: '{r.unit_raw}' → '{r.normalized_unit}'")
            for e in r.errors:
                lines.append(f"     🚫 {e}")
            for w in r.warnings:
                lines.append(f"     ⚠️  {w}")
        return "\n".join(lines)


# ── 사용 예시 ──────────────────────────────────────────────────
if __name__ == "__main__":
    validator = GoldenIngredientValidator("golden_ingredients.tsv")

    # 테스트 케이스 (크롤링으로 나올 수 있는 다양한 케이스)
    test_recipe = [
        {"name": "소고기", "qty": "200", "unit": "g"},           # ✅ 정상
        {"name": "쇠고기", "qty": "200", "unit": "g"},           # ✅ alias 매칭
        {"name": "마늘", "qty": "100", "unit": "개"},             # ⚠️ 너무 많음
        {"name": "마늘 다진 것", "qty": "2", "unit": "큰술"},     # ✅ 다진마늘 부분매칭
        {"name": "소금", "qty": "3", "unit": "T"},               # ✅ 단위 정규화 (T→큰술)
        {"name": "간장", "qty": "2", "unit": "Ts"},              # ✅ 단위 정규화 (Ts→큰술)
        {"name": "식용유", "qty": "2", "unit": "큰술"},           # ✅ 정상
        {"name": "당근 반 개", "qty": "0.5", "unit": "개"},      # ✅ 정상
        {"name": "파닭", "qty": "1", "unit": "마리"},             # ❌ 골든 리스트 없음
        {"name": "두부", "qty": "1", "unit": "모"},               # ✅ 정상
        {"name": "계란", "qty": "30", "unit": "개"},              # ⚠️ 너무 많음 (3인)
        {"name": "참기름", "qty": "1", "unit": "큰술"},           # ✅ 정상
    ]

    results = validator.validate_recipe(test_recipe)
    print(validator.report(results))

    # JSON 출력 (DB 저장용)
    json_out = [
        {
            "ingredient_raw": r.ingredient_raw,
            "matched_name": r.matched_name,
            "qty": r.quantity_raw,
            "unit_raw": r.unit_raw,
            "unit_normalized": r.normalized_unit,
            "name_ok": r.name_ok,
            "unit_ok": r.unit_ok,
            "qty_ok": r.qty_ok,
            "errors": r.errors,
            "warnings": r.warnings,
        }
        for r in results
    ]
    with open("validation_output.json", "w", encoding="utf-8") as f:
        json.dump(json_out, f, ensure_ascii=False, indent=2)
    print("\n→ validation_output.json 저장 완료")
