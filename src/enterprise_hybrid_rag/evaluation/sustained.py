"""Bounded open-loop load: preserve offered requests, client drops and scheduling delay."""

import asyncio
import math
from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Literal

import httpx2
from pydantic import Field

from enterprise_hybrid_rag.evaluation.system import RequestResult


class LoadSample(RequestResult):
    sequence: int
    scheduled_ms: float
    schedule_delay_ms: float = Field(ge=0)
    outcome: Literal[
        "http", "transport_error", "client_capacity", "scheduler_late", "callback_error"
    ]
    error_type: str | None = None


async def run_paced(
    request: Callable[[int], Awaitable[RequestResult]],
    *,
    seconds: float,
    rate: float,
    max_in_flight: int,
    request_deadline_seconds: float = 90,
    clock: Callable[[], float] = perf_counter,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> list[LoadSample]:
    if not all(math.isfinite(v) and v > 0 for v in (seconds, rate, request_deadline_seconds)):
        raise ValueError("Duration, rate and timeout must be finite and positive")
    if not 1 <= max_in_flight <= 64 or seconds * rate > 100_000:
        raise ValueError("Load must have bounded concurrency and at most 100000 samples")
    start = clock()
    samples: list[LoadSample] = []
    pending: set[asyncio.Task[None]] = set()

    async def invoke(index: int, scheduled: float, delay: float) -> None:
        began = clock()
        outcome: Literal["http", "transport_error", "callback_error"]
        error_type = None
        try:
            async with asyncio.timeout(request_deadline_seconds):
                result = await request(index)
            outcome = "http" if result.status else "transport_error"
        except Exception as error:
            # The caller owns any sanitized diagnostics; never persist exception text.
            result = RequestResult(
                status=0, latency_ms=(clock() - began) * 1000, case_id=f"request-{index}"
            )
            outcome = (
                "transport_error"
                if isinstance(error, (httpx2.HTTPError, TimeoutError))
                else "callback_error"
            )
            error_type = type(error).__name__
        samples.append(
            LoadSample(
                **result.model_dump(),
                sequence=index,
                scheduled_ms=scheduled,
                schedule_delay_ms=delay,
                outcome=outcome,
                error_type=error_type,
            )
        )

    try:
        for index in range(math.ceil(seconds * rate)):
            scheduled = index / rate
            await sleep(max(0, start + scheduled - clock()))
            delay = max(0, clock() - start - scheduled)
            if delay > max(1 / rate, 1) or len(pending) >= max_in_flight:
                samples.append(
                    LoadSample(
                        status=0,
                        latency_ms=0,
                        case_id=f"request-{index}",
                        sequence=index,
                        scheduled_ms=scheduled * 1000,
                        schedule_delay_ms=delay * 1000,
                        outcome="scheduler_late" if delay > max(1 / rate, 1) else "client_capacity",
                    )
                )
                continue
            task = asyncio.create_task(invoke(index, scheduled * 1000, delay * 1000))
            pending.add(task)
            task.add_done_callback(pending.discard)
        await sleep(max(0, start + seconds - clock()))
        if pending:
            await asyncio.gather(*pending)
    finally:
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    return sorted(samples, key=lambda row: row.sequence)
