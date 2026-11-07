from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.tokens import token_digest

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "name,expected", [("viewer", 1), ("editor", 2), ("admin", 3), ("outsider", 1)]
)
async def test_raw_sql_without_tenant_filter_still_obeys_rls(
    integration_url: str, auth_data: dict[str, Any], name: str, expected: int
) -> None:
    engine = create_async_engine(integration_url)
    try:
        async with engine.begin() as connection:
            await set_credential(
                connection, token_digest(auth_data["accounts"][name]["access_token"])
            )
            rows = (await connection.execute(text("SELECT * FROM rag.documents"))).mappings().all()
            assert len(rows) == expected
            tenant = auth_data["other_tenant_id"] if name == "outsider" else auth_data["tenant_id"]
            assert {str(row["tenant_id"]) for row in rows} == {tenant}
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "setting,value",
    [
        ("app.token_digest", "bad"),
        ("app.token_digest", "0" * 64),
        ("app.user_id", "admin"),
        ("app.role", "admin"),
    ],
)
async def test_forged_context_cannot_replace_a_valid_credential(
    integration_url: str, setting: str, value: str
) -> None:
    engine = create_async_engine(integration_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("SELECT set_config(:setting, :value, true)"),
                {"setting": setting, "value": value},
            )
            assert await connection.scalar(text("SELECT count(*) FROM rag.documents")) == 0
            assert await connection.scalar(text("SELECT rag.current_actor()")) is None
    finally:
        await engine.dispose()


@pytest.mark.parametrize("rollback", [False, True])
async def test_pooled_connections_clear_identity_after_commit_and_rollback(
    integration_url: str, auth_data: dict[str, Any], rollback: bool
) -> None:
    engine = create_async_engine(integration_url, pool_size=1, max_overflow=0)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            await set_credential(
                connection, token_digest(auth_data["accounts"]["admin"]["access_token"])
            )
            assert await connection.scalar(text("SELECT count(*) FROM rag.documents")) == 3
            if rollback:
                await transaction.rollback()
            else:
                await transaction.commit()
        async with engine.connect() as reused:
            assert await reused.scalar(text("SELECT rag.current_actor()")) is None
            assert await reused.scalar(text("SELECT count(*) FROM rag.documents")) == 0
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT * FROM private.users",
        "SELECT digest FROM private.api_tokens",
        "SELECT * FROM private.memberships",
        "SELECT * FROM private.audit_events",
        "DELETE FROM private.audit_events",
        "CREATE TABLE public.runtime_owned (id int)",
        "ALTER TABLE rag.documents DISABLE ROW LEVEL SECURITY",
        "TRUNCATE rag.documents",
        "SET ROLE rag_migrator",
        "CREATE TEMP TABLE runtime_owned (id int)",
    ],
)
async def test_application_role_cannot_access_private_data_or_change_security(
    integration_url: str, statement: str
) -> None:
    engine = create_async_engine(integration_url)
    try:
        with pytest.raises(DBAPIError):
            async with engine.begin() as connection:
                await connection.execute(text(statement))
    finally:
        await engine.dispose()


