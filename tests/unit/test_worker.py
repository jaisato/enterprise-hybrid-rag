import asyncio
import sys
from unittest.mock import AsyncMock

import pytest

from enterprise_hybrid_rag import worker
from enterprise_hybrid_rag.extraction import ExtractionError
from enterprise_hybrid_rag.ingestion_models import PDF


@pytest.mark.parametrize(
    "returncode,output", [(-9, b""), (0, b"invalid JSON"), (2, b'{"error":"private detail"}')]
)
async def test_worker_rejects_crashed_or_invalid_parser_output(
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    output: bytes,
) -> None:
    class Process:
        def __init__(self) -> None:
            self.returncode = returncode

        async def communicate(self, source: bytes) -> tuple[bytes, bytes]:
            return output, b"private detail"

    spawn = AsyncMock(return_value=Process())
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    with pytest.raises(ExtractionError, match="parser_failed"):
        await worker.parse_isolated(b"%PDF-test", PDF, 1)
    assert set(spawn.call_args.kwargs["env"]) == {"PATH", "LANG"}
    assert spawn.call_args.kwargs["stderr"] == asyncio.subprocess.DEVNULL


def test_worker_cli_configuration_errors_are_sanitized(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("WORKER_DATABASE_URL", "private-invalid-connection-string")
    monkeypatch.setattr(sys, "argv", ["rag-worker", "--once"])
    with pytest.raises(SystemExit) as result:
        worker.main()
    assert result.value.code == 1
    assert "private-invalid" not in capsys.readouterr().err
