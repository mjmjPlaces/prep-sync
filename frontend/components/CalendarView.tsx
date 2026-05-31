import React from "react";
import type { BudgetRecipe } from "@/lib/types/budget-plan";

interface CalendarViewProps {
  recipes: BudgetRecipe[];
  onRecipeClick: (recipe: BudgetRecipe) => void;
  onToggleLock: (recipeId: number) => void;
  onToggleExclude: (recipeId: number) => void;
  lockedIds: Set<number>;
  excludedIds: Set<number>;
}

const WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"];
const MEAL_TYPES = ["아침", "점심", "저녁"];

// 파스텔 색상 팔레트
const MEAL_COLORS = {
  아침: "bg-yellow-50 border-yellow-200 hover:bg-yellow-100",
  점심: "bg-blue-50 border-blue-200 hover:bg-blue-100",
  저녁: "bg-pink-50 border-pink-200 hover:bg-pink-100",
};

const MEAL_ICONS = {
  아침: "🌅",
  점심: "☀️",
  저녁: "🌙",
};

export default function CalendarView({
  recipes,
  onRecipeClick,
  onToggleLock,
  onToggleExclude,
  lockedIds,
  excludedIds,
}: CalendarViewProps) {
  // 요일별, 식사 시간별로 레시피 그룹화
  const recipesByDayAndMeal = React.useMemo(() => {
    const grouped: Record<string, Record<string, BudgetRecipe | null>> = {};
    
    WEEKDAYS.forEach((day) => {
      grouped[day] = {
        아침: null,
        점심: null,
        저녁: null,
      };
    });

    recipes.forEach((recipe) => {
      const day = recipe.day;
      const mealType = recipe.meal_type;
      if (day && mealType && grouped[day]) {
        grouped[day][mealType] = recipe;
      }
    });

    return grouped;
  }, [recipes]);

  const renderSlot = (day: string, mealType: string) => {
    const recipe = recipesByDayAndMeal[day]?.[mealType];
    const colorClass = MEAL_COLORS[mealType as keyof typeof MEAL_COLORS];
    const icon = MEAL_ICONS[mealType as keyof typeof MEAL_ICONS];

    if (!recipe) {
      return (
        <div
          key={`${day}-${mealType}`}
          className={`
            rounded-lg border-2 border-dashed border-gray-200 
            bg-gray-50 p-3 text-center text-xs text-gray-400
            min-h-[100px] flex items-center justify-center
          `}
        >
          <span className="opacity-50">{icon}</span>
        </div>
      );
    }

    const isLocked = lockedIds.has(recipe.id);
    const isExcluded = excludedIds.has(recipe.id);

    return (
      <div
        key={`${day}-${mealType}-${recipe.id}`}
        className={`
          ${colorClass}
          relative rounded-lg border-2 p-3 transition-all
          cursor-pointer shadow-sm hover:shadow-md
          ${isExcluded ? "opacity-40" : ""}
          ${isLocked ? "ring-2 ring-purple-400 ring-offset-1" : ""}
        `}
        onClick={() => onRecipeClick(recipe)}
      >
        {/* 슬롯 헤더 */}
        <div className="flex items-center justify-between mb-2">
          <span className="text-xs font-semibold text-gray-600 flex items-center gap-1">
            <span>{icon}</span>
            <span className="hidden sm:inline">{mealType}</span>
          </span>
          <div className="flex gap-1">
            {/* 고정 버튼 */}
            <button
              onClick={(e) => {
                e.stopPropagation();
                onToggleLock(recipe.id);
              }}
              className={`
                p-1 rounded text-xs transition-colors
                ${isLocked ? "bg-purple-200 text-purple-700" : "bg-white text-gray-400 hover:bg-purple-100"}
              `}
              title={isLocked ? "고정 해제" : "고정"}
            >
              📌
            </button>
            {/* 제외 버튼 */}
            <button
              onClick={(e) => {
                e.stopPropagation();
                onToggleExclude(recipe.id);
              }}
              className={`
                p-1 rounded text-xs transition-colors
                ${isExcluded ? "bg-red-200 text-red-700" : "bg-white text-gray-400 hover:bg-red-100"}
              `}
              title={isExcluded ? "제외 해제" : "제외"}
            >
              🚫
            </button>
          </div>
        </div>

        {/* 레시피 이름 */}
        <p className="text-sm font-medium text-gray-800 line-clamp-2 mb-2 leading-tight">
          {recipe.title}
        </p>

        {/* 배지 */}
        <div className="flex flex-wrap gap-1">
          {recipe.prep_time_mins && (
            <span className="inline-flex items-center px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-white/80 text-gray-700">
              ⏱️ {recipe.prep_time_mins}분
            </span>
          )}
          {recipe.is_spicy !== null && (
            <span
              className={`
                inline-flex items-center px-1.5 py-0.5 rounded-full text-[10px] font-medium
                ${recipe.is_spicy ? "bg-red-100 text-red-700" : "bg-green-100 text-green-700"}
              `}
            >
              {recipe.is_spicy ? "🌶️" : "👶"}
            </span>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      {/* 캘린더 그리드 - 가로 스크롤 적용 */}
      <div className="overflow-x-auto pb-2">
        <div className="inline-grid grid-cols-7 gap-3 min-w-[1400px]">
          {WEEKDAYS.map((day) => (
            <div
              key={day}
              className="rounded-xl bg-white border-2 border-gray-200 shadow-sm overflow-hidden min-w-[180px]"
            >
              {/* 요일 헤더 - 가로로 표시 */}
              <div className="bg-gradient-to-r from-indigo-500 to-purple-500 text-white py-2 px-3">
                <h3 className="text-center font-bold text-base whitespace-nowrap">
                  {day}
                </h3>
              </div>

              {/* 슬롯 리스트 */}
              <div className="p-2 space-y-2 bg-gray-50">
                {MEAL_TYPES.map((mealType) => renderSlot(day, mealType))}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* 스크롤 안내 */}
      <p className="text-xs text-gray-500 text-center">
        💡 화면이 좁으면 좌우로 스크롤하여 전체 주간 식단을 확인하세요
      </p>
    </div>
  );
}
