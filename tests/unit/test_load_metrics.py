import pytest

from enterprise_hybrid_rag.evaluation.system import RequestResult, estimate_cost, summarize_requests


def test_error_latency_does_not_hide_success_latency() -> None:
    rows = [
        RequestResult(status=200, latency_ms=100, case_id="a"),
        RequestResult(status=503, latency_ms=1, case_id="b"),
        RequestResult(status=0, latency_ms=1000, case_id="c"),
    ]
    summary = summarize_requests(rows, 2)
    assert summary["successes"] == 1
    assert summary["error_rate"] == pytest.approx(2 / 3)
    assert summary["successful_requests_per_second"] == 0.5
    assert summary["latency_ms_success"]["p95"] == 100
    assert summary["status_counts"] == {"200": 1, "503": 1, "0": 1}
    assert summarize_requests(rows[1:], 2)["latency_ms_success"]["p95"] is None
    with pytest.raises(ValueError):
        summarize_requests([], 1)
    with pytest.raises(ValueError):
        summarize_requests(rows, 0)


def test_cost_requires_explicit_finite_prices() -> None:
    args = dict(
        prompt_tokens=100_000,
        completion_tokens=10_000,
        measured_requests=100,
        monthly_requests=10_000,
        input_per_million=2,
        output_per_million=10,
        monthly_hosting=20,
        currency="EUR",
    )
    result = estimate_cost(**args)
    assert result["provider_per_request"] == pytest.approx(0.003)
    assert result["total_per_request"] == pytest.approx(0.005)
    assert result["estimated_monthly_total"] == pytest.approx(50)
    for change in (
        {"monthly_requests": 0},
        {"prompt_tokens": -1},
        {"monthly_hosting": float("nan")},
        {"currency": ""},
    ):
        with pytest.raises(ValueError):
            estimate_cost(**(args | change))
