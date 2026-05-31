"use client";

import type { MealPlanState } from "@/lib/types/budget-plan";

interface ControlPanelProps {
  state: MealPlanState;
  loading: boolean;
  onChange: (patch: Partial<MealPlanState>) => void;
  onRefresh: () => void;
  onAddKeyword: (keyword: string) => void;
  onRemoveKeyword: (keyword: string) => void;
}

export default function ControlPanel({
  state,
  loading,
  onChange,
  onRefresh,
  onAddKeyword,
  onRemoveKeyword,
}: ControlPanelProps) {
  return (
    <section className="rounded-2xl border border-emerald-100 bg-emerald-50/40 p-4">
      <h2 className="text-sm font-bold text-gray-900">예산 맞춤 식단 설정</h2>
      <p className="mt-1 text-xs text-gray-600">
        핀 고정 메뉴는 유지하고, 제외한 메뉴는 즉시 다시 추천됩니다.
      </p>

      <label className="mt-4 block">
        <span className="text-xs font-medium text-gray-700">
          목표 예산 · {state.targetBudget.toLocaleString()}원
        </span>
        <input
          type="range"
          min={30_000}
          max={100_000}
          step={5_000}
          value={state.targetBudget}
          onChange={(e) =>
            onChange({ targetBudget: Number(e.target.value) })
          }
          className="mt-1 w-full accent-emerald-600"
        />
      </label>

      <div className="mt-3 grid grid-cols-2 gap-2">
        <label className="block">
          <span className="text-xs text-gray-600">끼니 수</span>
          <input
            type="number"
            min={1}
            max={30}
            value={state.totalMeals}
            onChange={(e) =>
              onChange({ totalMeals: Math.max(1, Number(e.target.value) || 14) })
            }
            className="mt-1 w-full rounded-lg border border-gray-200 px-2 py-1.5 text-sm"
          />
        </label>
        <label className="block">
          <span className="text-xs text-gray-600">시드</span>
          <input
            type="number"
            value={state.seed}
            onChange={(e) => onChange({ seed: Number(e.target.value) || 0 })}
            className="mt-1 w-full rounded-lg border border-gray-200 px-2 py-1.5 text-sm"
          />
        </label>
      </div>

      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          const input = e.currentTarget.elements.namedItem(
            "kw",
          ) as HTMLInputElement;
          const kw = input.value.trim();
          if (kw) {
            onAddKeyword(kw);
            input.value = "";
          }
        }}
      >
        <input
          name="kw"
          type="text"
          placeholder="제외 키워드 (예: 매운)"
          className="min-w-0 flex-1 rounded-lg border border-gray-200 px-3 py-2 text-sm"
        />
        <button
          type="submit"
          className="shrink-0 rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs font-medium text-gray-700"
        >
          추가
        </button>
      </form>

      {state.excludedKeywords.length > 0 && (
        <ul className="mt-2 flex flex-wrap gap-1.5">
          {state.excludedKeywords.map((kw) => (
            <li key={kw}>
              <button
                type="button"
                onClick={() => onRemoveKeyword(kw)}
                className="rounded-full bg-red-50 px-2.5 py-1 text-xs text-red-700 ring-1 ring-red-200"
              >
                {kw} ×
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-3 flex flex-wrap gap-2 text-xs text-gray-600">
        <span className="rounded-md bg-amber-100 px-2 py-1 text-amber-800">
          📌 고정 {state.lockedRecipeIds.length}
        </span>
        <span className="rounded-md bg-gray-200 px-2 py-1">
          🚫 제외 ID {state.excludedRecipeIds.length}
        </span>
      </div>

      <button
        type="button"
        onClick={onRefresh}
        disabled={loading}
        className="mt-4 w-full rounded-xl bg-emerald-600 px-4 py-3 text-sm font-semibold text-white transition-colors hover:bg-emerald-700 disabled:opacity-60"
      >
        {loading ? "추천 중..." : "남은 식단 다시 짜기 (새로고침)"}
      </button>
    </section>
  );
}
