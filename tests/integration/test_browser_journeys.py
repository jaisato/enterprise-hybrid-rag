"""Real browser/API/RLS journeys; model adapters are deterministic test doubles."""

import asyncio
import json
import os
import socket
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from enterprise_hybrid_rag import indexer, worker
from enterprise_hybrid_rag.admin import write_credentials
from enterprise_hybrid_rag.config import Settings, WorkerSettings
from enterprise_hybrid_rag.llm import Completion
from enterprise_hybrid_rag.main import create_app
from tests.document_factory import docx_bytes
from tests.integration.test_retrieval import publish
from tests.search_factory import FakeEmbedder

REPO_ROOT = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.integration,
    pytest.mark.browser,
    pytest.mark.skipif(os.environ.get("RUN_BROWSER_TESTS") != "1", reason="run make test-browser"),
]


class BrowserReranker:
    model_id = "browser-test-reranker"

    def score(self, query: str, passages: list[str]) -> list[float]:
        return [-5.0 if "sin evidencia" in query else 4.0] * len(passages)


class BrowserGenerator:
    async def complete(self, system: str, user: str) -> Completion:
        source = json.loads(user)["evidence"][0]
        return Completion(
            model="browser-test-generator",
            text=json.dumps(
                {
                    "abstain": False,
                    "claims": [
                        {
                            "text": "El documento indica veinte días de vacaciones.",
                            "citations": [
                                {"source_id": source["source_id"], "quote": source["text"]}
                            ],
                        }
                    ],
                }
            ),
        )

    async def close(self) -> None:
        pass


async def test_browser_journeys_against_real_api(
    client: TestClient,
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    integration_url: str,
    worker_url: str,
    tmp_path: Path,
) -> None:
    root = REPO_ROOT
    model = FakeEmbedder()
    public = await publish(
        client, auth_data, worker_engine, "Las vacaciones son veinte días.", title="Manual público"
    )
    await publish(
        client,
        auth_data,
        worker_engine,
        "DOCUMENTO CONFIDENCIAL",
        role="admin",
        title="Manual restringido",
    )
    await indexer.run_once(worker_engine, model)
    source = tmp_path / "nueva-guia.docx"
    source.write_bytes(docx_bytes())
    data = tmp_path / "browser.token.json"
    write_credentials(
        data, auth_data | {"public_document_id": public["document_id"], "upload_path": str(source)}
    )
    settings = Settings(
        _env_file=None,
        database_url=integration_url,
        app_env="test",
        ui_directory=root / "frontend/dist",
    )
    app = create_app(
        settings, embedder=model, reranker=BrowserReranker(), generator=BrowserGenerator()
    )
    ready = threading.Event()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    worker_settings = WorkerSettings(_env_file=None, worker_database_url=worker_url)

    async def process_documents() -> None:
        engine = create_async_engine(worker_url)
        try:
            while True:
                await worker.run_once(engine, worker_settings)
                await indexer.run_once(engine, model)
                await asyncio.sleep(0.2)
        finally:
            await engine.dispose()

    class BrowserServer(uvicorn.Server):
        task: asyncio.Task[None]

        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets=sockets)
            self.task = asyncio.create_task(process_documents())
            ready.set()

        async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            await super().shutdown(sockets=sockets)

    server = BrowserServer(uvicorn.Config(app, access_log=False, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        assert await asyncio.to_thread(ready.wait, 5)
        result = await asyncio.to_thread(
            subprocess.run,
            ["npm", "test", "--", "real-journeys.spec.ts", "--workers=1"],
            cwd=root / "frontend",
            env=os.environ
            | {
                "EHR_BROWSER_DATA": str(data),
                "EHR_BASE_URL": f"http://127.0.0.1:{listener.getsockname()[1]}",
            },
            timeout=180,
            check=False,
        )
        assert result.returncode == 0, "Browser journeys failed; inspect the test report"
    finally:
        server.should_exit = True
        await asyncio.to_thread(thread.join, 10)
        listener.close()
        data.unlink(missing_ok=True)
    assert not thread.is_alive()
