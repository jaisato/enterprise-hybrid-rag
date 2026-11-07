import asyncio
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import httpx2 as httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from enterprise_hybrid_rag import indexer
from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.llm import Completion, LLMError
from enterprise_hybrid_rag.main import create_app
from tests.integration.test_access import authorization
from tests.integration.test_answers_api import adapters as adapters
from tests.integration.test_retrieval import publish
from tests.search_factory import FakeEmbedder

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("worker_engine")]


def stream(client: TestClient, data: dict[str, Any], name: str = "viewer") -> httpx.Response:
    return client.post(
        f"/v1/tenants/{data['tenant_id']}/answers/stream",
        headers=authorization(data, name),
        json={"query": "vacaciones"},
    )


def events(response: httpx.Response) -> list[tuple[str, dict[str, Any]]]:
    frames = response.text.strip().split("\n\n")
    return [
        (lines[1][7:], json.loads(lines[2][6:]))
        for frame in frames
        if not (lines := frame.splitlines())[0].startswith(":")
    ]


async def test_stream_auth_contract_and_validated_sources(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    embedder, _, _ = adapters
    assert stream(client, auth_data, "outsider").status_code == 403
    doc = await publish(client, auth_data, worker_engine, "Las vacaciones son veinte días.")
    pending = stream(client, auth_data)
    assert pending.status_code == 503 and "application/json" in pending.headers["content-type"]
    await indexer.run_once(worker_engine, embedder)
    result = stream(client, auth_data)
    assert result.status_code == 200 and result.headers["content-type"].startswith(
        "text/event-stream"
    )
    assert result.headers["cache-control"] == "no-store"
    assert result.headers["x-accel-buffering"] == "no"
    frames = events(result)
    assert [item[0] for item in frames] == ["progress", "answer", "done"]
    answer = frames[1][1]
    assert answer["status"] == "answered"
    assert answer["request_id"] == result.headers["x-request-id"]
    assert answer["claims"][0]["citations"][0]["document_id"] == doc["document_id"]


async def test_stream_abstains_or_reports_safe_error_without_unvalidated_tokens(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    embedder, _, generator = adapters
    assert events(stream(client, auth_data))[1][1]["reason"] == "no_evidence"
    generator.complete.assert_not_called()
    await publish(client, auth_data, worker_engine, "vacaciones veinte días")
    await indexer.run_once(worker_engine, embedder)
    generator.complete.side_effect = None
    generator.complete.return_value = Completion(text='{"answer":"PRIVATE"}', model="fake")
    result = stream(client, auth_data)
    assert events(result)[1][1]["reason"] == "unverified_output" and "PRIVATE" not in result.text
    generator.complete.side_effect = LLMError("PRIVATE")
    result = stream(client, auth_data)
    assert [item[0] for item in events(result)] == ["progress", "error"]
    assert events(result)[-1][1]["status_code"] == 503 and "PRIVATE" not in result.text


async def test_socket_disconnect_propagates_through_uvicorn_to_provider_connection(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    integration_url: str,
    owner: AsyncConnection,
    adapters: tuple[FakeEmbedder, MagicMock, AsyncMock],
) -> None:
    embedder, reranker, _ = adapters
    await publish(client, auth_data, worker_engine, "vacaciones veinte días")
    await indexer.run_once(worker_engine, embedder)
    provider_started, provider_closed = threading.Event(), threading.Event()

    class Provider(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            provider_started.set()
            self.connection.settimeout(3)
            try:
                if self.connection.recv(1) == b"":
                    provider_closed.set()
            except OSError:
                pass

        def log_message(self, *args: object) -> None:
            pass

    provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    provider_thread = threading.Thread(target=provider.serve_forever, daemon=True)
    provider_thread.start()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    app = create_app(
        Settings(
            _env_file=None,
            database_url=integration_url,
            app_env="test",
            llm_base_url=f"http://127.0.0.1:{provider.server_port}/v1",
            llm_model="fake",
        ),
        embedder=embedder,
        reranker=reranker,
    )
    server_ready = threading.Event()

    class ReadyServer(uvicorn.Server):
        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets=sockets)
            server_ready.set()

    server = ReadyServer(uvicorn.Config(app, log_level="error", access_log=False))
    server_thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    server_thread.start()
    try:
        assert await asyncio.to_thread(server_ready.wait, 5)
        assert server.started
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/v1/tenants/{auth_data['tenant_id']}/answers/stream"
        with httpx.Client(timeout=5, trust_env=False) as http:
            with http.stream(
                "POST",
                url,
                headers=authorization(auth_data, "viewer"),
                json={"query": "vacaciones"},
            ) as response:
                assert response.status_code == 200
                # Retain the iterator: httpx2 closes its stream when an abandoned
                # iterator is finalized, which would disconnect before the LLM starts.
                lines = response.iter_lines()
                for line in lines:
                    if line.startswith("data:"):
                        assert "generating" in line
                        break
                assert provider_started.wait(3)
            # Closing the downstream TCP response must cancel the upstream request promptly,
            # well before the configured 30-second provider timeout or ten-second heartbeat.
            assert provider_closed.wait(3)
    finally:
        server.should_exit = True
        await asyncio.to_thread(server_thread.join, 5)
        listener.close()
        await asyncio.to_thread(provider.shutdown)
        provider.server_close()
        await asyncio.to_thread(provider_thread.join, 2)
    assert not server_thread.is_alive() and not provider_thread.is_alive()

    assert (
        await owner.scalar(
            text("SELECT count(*) FROM private.answer_leases WHERE tenant_id=:tenant"),
            {"tenant": UUID(auth_data["tenant_id"])},
        )
        == 0
    )
    details = await owner.scalar(
        text(
            "SELECT details FROM private.audit_events WHERE tenant_id=:tenant "
            "AND action='answers.complete' ORDER BY sequence DESC LIMIT 1"
        ),
        {"tenant": UUID(auth_data["tenant_id"])},
    )
    assert details["status"] == "cancelled"
