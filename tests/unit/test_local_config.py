import os
import secrets
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import URL
from sqlalchemy.engine import make_url

from enterprise_hybrid_rag.local_config import configure_local_environment


@pytest.fixture
def template(tmp_path: Path) -> Path:
    path = tmp_path / ".env.example"
    path.write_text(
        "# Test local configuration\nPOSTGRES_USER=rag\nPOSTGRES_DB=rag\nDATABASE_PORT=55432\n"
        "POSTGRES_PASSWORD=\nRAG_APP_PASSWORD=\nRAG_MIGRATOR_PASSWORD=\n"
        "DATABASE_URL=\nMIGRATION_DATABASE_URL=\n"
    )
    return path


def test_fresh_configuration_generates_private_distinct_credentials_and_encoded_urls(
    template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / ".env"
    monkeypatch.setenv("DATABASE_PORT", "55434")
    assert configure_local_environment(template, target)
    values = dotenv_values(target)
    passwords = {
        values[key]
        for key in (
            "POSTGRES_PASSWORD",
            "RAG_APP_PASSWORD",
            "RAG_MIGRATOR_PASSWORD",
            "RAG_WORKER_PASSWORD",
        )
    }
    assert len(passwords) == 4 and all(len(password) == 48 for password in passwords)
    assert target.stat().st_mode & 0o777 == 0o600
    app_url = make_url(values["DATABASE_URL"])
    migration_url = make_url(values["MIGRATION_DATABASE_URL"])
    assert app_url.username == "rag_app" and app_url.password == values["RAG_APP_PASSWORD"]
    assert (
        migration_url.username == "rag_migrator"
        and migration_url.password == values["RAG_MIGRATOR_PASSWORD"]
    )
    assert app_url.port == migration_url.port == 55434
    worker_url = make_url(values["WORKER_DATABASE_URL"])
    assert worker_url.username == "rag_worker" and worker_url.port == 55434
    assert worker_url.password == values["RAG_WORKER_PASSWORD"]
    original = target.read_bytes()
    assert not configure_local_environment(template, target)
    assert target.read_bytes() == original


def test_upgrade_preserves_existing_credentials_urls_comments_and_custom_values(
    template: Path, tmp_path: Path
) -> None:
    target = tmp_path / ".env"
    root_password = secrets.token_hex(24)
    old_url = URL.create(
        "postgresql+asyncpg",
        username="rag",
        password=root_password,
        host="127.0.0.1",
        port=55432,
        database="rag",
    ).render_as_string(hide_password=False)
    original = (
        f"# Preserve me\nPOSTGRES_USER=rag\nPOSTGRES_PASSWORD={root_password}\n"
        f"DATABASE_URL={old_url}\nCUSTOM_OPTION=preserved\n"
    )
    target.write_text(original)
    assert configure_local_environment(template, target)
    updated = target.read_text()
    assert updated.startswith(original)
    values = dotenv_values(target)
    assert values["POSTGRES_PASSWORD"] == root_password
    assert values["DATABASE_URL"] == old_url
    assert values["CUSTOM_OPTION"] == "preserved"
    assert values["RAG_APP_PASSWORD"] and values["RAG_MIGRATOR_PASSWORD"]
    assert make_url(values["MIGRATION_DATABASE_URL"]).username == "rag_migrator"
    assert make_url(values["WORKER_DATABASE_URL"]).username == "rag_worker"


def test_symlinked_configuration_is_never_replaced(template: Path, tmp_path: Path) -> None:
    original = tmp_path / "original"
    original.write_text("untouched")
    target = tmp_path / ".env"
    target.symlink_to(original)
    with pytest.raises(ValueError, match="symlinked"):
        configure_local_environment(template, target)
    assert target.is_symlink() and original.read_text() == "untouched"


def test_failed_atomic_replace_preserves_configuration_and_removes_temporary_file(
    template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / ".env"
    target.write_text("# original\n")

    def fail_replace(*args: object) -> None:
        raise PermissionError("Simulated write failure")

    monkeypatch.setattr(os, "replace", fail_replace)
    with pytest.raises(PermissionError):
        configure_local_environment(template, target)
    assert target.read_text() == "# original\n"
    assert not list(tmp_path.glob(".env.bootstrap-*"))
