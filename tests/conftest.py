import os

import pytest

from enterprise_hybrid_rag.config import Settings


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "DATABASE_TIMEOUT_SECONDS", "APP_ENV"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://test:private-password@127.0.0.1:1/test",
        app_env="test",
    )


@pytest.fixture
def integration_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("Set TEST_DATABASE_URL or run make test-integration / make coverage")
    return url
