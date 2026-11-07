"""SSE progress and validated answers, with cancellation on every ASGI disconnect path."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from typing import cast
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Request
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from enterprise_hybrid_rag.answers import AnswerRequest
from enterprise_hybrid_rag.answers_api import AnswerSession, Credentials
from enterprise_hybrid_rag.retrieval import SearchHit

router = APIRouter(prefix="/v1", tags=["answers"])
logger = logging.getLogger(__name__)
HEARTBEAT_SECONDS = 10.0
GENERATION_SECONDS = 70.0
RESPONSE_SECONDS = 90.0


def event(name: str, data: dict[str, object], request_id: UUID, sequence: int) -> str:
    # JSON escapes embedded newlines, so provider/document text cannot inject SSE events.
    return (
        f"id: {request_id}:{sequence}\nevent: {name}\n"
        f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
    )


async def answer_events(
    session: AnswerSession, body: AnswerRequest, evidence: list[SearchHit]
) -> AsyncGenerator[str, None]:
    yield event(
        "progress",
        {"stage": "generating", "request_id": str(session.request_id)},
        session.request_id,
        1,
    )
    task = asyncio.create_task(session.generate(body, evidence))
    try:
        async with asyncio.timeout(GENERATION_SECONDS):
            while not task.done():
                done, _ = await asyncio.wait({task}, timeout=HEARTBEAT_SECONDS)
                if not done:
                    yield ": keepalive\n\n"
            answer = await task
        yield event("answer", answer.model_dump(mode="json"), session.request_id, 2)
        yield event("done", {"request_id": str(session.request_id)}, session.request_id, 3)
    except HTTPException as error:
        yield event(
            "error",
            {
                "request_id": str(session.request_id),
                "status_code": error.status_code,
                "detail": error.detail,
            },
            session.request_id,
            2,
        )
    except TimeoutError:
        yield event(
            "error",
            {
                "request_id": str(session.request_id),
                "status_code": 504,
                "detail": "Answer generation timed out",
            },
            session.request_id,
            2,
        )
    except Exception:
        logger.warning("answer_stream_failed")
        yield event(
            "error",
            {
                "request_id": str(session.request_id),
                "status_code": 500,
                "detail": "Answer temporarily unavailable",
            },
            session.request_id,
            2,
        )
    finally:
        task.cancel()
        # AnyIO uses level cancellation. Shield only cleanup, never the generation itself.
        with anyio.CancelScope(shield=True):
            await asyncio.gather(task, return_exceptions=True)


class AnswerStreamResponse(StreamingResponse):
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Listen explicitly even on ASGI >=2.4: send() may not report a disconnected
        # client until the next heartbeat. Always close an iterator suspended at yield.
        try:
            with anyio.move_on_after(RESPONSE_SECONDS):
                async with anyio.create_task_group() as group:

                    async def stream() -> None:
                        try:
                            await self.stream_response(send)
                        except OSError:
                            pass  # Broken connection; cancellation below releases generation.
                        finally:
                            group.cancel_scope.cancel()

                    group.start_soon(stream)
                    await self.listen_for_disconnect(receive)
                    group.cancel_scope.cancel()
        finally:
            with anyio.CancelScope(shield=True):
                await cast(AsyncGenerator[str, None], self.body_iterator).aclose()


@router.post("/tenants/{tenant_id}/answers/stream", response_class=StreamingResponse)
async def answer_stream(
    tenant_id: UUID, body: AnswerRequest, request: Request, credentials: Credentials
) -> StreamingResponse:
    session = AnswerSession(request, credentials, tenant_id)
    # Authentication, authorization and index failures retain normal HTTP error statuses.
    evidence = await session.prepare(body)
    return AnswerStreamResponse(
        answer_events(session, body, evidence),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "X-Request-ID": str(session.request_id),
        },
    )
