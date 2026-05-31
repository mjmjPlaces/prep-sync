"""
golden_ingredients.tsv 기반 크롤링·DB 식재료 검증기.

검증 항목:
  1. name_check — 골든 리스트 존재 (aliases·부분 매칭)
  2. unit_check — 허용 단위
  3. qty_check — ref_unit 기준 min~max (경고)
  4. unit_norm — 단위 표준화
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

GOLDEN_DIR = Path(__file__).resolve().parent
DEFAULT_TSV = GOLDEN_DIR / "golden_ingredients.tsv"

UNIT_NORMALIZE = {
    "큰술": "큰술",
    "큰 술": "큰술",
    "테이블스푼": "큰술",
    "tbsp": "큰술",
    "T": "큰술",
    "Ts": "큰술",
    "tablespoon": "큰술",
    "작은술": "작은술",
    "작은 술": "작은술",
    "티스푼": "작은술",
    "tsp": "작은술",
    "t": "작은술",
    "teaspoon": "작은술",
    "g": "g",
    "그램": "g",
    "gram": "g",
    "grams": "g",
    "kg": "kg",
    "킬로그램": "kg",
    "ml": "ml",
    "mL": "ml",
    "밀리리터": "ml",
    "cc": "ml",
    "l": "L",
    "L": "L",
    "리터": "L",
    "개": "개",
    "ea": "개",
    "알": "개",
    "마리": "마리",
    "장": "장",
    "쪽": "쪽",
    "통": "통",
    "줄": "줄",
    "봉": "봉지",
    "봉지": "봉지",
    "팩": "팩",
    "캔": "캔",
    "인분": "인분",
    "줌": "줌",
    "단": "단",
    "대": "대",
    "컵": "컵",
    "cup": "컵",
    "꼬집": "꼬집",
    "방울": "방울",
    "슬라이스": "슬라이스",
    "cm": "cm",
    "토막": "토막",
    "송이": "송이",
    "포기": "포기",
    "모": "모",
}

UNIT_TO_G_ML = {
    "g": 1.0,
    "kg": 1000.0,
    "ml": 1.0,
    "L": 1000.0,
    "큰술": 15.0,
    "작은술": 5.0,
    "컵": 200.0,
    "줌": 30.0,
    "꼬집": 1.0,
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
    ingredient_raw: str
    quantity_raw: str
    unit_raw: str
    row_id: int | None = None
    recipe_id: int | None = None
    matched_name: Optional[str] = None
    normalized_unit: Optional[str] = None
    name_ok: bool = False
    unit_ok: bool = False
    qty_ok: bool = False
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return self.name_ok and self.unit_ok and not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_id": self.row_id,
            "recipe_id": self.recipe_id,
            "ingredient_raw": self.ingredient_raw,
            "matched_name": self.matched_name,
            "quantity_raw": self.quantity_raw,
            "unit_raw": self.unit_raw,
            "unit_normalized": self.normalized_unit,
            "name_ok": self.name_ok,
            "unit_ok": self.unit_ok,
            "qty_ok": self.qty_ok,
            "errors": self.errors,
            "warnings": self.warnings,
        }


class GoldenIngredientValidator:
    def __init__(self, tsv_path: str | Path | None = None) -> None:
        self.specs: dict[str, IngredientSpec] = {}
        self.alias_map: dict[str, str] = {}
        path = Path(tsv_path) if tsv_path else DEFAULT_TSV
        self._load(path)

    @property
    def spec_count(self) -> int:
        return len(self.specs)

    def _load(self, path: Path) -> None:
        if not path.exists():
            raise FileNotFoundError(f"골든 TSV 없음: {path}")
        with path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) < 7:
                    continue
                name, aliases_raw, category, units_raw, min_q, max_q, ref_unit = (
                    parts[:7]
                )
                notes = parts[7] if len(parts) > 7 else ""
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
                for alias in aliases:
                    self.alias_map[alias.lower()] = canon

    def resolve_name(self, raw: str) -> Optional[str]:
        key = raw.strip().lower()
        if key in self.alias_map:
            return self.alias_map[key]
        for alias, canon in self.alias_map.items():
            if len(alias) >= 2 and (alias in key or key in alias):
                return canon
        return None

    def normalize_unit(self, raw_unit: str) -> Optional[str]:
        u = (raw_unit or "").strip()
        if not u:
            return None
        return UNIT_NORMALIZE.get(u) or UNIT_NORMALIZE.get(u.lower())

    def _qty_in_range(
        self, spec: IngredientSpec, qty: float, unit: str
    ) -> tuple[bool, str]:
        ref = spec.ref_unit
        conv_qty = qty
        if unit != ref:
            factor = UNIT_TO_G_ML.get(unit)
            ref_factor = UNIT_TO_G_ML.get(ref, 1.0)
            if factor:
                conv_qty = qty * factor / ref_factor
            else:
                return True, "개수 단위 범위 체크 스킵"
        if conv_qty < spec.min_qty:
            return False, f"너무 적음: {conv_qty:.1f}{ref} (최소 {spec.min_qty}{ref})"
        if conv_qty > spec.max_qty:
            return False, f"너무 많음: {conv_qty:.1f}{ref} (최대 {spec.max_qty}{ref})"
        return True, "OK"

    def validate(
        self,
        ingredient: str,
        quantity: str,
        unit: str,
        *,
        row_id: int | None = None,
        recipe_id: int | None = None,
    ) -> ValidationResult:
        result = ValidationResult(
            ingredient_raw=ingredient,
            quantity_raw=quantity,
            unit_raw=unit,
            row_id=row_id,
            recipe_id=recipe_id,
        )

        canon = self.resolve_name(ingredient)
        if canon is None:
            result.errors.append(f"'{ingredient}' — 골든 리스트에 없는 식재료명")
            return result
        result.matched_name = canon
        result.name_ok = True
        spec = self.specs[canon]

        norm_unit = self.normalize_unit(unit)
        if norm_unit is None:
            result.errors.append(f"'{unit or '(없음)'}' — 알 수 없는 단위")
            return result
        result.normalized_unit = norm_unit

        if norm_unit not in spec.allowed_units:
            result.errors.append(
                f"'{norm_unit}' — '{canon}'에 허용되지 않는 단위 "
                f"(허용: {', '.join(spec.allowed_units)})"
            )
        else:
            result.unit_ok = True

        qty_text = (quantity or "").strip()
        if not qty_text:
            result.warnings.append("수량 없음")
            return result

        try:
            qty_val = float(re.sub(r"[^\d.]", "", qty_text))
        except ValueError:
            result.warnings.append(f"수량 파싱 불가: '{quantity}'")
            return result

        in_range, msg = self._qty_in_range(spec, qty_val, norm_unit)
        if in_range:
            result.qty_ok = True
        else:
            result.warnings.append(f"계량 범위 이상: {msg}")

        return result

    def validate_recipe(
        self, recipe_ingredients: list[dict[str, Any]]
    ) -> list[ValidationResult]:
        results: list[ValidationResult] = []
        for row in recipe_ingredients:
            qty = row.get("qty")
            if qty is None and row.get("amount") is not None:
                qty = row["amount"]
            unit = row.get("unit") or ""
            results.append(
                self.validate(
                    str(row.get("name") or ""),
                    str(qty if qty is not None else row.get("amount_raw") or ""),
                    str(unit),
                    row_id=row.get("id"),
                    recipe_id=row.get("recipe_id"),
                )
            )
        return results

    def report(self, results: list[ValidationResult]) -> str:
        lines: list[str] = []
        ok = sum(1 for r in results if r.is_valid)
        lines.append(f"검증 결과: {ok}/{len(results)} 통과")
        for r in results:
            status = "OK" if r.is_valid else "NG"
            warn = "!" if r.warnings else ""
            lines.append(
                f"{status}{warn} {r.ingredient_raw} ({r.quantity_raw} {r.unit_raw})"
            )
            if r.matched_name and r.matched_name != r.ingredient_raw:
                lines.append(f"     -> 매칭: {r.matched_name}")
            if r.normalized_unit and r.normalized_unit != r.unit_raw:
                lines.append(
                    f"     -> 단위: '{r.unit_raw}' -> '{r.normalized_unit}'"
                )
            for err in r.errors:
                lines.append(f"     ERR {err}")
            for w in r.warnings:
                lines.append(f"     WARN {w}")
        return "\n".join(lines)


def run_self_test() -> None:
    validator = GoldenIngredientValidator()
    test_recipe = [
        {"name": "소고기", "qty": "200", "unit": "g"},
        {"name": "쇠고기", "qty": "200", "unit": "g"},
        {"name": "마늘", "qty": "100", "unit": "개"},
        {"name": "소금", "qty": "3", "unit": "T"},
        {"name": "파닭", "qty": "1", "unit": "마리"},
    ]
    results = validator.validate_recipe(test_recipe)
    print(validator.report(results))


if __name__ == "__main__":
    run_self_test()
