"use client";

import type { BudgetMealPlanResponse } from "@/lib/types/budget-plan";

function formatAmount(amount: number | string, unit: string): string {
  const n = Number(amount);
  const display =
    Number.isInteger(n) || Math.abs(n - Math.round(n)) < 1e-6
      ? String(Math.round(n))
      : String(n);
  return `${display}${unit}`;
}

interface BudgetShoppingSectionProps {
  result: BudgetMealPlanResponse;
}

export default function BudgetShoppingSection({
  result,
}: BudgetShoppingSectionProps) {
  const optionalNames = (result.optional_pantry ?? []).map((o) => o.name);
  const pantryAll = [
    ...new Set([...optionalNames, ...result.pantry_items]),
  ].sort((a, b) => a.localeCompare(b, "ko"));

  return (
    <section className="rounded-2xl border-2 border-gray-200 bg-white shadow-lg overflow-hidden">
      {/* 헤더 */}
      <div className="bg-gradient-to-r from-emerald-500 to-teal-500 text-white px-6 py-4">
        <div className="flex items-center justify-between">
          <h2 className="text-xl font-bold flex items-center gap-2">
            🛒 주간 장보기 목록
          </h2>
          <div className="text-right">
            <div className="text-2xl font-bold">
              {result.total_budget.toLocaleString()}원
            </div>
            <div className="text-sm opacity-90">
              목표: {result.target_budget.toLocaleString()}원
            </div>
          </div>
        </div>
        {result.soft_margin_applied && result.soft_budget_cap && (
          <div className="mt-2 text-xs bg-white/20 rounded px-3 py-1 inline-block">
            소프트 한도 적용: {result.soft_budget_cap.toLocaleString()}원
          </div>
        )}
      </div>

      {/* 메시지 & 경고 */}
      <div className="px-6 py-3 bg-gray-50 border-b border-gray-200">
        <p className="text-sm text-gray-700">{result.message}</p>
        {result.warnings.length > 0 && (
          <ul className="mt-2 space-y-1 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900 border border-amber-200">
            {result.warnings.map((w) => (
              <li key={w} className="flex items-start gap-2">
                <span className="mt-0.5">⚠️</span>
                <span>{w}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* 장보기 테이블 */}
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="bg-gray-100 border-b-2 border-gray-300">
            <tr>
              <th className="px-6 py-3 text-left text-xs font-bold text-gray-700 uppercase tracking-wider">
                식재료명
              </th>
              <th className="px-6 py-3 text-center text-xs font-bold text-gray-700 uppercase tracking-wider">
                총 필요량
              </th>
              <th className="px-6 py-3 text-left text-xs font-bold text-gray-700 uppercase tracking-wider">
                매칭된 마트 상품
              </th>
              <th className="px-6 py-3 text-right text-xs font-bold text-gray-700 uppercase tracking-wider">
                비용
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {[...result.items_to_buy]
              .sort((a, b) => b.estimated_cost - a.estimated_cost)
              .map((item, idx) => (
                <tr
                  key={item.ingredient_id ?? `${item.name}-${item.unit}-${idx}`}
                  className="hover:bg-emerald-50/50 transition-colors"
                >
                  {/* 식재료명 */}
                  <td className="px-6 py-4">
                    <div className="flex items-center gap-2">
                      <span className="text-2xl">🥬</span>
                      <div>
                        <p className="font-semibold text-gray-900">{item.name}</p>
                        {item.ingredient_id && (
                          <p className="text-xs text-gray-500 font-mono">
                            ID: {item.ingredient_id}
                          </p>
                        )}
                      </div>
                    </div>
                  </td>

                  {/* 총 필요량 */}
                  <td className="px-6 py-4 text-center">
                    <div className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-blue-100 rounded-lg">
                      <span className="text-sm font-bold text-blue-900">
                        {formatAmount(item.total_amount, item.unit)}
                      </span>
                      {item.buy_packages && item.buy_packages > 1 && (
                        <span className="text-xs text-blue-700">
                          (×{item.buy_packages}팩)
                        </span>
                      )}
                    </div>
                  </td>

                  {/* 매칭된 마트 상품 */}
                  <td className="px-6 py-4">
                    {item.market_product_name ? (
                      <div>
                        <p className="text-sm text-gray-900 leading-tight">
                          {item.market_product_name}
                        </p>
                        {item.product_id && (
                          <p className="text-xs text-gray-500 mt-0.5 font-mono">
                            SKU: {item.product_id}
                          </p>
                        )}
                        {item.package_qty && item.package_unit && (
                          <p className="text-xs text-gray-600 mt-0.5">
                            패키지: {item.package_qty}{item.package_unit}
                          </p>
                        )}
                      </div>
                    ) : (
                      <span className="text-xs text-gray-400 italic">
                        매칭 상품 없음
                      </span>
                    )}
                  </td>

                  {/* 비용 */}
                  <td className="px-6 py-4 text-right">
                    {item.estimated_cost > 0 ? (
                      <div>
                        <p className="text-lg font-bold text-emerald-700">
                          {item.estimated_cost.toLocaleString()}원
                        </p>
                        {item.unit_price && item.unit_price > 0 && (
                          <p className="text-xs text-gray-500 mt-0.5">
                            단가: {item.unit_price.toLocaleString()}원
                          </p>
                        )}
                      </div>
                    ) : (
                      <span className="text-xs text-gray-400">-</span>
                    )}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>

      {/* Pantry 섹션 */}
      {pantryAll.length > 0 && (
        <div className="px-6 py-4 bg-gray-50 border-t-2 border-gray-200">
          <div className="flex items-center gap-2 mb-3">
            <span className="text-lg">🏠</span>
            <h3 className="text-sm font-bold text-gray-700 uppercase tracking-wide">
              집에 있는 기본 재료 (Pantry)
            </h3>
          </div>
          <ul className="flex flex-wrap gap-2">
            {pantryAll.map((name) => (
              <li
                key={name}
                className="
                  rounded-full bg-gradient-to-r from-gray-100 to-gray-200 
                  px-3 py-1.5 text-xs font-medium text-gray-700
                  border border-gray-300 shadow-sm
                "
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
