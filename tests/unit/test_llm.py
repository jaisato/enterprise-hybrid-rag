import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx2 as httpx
import pytest
from pydantic import ValidationError

from enterprise_hybrid_rag.config import LLMSettings
from enterprise_hybrid_rag.llm import MAX_RESPONSE_BYTES, ChatGenerator, LLMError


def config(**overrides: Any) -> LLMSettings:
    return LLMSettings(
        _env_file=None,
        **{"llm_base_url": "https://model.example/v1/", "llm_model": "test", **overrides},
    )


def response(**message: Any) -> dict[str, Any]:
    return {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": '{"answer":"ok"}',
                    **message,
                },
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 4, "total_tokens": 14},
    }


@pytest.mark.parametrize("api_style", ["ollama", "openai"])
async def test_explicit_schema_preserves_bounded_transport(api_style: str) -> None:
    schema = {
        "type": "object",
        "properties": {"score": {"type": "number"}},
        "required": ["score"],
        "additionalProperties": False,
    }
    seen = []

    def handle(request):
        seen.append(json.loads(request.content))
        body = (
            response(content='{"score":1}')
            if api_style == "openai"
            else {
                "message": {"role": "assistant", "content": '{"score":1}'},
                "done": True,
                "done_reason": "stop",
            }
        )
        return httpx.Response(200, json=body)

    model = ChatGenerator(
        config(llm_api_style=api_style),
        response_schema=schema,
        transport=httpx.MockTransport(handle),
    )
    try:
        assert (await model.complete("Score", "evidence")).text == '{"score":1}'
    finally:
        await model.close()
    if api_style == "ollama":
        assert seen[0]["format"] == schema
    else:
        assert seen[0]["response_format"]["json_schema"]["schema"] == schema
        assert seen[0]["response_format"]["json_schema"]["strict"] is True
    with pytest.raises(ValueError, match="JSON mode"):
        ChatGenerator(config(llm_json_mode=False), response_schema=schema)


@pytest.mark.parametrize("legacy", [True, False])
async def test_request_contract_and_lifecycle(legacy: bool) -> None:
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=response())

    model = ChatGenerator(
        config(
            llm_api_key="private-key",
            llm_json_mode=not legacy,
            llm_token_parameter="max_tokens" if legacy else "max_completion_tokens",
        ),
        transport=httpx.MockTransport(handle),
    )
    result = await model.complete("Return JSON", "question")
    assert result.text == '{"answer":"ok"}' and result.model == "test"
    assert result.usage.total_tokens == 14
    request = seen[0]
    assert str(request.url) == "https://model.example/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer private-key"
    payload = json.loads(request.content)
    assert payload["messages"][0] == {"role": "system", "content": "Return JSON"}
    assert payload["max_tokens" if legacy else "max_completion_tokens"] == 1024
    assert ("response_format" in payload) == (not legacy)
    assert "tools" not in payload and payload["stream"] is False
    await model.close()
    assert model._client.is_closed


@pytest.mark.parametrize("status", [301, 401, 429, 500, 503])
async def test_provider_errors_are_redacted_without_retries(status: int) -> None:
    calls = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, text="private-key", headers={"location": "https://evil.test"})

    model = ChatGenerator(config(), transport=httpx.MockTransport(handle))
    with pytest.raises(LLMError) as caught:
        await model.complete("JSON", "query")
    assert "private-key" not in str(caught.value) and len(calls) == 1
    assert "authorization" not in calls[0].headers
    await model.close()


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"choices": []},
        {"choices": [response()["choices"][0]] * 2},
        response(content=" "),
        response(content=None),
        response(role="user"),
        response(tool_calls=[{"id": "call"}]),
        response(function_call={}),
        response(refusal="no"),
        {"choices": [{"finish_reason": "length", "message": {}}]},
        {**response(), "usage": {"prompt_tokens": -1, "completion_tokens": 2, "total_tokens": 1}},
    ],
)
async def test_rejects_incomplete_or_unsupported_outputs(body: dict[str, Any]) -> None:
    model = ChatGenerator(
        config(), transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    )
    with pytest.raises(LLMError):
        await model.complete("JSON", "query")
    await model.close()


@pytest.mark.parametrize(
    "body,headers",
    [
        (b"{invalid JSON", {}),
        (b"x" * (MAX_RESPONSE_BYTES + 1), {}),
        (b"", {"content-encoding": "gzip"}),
    ],
)
async def test_bounded_response_parsing(body: bytes, headers: dict[str, str]) -> None:
    model = ChatGenerator(
        config(),
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=body, headers=headers)
        ),
    )
    with pytest.raises(LLMError):
        await model.complete("JSON", "query")
    await model.close()


async def test_cancellation_closes_stream_and_releases_slot() -> None:
    started, closed = asyncio.Event(), asyncio.Event()

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            started.set()
            await asyncio.Event().wait()
            yield b""

        async def aclose(self) -> None:
            closed.set()

    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return (
            httpx.Response(200, stream=Stream())
            if calls == 1
            else httpx.Response(200, json=response())
        )

    model = ChatGenerator(config(llm_max_concurrency=1), transport=httpx.MockTransport(handle))
    task = asyncio.create_task(model.complete("JSON", "query"))
    await asyncio.wait_for(started.wait(), 1)
    with pytest.raises(LLMError, match="busy"):
        await model.complete("JSON", "query")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert closed.is_set()
    assert (await model.complete("JSON", "query")).text
    await model.close()