async def test_turning_off_row_security_does_not_bypass_policy(
    integration_url: str, auth_data: dict[str, Any]
) -> None:
    engine = create_async_engine(integration_url)
    try:
        with pytest.raises(DBAPIError):
            async with engine.begin() as connection:
                await connection.execute(text("SET LOCAL row_security = off"))
                await connection.execute(text("SELECT * FROM rag.documents"))
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "name,role,foreign,spoof,allowed",
    [
        ("viewer", "viewer", False, False, False),
        ("editor", "viewer", False, False, True),
        ("editor", "editor", False, False, True),
        ("editor", "admin", False, False, False),
        ("admin", "admin", False, False, True),
        ("admin", "viewer", True, False, False),
        ("editor", "viewer", False, True, False),
    ],
)
async def test_raw_inserts_enforce_tenant_role_and_creator(
    integration_url: str,
    auth_data: dict[str, Any],
    name: str,
    role: str,
    foreign: bool,
    spoof: bool,
    allowed: bool,
) -> None:
    engine = create_async_engine(integration_url)

    async def insert() -> None:
        async with engine.begin() as connection:
            account = auth_data["accounts"][name]
            await set_credential(connection, token_digest(account["access_token"]))
            await connection.execute(
                text(
                    "INSERT INTO rag.documents (tenant_id, title, required_role, created_by) "
                    "VALUES (:tenant, :title, CAST(:role AS rag.member_role), :creator)"
                ),
                {
                    "tenant": UUID(
                        auth_data["other_tenant_id"] if foreign else auth_data["tenant_id"]
                    ),
                    "title": "Synthetic insertion",
                    "role": role,
                    "creator": UUID(
                        auth_data["accounts"]["admin"]["user_id"] if spoof else account["user_id"]
                    ),
                },
            )

    try:
        if allowed:
            await insert()
        else:
            with pytest.raises(DBAPIError):
                await insert()
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    "column,value",
    [
        ("required_role", "'viewer'"),
        ("tenant_id", "gen_random_uuid()"),
        ("created_by", "gen_random_uuid()"),
    ],
)
async def test_security_columns_cannot_be_updated_by_runtime_role(
    integration_url: str, auth_data: dict[str, Any], column: str, value: str
) -> None:
    engine = create_async_engine(integration_url)
    try:
        with pytest.raises(DBAPIError):
            async with engine.begin() as connection:
                await set_credential(
                    connection, token_digest(auth_data["accounts"]["admin"]["access_token"])
                )
                await connection.execute(text(f"UPDATE rag.documents SET {column} = {value}"))
    finally:
        await engine.dispose()


async def test_editor_can_update_title_but_only_admin_can_delete(
    integration_url: str, auth_data: dict[str, Any]
) -> None:
    engine = create_async_engine(integration_url)
    try:
        async with engine.begin() as connection:
            await set_credential(
                connection, token_digest(auth_data["accounts"]["editor"]["access_token"])
            )
            updated = await connection.execute(
                text("UPDATE rag.documents SET title='Updated synthetic title'")
            )
            assert updated.rowcount == 2
            deleted = await connection.execute(text("DELETE FROM rag.documents"))
            assert deleted.rowcount == 0
            assert (
                await connection.execute(
                    text("SELECT * FROM rag.list_members(:tenant)"),
                    {"tenant": UUID(auth_data["tenant_id"])},
                )
            ).all() == []
            await set_credential(
                connection, token_digest(auth_data["accounts"]["admin"]["access_token"])
            )
            deleted = await connection.execute(text("DELETE FROM rag.documents"))
            assert deleted.rowcount == 3
    finally:
        await engine.dispose()


async def test_security_definers_are_private_and_use_fixed_search_path(
    owner: AsyncConnection,
) -> None:
    rows = (
        (
            await owner.execute(
                text(
                    "SELECT p.prosecdef, p.proconfig, p.proacl FROM pg_proc AS p "
                    "JOIN pg_namespace AS n ON n.oid=p.pronamespace WHERE n.nspname='rag'"
                )
            )
        )
        .mappings()
        .all()
    )
    assert len(rows) == 11
    assert all(row["prosecdef"] and row["proconfig"] == ["search_path=pg_catalog"] for row in rows)
    assert all(not any(entry.startswith("=") for entry in row["proacl"]) for row in rows)
    assert await owner.scalar(text("SELECT count(*) FROM rag.documents")) == 0
    assert await owner.scalar(
        text("SELECT relforcerowsecurity FROM pg_class WHERE oid='rag.documents'::regclass")
    )


async def test_audit_append_requires_authenticated_context(integration_url: str) -> None:
    engine = create_async_engine(integration_url)
    try:
        with pytest.raises(DBAPIError):
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "SELECT rag.record_audit_event(gen_random_uuid(), NULL, NULL, "
                        "'identity.read', 'allowed')"
                    )
                )
    finally:
        await engine.dispose()
