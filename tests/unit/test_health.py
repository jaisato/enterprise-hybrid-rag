import asyncio
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.main import create_app


class Probe:
    def __init__(self, error: Exception | None = None, *, delay: float = 0) -> None:
        self.error = error
        self.delay = delay
        self.closed = False
        self.calls = 0

    async def check(self) -> None:
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error

    async def close(self) -> None:
        self.closed = True


def test_liveness_does_not_query_database_and_pool_closes(settings: Settings) -> None:
    probe = Probe(ConnectionError("database offline"))
    with TestClient(create_app(settings, database=probe)) as client:
        response = client.get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert probe.calls == 0
        assert not probe.closed
    assert probe.closed


def test_readiness_checks_database(settings: Settings) -> None:
    probe = Probe()
    with TestClient(create_app(settings, database=probe)) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok"}}
    assert probe.calls == 1


@pytest.mark.parametrize(
    "error",
    [
        ConnectionError("private-password"),
        OperationalError("SELECT 1", {}, Exception("private-password")),
        TimeoutError("private-password"),
    ],
)
def test_readiness_failure_is_redacted_and_recovers(
    settings: Settings, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    probe = Probe(error)
    with TestClient(create_app(settings, database=probe)) as client:
        with caplog.at_level(logging.WARNING):
            response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable", "checks": {"database": "unavailable"}}
        assert "private-password" not in response.text + caplog.text
        assert client.get("/health/live").status_code == 200
        probe.error = None
        assert client.get("/health/ready").status_code == 200


def test_readiness_has_an_overall_deadline(settings: Settings) -> None:
    config = settings.model_copy(update={"database_timeout_seconds": 0.01})
    with TestClient(create_app(config, database=Probe(delay=1))) as client:
        assert client.get("/health/ready").status_code == 503


@pytest.mark.parametrize("environment,expected", [("development", 200), ("production", 404)])
def test_api_documentation_is_development_only(
    settings: Settings, environment: str, expected: int
) -> None:
    config = settings.model_copy(update={"app_env": environment})
    with TestClient(create_app(config, database=Probe())) as client:
        assert client.get("/docs").status_code == expected
        assert client.get("/openapi.json").status_code == expected


def test_factory_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:secret@localhost/test")
    with TestClient(create_app(database=Probe())) as client:
        assert client.get("/health/live").status_code == 200
