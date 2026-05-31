# Step 9: 로딩 스켈레톤

## 컴포넌트

- `MealCardSkeleton.tsx` — `MealCard`와 동일 레이아웃 (`rounded-2xl`, 핀/제외 버튼 영역 포함)
- `BudgetShoppingSkeleton.tsx` — 장바구니 영역 6줄 플레이스홀더

## 동작 (`page.tsx`)

| 상태 | 화면 |
|------|------|
| `loading === true` (예산 탭) | `totalMeals`개 스켈레톤 + 장바구니 스켈레톤 |
| `loading === false` | 실제 `MealCard` + `BudgetShoppingSection` |
| 기본 주간 탭 로딩 | 카드 스켈레톤 4개 |

`aria-busy` / `aria-live="polite"` 로 스크린리더에 연산 중 안내.

## 확인

제외·다시 짜기 클릭 시 ~11초 동안 스켈레톤 펄스 표시 후 결과로 교체.
