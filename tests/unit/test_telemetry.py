import json
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.main import create_app
from enterprise_hybrid_rag.telemetry import AuditDetails, CorrelationMiddleware


def test_logs_are_correlated_and_never_include_untrusted_content(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(create_app(settings, database=AsyncMock())) as client:
        result = client.get(
            "/v1/me?secret=PRIVATE_QUERY",
            headers={"Authorization": "Bearer PRIVATE_TOKEN", "X-Request-ID": "FORGED_ID"},
        )
        unknown = client.get("/PRIVATE_PATH?prompt=PRIVATE_TEXT")
    rows = [json.loads(r.message) for r in caplog.records if r.name.endswith(".telemetry")]
    assert str(UUID(result.headers["x-request-id"])) == rows[0]["request_id"]
    assert rows[0]["route"] == "/v1/me" and rows[0]["status"] == 401
    assert rows[1]["route"] == "unmatched" and unknown.status_code == 404
    assert "PRIVATE" not in json.dumps(rows) and "FORGED" not in json.dumps(rows)
    assert all(r["duration_ms"] >= 0 and r["completed"] for r in rows)


@pytest.mark.parametrize("data", [{"prompt": "secret"}, {"total_ms": -1}, {"status": "secret"}])
def test_metadata_allowlist_rejects_content_and_invalid_values(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AuditDetails.model_validate(data)


async def test_non_http_passthrough() -> None:
    app = AsyncMock()
    receive, send = AsyncMock(), AsyncMock()
    scope = {"type": "lifespan"}
    await CorrelationMiddleware(app)(scope, receive, send)
    app.assert_awaited_once_with(scope, receive, send)


def test_unexpected_errors_are_safe_and_correlated(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    app = create_app(settings, database=AsyncMock())

    @app.get("/broken")
    async def broken() -> None:
        raise RuntimeError("PRIVATE_EXCEPTION")

    with TestClient(app) as client:
        result = client.get("/broken")
    assert result.status_code == 500 and UUID(result.headers["x-request-id"])
    assert "PRIVATE_EXCEPTION" not in result.text + caplog.text
