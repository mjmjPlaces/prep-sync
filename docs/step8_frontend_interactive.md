# Step 8: Next.js Lock / Exclude UI

## 실행

```powershell
# 터미널 1
python -m uvicorn backend.main:app --reload --port 8000

# 터미널 2
cd frontend
npm run dev
```

http://localhost:3000 → **예산 맞춤** 탭

## 상호작용

| 동작 | 상태 | API |
|------|------|-----|
| 📌 고정 | `lockedRecipeIds`만 갱신 | 재요청 없음 |
| 🚫 제외 | `excludedRecipeIds` 추가 | **즉시 POST** |
| 키워드 추가/삭제 | `excludedKeywords` | **즉시 POST** |
| 남은 식단 다시 짜기 | 시드·예산·끼니 반영 | **POST** |

## 파일

- `frontend/lib/types/budget-plan.ts` — 상태·요청·응답 타입
- `frontend/lib/api.ts` — `fetchBudgetMealPlan`
- `frontend/components/ControlPanel.tsx`
- `frontend/components/MealCard.tsx` — 핀/제외 버튼
- `frontend/components/BudgetShoppingSection.tsx`
- `frontend/app/page.tsx` — 탭(예산 맞춤 / 기본 주간)
