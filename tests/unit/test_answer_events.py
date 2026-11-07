import asyncio
import json
import logging
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx2 as httpx
import pytest
from fastapi import HTTPException

from enterprise_hybrid_rag import answer_streaming as streaming
from enterprise_hybrid_rag.answers import AnswerRequest, abstain
from enterprise_hybrid_rag.config import LLMSettings
from enterprise_hybrid_rag.llm import ChatGenerator


@pytest.fixture
def session() -> AsyncMock:
    session = AsyncMock(request_id=uuid4())
    session.generate.return_value = abstain(session.request_id, "no_evidence")
    return session


def parse(events: list[str]) -> list[tuple[str, dict[str, Any]]]:
    result = []
    for frame in events:
        lines = frame.strip().split("\n")
        if lines[0].startswith(":"):
            continue
        result.append((lines[1].removeprefix("event: "), json.loads(lines[2][6:])))
    return result


async def test_frames_contain_only_validated_answer_and_terminal_event(session: AsyncMock) -> None:
    frames = [
        frame async for frame in streaming.answer_events(session, AnswerRequest(query="q"), [])
    ]
    events = parse(frames)
    assert [event[0] for event in events] == ["progress", "answer", "done"]
    assert events[1][1]["reason"] == "no_evidence"
    assert all(f"id: {session.request_id}:{i}" in frame for i, frame in enumerate(frames, 1))
    encoded = streaming.event(
        "answer", {"answer": "a\n\nevent: injected\ndata: secret"}, uuid4(), 1
    )
    assert encoded.count("\nevent:") == 1 and encoded.count("\ndata:") == 1


@pytest.mark.parametrize(
    "error,status", [(HTTPException(409, "Sources changed"), 409), (ValueError("PRIVATE"), 500)]
)
async def test_error_events_do_not_publish_partial_answer(
    session: AsyncMock,
    error: Exception,
    status: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    session.generate.side_effect = error
    with caplog.at_level(logging.WARNING):
        frames = [
            frame async for frame in streaming.answer_events(session, AnswerRequest(query="q"), [])
        ]
    events = parse(frames)
    assert [item[0] for item in events] == ["progress", "error"]
    assert events[-1][1]["status_code"] == status
    assert "PRIVATE" not in "".join(frames) + caplog.text


async def test_deadline_sends_error_and_cancels_generation(
    session: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled = asyncio.Event()

    async def wait(*args: object) -> None:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    session.generate.side_effect = wait
    monkeypatch.setattr(streaming, "HEARTBEAT_SECONDS", 0.005)
    monkeypatch.setattr(streaming, "GENERATION_SECONDS", 0.025)
    frames = [
        frame async for frame in streaming.answer_events(session, AnswerRequest(query="q"), [])
    ]
    assert ": keepalive\n\n" in frames
    assert parse(frames)[-1][1]["status_code"] == 504 and cancelled.is_set()


@pytest.mark.parametrize(
    "spec,mode",
    [("2.3", "disconnect"), ("2.4", "disconnect"), ("2.4", "send_error"), ("2.4", "backpressure")],
)
async def test_asgi_disconnect_or_stalled_client_cancels_real_http_adapter(
    session: AsyncMock,
    spec: str,
    mode: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def provider(request: httpx.Request) -> httpx.Response:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
        return httpx.Response(200)

    model = ChatGenerator(
        LLMSettings(
            _env_file=None, llm_base_url="http://local/v1", llm_model="test", llm_max_concurrency=1
        ),
        transport=httpx.MockTransport(provider),
    )

    async def generate(*args: object) -> object:
        return await model.complete("JSON", "query")

    session.generate.side_effect = generate
    frames = []
    monkeypatch.setattr(streaming, "HEARTBEAT_SECONDS", 0.005)
    monkeypatch.setattr(streaming, "RESPONSE_SECONDS", 0.1)

    async def receive() -> dict[str, Any]:
        await started.wait()
        if mode != "disconnect":
            await asyncio.Event().wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        frames.append(message)
        if message.get("body") == b": keepalive\n\n":
            if mode == "send_error":
                raise OSError("disconnected")
            if mode == "backpressure":
                await asyncio.Event().wait()

    response = streaming.AnswerStreamResponse(
        streaming.answer_events(session, AnswerRequest(query="q"), []),
        media_type="text/event-stream",
    )
    await asyncio.wait_for(
        response({"type": "http", "asgi": {"spec_version": spec}}, receive, send), 1
    )
    assert started.is_set() and cancelled.is_set() and not model._slots.locked()
    assert not any(b"event: answer" in frame.get("body", b"") for frame in frames)
    await model.close()


async def test_disconnect_before_first_event_never_starts_provider(session: AsyncMock) -> None:
    async def receive() -> dict[str, Any]:
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        await asyncio.Event().wait()

    response = streaming.AnswerStreamResponse(
        streaming.answer_events(session, AnswerRequest(query="q"), [])
    )
    await asyncio.wait_for(response({"type": "http"}, receive, send), 1)
    session.generate.assert_not_called()
