/** BudgetShoppingSection 플레이스홀더 */

export default function BudgetShoppingSkeleton() {
  return (
    <section
      className="animate-pulse rounded-2xl border border-gray-200 bg-white p-4 shadow-sm"
      aria-hidden
    >
      <div className="h-6 w-40 rounded bg-gray-200" />
      <div className="mt-2 h-4 w-full max-w-md rounded bg-gray-200" />
      <div className="mt-1 h-4 w-48 rounded bg-gray-200" />

      <ul className="mt-4 space-y-3">
        {Array.from({ length: 6 }).map((_, i) => (
          <li
            key={i}
            className="flex justify-between gap-2 border-b border-gray-50 pb-2"
          >
            <div className="min-w-0 flex-1 space-y-1">
              <div className="h-4 w-24 rounded bg-gray-200" />
              <div className="h-3 w-32 rounded bg-gray-100" />
            </div>
            <div className="space-y-1">
              <div className="h-4 w-16 rounded bg-gray-200" />
              <div className="h-4 w-14 rounded bg-gray-200" />
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
