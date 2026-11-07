import argparse
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from enterprise_hybrid_rag import admin, migrate
from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.main import create_app

pytestmark = pytest.mark.integration


async def test_admin_can_provision_issue_revoke_and_disable(
    migration_url: str, integration_url: str, tmp_path: Path
) -> None:
    async def run(operation: str, **kwargs: Any) -> dict[str, str]:
        return await admin.run_admin(argparse.Namespace(command=operation, **kwargs), migration_url)

    tenant = UUID((await run("tenant", name="Custom enterprise"))["tenant_id"])
    user = UUID((await run("user", name="Custom user", tenant=tenant, role="viewer"))["user_id"])
    path = tmp_path / "identity.token.json"
    await run("token", user=user, ttl_hours=1, output=path)
    credential = json.loads(path.read_text())
    headers = {"Authorization": "Bearer " + credential["access_token"]}
    config = Settings(_env_file=None, database_url=integration_url, app_env="test")
    with TestClient(create_app(config)) as client:
        assert client.get("/v1/me", headers=headers).json()["memberships"][0]["role"] == "viewer"
        await run("grant", user=user, tenant=tenant, role="admin")
        assert client.get(f"/v1/tenants/{tenant}/members", headers=headers).status_code == 200
        await run("revoke", token=UUID(credential["token_id"]))
        assert client.get("/v1/me", headers=headers).status_code == 401
        fresh_path = tmp_path / "fresh.token.json"
        await run("token", user=user, ttl_hours=1, output=fresh_path)
        headers = {"Authorization": "Bearer " + json.loads(fresh_path.read_text())["access_token"]}
        await run("disable", user=user)
        assert client.get("/v1/me", headers=headers).status_code == 401
    with pytest.raises(ValueError, match="Active user not found"):
        await run("token", user=user, ttl_hours=1, output=tmp_path / "disabled.token.json")


@pytest.mark.parametrize("ttl", [0, 25])
async def test_issue_token_rejects_unbounded_lifetime(owner: AsyncConnection, ttl: int) -> None:
    with pytest.raises(ValueError, match="Credential lifetime"):
        await admin.issue_token(owner, uuid4(), ttl)


async def test_no_tokens_are_committed_when_output_file_exists(
    migration_url: str, owner: AsyncConnection, auth_data: dict[str, Any], tmp_path: Path
) -> None:
    path = tmp_path / "untouched.token.json"
    path.write_text("original")
    user_id = UUID(auth_data["accounts"]["viewer"]["user_id"])
    before = await owner.scalar(
        text("SELECT count(*) FROM private.api_tokens WHERE user_id=:user"), {"user": user_id}
    )
    with pytest.raises(FileExistsError):
        await admin.run_admin(
            argparse.Namespace(command="token", user=user_id, ttl_hours=1, output=path),
            migration_url,
        )
    after = await owner.scalar(
        text("SELECT count(*) FROM private.api_tokens WHERE user_id=:user"), {"user": user_id}
    )
    assert before == after
    assert path.read_text() == "original"


def test_demo_cli_writes_private_credentials_without_stdout_secrets(
    migration_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "demo.token.json"
    monkeypatch.setenv("MIGRATION_DATABASE_URL", migration_url)
    monkeypatch.setattr(sys, "argv", ["rag-admin", "demo", "--output", str(path)])
    admin.main()
    payload = json.loads(path.read_text())
    output = capsys.readouterr().out
    assert set(payload["accounts"]) == {"viewer", "editor", "admin", "outsider"}
    assert all(account["access_token"] not in output for account in payload["accounts"].values())
    assert path.stat().st_mode & 0o777 == 0o600


def test_migration_upgrade_is_idempotent_and_downgrade_roundtrips(
    migration_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MIGRATION_DATABASE_URL", migration_url)
    for arguments in (["upgrade", "head"], ["current"], ["downgrade", "base"], ["upgrade"]):
        monkeypatch.setattr(sys, "argv", ["rag-migrate", *arguments])
        migrate.main()
    command.upgrade(migrate.migration_config(migration_url), "head")


def test_audit_migration_backfills_history_and_empty_chain(
    migration_url: str,
) -> None:
    import asyncio

    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from enterprise_hybrid_rag import audit

    config = migrate.migration_config(migration_url)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    assert asyncio.run(audit.inspect(migration_url)).sequence == 0
    command.downgrade(config, "base")
    command.upgrade(config, "0005_audit_metadata")

    async def seed_history() -> None:
        engine = create_async_engine(migration_url, poolclass=NullPool)
        try:
            async with engine.begin() as connection:
                await admin.seed_demo(connection)
                await connection.execute(
                    text(
                        "SELECT rag.record_audit_event(gen_random_uuid(), "
                        "NULL,NULL,'identity.read','allowed')"
                    )
                )
        finally:
            await engine.dispose()

    asyncio.run(seed_history())
    command.upgrade(config, "head")
    assert asyncio.run(audit.inspect(migration_url)).sequence == 1
