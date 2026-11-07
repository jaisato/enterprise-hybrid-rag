import asyncio
import json
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from enterprise_hybrid_rag import audit
from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.tokens import token_digest
from tests.integration.test_access import authorization

pytestmark = pytest.mark.integration


async def test_concurrent_appends_are_contiguous_and_keep_external_checkpoint(
    integration_url: str,
    migration_url: str,
    auth_data: dict[str, Any],
    client: TestClient,
) -> None:
    before = await audit.inspect(migration_url)
    engine = create_async_engine(integration_url, poolclass=NullPool)

    async def append() -> None:
        async with engine.begin() as connection:
            await set_credential(
                connection, token_digest(auth_data["accounts"]["viewer"]["access_token"])
            )
            await connection.execute(
                text(
                    "SELECT rag.record_audit_event(gen_random_uuid(), "
                    "NULL,NULL,'identity.read','allowed')"
                )
            )

    try:
        await asyncio.gather(*(append() for _ in range(20)))
    finally:
        await engine.dispose()
    after = await audit.inspect(migration_url, before)
    assert after.sequence == before.sequence + 20 and after.hash != before.hash
    client.get("/v1/me", headers=authorization(auth_data, "viewer"))
    assert (await audit.inspect(migration_url, after)).sequence == after.sequence + 1


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE private.audit_events SET outcome=outcome",
        "DELETE FROM private.audit_events",
        "TRUNCATE private.audit_events",
    ],
)
async def test_mutation_guard_even_for_normal_owner_operations(
    owner: AsyncConnection, mutation: str
) -> None:
    with pytest.raises(DBAPIError, match="append-only"):
        await owner.execute(text(mutation))


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE private.audit_events SET outcome=CASE WHEN outcome='allowed' "
        "THEN 'denied' ELSE 'allowed' END WHERE sequence=1",
        "DELETE FROM private.audit_events WHERE sequence=1",
        "DELETE FROM private.audit_events WHERE sequence="
        "(SELECT max(sequence) FROM private.audit_events)",
        "UPDATE private.audit_head SET hash=decode(repeat('ff',32),'hex')",
    ],
)
async def test_detects_privileged_content_deletion_or_head_tampering(
    owner: AsyncConnection,
    client: TestClient,
    auth_data: dict[str, Any],
    mutation: str,
) -> None:
    client.get("/v1/me", headers=authorization(auth_data, "viewer"))
    async with owner.begin():
        await owner.execute(
            text("ALTER TABLE private.audit_events DISABLE TRIGGER protect_audit_events")
        )
        before = await audit.verify(owner)
        await owner.execute(text(mutation))
        with pytest.raises(ValueError, match="Audit"):
            await audit.verify(owner, before)
        await owner.rollback()  # restore history and trigger, never modify a live database


async def test_external_checkpoint_detects_consistent_truncation(
    owner: AsyncConnection,
    client: TestClient,
    auth_data: dict[str, Any],
) -> None:
    client.get("/v1/me", headers=authorization(auth_data, "viewer"))
    async with owner.begin():
        await owner.execute(
            text("ALTER TABLE private.audit_events DISABLE TRIGGER protect_audit_events")
        )
        before = await audit.verify(owner)
        await owner.execute(
            text("DELETE FROM private.audit_events WHERE sequence=:n"), {"n": before.sequence}
        )
        # Repair the head exactly as an owner able to rewrite storage could do.
        await owner.execute(
            text(
                "UPDATE private.audit_head SET sequence=e.sequence, hash=e.hash "
                "FROM private.audit_events e WHERE e.sequence=:n"
            ),
            {"n": before.sequence - 1},
        )
        assert (await audit.verify(owner)).sequence == before.sequence - 1
        with pytest.raises(ValueError, match="checkpoint"):
            await audit.verify(owner, before)
        await owner.rollback()


async def test_rejects_other_chain_and_wrong_or_future_checkpoints(
    migration_url: str,
    client: TestClient,
    auth_data: dict[str, Any],
) -> None:
    client.get("/v1/me", headers=authorization(auth_data, "viewer"))
    checkpoint = await audit.inspect(migration_url)
    for changes in (
        {"chain_id": uuid4()},
        {"hash": "f" * 64},
        {"sequence": checkpoint.sequence + 1},
        {"sequence": 0, "hash": "f" * 64},
    ):
        with pytest.raises(ValueError):
            await audit.inspect(migration_url, checkpoint.model_copy(update=changes))


def test_cli_checkpoint_export_and_verify(
    migration_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "anchor.json"
    monkeypatch.setenv("MIGRATION_DATABASE_URL", migration_url)
    monkeypatch.setattr(sys, "argv", ["rag-audit", "checkpoint", "--output", str(path)])
    audit.main()
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(capsys.readouterr().out)["valid"]
    monkeypatch.setattr(sys, "argv", ["rag-audit", "verify", "--checkpoint", str(path)])
    audit.main()
    assert json.loads(capsys.readouterr().out)["hash"] == json.loads(path.read_text())["hash"]
    path.write_text("invalid")
    with pytest.raises(SystemExit) as error:
        audit.main()
    assert error.value.code == 1


async def test_checkpoint_detects_consistent_rewrite(
    owner: AsyncConnection,
    client: TestClient,
    auth_data: dict[str, Any],
) -> None:
    client.get("/v1/me", headers=authorization(auth_data, "viewer"))
    async with owner.begin():
        await owner.execute(
            text("ALTER TABLE private.audit_events DISABLE TRIGGER protect_audit_events")
        )
        before = await audit.verify(owner)
        await owner.execute(
            text("UPDATE private.audit_events SET outcome='denied' WHERE sequence=:n"),
            {"n": before.sequence},
        )
        await owner.execute(
            text(
                "UPDATE private.audit_events e SET hash=sha256(previous_hash || "
                "convert_to(private.audit_payload(e),'UTF8')) WHERE sequence=:n"
            ),
            {"n": before.sequence},
        )
        await owner.execute(
            text(
                "UPDATE private.audit_head SET hash=e.hash FROM private.audit_events e "
                "WHERE e.sequence=:n"
            ),
            {"n": before.sequence},
        )
        assert (await audit.verify(owner)).hash != before.hash
        with pytest.raises(ValueError, match="checkpoint"):
            await audit.verify(owner, before)
        await owner.rollback()
