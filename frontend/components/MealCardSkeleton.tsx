/** MealCard 레이아웃과 동일한 플레이스홀더 (Tailwind animate-pulse) */

export default function MealCardSkeleton() {
  return (
    <article
      className="animate-pulse rounded-2xl border border-gray-100 bg-gradient-to-br from-white to-gray-50/80 p-4 shadow-sm"
      aria-hidden
    >
      <div className="mb-2 flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1 space-y-2">
          <div className="h-3 w-16 rounded bg-gray-200" />
          <div className="h-5 w-[85%] rounded bg-gray-200" />
          <div className="h-5 w-[60%] rounded bg-gray-200" />
        </div>
        <div className="h-6 w-14 shrink-0 rounded-full bg-gray-200" />
      </div>

      <div className="mb-3 flex gap-2">
        <div className="h-4 w-20 rounded bg-gray-200" />
        <div className="h-4 w-14 rounded bg-gray-200" />
      </div>

      <ul className="mb-3 flex gap-1.5">
        <li className="h-5 w-16 rounded-md bg-gray-200" />
        <li className="h-5 w-12 rounded-md bg-gray-200" />
      </ul>

      <div className="flex gap-2 border-t border-gray-100 pt-3">
        <div className="h-9 flex-1 rounded-lg bg-gray-200" />
        <div className="h-9 flex-1 rounded-lg bg-gray-200" />
      </div>
    </article>
  );
}
