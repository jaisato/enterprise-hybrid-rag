"""Explicit local identity administration, never loaded with migration credentials by the API."""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from uuid import UUID

from asyncpg.exceptions import PostgresError  # type: ignore[import-untyped]
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from enterprise_hybrid_rag.access import Role, set_credential
from enterprise_hybrid_rag.config import MigrationSettings
from enterprise_hybrid_rag.tokens import generate_token, token_digest


async def create_tenant(connection: AsyncConnection, name: str) -> UUID:
    return cast(
        UUID,
        await connection.scalar(
            text("INSERT INTO private.tenants (name) VALUES (:name) RETURNING id"), {"name": name}
        ),
    )


async def create_user(connection: AsyncConnection, name: str, tenant_id: UUID, role: Role) -> UUID:
    user_id = cast(
        UUID,
        await connection.scalar(
            text("INSERT INTO private.users (display_name) VALUES (:name) RETURNING id"),
            {"name": name},
        ),
    )
    await grant_role(connection, user_id, tenant_id, role)
    return user_id


async def grant_role(
    connection: AsyncConnection, user_id: UUID, tenant_id: UUID, role: Role
) -> None:
    await connection.execute(
        text(
            "INSERT INTO private.memberships (user_id, tenant_id, role) "
            "VALUES (:user, :tenant, CAST(:role AS rag.member_role)) "
            "ON CONFLICT (user_id, tenant_id) DO UPDATE SET role = EXCLUDED.role"
        ),
        {"user": user_id, "tenant": tenant_id, "role": role.value},
    )


async def issue_token(
    connection: AsyncConnection, user_id: UUID, ttl_hours: int = 1
) -> dict[str, str]:
    if not 1 <= ttl_hours <= 24:
        raise ValueError("Credential lifetime must be between 1 and 24 hours")
    token = generate_token()
    expires = datetime.now(UTC) + timedelta(hours=ttl_hours)
    token_id = await connection.scalar(
        text(
            "INSERT INTO private.api_tokens (user_id, digest, expires_at) "
            "SELECT id, :digest, :expires FROM private.users WHERE id = :user AND is_active "
            "RETURNING id"
        ),
        {"digest": token_digest(token), "expires": expires, "user": user_id},
    )
    if token_id is None:
        raise ValueError("Active user not found")
    return {
        "token_id": str(token_id),
        "user_id": str(user_id),
        "access_token": token,
        "token_type": "Bearer",
        "expires_at": expires.isoformat(),
    }


def write_credentials(path: Path, payload: object) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "w") as output:
        json.dump(payload, output, indent=2)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())


async def seed_demo(connection: AsyncConnection) -> dict[str, object]:
    tenant = await create_tenant(connection, "Demo enterprise")
    other_tenant = await create_tenant(connection, "Isolated enterprise")
    accounts: dict[str, dict[str, str]] = {}
    for name, role, target in (
        ("viewer", Role.VIEWER, tenant),
        ("editor", Role.EDITOR, tenant),
        ("admin", Role.ADMIN, tenant),
        ("outsider", Role.ADMIN, other_tenant),
    ):
        user = await create_user(connection, name, target, role)
        accounts[name] = await issue_token(connection, user)
    await set_credential(connection, token_digest(accounts["admin"]["access_token"]))
    documents: dict[str, str] = {}
    for role in Role:
        document_id = await connection.scalar(
            text(
                "INSERT INTO rag.documents (tenant_id, title, required_role) "
                "VALUES (:tenant, :title, CAST(:role AS rag.member_role)) RETURNING id"
            ),
            {"tenant": tenant, "title": f"Synthetic {role.value} document", "role": role.value},
        )
        documents[role.value] = str(document_id)
    await set_credential(connection, token_digest(accounts["outsider"]["access_token"]))
    other_document = await connection.scalar(
        text("INSERT INTO rag.documents (tenant_id, title) VALUES (:tenant, :title) RETURNING id"),
        {"tenant": other_tenant, "title": "Isolated synthetic document"},
    )
    return {
        "tenant_id": str(tenant),
        "other_tenant_id": str(other_tenant),
        "accounts": accounts,
        "documents": documents,
        "other_document_id": str(other_document),
    }


async def run_admin(args: argparse.Namespace, url: str) -> dict[str, str]:
    engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.begin() as connection:
            if args.command == "limits":
                await connection.execute(
                    text(
                        "INSERT INTO private.tenant_limits"
                        "(tenant_id,requests_per_minute,max_concurrent) "
                        "VALUES(:tenant,:rate,:capacity) ON CONFLICT(tenant_id) DO UPDATE SET "
                        "requests_per_minute=EXCLUDED.requests_per_minute, "
                        "max_concurrent=EXCLUDED.max_concurrent"
                    ),
                    {
                        "tenant": args.tenant,
                        "rate": args.requests_per_minute,
                        "capacity": args.max_concurrent,
                    },
                )
                return {"status": "ok"}
            if args.command == "tenant":
                return {"tenant_id": str(await create_tenant(connection, args.name))}
            if args.command == "user":
                user = await create_user(connection, args.name, args.tenant, Role(args.role))
                return {"user_id": str(user)}
            if args.command == "grant":
                await grant_role(connection, args.user, args.tenant, Role(args.role))
            elif args.command == "revoke":
                await connection.execute(
                    text(
                        "UPDATE private.api_tokens SET revoked_at = statement_timestamp() "
                        "WHERE id = :token"
                    ),
                    {"token": args.token},
                )
            elif args.command == "disable":
                await connection.execute(
                    text("UPDATE private.users SET is_active = false WHERE id = :user"),
                    {"user": args.user},
                )
            else:
                payload = (
                    await issue_token(connection, args.user, args.ttl_hours)
                    if args.command == "token"
                    else await seed_demo(connection)
                )
                write_credentials(args.output, payload)
                return {"credentials_file": str(args.output)}
            return {"status": "ok"}
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Trusted local identity administration")
    commands = parser.add_subparsers(dest="command", required=True)
    limits = commands.add_parser("limits")
    limits.add_argument("--tenant", type=UUID, required=True)
    limits.add_argument("--requests-per-minute", type=int, choices=range(1, 601), default=30)
    limits.add_argument("--max-concurrent", type=int, choices=range(1, 9), default=2)
    tenant = commands.add_parser("tenant")
    tenant.add_argument("--name", required=True)
    user = commands.add_parser("user")
    user.add_argument("--name", required=True)
    for command_parser in (user, commands.add_parser("grant")):
        command_parser.add_argument("--tenant", type=UUID, required=True)
        command_parser.add_argument("--role", choices=tuple(Role), required=True)
    for name in ("grant", "token", "disable"):
        command_parser = commands.choices[name] if name == "grant" else commands.add_parser(name)
        command_parser.add_argument("--user", type=UUID, required=True)
    token = commands.choices["token"]
    token.add_argument("--ttl-hours", type=int, choices=range(1, 25), default=1)
    for command_parser in (token, commands.add_parser("demo")):
        command_parser.add_argument("--output", type=Path, required=True)
    commands.add_parser("revoke").add_argument("--token", type=UUID, required=True)
    args = parser.parse_args()
    try:
        settings = MigrationSettings()
        result = asyncio.run(run_admin(args, settings.migration_database_url.get_secret_value()))
    except (ValidationError, ValueError, OSError, PostgresError, SQLAlchemyError):
        parser.exit(1, "Administration failed; check configuration, identifiers and output file\n")
    print(json.dumps(result))
