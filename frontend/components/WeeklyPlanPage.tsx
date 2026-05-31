"use client";

import { useCallback, useEffect, useState } from "react";

import MealCard from "@/components/MealCard";
import ShoppingListSection from "@/components/ShoppingListSection";
import { fetchWeeklyMealPlan } from "@/lib/api";
import type { MealBadge, WeeklyMealPlan } from "@/lib/types";

export default function WeeklyPlanPage() {
  const [plan, setPlan] = useState<WeeklyMealPlan | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadPlan = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchWeeklyMealPlan();
      setPlan(data);
    } catch (e) {
      setError(
        e instanceof Error
          ? e.message
          : "식단을 불러오지 못했습니다. 백엔드 서버를 확인해 주세요.",
      );
      setPlan(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadPlan();
  }, [loadPlan]);

  return (
    <div className="flex flex-col pb-4">
      <header className="sticky top-0 z-10 border-b border-gray-100 bg-white/95 px-5 py-5 backdrop-blur-sm">
        <p className="text-xs font-medium uppercase tracking-wide text-emerald-600">
          이번 주 식단
        </p>
        <h1 className="mt-1 text-2xl font-bold text-gray-900">주간 식단표</h1>
        <p className="mt-1 text-sm text-gray-500">
          {plan?.week_label ?? "로딩 중..."} · 뚝딱이형 레시피 DB
        </p>
        <button
          type="button"
          onClick={loadPlan}
          disabled={loading}
          className="mt-3 w-full rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-emerald-700 disabled:opacity-60"
        >
          {loading ? "식단 생성 중..." : "다시 뽑기"}
        </button>
      </header>

      <div className="flex flex-col gap-8 px-5 py-6">
        {error && (
          <div
            role="alert"
            className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800"
          >
            <p className="font-semibold">연결 오류</p>
            <p className="mt-1 break-all">{error}</p>
            <p className="mt-2 text-xs text-red-600">
              프로젝트 루트에서 백엔드를 재시작한 뒤 새로고침하세요.
            </p>
            <code className="mt-1 block rounded bg-red-100 px-2 py-1 text-[11px]">
              python -m uvicorn backend.main:app --reload --port 8000
            </code>
          </div>
        )}

        {loading && !plan && !error && (
          <p className="text-center text-sm text-gray-500">이번 주 메뉴를 골라오는 중...</p>
        )}

        {plan?.days.map((day) => (
          <section key={day.label}>
            <h2 className="mb-3 flex items-center gap-2 text-lg font-bold text-gray-900">
              <span className="h-5 w-1 rounded-full bg-emerald-500" aria-hidden />
              {day.label}
            </h2>
            <ul className="flex flex-col gap-3">
              {day.meals.map((meal) => (
                <li key={`${day.label}-${meal.slot}-${meal.name}`}>
                  <MealCard
                    name={meal.name}
                    cookTime={meal.cook_time}
                    tags={[meal.slot, ...meal.tags]}
                    badge={(meal.badge as MealBadge | null) ?? undefined}
                  />
                </li>
              ))}
            </ul>
          </section>
        ))}

        {plan?.shopping && <ShoppingListSection shopping={plan.shopping} />}
      </div>
    </div>
  );
}
