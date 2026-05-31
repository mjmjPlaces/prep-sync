import logging

from fastapi import Depends, FastAPI

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(name)s: %(message)s",
)
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.deps import get_session
from backend.routers.meal_plan import generate_weekly_meal_plan, router as meal_plan_router
from backend.routers.recipes import router as recipes_router
from backend.routers.shopping import router as shopping_router
from backend.schemas.meal_plan import WeeklyMealPlanResponse

app = FastAPI(title="MealPlan API")
app.include_router(recipes_router)
app.include_router(shopping_router)
app.include_router(meal_plan_router)


@app.get("/plan", response_model=WeeklyMealPlanResponse, tags=["meal-plan"])
async def get_weekly_plan(
    session: AsyncSession = Depends(get_session),
) -> WeeklyMealPlanResponse:
    """프론트엔드 연동용 별칭 (동일: GET /meal-plan/weekly)."""
    return await generate_weekly_meal_plan(session)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "*",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def health_check() -> str:
    return "MealPlan API Running"
