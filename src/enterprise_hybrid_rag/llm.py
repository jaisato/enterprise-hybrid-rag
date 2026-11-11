"""Bounded, cancellable Chat Completions transport; no tools or implicit provider."""

import asyncio
from typing import Literal, Protocol

import httpx2 as httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from enterprise_hybrid_rag.config import LLMSettings

MAX_INPUT_CHARACTERS = 32_000
MAX_RESPONSE_BYTES = 262_144


class LLMError(Exception):
    """Safe to expose; never includes provider output, URLs, prompts or credentials."""


class Usage(BaseModel):
    model_config = ConfigDict(strict=True)
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)


class Completion(BaseModel):
    text: str
    model: str
    usage: Usage | None = None


class Generator(Protocol):
    async def complete(self, system: str, user: str) -> Completion: ...

    async def close(self) -> None: ...


class _Message(BaseModel):
    model_config = ConfigDict(strict=True)
    role: Literal["assistant"]
    content: str = Field(min_length=1, max_length=32_000)
    refusal: str | None = None
    tool_calls: list[object] | None = None
    function_call: object | None = None


class _Choice(BaseModel):
    finish_reason: Literal["stop"]
    message: _Message


class _Response(BaseModel):
    choices: list[_Choice] = Field(min_length=1, max_length=1)
    usage: Usage | None = None


class _OllamaResponse(BaseModel):
    model_config = ConfigDict(strict=True)
    message: _Message
    done: Literal[True]
    done_reason: Literal["stop"]
    prompt_eval_count: int | None = Field(default=None, ge=0)
    eval_count: int | None = Field(default=None, ge=0)


class ChatGenerator:
    def __init__(
        self,
        config: LLMSettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        response_schema: dict[str, object] | None = None,
    ) -> None:
        if response_schema is not None and not config.llm_json_mode:
            raise ValueError("A response schema requires JSON mode")
        self._config = config
        self._response_schema = response_schema
        self._slots = asyncio.Semaphore(config.llm_max_concurrency)
        self._client = httpx.AsyncClient(
            timeout=config.llm_timeout_seconds,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            limits=httpx.Limits(
                max_connections=config.llm_max_concurrency,
                max_keepalive_connections=config.llm_max_concurrency,
            ),
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def complete(self, system: str, user: str) -> Completion:
        config = self._config
        if config.llm_base_url is None or config.llm_model is None:
            raise LLMError("Generation provider is not configured")
        if not system.strip() or not user.strip() or len(system) + len(user) > MAX_INPUT_CHARACTERS:
            raise LLMError("Generation input exceeds supported limits")
        if self._slots.locked():
            raise LLMError("Generation provider is busy")
        headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
        if config.llm_api_key is not None:
            headers["Authorization"] = f"Bearer {config.llm_api_key.get_secret_value()}"
        payload: dict[str, object] = {
            "model": config.llm_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            config.llm_token_parameter: config.llm_max_output_tokens,
        }
        if config.llm_json_mode:
            payload["response_format"] = {"type": "json_object"}
            if self._response_schema is not None:
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "response",
                        "strict": True,
                        "schema": self._response_schema,
                    },
                }
        for name, value in (
            ("reasoning_effort", config.llm_reasoning_effort),
            ("temperature", config.llm_temperature),
            ("seed", config.llm_seed),
        ):
            if value is not None:
                payload[name] = value
        endpoint = "chat/completions"
        if config.llm_api_style == "ollama":
            endpoint = "chat"
            options: dict[str, object] = {"num_predict": config.llm_max_output_tokens}
            for name, value in (("temperature", config.llm_temperature), ("seed", config.llm_seed)):
                if value is not None:
                    options[name] = value
            payload = {
                "model": config.llm_model,
                "messages": payload["messages"],
                "stream": False,
                "options": options,
            }
            if config.llm_reasoning_effort is not None:
                payload["think"] = (
                    False if config.llm_reasoning_effort == "none" else config.llm_reasoning_effort
                )
            if config.llm_json_mode:
                payload["format"] = self._response_schema if self._response_schema else "json"
        try:
            async with self._slots, asyncio.timeout(config.llm_timeout_seconds):
                async with self._client.stream(
                    "POST", f"{config.llm_base_url}/{endpoint}", headers=headers, json=payload
                ) as response:
                    if response.status_code != 200:
                        raise LLMError("Generation provider temporarily unavailable")
                    if response.headers.get("content-encoding", "identity") != "identity":
                        raise LLMError("Generation provider returned an unsupported response")
                    data = bytearray()
                    async for part in response.aiter_bytes(chunk_size=8192):
                        if len(data) + len(part) > MAX_RESPONSE_BYTES:
                            raise LLMError("Generation response exceeds supported limits")
                        data.extend(part)
                    if config.llm_api_style == "ollama":
                        native = _OllamaResponse.model_validate_json(data)
                        message = native.message
                        usage = None
                        if native.prompt_eval_count is not None and native.eval_count is not None:
                            usage = Usage(
                                prompt_tokens=native.prompt_eval_count,
                                completion_tokens=native.eval_count,
                                total_tokens=native.prompt_eval_count + native.eval_count,
                            )
                    else:
                        result = _Response.model_validate_json(data)
                        message = result.choices[0].message
                        usage = result.usage
                    if (
                        not message.content.strip()
                        or message.refusal
                        or message.tool_calls
                        or message.function_call is not None
                    ):
                        raise LLMError("Generation provider returned an unsupported response")
                    return Completion(text=message.content, model=config.llm_model, usage=usage)
        except (httpx.HTTPError, TimeoutError, ValidationError, ValueError):
            raise LLMError("Generation provider temporarily unavailable") from None
