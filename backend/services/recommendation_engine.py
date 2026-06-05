"""
Step 5~6: 예산 제약 + 돌려막기 + 다양성 패널티 식단 추천
슬롯 기반 주간 식단표 (7일 x 3끼 = 21끼)

- Score = (Reuse × 1000) − Marginal Cost − Diversity Penalty
- Soft Margin: step≥18 → 예산 ×1.15

사용법 (프로젝트 루트):
    python -m backend.services.recommendation_engine --budget 70000 --seed 42
"""

from __future__ import annotations

import argparse
import random
import sqlite3
from pathlib import Path
from typing import Any

from backend.services.shopping_calculator import generate_shopping_list

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = PROJECT_ROOT / "data" / "mealplan.db"

REUSE_WEIGHT = 1000.0
DEFAULT_SOFT_MARGIN_RATIO = 1.15
DEFAULT_SOFT_MARGIN_FROM_STEP = 18  # 21끼 중 18번째부터
DEFAULT_DIVERSITY_PENALTY_LAST = 500.0
DEFAULT_DIVERSITY_PENALTY_PREV = 250.0
DEFAULT_CATEGORY_WINDOW = 2

_cart_cache: dict[tuple[int, ...], dict[str, Any]] = {}

# 주간 템플릿: 21끼 슬롯 정의 (7일 x 3끼)
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]
WEEKLY_SLOTS = []
for day in WEEKDAYS:
    # 아침: 맵지 않고 조리시간 15분 이내
    WEEKLY_SLOTS.append({
        "day": day,
        "meal_type": "아침",
        "is_spicy": False,
        "max_prep_time": 15,
    })
    # 점심: 조리시간 20분 이내 (매워도 상관없음)
    WEEKLY_SLOTS.append({
        "day": day,
        "meal_type": "점심",
        "is_spicy": None,  # None = 상관없음
        "max_prep_time": 20,
    })
    # 저녁: 아이와 함께 먹을 수 있는 메인 메뉴 (맵지 않음)
    WEEKLY_SLOTS.append({
        "day": day,
        "meal_type": "저녁",
        "is_spicy": False,
        "max_prep_time": None,  # None = 상관없음
    })


def classify_recipe_type(title: str) -> str:
    """제목 휴리스틱으로 요리 형태 분류 (DB recipe_type 없을 때)."""
    t = (title or "").replace(" ", "")
    if any(k in t for k in ("찌개", "국", "탕", "전골", "샤브", "국수", "칼국수", "라면")):
        return "국/찌개"
    if any(
        k in t
        for k in (
            "볶음",
            "구이",
            "조림",
            "삼겹",
            "불고기",
            "제육",
            "갈비",
            "스테이크",
            "술밥",
        )
    ):
        return "메인요리"
    if any(k in t for k in ("밥", "덮밥", "비빔밥", "볶음밥", "죽")):
        return "한그릇"
    if any(k in t for k in ("면", "파스타", "떡볶이")):
        return "면/분식"
    return "반찬"


def classify_protein_cluster(title: str) -> str:
    """고기류 연속 편향 완화용 주단백질 태그."""
    t = title or ""
    if any(k in t for k in ("삼겹", "돼지", "제육", "목살", "대패")):
        return "돼지"
    if any(k in t for k in ("소고기", "소불고기", "한우", "차돌", "사태", "국거리")):
        return "소고기"
    if any(k in t for k in ("닭", "치킨", "닭봉", "닭다리")):
        return "닭"
    if any(k in t for k in ("고등어", "갈치", "꽁치", "생선", "조기", "명태")):
        return "생선"
    return "기타"


