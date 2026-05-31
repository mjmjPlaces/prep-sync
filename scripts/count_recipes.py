#!/usr/bin/env python3
"""레시피 개수 확인 스크립트"""
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.database.connection import async_session_factory
from sqlalchemy import select, func
from backend.models.recipe import Recipe

async def count_recipes():
    async with async_session_factory() as session:
        total = await session.scalar(select(func.count()).select_from(Recipe))
        untagged = await session.scalar(
            select(func.count()).select_from(Recipe).where(Recipe.meal_time.is_(None))
        )
        print(f"Total recipes: {total}")
        print(f"Untagged recipes: {untagged}")
        
        if untagged > 0:
            batch_size = max(10, (untagged + 19) // 20)  # 20 RPD로 나누기
            print(f"\nRecommended batch size: {batch_size}")
            print(f"(Will take {(untagged + batch_size - 1) // batch_size} API calls)")

if __name__ == "__main__":
    asyncio.run(count_recipes())
