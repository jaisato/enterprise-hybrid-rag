from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.database import Database
from enterprise_hybrid_rag.main import create_app

pytestmark = pytest.mark.integration


async def test_postgres_and_vector_extension(integration_url: str) -> None:
    database = Database(Settings(_env_file=None, database_url=integration_url))
    try:
        await database.check()
        async with database.engine.connect() as connection:
            assert (
                await connection.scalar(text("SELECT '[1,2,3]'::vector <-> '[1,2,4]'::vector")) == 1
            )
    finally:
        await database.close()


def test_application_lifecycle_uses_real_database(integration_url: str) -> None:
    config = Settings(_env_file=None, database_url=integration_url, app_env="test")
    with TestClient(create_app(config)) as client:
        assert client.get("/health/ready").status_code == 200


def test_unreachable_database_is_unready_but_alive(settings: Settings) -> None:
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/ready").status_code == 503
        assert client.get("/health/live").status_code == 200


@pytest.mark.parametrize("invalid_field", ["password", "database"])
def test_rejected_database_connection_is_unready_but_alive(
    integration_url: str, invalid_field: str, caplog: pytest.LogCaptureFixture
) -> None:
    invalid_value = uuid4().hex
    url = make_url(integration_url).set(**{invalid_field: invalid_value})
    config = Settings(
        _env_file=None, database_url=url.render_as_string(hide_password=False), app_env="test"
    )
    with TestClient(create_app(config)) as client:
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable", "checks": {"database": "unavailable"}}
        assert "database_readiness_failed" in caplog.text
        assert invalid_value not in response.text + caplog.text
        assert client.get("/health/live").status_code == 200
