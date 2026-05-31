"""
DB 테이블 생성 (Task-008)

사용법 (프로젝트 루트):
    python -m backend.scripts.init_db
"""

import asyncio

from backend.database.connection import DATABASE_URL, engine
from backend.models import Base


async def main() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print(f"[DONE] 테이블 생성 완료")
    print(f"[DB] {DATABASE_URL}")


if __name__ == "__main__":
    asyncio.run(main())
