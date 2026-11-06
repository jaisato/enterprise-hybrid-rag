"""Generate local credentials without replacing existing configuration values."""

import os
import secrets
import tempfile
from io import StringIO
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL


def configure_local_environment(template: Path, target: Path) -> bool:
    if target.is_symlink():
        raise ValueError("Configure symlinked environments explicitly")
    original = target.read_text() if target.exists() else template.read_text()
    values = dotenv_values(stream=StringIO(original), interpolate=False)
    generated: dict[str, str] = {}
    for key in (
        "POSTGRES_PASSWORD",
        "RAG_APP_PASSWORD",
        "RAG_MIGRATOR_PASSWORD",
        "RAG_WORKER_PASSWORD",
    ):
        if not values.get(key):
            generated[key] = secrets.token_hex(24)
    effective = values | generated
    for key, user, password_key in (
        ("DATABASE_URL", "rag_app", "RAG_APP_PASSWORD"),
        ("MIGRATION_DATABASE_URL", "rag_migrator", "RAG_MIGRATOR_PASSWORD"),
        ("WORKER_DATABASE_URL", "rag_worker", "RAG_WORKER_PASSWORD"),
    ):
        if not values.get(key):
            generated[key] = URL.create(
                "postgresql+asyncpg",
                username=user,
                password=effective[password_key],
                host="127.0.0.1",
                port=int(
                    os.environ.get("DATABASE_PORT", effective.get("DATABASE_PORT") or "55432")
                ),
                database=effective.get("POSTGRES_DB") or "rag",
            ).render_as_string(hide_password=False)
    if not generated and target.exists():
        return False
    lines = original.splitlines()
    for key, value in generated.items():
        lines = [line for line in lines if not line.startswith(key + "=")]
        lines.append(f"{key}={value}")
    descriptor, temporary_name = tempfile.mkstemp(dir=target.parent, prefix=".env.bootstrap-")
    try:
        with os.fdopen(descriptor, "w") as output:
            output.write("\n".join(lines) + "\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_name, target)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)
    return True
