"use client";

import type { ShoppingList } from "@/lib/types";

interface ShoppingListSectionProps {
  shopping: ShoppingList;
}

function formatAmount(amount: number | string, unit: string): string {
  const n = Number(amount);
  const display = Number.isInteger(n) || Math.abs(n - Math.round(n)) < 1e-6
    ? String(Math.round(n))
    : String(n);
  return `${display}${unit}`;
}

export default function ShoppingListSection({
  shopping,
}: ShoppingListSectionProps) {
  const optionalNames = (shopping.optional_pantry ?? []).map((o) => o.name);
  const pantryAll = [
    ...new Set([...optionalNames, ...shopping.pantry_items]),
  ].sort((a, b) => a.localeCompare(b, "ko"));

  return (
    <section className="rounded-2xl border border-gray-200 bg-white p-4 shadow-sm">
      <h2 className="text-lg font-bold text-gray-900">🛒 이번 주 장바구니</h2>
      <p className="mt-0.5 text-sm text-gray-500">
        합산 완료 · 레시피 {shopping.recipe_count}개
        {shopping.estimated_total_budget > 0 && (
          <span className="ml-2 font-semibold text-emerald-700">
            가예산 {shopping.estimated_total_budget.toLocaleString()}원
          </span>
        )}
      </p>

      {shopping.items_to_buy.length > 0 ? (
        <ul className="mt-4 flex flex-col gap-1.5">
          {[...shopping.items_to_buy]
            .sort((a, b) => a.name.localeCompare(b.name, "ko"))
            .map((item) => (
              <li
                key={item.ingredient_id ?? `${item.name}-${item.unit}`}
                className="flex items-baseline justify-between gap-2 border-b border-gray-50 py-2 last:border-0"
              >
                <span className="font-medium text-gray-900">{item.name}</span>
                <span className="shrink-0 text-sm text-gray-600">
                  {formatAmount(item.total_amount, item.unit)}
                </span>
              </li>
            ))}
        </ul>
      ) : (
        <p className="mt-4 text-sm text-gray-500">구매 목록이 비어 있습니다.</p>
      )}

      {pantryAll.length > 0 && (
        <div className="mt-6 border-t border-gray-100 pt-4">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-gray-400">
            🧂 집에 있는 양념 (Pantry)
          </h3>
          <ul className="flex flex-wrap gap-1.5">
            {pantryAll.map((name) => (
              <li
                key={name}
                className="rounded-full bg-gray-100 px-2.5 py-1 text-xs text-gray-600"
              >
                {name}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
