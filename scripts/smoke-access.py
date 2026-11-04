"""Exercise Docker HTTP authorization with disposable identities; never print credentials."""

import asyncio
import json
import urllib.error
import urllib.request
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.admin import seed_demo
from enterprise_hybrid_rag.config import MigrationSettings
from enterprise_hybrid_rag.tokens import token_digest


def fetch(request: urllib.request.Request) -> tuple[int, object]:
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, None


async def exercise() -> None:
    settings = MigrationSettings()
    engine = create_async_engine(
        settings.migration_database_url.get_secret_value(), poolclass=NullPool, hide_parameters=True
    )
    payload = None
    try:
        async with engine.begin() as connection:
            payload = await seed_demo(connection)
        accounts = payload["accounts"]
        base = f"http://api:8000/v1/tenants/{payload['tenant_id']}"
        for name, expected_status, expected_count in (
            ("viewer", 200, 1),
            ("editor", 200, 2),
            ("admin", 200, 3),
            ("outsider", 403, None),
        ):
            request = urllib.request.Request(
                base + "/documents",
                headers={"Authorization": "Bearer " + accounts[name]["access_token"]},
            )
            status, documents = await asyncio.to_thread(fetch, request)
            assert status == expected_status, f"Unexpected authorization status for {name}"
            if expected_count is not None:
                assert isinstance(documents, list)
                assert len(documents) == expected_count, f"Unexpected document scope for {name}"
            print(f"{name}: HTTP {status}; authorization smoke passed")
    finally:
        if payload is not None:
            async with engine.begin() as connection:
                for name, tenant_key in (("admin", "tenant_id"), ("outsider", "other_tenant_id")):
                    await set_credential(
                        connection, token_digest(payload["accounts"][name]["access_token"])
                    )
                    await connection.execute(
                        text("DELETE FROM rag.documents WHERE tenant_id=:tenant"),
                        {"tenant": UUID(payload[tenant_key])},
                    )
                users = [UUID(account["user_id"]) for account in payload["accounts"].values()]
                for table, column in (
                    ("audit_events", "actor_id"),
                    ("api_tokens", "user_id"),
                    ("memberships", "user_id"),
                    ("users", "id"),
                ):
                    await connection.execute(
                        text(f"DELETE FROM private.{table} WHERE {column}=ANY(:users)"),
                        {"users": users},
                    )
                await connection.execute(
                    text("DELETE FROM private.tenants WHERE id=ANY(:tenants)"),
                    {"tenants": [UUID(payload["tenant_id"]), UUID(payload["other_tenant_id"])]},
                )
        await engine.dispose()


asyncio.run(exercise())
