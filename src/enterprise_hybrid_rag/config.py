"""Validated runtime configuration; credentials never appear in representations."""

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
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


class LLMSettings(BaseSettings):
    """Operator-only provider configuration. Empty configuration performs no network I/O."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    llm_base_url: str | None = None
    llm_model: str | None = Field(default=None, max_length=128)
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = Field(default=30, ge=1, le=60)
    llm_max_output_tokens: int = Field(default=1024, ge=128, le=4096)
    llm_max_concurrency: int = Field(default=2, ge=1, le=8)
    llm_token_parameter: Literal["max_completion_tokens", "max_tokens"] = "max_completion_tokens"
    llm_json_mode: bool = True
    llm_api_style: Literal["openai", "ollama"] = "openai"
    llm_reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] | None = None
    llm_temperature: float | None = Field(default=None, ge=0, le=2, allow_inf_nan=False)
    llm_seed: int | None = Field(default=None, ge=0, le=2**31 - 1)

    @field_validator(
        "llm_base_url",
        "llm_model",
        "llm_api_key",
        "llm_reasoning_effort",
        "llm_temperature",
        "llm_seed",
        mode="before",
    )
    @classmethod
    def empty_to_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("llm_base_url")
    @classmethod
    def validate_llm_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            url = urlsplit(value)
            valid = (
                url.scheme in {"http", "https"}
                and url.hostname
                and not url.username
                and not url.password
                and not url.query
                and not url.fragment
                and not any(char.isspace() or ord(char) < 32 for char in value)
            )
            _ = url.port
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("LLM base URL must be HTTP(S) without credentials, query or fragment")
        return value.rstrip("/")

    @field_validator("llm_model")
    @classmethod
    def validate_llm_model(cls, value: str | None) -> str | None:
        if value is not None and (not value.strip() or any(ord(c) < 32 for c in value)):
            raise ValueError("LLM model must be a nonblank identifier")
        return value

    @model_validator(mode="after")
    def validate_provider(self) -> "LLMSettings":
        if bool(self.llm_base_url) != bool(self.llm_model):
            raise ValueError("Configure both LLM_BASE_URL and LLM_MODEL, or neither")
        if self.llm_api_key is not None and not self.llm_base_url:
            raise ValueError("LLM_API_KEY requires an explicitly configured provider")
        return self


class Settings(LLMSettings):
    rerank_cache_entries: int = Field(default=2048, ge=0, le=8192)
    answer_mode: Literal["extractive", "abstractive"] = "extractive"
    ui_directory: Path | None = None

    @field_validator("ui_directory", mode="before")
    @classmethod
    def empty_ui_directory(cls, value: object) -> object:
        return None if value == "" else value

    answer_min_rerank_score: float = Field(default=0, ge=-100, le=100, allow_inf_nan=False)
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
