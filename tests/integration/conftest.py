import os
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from enterprise_hybrid_rag.admin import seed_demo
from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.main import create_app


@pytest.fixture
def migration_url() -> str:
    return os.environ["TEST_MIGRATION_DATABASE_URL"]


@pytest.fixture
def admin_url() -> str:
    return os.environ["TEST_ADMIN_DATABASE_URL"]


@pytest.fixture
async def owner(migration_url: str) -> AsyncIterator[AsyncConnection]:
    engine = create_async_engine(migration_url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            yield connection
    finally:
        await engine.dispose()


@pytest.fixture
async def auth_data(owner: AsyncConnection) -> dict[str, Any]:
    async with owner.begin():
        return await seed_demo(owner)


@pytest.fixture
def client(integration_url: str, auth_data: dict[str, Any]) -> Iterator[TestClient]:
    settings = Settings(_env_file=None, database_url=integration_url, app_env="test")
    with TestClient(create_app(settings)) as client:
        yield client
