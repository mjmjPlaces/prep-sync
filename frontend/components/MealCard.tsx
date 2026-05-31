export type MealBadge = "점심(어른용)" | "저녁(가족용)";

export interface MealCardProps {
  name: string;
  cookTime: string;
  tags: string[];
  badge?: MealBadge;
  recipeId?: number;
  recipeType?: string | null;
  locked?: boolean;
  excluded?: boolean;
  onToggleLock?: () => void;
  onExclude?: () => void;
  index?: number;
}

const badgeStyles: Record<MealBadge, string> = {
  "점심(어른용)": "bg-sky-50 text-sky-700 ring-sky-200",
  "저녁(가족용)": "bg-amber-50 text-amber-800 ring-amber-200",
};

export default function MealCard({
  name,
  cookTime,
  tags,
  badge,
  recipeId,
  recipeType,
  locked = false,
  excluded = false,
  onToggleLock,
  onExclude,
  index,
}: MealCardProps) {
  const interactive = recipeId != null && (onToggleLock || onExclude);

  return (
    <article
      className={`rounded-2xl border p-4 shadow-sm transition-all ${
        excluded
          ? "scale-95 opacity-40 border-gray-200 bg-gray-50"
          : locked
            ? "border-amber-300 bg-amber-50/80 ring-2 ring-amber-200"
            : "border-gray-100 bg-gradient-to-br from-white to-gray-50/80 hover:shadow-md"
      }`}
    >
      <div className="mb-2 flex items-start justify-between gap-2">
        <div className="min-w-0">
          {index != null && (
            <span className="text-[11px] font-medium text-gray-400">
              {index}끼
              {recipeId != null ? ` · #${recipeId}` : ""}
            </span>
          )}
          <h3 className="text-base font-semibold leading-snug text-gray-900">
            {name}
          </h3>
        </div>
        {badge && (
          <span
            className={`shrink-0 rounded-full px-2.5 py-1 text-[11px] font-semibold ring-1 ring-inset ${badgeStyles[badge]}`}
          >
            {badge}
          </span>
        )}
      </div>

      <p className="mb-2 flex items-center gap-1.5 text-sm text-gray-500">
        <span className="text-gray-400" aria-hidden>
          ⏱
        </span>
        <span>{cookTime}</span>
        {recipeType && (
          <span className="rounded bg-gray-100 px-1.5 py-0.5 text-[10px] text-gray-600">
            {recipeType}
          </span>
        )}
      </p>

      {tags.length > 0 && (
        <ul className="mb-3 flex flex-wrap gap-1.5">
          {tags.map((tag) => (
            <li
              key={tag}
              className="rounded-md bg-gray-100 px-2 py-0.5 text-xs font-medium text-gray-600"
            >
              {tag}
            </li>
          ))}
        </ul>
      )}

      {interactive && !excluded && (
        <div className="flex gap-2 border-t border-gray-100 pt-3">
          {onToggleLock && (
            <button
              type="button"
              onClick={onToggleLock}
              className={`flex-1 rounded-lg px-3 py-2 text-xs font-semibold transition-colors ${
                locked
                  ? "bg-amber-500 text-white"
                  : "bg-white text-amber-800 ring-1 ring-amber-300"
              }`}
              aria-pressed={locked}
            >
              {locked ? "📌 고정 해제" : "📌 이 메뉴 고정"}
            </button>
          )}
          {onExclude && (
            <button
              type="button"
              onClick={onExclude}
              className="flex-1 rounded-lg bg-white px-3 py-2 text-xs font-semibold text-red-700 ring-1 ring-red-200 transition-colors hover:bg-red-50"
            >
              🚫 제외
            </button>
          )}
        </div>
      )}
    </article>
  );
}
