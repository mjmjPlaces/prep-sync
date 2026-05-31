import React from "react";
import type { BudgetRecipe } from "@/lib/types/budget-plan";

interface RecipeModalProps {
  recipe: BudgetRecipe | null;
  isOpen: boolean;
  onClose: () => void;
  onToggleLock: (recipeId: number) => void;
  onToggleExclude: (recipeId: number) => void;
  isLocked: boolean;
  isExcluded: boolean;
}

export default function RecipeModal({
  recipe,
  isOpen,
  onClose,
  onToggleLock,
  onToggleExclude,
  isLocked,
  isExcluded,
}: RecipeModalProps) {
  if (!isOpen || !recipe) return null;

  return (
    <>
      {/* 배경 오버레이 */}
      <div
        className="fixed inset-0 bg-black/50 backdrop-blur-sm z-40 animate-in fade-in duration-200"
        onClick={onClose}
      />

      {/* 모달 컨텐츠 */}
      <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
        <div
          className="
            bg-white rounded-2xl shadow-2xl max-w-2xl w-full max-h-[90vh] overflow-y-auto
            animate-in zoom-in-95 slide-in-from-bottom-4 duration-200
          "
          onClick={(e) => e.stopPropagation()}
        >
          {/* 헤더 */}
          <div className="sticky top-0 bg-gradient-to-r from-indigo-500 to-purple-500 text-white px-6 py-5 rounded-t-2xl">
            <div className="flex items-start justify-between gap-4">
              <div className="flex-1">
                <div className="flex items-center gap-2 mb-2">
                  {recipe.day && (
                    <span className="px-3 py-1 bg-white/20 rounded-full text-sm font-medium">
                      {recipe.day}요일
                    </span>
                  )}
                  {recipe.meal_type && (
                    <span className="px-3 py-1 bg-white/20 rounded-full text-sm font-medium">
                      {recipe.meal_type === "아침" && "🌅"}
                      {recipe.meal_type === "점심" && "☀️"}
                      {recipe.meal_type === "저녁" && "🌙"}
                      {" "}{recipe.meal_type}
                    </span>
                  )}
                </div>
                <h2 className="text-2xl font-bold leading-tight">
                  {recipe.title}
                </h2>
              </div>

              {/* 닫기 버튼 */}
              <button
                onClick={onClose}
                className="flex-shrink-0 p-2 hover:bg-white/20 rounded-full transition-colors"
                aria-label="닫기"
              >
                <svg
                  className="w-6 h-6"
                  fill="none"
                  viewBox="0 0 24 24"
                  stroke="currentColor"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M6 18L18 6M6 6l12 12"
                  />
                </svg>
              </button>
            </div>
          </div>

          {/* 본문 */}
          <div className="p-6 space-y-6">
            {/* 메타 정보 */}
            <div className="flex flex-wrap gap-3">
              {recipe.prep_time_mins !== null && (
                <div className="flex items-center gap-2 px-4 py-2 bg-blue-50 rounded-lg">
                  <span className="text-2xl">⏱️</span>
                  <div>
                    <div className="text-xs text-gray-600">조리 시간</div>
                    <div className="font-semibold text-blue-900">
                      {recipe.prep_time_mins}분
                    </div>
                  </div>
                </div>
              )}

              {recipe.is_spicy !== null && (
                <div
                  className={`
                    flex items-center gap-2 px-4 py-2 rounded-lg
                    ${recipe.is_spicy ? "bg-red-50" : "bg-green-50"}
                  `}
                >
                  <span className="text-2xl">
                    {recipe.is_spicy ? "🌶️" : "👶"}
                  </span>
                  <div>
                    <div className="text-xs text-gray-600">맵기</div>
                    <div
                      className={`
                        font-semibold
                        ${recipe.is_spicy ? "text-red-900" : "text-green-900"}
                      `}
                    >
                      {recipe.is_spicy ? "매운 메뉴" : "안매운 메뉴"}
                    </div>
                  </div>
                </div>
              )}

              {recipe.ingredient_count > 0 && (
                <div className="flex items-center gap-2 px-4 py-2 bg-purple-50 rounded-lg">
                  <span className="text-2xl">🥕</span>
                  <div>
                    <div className="text-xs text-gray-600">재료 수</div>
                    <div className="font-semibold text-purple-900">
                      {recipe.ingredient_count}가지
                    </div>
                  </div>
                </div>
              )}

              {recipe.recipe_type && (
                <div className="flex items-center gap-2 px-4 py-2 bg-amber-50 rounded-lg">
                  <span className="text-2xl">🍳</span>
                  <div>
                    <div className="text-xs text-gray-600">요리 형태</div>
                    <div className="font-semibold text-amber-900">
                      {recipe.recipe_type}
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* 필요 식재료 목록 */}
            {recipe.ingredients && recipe.ingredients.length > 0 && (
              <div className="space-y-3">
                <h3 className="text-lg font-bold text-gray-800 flex items-center gap-2">
                  🛒 필요한 식재료
                </h3>
                <div className="bg-gradient-to-br from-green-50 to-emerald-50 rounded-xl p-4 border-2 border-green-200">
                  <ul className="space-y-2">
                    {recipe.ingredients.map((ingredient, idx) => (
                      <li
                        key={idx}
                        className="flex items-start gap-3 text-gray-800"
                      >
                        <span className="text-green-600 font-bold mt-0.5">•</span>
                        <div className="flex-1">
                          <span className="font-semibold">{ingredient.name}</span>
                          <span className="text-gray-600 ml-2">
                            {ingredient.amount_raw}
                          </span>
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            {/* 레시피 정보 안내 */}
            <div className="p-4 bg-gray-50 rounded-lg border border-gray-200">
              <p className="text-sm text-gray-600 leading-relaxed">
                📝 상세 조리법은 원본 출처를 확인하시면 단계별 조리 방법을 자세히 볼 수 있습니다.
              </p>
              {recipe.post_id && (
                <p className="text-xs text-gray-500 mt-2">
                  레시피 ID: {recipe.post_id}
                </p>
              )}
            </div>

            {/* 액션 버튼 */}
            <div className="flex gap-3 pt-4 border-t border-gray-200">
              <button
                onClick={() => onToggleLock(recipe.id)}
                className={`
                  flex-1 py-3 px-4 rounded-xl font-medium transition-all
                  flex items-center justify-center gap-2
                  ${
                    isLocked
                      ? "bg-purple-100 text-purple-700 hover:bg-purple-200 ring-2 ring-purple-300"
                      : "bg-gray-100 text-gray-700 hover:bg-gray-200"
                  }
                `}
              >
                <span className="text-xl">📌</span>
                {isLocked ? "고정됨" : "고정하기"}
              </button>

              <button
                onClick={() => onToggleExclude(recipe.id)}
                className={`
                  flex-1 py-3 px-4 rounded-xl font-medium transition-all
                  flex items-center justify-center gap-2
                  ${
                    isExcluded
                      ? "bg-red-100 text-red-700 hover:bg-red-200 ring-2 ring-red-300"
                      : "bg-gray-100 text-gray-700 hover:bg-gray-200"
                  }
                `}
              >
                <span className="text-xl">🚫</span>
                {isExcluded ? "제외됨" : "제외하기"}
              </button>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}
