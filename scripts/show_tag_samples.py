#!/usr/bin/env python3
"""태깅 결과 샘플 확인"""
import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.database.connection import async_session_factory
from sqlalchemy import select
from backend.models.recipe import Recipe

async def show_samples():
    async with async_session_factory() as session:
        # 태깅된 레시피 샘플 10개
        stmt = (
            select(Recipe)
            .where(Recipe.meal_time.is_not(None))
            .limit(10)
        )
        
        result = await session.execute(stmt)
        recipes = result.scalars().all()
        
        print("=" * 80)
        print("태깅된 레시피 샘플 (10개)")
        print("=" * 80)
        
        for r in recipes:
            print(f"\n[{r.id}] {r.title[:50]}")
            print(f"  - meal_time: {r.meal_time}")
            print(f"  - is_spicy: {r.is_spicy}")
            print(f"  - prep_time_mins: {r.prep_time_mins}분")
        
        # 통계
        breakfast = len([r for r in recipes if r.meal_time == '아침'])
        lunch = len([r for r in recipes if r.meal_time == '점심'])
        dinner = len([r for r in recipes if r.meal_time == '저녁'])
        anytime = len([r for r in recipes if r.meal_time == '무관'])
        spicy = len([r for r in recipes if r.is_spicy])
        
        print("\n" + "=" * 80)
        print("샘플 통계")
        print("=" * 80)
        print(f"아침: {breakfast}개, 점심: {lunch}개, 저녁: {dinner}개, 무관: {anytime}개")
        print(f"매운 메뉴: {spicy}개 / 10개")

if __name__ == "__main__":
    asyncio.run(show_samples())
