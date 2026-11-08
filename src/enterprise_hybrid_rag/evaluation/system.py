"""HTTP load summaries and explicit, auditable cost scenarios."""

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from enterprise_hybrid_rag.evaluation.metrics import percentile


class RequestResult(BaseModel):
    status: int = Field(ge=0, le=599)  # 0 means transport failure, never success.
    latency_ms: float = Field(ge=0, allow_inf_nan=False)
    case_id: str


def summarize_requests(rows: list[RequestResult], elapsed_seconds: float) -> dict[str, Any]:
    if not rows or not math.isfinite(elapsed_seconds) or elapsed_seconds <= 0:
        raise ValueError("A nonempty sample and positive duration are required")
    successes = [r for r in rows if 200 <= r.status < 300]
    return {
        "requests": len(rows),
        "successes": len(successes),
        "status_counts": dict(Counter(str(r.status) for r in rows)),
        "error_rate": 1 - len(successes) / len(rows),
        "elapsed_seconds": elapsed_seconds,
        "successful_requests_per_second": len(successes) / elapsed_seconds,
        "latency_ms_all": {
            "p50": percentile([r.latency_ms for r in rows], 50),
            "p95": percentile([r.latency_ms for r in rows], 95),
        },
        "latency_ms_success": {
            "p50": percentile([r.latency_ms for r in successes], 50),
            "p95": percentile([r.latency_ms for r in successes], 95),
        },
    }


def estimate_cost(
    *,
    prompt_tokens: int,
    completion_tokens: int,
    measured_requests: int,
    monthly_requests: int,
    input_per_million: float,
    output_per_million: float,
    monthly_hosting: float,
    currency: str,
) -> dict[str, Any]:
    if measured_requests <= 0 or monthly_requests <= 0:
        raise ValueError("Request counts must be positive")
    if prompt_tokens < 0 or completion_tokens < 0:
        raise ValueError("Token counts cannot be negative")
    if not currency.strip() or any(
        not math.isfinite(v) or v < 0
        for v in (input_per_million, output_per_million, monthly_hosting)
    ):
        raise ValueError("Specify a currency and finite nonnegative prices")
    provider = (
        (prompt_tokens * input_per_million + completion_tokens * output_per_million)
        / 1_000_000
        / measured_requests
    )
    per_request = provider + monthly_hosting / monthly_requests
    return {
        "currency": currency,
        "assumptions": dict(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            measured_requests=measured_requests,
            monthly_requests=monthly_requests,
            input_per_million=input_per_million,
            output_per_million=output_per_million,
            monthly_hosting=monthly_hosting,
        ),
        "provider_per_request": provider,
        "total_per_request": per_request,
        "estimated_monthly_total": per_request * monthly_requests,
        "scope": (
            "User-supplied price scenario, not a quote. Excludes tax, backups, "
            "egress, evaluation and operations unless included in hosting."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Price a measured generation report with explicit rates"
    )
    parser.add_argument("report", type=Path)
    parser.add_argument("--monthly-requests", type=int, required=True)
    parser.add_argument("--input-per-million", type=float, required=True)
    parser.add_argument("--output-per-million", type=float, required=True)
    parser.add_argument("--monthly-hosting", type=float, required=True)
    parser.add_argument("--currency", required=True)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())["summary"]
    if report["unknown_usage_calls"]:
        parser.error("Cannot estimate complete token costs when usage is unknown")
    print(
        json.dumps(
            estimate_cost(
                prompt_tokens=report["prompt_tokens"],
                completion_tokens=report["completion_tokens"],
                measured_requests=report["cases"],
                monthly_requests=args.monthly_requests,
                input_per_million=args.input_per_million,
                output_per_million=args.output_per_million,
                monthly_hosting=args.monthly_hosting,
                currency=args.currency,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
