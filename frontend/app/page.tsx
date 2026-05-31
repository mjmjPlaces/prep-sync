"use client";

import { useCallback, useEffect, useState } from "react";

import BudgetShoppingSection from "@/components/BudgetShoppingSection";
import BudgetShoppingSkeleton from "@/components/BudgetShoppingSkeleton";
import CalendarView from "@/components/CalendarView";
import ControlPanel from "@/components/ControlPanel";
import MealCard from "@/components/MealCard";
import MealCardSkeleton from "@/components/MealCardSkeleton";
import RecipeModal from "@/components/RecipeModal";
import ShoppingListSection from "@/components/ShoppingListSection";
import { fetchBudgetMealPlan, fetchWeeklyMealPlan } from "@/lib/api";
import type { MealBadge, WeeklyMealPlan } from "@/lib/types";
import {
  DEFAULT_MEAL_PLAN_STATE,
  toBudgetPlanRequest,
  type BudgetMealPlanResponse,
  type BudgetRecipe,
  type MealPlanState,
} from "@/lib/types/budget-plan";

type ViewMode = "budget" | "weekly";

const MEAL_SLOTS = new Set(["아침", "저녁"]);

export default function HomePage() {
  const [view, setView] = useState<ViewMode>("budget");
  const [mealState, setMealState] = useState<MealPlanState>(
    DEFAULT_MEAL_PLAN_STATE,
  );
  const [budgetResult, setBudgetResult] = useState<BudgetMealPlanResponse | null>(
    null,
  );
  const [plan, setPlan] = useState<WeeklyMealPlan | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  
  // 모달 상태
  const [selectedRecipe, setSelectedRecipe] = useState<BudgetRecipe | null>(null);
  const [isModalOpen, setIsModalOpen] = useState(false);

  const patchState = useCallback((patch: Partial<MealPlanState>) => {
    setMealState((prev) => ({ ...prev, ...patch }));
  }, []);

  const loadBudget = useCallback(async (state: MealPlanState) => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchBudgetMealPlan(toBudgetPlanRequest(state));
      setBudgetResult(data);
    } catch (e) {
      setError(
        e instanceof Error
          ? e.message
          : "예산 식단을 불러오지 못했습니다.",
      );
      setBudgetResult(null);
    } finally {
      setLoading(false);
    }
  }, []);

  const loadWeekly = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchWeeklyMealPlan();
      setPlan(data);
    } catch (e) {
      setError(
        e instanceof Error
          ? e.message
          : "식단을 불러오지 못했습니다.",
      );
      setPlan(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (view === "budget") {
      loadBudget(mealState);
    } else {
      loadWeekly();
    }
    // 초기 마운트·탭 전환만; mealState 변경은 버튼/제외에서 명시 호출
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view]);

  const handleRefreshBudget = () => {
    loadBudget(mealState);
  };

  const handleToggleLock = (recipeId: number) => {
    setMealState((prev) => {
      const locked = prev.lockedRecipeIds.includes(recipeId);
      const lockedRecipeIds = locked
        ? prev.lockedRecipeIds.filter((id) => id !== recipeId)
        : [...prev.lockedRecipeIds, recipeId];
      return { ...prev, lockedRecipeIds };
    });
  };

  const handleToggleExclude = (recipeId: number) => {
    setMealState((prev) => {
      const excluded = prev.excludedRecipeIds.includes(recipeId);
      const next: MealPlanState = {
        ...prev,
        excludedRecipeIds: excluded
          ? prev.excludedRecipeIds.filter((id) => id !== recipeId)
          : [...prev.excludedRecipeIds, recipeId],
        lockedRecipeIds: excluded
          ? prev.lockedRecipeIds
          : prev.lockedRecipeIds.filter((id) => id !== recipeId),
      };
      if (!excluded) {
        // 제외할 때만 자동 리로드
        loadBudget(next);
      }
      return next;
    });
  };

  const handleExclude = (recipeId: number) => {
    setMealState((prev) => {
      const next: MealPlanState = {
        ...prev,
        excludedRecipeIds: [...prev.excludedRecipeIds, recipeId],
        lockedRecipeIds: prev.lockedRecipeIds.filter((id) => id !== recipeId),
      };
      loadBudget(next);
      return next;
    });
  };

  const handleRecipeClick = (recipe: BudgetRecipe) => {
    setSelectedRecipe(recipe);
    setIsModalOpen(true);
  };

  const handleCloseModal = () => {
    setIsModalOpen(false);
  };

  const handleAddKeyword = (keyword: string) => {
    setMealState((prev) => {
      if (prev.excludedKeywords.includes(keyword)) {
        return prev;
      }
      const next = {
        ...prev,
        excludedKeywords: [...prev.excludedKeywords, keyword],
      };
      loadBudget(next);
      return next;
    });
  };

  const excludedSet = new Set(mealState.excludedRecipeIds);
  const lockedSet = new Set(mealState.lockedRecipeIds);

  return (
    <div className="flex flex-col pb-6">
      <header className="sticky top-0 z-10 border-b border-gray-100 bg-white/95 px-5 py-4 backdrop-blur-sm">
        <p className="text-xs font-medium uppercase tracking-wide text-emerald-600">
          Step 8 · 인터랙티브
        </p>
        <h1 className="mt-1 text-2xl font-bold text-gray-900">주간 식단표</h1>

        <div className="mt-3 flex rounded-xl bg-gray-100 p-1">
          <button
            type="button"
            onClick={() => setView("budget")}
            className={`flex-1 rounded-lg py-2 text-sm font-semibold transition-colors ${
              view === "budget"
                ? "bg-white text-emerald-700 shadow-sm"
                : "text-gray-600"
            }`}
          >
            예산 맞춤
          </button>
          <button
            type="button"
            onClick={() => setView("weekly")}
            className={`flex-1 rounded-lg py-2 text-sm font-semibold transition-colors ${
              view === "weekly"
                ? "bg-white text-emerald-700 shadow-sm"
                : "text-gray-600"
            }`}
          >
            기본 주간
          </button>
        </div>
      </header>

      <div className="flex flex-col gap-6 px-5 py-6">
        {error && (
          <div
            role="alert"
            className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
          >
            <p className="font-semibold">연결 오류</p>
            <p className="mt-1 break-all">{error}</p>
            <code className="mt-2 block rounded bg-red-100 px-2 py-1 text-[11px]">
              python -m uvicorn backend.main:app --reload --port 8000
            </code>
          </div>
        )}

        {view === "budget" && (
          <>
            <ControlPanel
              state={mealState}
              loading={loading}
              onChange={patchState}
              onRefresh={handleRefreshBudget}
              onAddKeyword={handleAddKeyword}
              onRemoveKeyword={(kw) => {
                setMealState((prev) => {
                  const next = {
                    ...prev,
                    excludedKeywords: prev.excludedKeywords.filter(
                      (k) => k !== kw,
                    ),
                  };
                  loadBudget(next);
                  return next;
                });
              }}
            />

            <section aria-busy={loading} aria-live="polite">
              <div className="mb-3 flex items-baseline justify-between gap-2">
                <h2 className="text-lg font-bold text-gray-900">
                  {loading
                    ? `주간 식단 캘린더 (${mealState.totalMeals}끼 준비 중)`
                    : budgetResult
                      ? `주간 식단 캘린더 (${budgetResult.selected_recipe_count}끼)`
                      : "주간 식단 캘린더"}
                </h2>
                {loading && (
                  <span className="shrink-0 text-xs font-medium text-emerald-600 animate-pulse">
                    엔진 연산 중…
                  </span>
                )}
              </div>

              {loading ? (
                <>
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7 gap-4">
                    {Array.from({ length: 7 }).map((_, index) => (
                      <div key={`skeleton-${index}`} className="space-y-2">
                        <MealCardSkeleton />
                        <MealCardSkeleton />
                        <MealCardSkeleton />
                      </div>
                    ))}
                  </div>
                  <div className="mt-6">
                    <BudgetShoppingSkeleton />
                  </div>
                </>
              ) : (
                budgetResult && (
                  <>
                    {budgetResult.warnings.length > 0 && (
                      <div className="mb-4 p-3 bg-amber-50 border border-amber-200 rounded-lg">
                        <p className="text-xs font-semibold text-amber-800 mb-1">⚠️ 알림</p>
                        {budgetResult.warnings.map((warning, idx) => (
                          <p key={idx} className="text-xs text-amber-700">{warning}</p>
                        ))}
                      </div>
                    )}
                    
                    <CalendarView
                      recipes={budgetResult.selected_recipes}
                      onRecipeClick={handleRecipeClick}
                      onToggleLock={handleToggleLock}
                      onToggleExclude={handleToggleExclude}
                      lockedIds={lockedSet}
                      excludedIds={excludedSet}
                    />
                    
                    <div className="mt-6">
                      <BudgetShoppingSection result={budgetResult} />
                    </div>
                  </>
                )
              )}
            </section>
            
            {/* 레시피 상세 모달 */}
            <RecipeModal
              recipe={selectedRecipe}
              isOpen={isModalOpen}
              onClose={handleCloseModal}
              onToggleLock={handleToggleLock}
              onToggleExclude={handleToggleExclude}
              isLocked={selectedRecipe ? lockedSet.has(selectedRecipe.id) : false}
              isExcluded={selectedRecipe ? excludedSet.has(selectedRecipe.id) : false}
            />
          </>
        )}

        {view === "weekly" && (
          <>
            <button
              type="button"
              onClick={loadWeekly}
              disabled={loading}
              className="w-full rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-60"
            >
              {loading ? "생성 중..." : "이번 주 식단 생성 (/weekly)"}
            </button>

            {loading && !plan && !error && (
              <ul className="flex flex-col gap-3" aria-busy="true">
                {Array.from({ length: 4 }).map((_, index) => (
                  <li key={`weekly-skeleton-${index}`}>
                    <MealCardSkeleton />
                  </li>
                ))}
              </ul>
            )}

            {plan && (
              <>
                <p className="text-sm text-gray-600">{plan.week_label}</p>
                <section>
                  <div className="flex flex-col gap-6">
                    {plan.days.map((day) => {
                      const meals = day.meals.filter((m) =>
                        MEAL_SLOTS.has(m.slot),
                      );
                      return (
                        <div key={day.label}>
                          <h3 className="mb-2 font-bold text-gray-800">
                            {day.label}
                          </h3>
                          <ul className="flex flex-col gap-2">
                            {meals.map((meal) => (
                              <li
                                key={`${day.label}-${meal.slot}-${meal.name}`}
                              >
                                <MealCard
                                  name={meal.name}
                                  cookTime={meal.cook_time}
                                  tags={[meal.slot, ...meal.tags]}
                                  badge={
                                    (meal.badge as MealBadge | null) ??
                                    undefined
                                  }
                                />
                              </li>
                            ))}
                          </ul>
                        </div>
                      );
                    })}
                  </div>
                </section>
                {plan.shopping && (
                  <ShoppingListSection shopping={plan.shopping} />
                )}
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
