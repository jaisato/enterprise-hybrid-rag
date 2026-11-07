"""Trusted read-only verification and export of independently retainable audit checkpoints."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from typing import Literal
from uuid import UUID

from asyncpg.exceptions import PostgresError  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

from enterprise_hybrid_rag.admin import write_credentials
from enterprise_hybrid_rag.config import MigrationSettings

ZERO_HASH = bytes(32)


class Checkpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal[1] = 1
    chain_id: UUID
    sequence: int = Field(ge=0)
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")


async def verify(connection: AsyncConnection, checkpoint: Checkpoint | None = None) -> Checkpoint:
    """Caller must hold a READ ONLY REPEATABLE READ transaction for a consistent snapshot."""
    head = (await connection.execute(text("SELECT * FROM private.audit_head"))).mappings().one()
    if checkpoint is not None and checkpoint.chain_id != head["chain_id"]:
        raise ValueError("Checkpoint belongs to a different audit chain")
    previous, sequence = ZERO_HASH, 0
    matched = checkpoint is None or (checkpoint.sequence == 0 and checkpoint.hash == previous.hex())
    async with connection.stream(
        text(
            "SELECT sequence, previous_hash, hash, private.audit_payload(e) AS payload "
            "FROM private.audit_events e ORDER BY sequence"
        ).execution_options(yield_per=1000)
    ) as rows:
        async for row in rows:
            digest = hashlib.sha256(previous + row.payload.encode("utf-8")).digest()
            if row.sequence != sequence + 1 or row.previous_hash != previous or row.hash != digest:
                raise ValueError("Audit integrity verification failed")
            previous, sequence = digest, row.sequence
            if checkpoint is not None and sequence == checkpoint.sequence:
                matched = digest.hex() == checkpoint.hash
    if head["sequence"] != sequence or head["hash"] != previous or not matched:
        raise ValueError("Audit head or checkpoint does not match history")
    return Checkpoint(chain_id=head["chain_id"], sequence=sequence, hash=previous.hex())


async def inspect(url: str, checkpoint: Checkpoint | None = None) -> Checkpoint:
    engine = create_async_engine(
        url, poolclass=NullPool, hide_parameters=True, isolation_level="REPEATABLE READ"
    )
    try:
        async with engine.begin() as connection:
            await connection.execute(text("SET TRANSACTION READ ONLY"))
            await connection.execute(text("SET LOCAL statement_timeout='30s'"))
            return await verify(connection, checkpoint)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify protected audit history (trusted operator)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("verify", "checkpoint"):
        command = commands.add_parser(name)
        command.add_argument(
            "--checkpoint", type=Path, help="Previously retained trusted checkpoint"
        )
    commands.choices["checkpoint"].add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        previous = None
        if args.checkpoint:
            with args.checkpoint.open("rb") as source:
                previous = Checkpoint.model_validate_json(source.read(4097))
        settings = MigrationSettings()
        result = asyncio.run(inspect(settings.migration_database_url.get_secret_value(), previous))
        if args.command == "checkpoint":
            write_credentials(args.output, result.model_dump(mode="json"))
    except (ValueError, ValidationError, OSError, PostgresError, SQLAlchemyError):
        parser.exit(
            1, "Audit verification failed; check chain, checkpoint, configuration or output file\n"
        )
    print(json.dumps({"valid": True, **result.model_dump(mode="json")}))
