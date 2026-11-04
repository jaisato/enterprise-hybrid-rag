"""Packaged Alembic entry point, using migration credentials separately from the API."""

import argparse
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import ValidationError

from enterprise_hybrid_rag.config import MigrationSettings


def migration_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    config.attributes["database_url"] = url
    return config


def main() -> None:
    parser = argparse.ArgumentParser(description="Explicit PostgreSQL schema migrations")
    parser.add_argument("command", choices=("upgrade", "downgrade", "current"))
    parser.add_argument("revision", nargs="?")
    args = parser.parse_args()
    if args.command == "downgrade" and args.revision is None:
        parser.error("downgrade requires an explicit revision")
    try:
        settings = MigrationSettings()
    except ValidationError:
        parser.error("Set a valid MIGRATION_DATABASE_URL; no application credentials are used")
    config = migration_config(settings.migration_database_url.get_secret_value())
    if args.command == "current":
        command.current(config)
    elif args.command == "upgrade":
        command.upgrade(config, args.revision or "head")
    else:
        command.downgrade(config, args.revision)