def _cart_for_recipe_ids(recipe_ids: list[int]) -> dict[str, Any]:
    key = tuple(sorted(recipe_ids))
    if key in _cart_cache:
        return _cart_cache[key]
    
    print(f"🛒 _cart_for_recipe_ids: Computing cart for {len(recipe_ids)} recipes")
    stubs = [{"id": rid, "title": "", "ingredients": []} for rid in recipe_ids]
    cart = generate_shopping_list(stubs)
    _cart_cache[key] = cart
    
    budget = cart.get("estimated_total_budget", 0)
    items_count = len(cart.get("items_to_buy", []))
    print(f"💵 Cart computed: {budget}원, {items_count} items")
    
    return cart


def _marginal_budget(recipe_ids: list[int], new_id: int) -> int:
    if not recipe_ids:
        return int(_cart_for_recipe_ids([new_id]).get("estimated_total_budget", 0))
    before = int(_cart_for_recipe_ids(recipe_ids).get("estimated_total_budget", 0))
    after = int(_cart_for_recipe_ids([*recipe_ids, new_id]).get("estimated_total_budget", 0))
    return max(0, after - before)


class BudgetMealPlanner:
    """AdvancedBudgetMealPlanner와 동일 — API/CLI 호환 클래스명 유지."""

    def __init__(
        self,
        *,
        target_budget: int = 70_000,  # 21끼 기준으로 증액
        total_meals: int = 21,  # 7일 x 3끼 고정
        seed: int | None = None,
        allow_repeat: bool = False,
        candidate_pool_size: int = 80,
        soft_margin_ratio: float = DEFAULT_SOFT_MARGIN_RATIO,
        soft_margin_from_step: int = DEFAULT_SOFT_MARGIN_FROM_STEP,
        reuse_weight: float = REUSE_WEIGHT,
        diversity_enabled: bool = True,
        diversity_penalty_last: float = DEFAULT_DIVERSITY_PENALTY_LAST,
        diversity_penalty_prev: float = DEFAULT_DIVERSITY_PENALTY_PREV,
        category_window_size: int = DEFAULT_CATEGORY_WINDOW,
        protein_penalty_last: float = 300.0,
        locked_recipe_ids: list[int] | None = None,
        excluded_recipe_ids: set[int] | None = None,
        excluded_keywords: list[str] | None = None,
        debug: bool = False,
    ) -> None:
        self.target_budget = target_budget
        self.total_meals = 21  # 주간 식단 고정
        self.seed = seed
        self.allow_repeat = allow_repeat
        self.candidate_pool_size = candidate_pool_size
        self.locked_recipe_ids = list(locked_recipe_ids or [])
        self.excluded_ids = set(excluded_recipe_ids or ())
        self.excluded_keywords = list(excluded_keywords or [])
        self.soft_margin_ratio = soft_margin_ratio
        self.soft_margin_from_step = soft_margin_from_step
        self.reuse_weight = reuse_weight
        self.diversity_enabled = diversity_enabled
        self.diversity_penalty_last = diversity_penalty_last
        self.diversity_penalty_prev = diversity_penalty_prev
        self.category_window_size = max(1, category_window_size)
        self.protein_penalty_last = protein_penalty_last
        self.debug = debug
        if seed is not None:
            random.seed(seed)

    @classmethod
    def from_request(cls, request: Any, *, debug: bool = False) -> BudgetMealPlanner:
        """BudgetPlanRequest → 플래너 인스턴스."""
        return cls(
            target_budget=request.target_budget,
            total_meals=request.total_meals,
            seed=request.seed,
            locked_recipe_ids=request.locked_recipe_ids,
            excluded_recipe_ids=set(request.excluded_recipe_ids),
            excluded_keywords=request.excluded_keywords,
            debug=debug,
        )

    def _is_excluded_by_keyword(self, title: str) -> bool:
        if not self.excluded_keywords:
            return False
        return any(kw in title for kw in self.excluded_keywords)

    def _filter_recipes(
        self, all_recipes: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Exclude ID·키워드 선행 필터."""
        filtered: list[dict[str, Any]] = []
        for recipe in all_recipes:
            rid = recipe["id"]
            if rid in self.excluded_ids:
                continue
            if self._is_excluded_by_keyword(recipe.get("title") or ""):
                continue
            filtered.append(recipe)
        return filtered

    def _filter_by_slot(
        self,
        recipes: list[dict[str, Any]],
        slot: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """슬롯 조건에 맞는 레시피만 필터링."""
        filtered: list[dict[str, Any]] = []
        for recipe in recipes:
            # is_spicy 조건
            if slot["is_spicy"] is not None:
                recipe_spicy = recipe.get("is_spicy")
                if recipe_spicy is None:
                    # 메타데이터 없으면 보수적으로 제외
                    continue
                if slot["is_spicy"] != recipe_spicy:
                    continue
            
            # max_prep_time 조건
            if slot["max_prep_time"] is not None:
                recipe_prep = recipe.get("prep_time_mins")
                if recipe_prep is None:
                    # 메타데이터 없으면 보수적으로 제외
                    continue
                if recipe_prep > slot["max_prep_time"]:
                    continue
            
            filtered.append(recipe)
        return filtered

    def _append_recent_meta(
        self,
        recipe: dict[str, Any],
        recent_types: list[str],
        recent_proteins: list[str],
    ) -> None:
        recent_types.append(recipe["recipe_type"])
        recent_proteins.append(recipe["protein_cluster"])
        if len(recent_types) > self.category_window_size:
            recent_types.pop(0)
        if len(recent_proteins) > self.category_window_size:
            recent_proteins.pop(0)

    def _init_locked_selection(
        self,
        filtered_recipes: list[dict[str, Any]],
        warnings: list[str],
    ) -> tuple[list[int], list[str], list[str]]:
        """Lock 선점 → selected_ids, recent 큐."""
        recipe_by_id = {r["id"]: r for r in filtered_recipes}
        selected_ids: list[int] = []

        for lid in self.locked_recipe_ids:
            if lid in self.excluded_ids:
                warnings.append(f"Lock ID {lid}는 Exclude 목록과 충돌하여 무시됨")
                continue
            recipe = recipe_by_id.get(lid)
            if not recipe:
                warnings.append(
                    f"Lock ID {lid}를 찾을 수 없음 (제외·미연결 ingredient 등)"
                )
                continue
            if lid not in selected_ids:
                selected_ids.append(lid)

        if len(self.locked_recipe_ids) > self.total_meals:
            warnings.append(
                f"Lock {len(self.locked_recipe_ids)}개 > total_meals {self.total_meals} "
                "— Lock 순서대로 앞쪽만 반영"
            )
            selected_ids = selected_ids[: self.total_meals]

        recent_types: list[str] = []
        recent_proteins: list[str] = []
        for rid in selected_ids:
            r = recipe_by_id[rid]
            self._append_recent_meta(r, recent_types, recent_proteins)

        if selected_ids:
            lock_cart = _cart_for_recipe_ids(selected_ids)
            lock_budget = int(lock_cart.get("estimated_total_budget", 0))
            if lock_budget > self.target_budget:
                warnings.append(
                    f"고정 메뉴만 {lock_budget:,}원으로 목표 예산 "
                    f"{self.target_budget:,}원 초과 — Greedy는 한도 내에서만 추가"
                )

        return selected_ids, recent_types, recent_proteins

    def _dynamic_budget_limit(self, step: int) -> int:
        """
        step: 다음 끼니를 고르는 0-based 인덱스 (첫 끼니=0, 13번째 추가 시 step=12).
        """
        if step >= self.soft_margin_from_step:
            return int(self.target_budget * self.soft_margin_ratio)
        return self.target_budget

    def _load_recipes(self, cursor: sqlite3.Cursor) -> list[dict[str, Any]]:
        cursor.execute(
            """
            SELECT r.id, r.title, r.post_id,
                   r.meal_time, r.is_spicy, r.prep_time_mins
            FROM recipes r
            WHERE EXISTS (
                SELECT 1 FROM recipe_ingredients ri
                WHERE ri.recipe_id = r.id
                  AND ri.ingredient_id IS NOT NULL
                  AND trim(ri.ingredient_id) != ''
            )
            ORDER BY r.id;
            """
        )
        recipes: list[dict[str, Any]] = []
        for row in cursor.fetchall():
            title = row[1] or ""
            recipe_id = int(row[0])
            
            # 각 레시피의 ingredient_id 목록 조회
            cursor.execute(
                """
                SELECT DISTINCT ingredient_id
                FROM recipe_ingredients
                WHERE recipe_id = ? AND ingredient_id IS NOT NULL AND trim(ingredient_id) != ''
                ORDER BY sort_order
                """,
                (recipe_id,)
            )
            ing_list = [r[0].strip() for r in cursor.fetchall() if r[0] and r[0].strip()]
            
            recipes.append(
                {
                    "id": recipe_id,
                    "title": title,
                    "post_id": row[2],
                    "meal_time": row[3],
                    "is_spicy": bool(row[4]) if row[4] is not None else None,
                    "prep_time_mins": int(row[5]) if row[5] is not None else None,
                    "ingredients": ing_list,
                    "recipe_type": classify_recipe_type(title),
                    "protein_cluster": classify_protein_cluster(title),
                }
            )
        return recipes

    def calculate_diversity_penalty(
        self,
        candidate: dict[str, Any],
        recent_types: list[str],
        recent_proteins: list[str],
    ) -> float:
        """직전·전전 요리형태/주단백질 겹침 패널티."""
        if not self.diversity_enabled or not recent_types:
            return 0.0

        penalty = 0.0
        cand_type = candidate.get("recipe_type", "반찬")
        cand_protein = candidate.get("protein_cluster", "기타")

        if recent_types[-1] == cand_type:
            penalty += self.diversity_penalty_last
        if len(recent_types) >= 2 and recent_types[-2] == cand_type:
            penalty += self.diversity_penalty_prev

        if recent_proteins and cand_protein != "기타":
            if recent_proteins[-1] == cand_protein:
                penalty += self.protein_penalty_last
            if (
                len(recent_proteins) >= 2
                and recent_proteins[-2] == cand_protein
            ):
                penalty += self.protein_penalty_last * 0.5

        return penalty

    def _reuse_ratio(
        self,
        recipe: dict[str, Any],
        current_cart: dict[str, Any],
    ) -> float:
        if not recipe["ingredients"]:
            return 0.0
        items = current_cart.get("items_to_buy") or []
        purchased_ids = {
            str(item["ingredient_id"])
            for item in items
            if item.get("ingredient_id")
        }
        if not purchased_ids:
            return 0.0
        match_count = sum(
            1 for ing_id in recipe["ingredients"] if ing_id in purchased_ids
        )
        return match_count / len(recipe["ingredients"])

    def calculate_advanced_score(
        self,
        recipe: dict[str, Any],
        current_cart: dict[str, Any],
        marginal_cost: int,
        *,
        recent_types: list[str] | None = None,
        recent_proteins: list[str] | None = None,
    ) -> float:
        """Score = (Reuse × reuse_weight) − Marginal Cost − Diversity Penalty"""
        if not recipe["ingredients"]:
            return -9999.0
        reuse_ratio = self._reuse_ratio(recipe, current_cart)
        base = (reuse_ratio * self.reuse_weight) - float(marginal_cost)
        diversity = self.calculate_diversity_penalty(
            recipe,
            recent_types or [],
            recent_proteins or [],
        )
        return base - diversity

    def _score_components(
        self,
        recipe: dict[str, Any],
        current_cart: dict[str, Any],
        marginal_cost: int,
        *,
        recent_types: list[str] | None = None,
        recent_proteins: list[str] | None = None,
    ) -> tuple[float, float, float, float]:
        """(reuse_ratio, reuse_score, diversity_penalty, final_score) 반환."""
        if not recipe["ingredients"]:
            return 0.0, 0.0, 0.0, -9999.0
        reuse_ratio = self._reuse_ratio(recipe, current_cart)
        reuse_score = reuse_ratio * self.reuse_weight
        diversity = self.calculate_diversity_penalty(
            recipe, recent_types or [], recent_proteins or []
        )
        final = reuse_score - float(marginal_cost) - diversity
        return reuse_ratio, reuse_score, diversity, final

    def _reuse_detail(
        self,
        recipe: dict[str, Any],
        current_cart: dict[str, Any],
    ) -> str:
        """재활용 재료명 문자열 (예: '대파/양파/마늘')."""
        items = current_cart.get("items_to_buy") or []
        purchased_ids = {
            str(item["ingredient_id"])
            for item in items
            if item.get("ingredient_id")
        }
        reused = [
            ing_id.replace("ING_", "")
            for ing_id in recipe["ingredients"]
            if ing_id in purchased_ids
        ]
        return "/".join(reused[:5]) if reused else "없음"

    def _build_score_breakdown(
        self,
        recipe: dict[str, Any],
        current_cart: dict[str, Any],
        marginal_cost: int,
        *,
        recent_types: list[str],
        recent_proteins: list[str],
        step: int,
        day: str,
        meal_type: str,
        budget_after: int,
        candidates_evaluated: int,
        candidates_budget_ok: int,
    ) -> dict[str, Any]:
        """선택된 레시피 1개의 점수 분해 딕셔너리."""
        reuse_ratio, reuse_score, diversity_penalty, final_score = self._score_components(
            recipe, current_cart, marginal_cost,
            recent_types=recent_types, recent_proteins=recent_proteins,
        )
        reuse_count = round(reuse_ratio * len(recipe["ingredients"]))
        reuse_detail = self._reuse_detail(recipe, current_cart)

        if reuse_count > 0:
            reason = f"reuse 최고: {reuse_detail} {reuse_count}종 재활용"
        elif marginal_cost == 0:
            reason = "증분 예산 0원 (재료 전량 기존 장바구니 포함)"
        else:
            reason = "신규 재료 추가 (재활용 없음)"

        if diversity_penalty > 0:
            reason += f" | 다양성 패널티 -{diversity_penalty:.0f}점"

        return {
            "step": step + 1,
            "day": day,
            "meal_type": meal_type,
            "recipe_id": recipe["id"],
            "recipe_title": recipe.get("title", "")[:50],
            "recipe_type": recipe.get("recipe_type", ""),
            "protein_cluster": recipe.get("protein_cluster", ""),
            "reuse_count": reuse_count,
            "reuse_ratio": round(reuse_ratio, 3),
            "reuse_score": round(reuse_score, 1),
            "marginal_cost": marginal_cost,
            "diversity_penalty": round(diversity_penalty, 1),
            "final_score": round(final_score, 1),
            "budget_after": budget_after,
            "reuse_detail": reuse_detail,
            "candidates_evaluated": candidates_evaluated,
            "candidates_budget_ok": candidates_budget_ok,
            "selection_reason": reason,
        }

    def calculate_reuse_score(
        self,
        recipe: dict[str, Any],
        current_cart: dict[str, Any],
    ) -> float:
        """하위 호환: 재사용 비율만 반환."""
        return self._reuse_ratio(recipe, current_cart)

    def _pick_first_recipe(self, recipes: list[dict[str, Any]]) -> dict[str, Any] | None:
        sample = recipes
        if len(recipes) > self.candidate_pool_size:
            sample = random.sample(recipes, self.candidate_pool_size)
        affordable = []
        costs: list[tuple[int, dict[str, Any]]] = []
        for recipe in sample:
            cost = _marginal_budget([], recipe["id"])
            costs.append((cost, recipe))
            if cost <= self.target_budget:
                affordable.append(recipe)
        if affordable:
            return random.choice(affordable)
        if costs:
            return min(costs, key=lambda x: x[0])[1]
        return recipes[0] if recipes else None

    def _shortlist_candidates(
        self,
        all_recipes: list[dict[str, Any]],
        selected_ids: list[int],
        current_cart: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Reuse 비율로 1차 필터 → 상위 candidate_pool_size."""
        pool: list[tuple[float, float, dict[str, Any]]] = []
        for recipe in all_recipes:
            if not self.allow_repeat and recipe["id"] in selected_ids:
                continue
            ratio = self._reuse_ratio(recipe, current_cart)
            pool.append((ratio, random.random(), recipe))
        pool.sort(key=lambda x: (-x[0], x[1]))
        return [r for _ratio, _j, r in pool[: self.candidate_pool_size]]

    def generate_optimal_plan(self) -> dict[str, Any]:
        _cart_cache.clear()
        if not DB_PATH.exists():
            return self._empty_result(f"DB 없음: {DB_PATH}")

        conn = sqlite3.connect(DB_PATH)
        all_recipes = self._load_recipes(conn.cursor())
        conn.close()

        if not all_recipes:
            return self._empty_result("사용 가능한 레시피가 없습니다.")

        filtered_recipes = self._filter_recipes(all_recipes)
        candidate_pool_size = len(filtered_recipes)

        if not filtered_recipes:
            return self._empty_result(
                "Exclude/필터 후 사용 가능한 레시피가 없습니다.",
                candidate_pool_size=candidate_pool_size,
            )

        warnings: list[str] = []
        selected_ids: list[int] = []
        selected_recipes_with_slots: list[dict[str, Any]] = []
        recent_types: list[str] = []
        recent_proteins: list[str] = []
        recipe_by_id = {r["id"]: r for r in filtered_recipes}
        plan_debug_log: list[dict[str, Any]] = []

        # 슬롯 기반 루프 (21끼)
        for step, slot in enumerate(WEEKLY_SLOTS):
            current_cart = _cart_for_recipe_ids(selected_ids) if selected_ids else {}
            current_budget = int(current_cart.get("estimated_total_budget", 0)) if selected_ids else 0
            dynamic_limit = self._dynamic_budget_limit(step)

            # 슬롯 조건으로 후보군 필터링
            slot_candidates = self._filter_by_slot(filtered_recipes, slot)
            
            if not slot_candidates:
                warnings.append(
                    f"[{slot['day']} {slot['meal_type']}] 슬롯 조건을 만족하는 레시피가 없음 - 건너뜀"
                )
                continue

            # Reuse 비율로 1차 필터 → 상위 candidate_pool_size
            shortlist = self._shortlist_candidates(
                slot_candidates, selected_ids, current_cart
            )

            best_recipe: dict[str, Any] | None = None
            best_score = -999_999.0
            best_marginal_cost = 0
            candidates_budget_ok = 0

            for candidate in shortlist:
                marginal_cost = _marginal_budget(selected_ids, candidate["id"])
                trial_budget = current_budget + marginal_cost
                if trial_budget > dynamic_limit:
                    continue
                candidates_budget_ok += 1

                score = self.calculate_advanced_score(
                    candidate,
                    current_cart,
                    marginal_cost,
                    recent_types=recent_types,
                    recent_proteins=recent_proteins,
                )
                if score > best_score or (
                    score == best_score and random.random() < 0.5
                ):
                    best_score = score
                    best_recipe = candidate
                    best_marginal_cost = marginal_cost

            if not best_recipe:
                limit_label = (
                    f"{dynamic_limit:,}원(소프트)"
                    if dynamic_limit > self.target_budget
                    else f"{self.target_budget:,}원"
                )
                warnings.append(
                    f"[{slot['day']} {slot['meal_type']}] "
                    f"예산 {limit_label} 이내 후보 없음 — 건너뜀"
                )
                continue

            selected_ids.append(best_recipe["id"])
            
            # 슬롯 정보 추가하여 저장
            recipe_with_slot = dict(best_recipe)
            recipe_with_slot["day"] = slot["day"]
            recipe_with_slot["meal_type"] = slot["meal_type"]
            selected_recipes_with_slots.append(recipe_with_slot)
            
            self._append_recent_meta(best_recipe, recent_types, recent_proteins)

            if self.debug:
                budget_after = current_budget + best_marginal_cost
                plan_debug_log.append(
                    self._build_score_breakdown(
                        best_recipe, current_cart, best_marginal_cost,
                        recent_types=recent_types[:-1],  # before appending
                        recent_proteins=recent_proteins[:-1],
                        step=step,
                        day=slot["day"],
                        meal_type=slot["meal_type"],
                        budget_after=budget_after,
                        candidates_evaluated=len(shortlist),
                        candidates_budget_ok=candidates_budget_ok,
                    )
                )

        final_cart = _cart_for_recipe_ids(selected_ids) if selected_ids else {}
        recipe_type_flow = [r["recipe_type"] for r in selected_recipes_with_slots]
        final_budget = int(final_cart.get("estimated_total_budget", 0))
        soft_applied = final_budget > self.target_budget

        # 선택된 레시피들의 식재료 상세 정보 추가
        if selected_ids:
            print(f"🔍 Fetching ingredient details for {len(selected_ids)} selected recipes")
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            total_ingredients = 0
            for recipe in selected_recipes_with_slots:
                cursor.execute(
                    """
                    SELECT name, amount_raw, amount, unit
                    FROM recipe_ingredients
                    WHERE recipe_id = ?
                    ORDER BY sort_order
                    """,
                    (recipe["id"],)
                )
                ingredients_detail = []
                for row in cursor.fetchall():
                    ingredients_detail.append({
                        "name": row[0] or "",
                        "amount_raw": row[1] or "",
                        "amount": float(row[2]) if row[2] is not None else None,
                        "unit": row[3] or None,
                    })
                recipe["ingredients"] = ingredients_detail
                total_ingredients += len(ingredients_detail)
            conn.close()
            print(f"✓ Added {total_ingredients} total ingredients to {len(selected_recipes_with_slots)} recipes")
        else:
            print("⚠️  No recipes selected, skipping ingredient detail fetch")

        return {
            "selected_recipe_count": len(selected_ids),
            "selected_recipes": selected_recipes_with_slots,
            "selected_recipe_ids": selected_ids,
            "recipe_type_flow": recipe_type_flow,
            "shopping_list": final_cart.get("items_to_buy", []),
            "pantry_items": final_cart.get("pantry_items", []),
            "optional_pantry": final_cart.get("optional_pantry", []),
            "total_budget": final_budget,
            "target_budget": self.target_budget,
            "soft_budget_cap": int(self.target_budget * self.soft_margin_ratio),
            "soft_margin_applied": soft_applied,
            "warnings": warnings,
            "locked_recipe_ids_applied": [],  # 슬롯 기반에서는 locked 미지원
            "candidate_pool_size": candidate_pool_size,
            "debug_scores": plan_debug_log if self.debug else None,
            "message": (
                f"예산 {self.target_budget:,}원"
                f"{'(소프트→' + str(int(self.target_budget * self.soft_margin_ratio)) + ')' if soft_applied else ''} "
                f"대비 {final_budget:,}원 · "
                f"{len(selected_ids)}/21끼 선정"
            ),
        }

    def _empty_result(
        self,
        message: str,
        *,
        candidate_pool_size: int = 0,
    ) -> dict[str, Any]:
        return {
            "selected_recipe_count": 0,
            "selected_recipes": [],
            "selected_recipe_ids": [],
            "shopping_list": [],
            "pantry_items": [],
            "optional_pantry": [],
            "total_budget": 0,
            "target_budget": self.target_budget,
            "soft_budget_cap": int(self.target_budget * self.soft_margin_ratio),
            "soft_margin_applied": False,
            "warnings": [],
            "locked_recipe_ids_applied": [],
            "candidate_pool_size": candidate_pool_size,
            "message": message,
        }


def plan_budget_meal(request: Any, *, debug: bool = False) -> dict[str, Any]:
    """BudgetPlanRequest 편의 래퍼."""
    return BudgetMealPlanner.from_request(request, debug=debug).generate_optimal_plan()


def _print_report(result: dict[str, Any]) -> None:
    print("=" * 80)
    print(result.get("message", ""))
    if result.get("soft_margin_applied"):
        print(
            f"[SOFT]   소프트 한도 {result.get('soft_budget_cap', 0):,}원 적용됨 "
            f"(기준 {result.get('target_budget', 0):,}원)"
        )
    if result.get("warnings"):
        for w in result["warnings"]:
            print(f"[WARN]   {w}")
    print(f"[MEALS]  {result.get('selected_recipe_count', 0)}끼 / 21끼")
    print(
        f"[BUDGET] {result.get('total_budget', 0):,}원 / "
        f"한도 {result.get('target_budget', 0):,}원"
    )
    print("-" * 80)
    print("[주간 식단표] 슬롯별 배정")
    
    # 요일별로 그룹화
    selected_recipes = result.get("selected_recipes") or []
    for day in WEEKDAYS:
        day_recipes = [r for r in selected_recipes if r.get("day") == day]
        if not day_recipes:
            continue
        print(f"\n[{day}요일]")
        for recipe in day_recipes:
            meal_type = recipe.get("meal_type", "?")
            title = recipe.get("title", "")[:40]
            prep_time = recipe.get("prep_time_mins", "?")
            is_spicy = "매움" if recipe.get("is_spicy") else "안매움"
            rtype = recipe.get("recipe_type", "?")
            protein = recipe.get("protein_cluster", "")
            tag = f"{rtype}" + (f"·{protein}" if protein != "기타" else "")
            print(
                f"  {meal_type:4} | [{recipe['id']:3}] {title:40} | "
                f"조리{prep_time}분, {is_spicy:4} | {tag}"
            )
    
    print("\n" + "-" * 80)
    items = result.get("shopping_list") or []
    if items:
        print("[CART]   주요 구매 항목 (상위 10)")
        for item in sorted(
            items, key=lambda x: x.get("estimated_cost", 0), reverse=True
        )[:10]:
            packs = item.get("buy_packages")
            pack_s = f" ×{packs}팩" if packs else ""
            print(
                f"         {item['name']}: {item['total_amount']}{item['unit']}"
                f"{pack_s} → {item.get('estimated_cost', 0):,}원"
            )
    print("=" * 80)


def main() -> None:
    parser = argparse.ArgumentParser(description="슬롯 기반 주간 식단 추천 엔진 (21끼)")
    parser.add_argument("--budget", type=int, default=70_000, help="목표 예산 (기본 70,000원)")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--allow-repeat", action="store_true")
    parser.add_argument("--pool-size", type=int, default=80)
    parser.add_argument(
        "--soft-ratio",
        type=float,
        default=DEFAULT_SOFT_MARGIN_RATIO,
        help="18끼 이후 적용할 예산 배율 (기본 1.15)",
    )
    parser.add_argument(
        "--soft-from",
        type=int,
        default=DEFAULT_SOFT_MARGIN_FROM_STEP,
        help="소프트 마진 시작 step (기본 18 = 19번째 끼니 선택부터)",
    )
    parser.add_argument(
        "--no-diversity",
        action="store_true",
        help="다양성 패널티 비활성화",
    )
    args = parser.parse_args()

    planner = BudgetMealPlanner(
        target_budget=args.budget,
        seed=args.seed,
        allow_repeat=args.allow_repeat,
        candidate_pool_size=max(10, args.pool_size),
        soft_margin_ratio=args.soft_ratio,
        soft_margin_from_step=args.soft_from,
        diversity_enabled=not args.no_diversity,
    )
    result = planner.generate_optimal_plan()
    _print_report(result)


if __name__ == "__main__":
    main()
