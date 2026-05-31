from pydantic import BaseModel, Field

from backend.schemas.shopping import ShoppingListResponse


class MealSlotOut(BaseModel):
    slot: str
    name: str
    post_id: str | None = None
    source_url: str | None = None
    cook_time: str = "30분"
    tags: list[str] = Field(default_factory=list)
    badge: str | None = None


class DayPlanOut(BaseModel):
    label: str
    meals: list[MealSlotOut]


class WeeklyMealPlanResponse(BaseModel):
    week_label: str
    days: list[DayPlanOut]
    shopping: ShoppingListResponse
