"""Create and validate deployment inputs without printing credentials."""

import argparse
import ipaddress
import os
import re
import secrets
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pydantic import ValidationError

from enterprise_hybrid_rag.config import Settings

PASSWORD_KEYS = (
    "POSTGRES_PASSWORD",
    "RAG_APP_PASSWORD",
    "RAG_MIGRATOR_PASSWORD",
    "RAG_WORKER_PASSWORD",
)
IMAGE = re.compile(r"ghcr\.io/[a-z0-9][a-z0-9._/-]*@sha256:[0-9a-f]{64}")
HOST = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}")


def validate(values: dict[str, str | None], *, allow_local: bool = False) -> list[str]:
    errors = []
    if IMAGE.fullmatch(values.get("APP_IMAGE") or "") is None:
        errors.append("APP_IMAGE must be a GHCR repository pinned by sha256 digest")
    host = values.get("PUBLIC_HOST") or ""
    if not (allow_local and host == "localhost") and HOST.fullmatch(host) is None:
        errors.append("PUBLIC_HOST must be a DNS hostname without scheme, path or port")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        errors.append("PUBLIC_HOST must be a DNS hostname")
    passwords = [values.get(key) or "" for key in PASSWORD_KEYS]
    if any(re.fullmatch(r"[0-9a-f]{48,128}", password) is None for password in passwords):
        errors.append("Database passwords must contain 48-128 lowercase hex characters")
    if len(set(passwords)) != len(passwords):
        errors.append("Database roles must have distinct passwords")
    try:
        # Provide every field explicitly so ambient .env/process values cannot override this file.
        runtime: dict[str, Any] = {
            name: field.get_default()
            for name, field in Settings.model_fields.items()
            if not field.is_required()
        }
        runtime.update(
            database_url="postgresql+asyncpg://validation@localhost/validation",
            app_env="production",
        )
        for name in Settings.model_fields:
            if name.startswith("llm_") or name in {"answer_min_rerank_score", "answer_mode"}:
                value = values.get(name.upper())
                if value:
                    runtime[name] = value
        Settings(_env_file=None, **runtime)
    except ValidationError:
        errors.append(
            "Generation configuration invalid; configure the provider or leave it disabled"
        )
    return errors


def initialize(path: Path, image: str, host: str, *, allow_local: bool = False) -> None:
    values: dict[str, str | None] = {"APP_IMAGE": image, "PUBLIC_HOST": host}
    values.update({key: secrets.token_hex(24) for key in PASSWORD_KEYS})
    if errors := validate(values, allow_local=allow_local):
        raise ValueError("; ".join(errors))
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as output:
        output.write("# Private deployment inputs. Do not commit or print this file.\n")
        output.write("\n".join(f"{key}={value}" for key, value in values.items()))
        output.write("\nLLM_BASE_URL=\nLLM_MODEL=\nLLM_API_KEY=\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init", "check"))
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--image")
    parser.add_argument("--host")
    parser.add_argument(
        "--allow-local", action="store_true", help="Allow localhost for a disposable TLS drill"
    )
    args = parser.parse_args()
    try:
        if args.command == "init":
            if not args.image or not args.host:
                parser.error("init requires --image and --host")
            initialize(args.env_file, args.image, args.host, allow_local=args.allow_local)
        else:
            if args.env_file.stat().st_mode & 0o077:
                raise ValueError("Environment file must be private (chmod 600)")
            values = dict(dotenv_values(args.env_file, interpolate=False))
            if args.image:
                values["APP_IMAGE"] = args.image
            errors = validate(values, allow_local=args.allow_local)
            if errors:
                raise ValueError("; ".join(errors))
    except (OSError, ValueError) as error:
        parser.exit(
            1,
            f"Deployment configuration rejected: {type(error).__name__}. "
            "Check path, mode and documented input format.\n",
        )
    print("Deployment inputs valid; no remote resources have been created.")


if __name__ == "__main__":
    main()
