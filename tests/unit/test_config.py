import pytest
from pydantic import ValidationError

from enterprise_hybrid_rag.config import Settings

VALID_URL = "postgresql+asyncpg://rag:private-password@localhost:5432/rag"


def test_loads_environment_and_hides_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", VALID_URL)
    monkeypatch.setenv("APP_ENV", "production")
    settings = Settings(_env_file=None)
    assert settings.app_env == "production"
    assert settings.database_url.get_secret_value() == VALID_URL
    assert "private-password" not in repr(settings)
    assert "private-password" not in settings.model_dump_json()


def test_requires_database_url() -> None:
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "url",
    [
        "private-password",
        "sqlite:///test.db",
        "postgresql://localhost/rag",
        "postgresql+asyncpg:///rag",
    ],
)
def test_rejects_invalid_database_url_without_echoing_input(url: str) -> None:
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, database_url=url)
    assert "private-password" not in str(caught.value)


@pytest.mark.parametrize("timeout", [0, -1, 31])
def test_rejects_unbounded_timeouts(timeout: float) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, database_timeout_seconds=timeout)


def test_rejects_unknown_environment() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, app_env="prodution")


@pytest.mark.parametrize("entries", [-1, 8193])
def test_rejects_invalid_rerank_cache_capacity(entries):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=VALID_URL, rerank_cache_entries=entries)
