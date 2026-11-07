from pathlib import Path

from fastapi.testclient import TestClient

from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.main import create_app


def test_compiled_ui_is_same_origin_and_has_restrictive_headers(
    settings: Settings, tmp_path: Path
) -> None:
    (tmp_path / "index.html").write_text('<div id="root"></div>')
    (tmp_path / "app.js").write_text("export const value=1")
    client = TestClient(create_app(settings.model_copy(update={"ui_directory": tmp_path})))
    response = client.get("/")
    assert response.status_code == 200 and response.url.path == "/app/"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert client.get("/app/app.js").status_code == 200
    assert client.get("/app/missing").status_code == 404
    assert client.get("/app/%2e%2e/pyproject.toml").status_code == 404
    assert client.get("/v1/me").status_code == 401


def test_empty_ui_configuration_disables_static_mount(settings: Settings) -> None:
    configured = Settings(_env_file=None, database_url=settings.database_url, ui_directory="")
    assert configured.ui_directory is None
    assert TestClient(create_app(configured)).get("/app/").status_code == 404
