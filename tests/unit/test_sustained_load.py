import asyncio

import pytest

from enterprise_hybrid_rag.evaluation.sustained import run_paced
from enterprise_hybrid_rag.evaluation.system import RequestResult, summarize_requests


class Clock:
    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.now = 0.0
        self.gate = gate

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        if self.gate is not None and self.now >= 1:
            self.gate.set()
        await asyncio.sleep(0)


async def test_open_loop_preserves_http_errors_and_schedule() -> None:
    clock = Clock()

    async def request(index):
        return RequestResult(status=503 if index == 1 else 200, latency_ms=5, case_id=str(index))

    rows = await run_paced(
        request, seconds=1, rate=4, max_in_flight=4, clock=lambda: clock.now, sleep=clock.sleep
    )
    assert [r.scheduled_ms for r in rows] == [0, 250, 500, 750]
    assert all(r.schedule_delay_ms == 0 for r in rows)
    assert summarize_requests(rows, 1)["error_rate"] == 0.25
    assert clock.now == 1


async def test_client_capacity_is_not_an_unbounded_queue_or_silent_drop() -> None:
    gate = asyncio.Event()
    clock = Clock(gate)
    calls = []

    async def request(index):
        calls.append(index)
        await gate.wait()
        return RequestResult(status=200, latency_ms=1000, case_id=str(index))

    rows = await run_paced(
        request, seconds=1, rate=4, max_in_flight=1, clock=lambda: clock.now, sleep=clock.sleep
    )
    assert calls == [0]
    assert [r.outcome for r in rows] == ["http", *["client_capacity"] * 3]
    assert summarize_requests(rows, 1)["error_rate"] == 0.75


async def test_callback_failures_do_not_expose_details() -> None:
    clock = Clock()

    async def request(index):
        raise RuntimeError("private token")

    rows = await run_paced(
        request, seconds=1, rate=1, max_in_flight=1, clock=lambda: clock.now, sleep=clock.sleep
    )
    assert rows[0].status == 0 and rows[0].outcome == "callback_error"
    assert rows[0].error_type == "RuntimeError"
    assert "private" not in rows[0].model_dump_json()


@pytest.mark.parametrize(
    "changes", [{"seconds": 0}, {"rate": float("nan")}, {"max_in_flight": 0}, {"rate": 100001}]
)
async def test_invalid_or_unbounded_load_is_rejected(changes) -> None:
    async def request(index):
        raise AssertionError("must not run")

    with pytest.raises(ValueError):
        await run_paced(request, **({"seconds": 1, "rate": 1, "max_in_flight": 1} | changes))
