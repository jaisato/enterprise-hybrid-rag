"""An application-scoped connection pool and its health probe."""

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from enterprise_hybrid_rag.config import Settings


class DatabaseProbe(Protocol):
    async def check(self) -> None: ...

    async def close(self) -> None: ...


class Database:
    def __init__(self, settings: Settings) -> None:
        self.engine = create_async_engine(
            settings.database_url.get_secret_value(),
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            pool_timeout=settings.database_timeout_seconds,
            connect_args={"timeout": settings.database_timeout_seconds},
        )

    async def check(self) -> None:
        async with self.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def close(self) -> None:
        await self.engine.dispose()