async def test_overall_deadline_and_network_error() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.Event().wait()
        return httpx.Response(200)

    model = ChatGenerator(
        config().model_copy(update={"llm_timeout_seconds": 0.01}),
        transport=httpx.MockTransport(slow),
    )
    with pytest.raises(LLMError):
        await model.complete("JSON", "query")
    assert not model._slots.locked()
    await model.close()

    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("private-key")

    model = ChatGenerator(config(), transport=httpx.MockTransport(fail))
    with pytest.raises(LLMError) as caught:
        await model.complete("JSON", "query")
    assert "private-key" not in str(caught.value)
    await model.close()


async def test_disabled_and_input_limits_never_call_provider() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        pytest.fail("unexpected network request")

    model = ChatGenerator(LLMSettings(_env_file=None), transport=httpx.MockTransport(fail))
    with pytest.raises(LLMError, match="not configured"):
        await model.complete("JSON", "query")
    await model.close()
    model = ChatGenerator(config(), transport=httpx.MockTransport(fail))
    for system, user in [(" ", "q"), ("JSON", ""), ("JSON", "x" * 32_000)]:
        with pytest.raises(LLMError, match="input"):
            await model.complete(system, user)
    await model.close()


@pytest.mark.parametrize(
    "values",
    [
        {"llm_base_url": "file:///tmp/model"},
        {"llm_base_url": "https://u:private-key@host/v1"},
        {"llm_base_url": "https://host/v1?key=private-key"},
        {"llm_base_url": "http://[broken"},
        {"llm_base_url": "https://host:bad"},
        {"llm_base_url": "https://ho st/v1"},
        {"llm_base_url": "https://host/#fragment"},
        {"llm_model": " "},
        {"llm_model": "x\ny"},
        {"llm_model": ""},
        {"llm_timeout_seconds": 0},
        {"llm_timeout_seconds": 61},
        {"llm_max_concurrency": 0},
        {"llm_max_output_tokens": 10000},
        {"llm_token_parameter": "invented"},
    ],
)
def test_invalid_configuration_is_redacted(values: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as caught:
        config(**values)
    assert "private-key" not in str(caught.value)


def test_disabled_config_and_secret_redaction() -> None:
    assert (
        LLMSettings(_env_file=None, llm_base_url="", llm_model="", llm_api_key="").llm_base_url
        is None
    )
    with pytest.raises(ValidationError):
        LLMSettings(_env_file=None, llm_api_key="private-key")
    assert "private-key" not in repr(config(llm_api_key="private-key"))


async def test_local_reasoning_and_sampling_are_explicit_optional_controls() -> None:
    seen = []

    def handle(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=response())

    for settings in (config(), config(llm_reasoning_effort="none", llm_temperature=0, llm_seed=42)):
        model = ChatGenerator(settings, transport=httpx.MockTransport(handle))
        try:
            await model.complete("system", "question")
        finally:
            await model.close()
    assert not {"reasoning_effort", "temperature", "seed"} & seen[0].keys()
    assert seen[1]["reasoning_effort"] == "none"
    assert seen[1]["temperature"] == 0 and seen[1]["seed"] == 42


@pytest.mark.parametrize("configured", [False, True])
async def test_native_ollama_payload_and_usage(configured: bool) -> None:
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": '{"ok":true}'},
                "done": True,
                "done_reason": "stop",
                **({"prompt_eval_count": 10, "eval_count": 4} if configured else {}),
            },
        )

    settings = config(
        llm_api_style="ollama",
        llm_base_url="http://localhost:11434/api",
        llm_json_mode=configured,
        llm_reasoning_effort="none" if configured else None,
        llm_temperature=0.7 if configured else None,
        llm_seed=42 if configured else None,
    )
    model = ChatGenerator(settings, transport=httpx.MockTransport(handle))
    result = await model.complete("JSON", "question")
    await model.close()
    assert str(seen[0].url) == "http://localhost:11434/api/chat"
    payload = json.loads(seen[0].content)
    assert payload["options"]["num_predict"] == 1024
    assert "response_format" not in payload and "max_tokens" not in payload
    if configured:
        assert payload["think"] is False and payload["format"] == "json"
        assert payload["options"] == {"num_predict": 1024, "temperature": 0.7, "seed": 42}
        assert result.usage.total_tokens == 14
    else:
        assert "think" not in payload and "format" not in payload
        assert result.usage is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"done": False},
        {"done_reason": "length"},
        {"eval_count": -1},
        {"message": {"role": "assistant", "content": "ok", "tool_calls": [{}]}},
    ],
)
async def test_native_ollama_rejects_incomplete_or_unsupported_results(overrides) -> None:
    body = {
        "message": {"role": "assistant", "content": "ok"},
        "done": True,
        "done_reason": "stop",
        **overrides,
    }
    model = ChatGenerator(
        config(llm_api_style="ollama"),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)),
    )
    try:
        with pytest.raises(LLMError):
            await model.complete("JSON", "question")
    finally:
        await model.close()
