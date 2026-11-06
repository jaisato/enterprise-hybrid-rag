"""Validated runtime configuration; credentials never appear in representations."""

from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def validate_postgres_url(value: SecretStr) -> SecretStr:
    try:
        url = make_url(value.get_secret_value())
    except ArgumentError:
        raise ValueError("Database URL must be a valid PostgreSQL connection URL") from None
    if url.drivername != "postgresql+asyncpg" or not url.host or not url.database:
        raise ValueError("Database URL must use postgresql+asyncpg with a host and database")
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
    database_timeout_seconds: float = Field(default=3, gt=0, le=30)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        return validate_postgres_url(value)


class MigrationSettings(BaseSettings):
    """Privileged credentials are loaded only by explicit administration commands."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    migration_database_url: SecretStr

    @field_validator("migration_database_url")
    @classmethod
    def validate_migration_url(cls, value: SecretStr) -> SecretStr:
        return validate_postgres_url(value)


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    worker_database_url: SecretStr
    worker_poll_seconds: float = Field(default=2, gt=0, le=60)
    worker_parse_timeout_seconds: float = Field(default=40, gt=0, le=60)

    @field_validator("worker_database_url")
    @classmethod
    def validate_worker_url(cls, value: SecretStr) -> SecretStr:
        return validate_postgres_url(value)
