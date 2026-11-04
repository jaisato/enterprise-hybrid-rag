import hashlib
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from enterprise_hybrid_rag import admin, migrate
from enterprise_hybrid_rag.config import MigrationSettings, Settings
from enterprise_hybrid_rag.main import create_app
from enterprise_hybrid_rag.tokens import generate_token, token_digest


def test_tokens_are_random_and_stored_as_fixed_size_digests() -> None:
    first, second = generate_token(), generate_token()
    assert first != second
    assert len(token_digest(first)) == 32
    assert token_digest(first) == hashlib.sha256(first.encode("ascii")).digest()
    assert first.encode() not in token_digest(first)


@pytest.mark.parametrize("token", ["", "ehr_", "x" * 1000, "ehr_" + "é" * 43, "a.b.c"])
def test_invalid_token_formats_are_rejected_without_echo(token: str) -> None:
    with pytest.raises(ValueError, match="Invalid bearer credential"):
        token_digest(token)


@pytest.mark.parametrize("header", [None, "Basic abc", "Bearer bad", "Bearer", "Digest abc"])
def test_missing_or_malformed_credentials_are_401(settings: Settings, header: str | None) -> None:
    headers = {"Authorization": header} if header else {}
    with TestClient(create_app(settings)) as client:
        response = client.get("/v1/me", headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_migration_configuration_is_separate_and_redacted() -> None:
    url = "postgresql+asyncpg://migrator:private-password@localhost/rag"
    settings = MigrationSettings(_env_file=None, migration_database_url=url)
    assert settings.migration_database_url.get_secret_value() == url
    assert "private-password" not in repr(settings) + settings.model_dump_json()
    with pytest.raises(ValidationError) as caught:
        MigrationSettings(_env_file=None, migration_database_url="private-password")
    assert "private-password" not in str(caught.value)


def test_credentials_file_is_private_and_never_overwrites(tmp_path: Path) -> None:
    path = tmp_path / "demo.token.json"
    payload = {"access_token": generate_token()}
    admin.write_credentials(path, payload)
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text()) == payload
    with pytest.raises(FileExistsError):
        admin.write_credentials(path, {"access_token": generate_token()})
    assert json.loads(path.read_text()) == payload


def test_credentials_file_refuses_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "untouched"
    target.write_text("original")
    link = tmp_path / "credentials"
    link.symlink_to(target)
    with pytest.raises(FileExistsError):
        admin.write_credentials(link, {"secret": "value"})
    assert target.read_text() == "original"


@pytest.mark.parametrize("command", ["upgrade", "downgrade"])
def test_migration_cli_requires_configuration_or_explicit_downgrade(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, command: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MIGRATION_DATABASE_URL", raising=False)
    monkeypatch.setattr(sys, "argv", ["rag-migrate", command])
    with pytest.raises(SystemExit) as caught:
        migrate.main()
    assert caught.value.code == 2


def test_admin_cli_missing_configuration_never_prints_secret(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", "private-password")
    monkeypatch.setattr(sys, "argv", ["rag-admin", "tenant", "--name", "example"])
    with pytest.raises(SystemExit) as caught:
        admin.main()
    assert caught.value.code == 1
    assert "private-password" not in capsys.readouterr().err
