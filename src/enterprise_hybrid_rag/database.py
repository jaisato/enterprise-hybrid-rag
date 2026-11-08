"""An application-scoped connection pool and its health probe."""

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.schema_contract import READABLE_SCHEMAS, WRITABLE_SCHEMAS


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
            hide_parameters=True,
            connect_args={
                "timeout": settings.database_timeout_seconds,
                "server_settings": {
                    "statement_timeout": str(max(1, int(settings.database_timeout_seconds * 1000)))
                },
            },
        )

    async def check(self) -> None:
        async with self.engine.connect() as connection:
            await self.verify_runtime_role(connection)
            await connection.execute(text("SELECT id FROM rag.documents LIMIT 0"))
            if (
                await connection.scalar(text("SELECT version_num FROM public.alembic_version"))
                not in READABLE_SCHEMAS & WRITABLE_SCHEMAS
            ):
                raise SQLAlchemyError("Missing database migration")

    @staticmethod
    async def verify_runtime_role(connection: AsyncConnection) -> None:
        safe_role = await connection.scalar(
            text(
                "SELECT rolname = 'rag_app' AND NOT rolsuper AND NOT rolbypassrls "
                "AND NOT pg_has_role(current_user, 'rag_migrator', 'MEMBER') "
                "AND NOT pg_has_role(current_user, 'rag_worker', 'MEMBER') "
                "FROM pg_roles WHERE rolname = current_user"
            )
        )
        if not safe_role:
            raise SQLAlchemyError("Unsafe application database role")

    async def close(self) -> None:
        await self.engine.dispose()
