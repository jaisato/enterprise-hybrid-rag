"""Opt-in measured HTTP load against disposable PostgreSQL and real local models."""

import asyncio
import io
import os
import socket
import subprocess
import threading
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

import httpx2
import pytest
import uvicorn
from docx import Document as DocxDocument
from sqlalchemy.ext.asyncio import AsyncEngine

from enterprise_hybrid_rag import indexer, worker
from enterprise_hybrid_rag.config import Settings, WorkerSettings
from enterprise_hybrid_rag.embeddings import LocalEmbedder
from enterprise_hybrid_rag.evaluation.dataset import authorized, load_dataset
from enterprise_hybrid_rag.evaluation.generation import model_provenance, write_report
from enterprise_hybrid_rag.evaluation.retrieval import MODES
from enterprise_hybrid_rag.evaluation.system import RequestResult, summarize_requests
from enterprise_hybrid_rag.ingestion_models import DOCX
from enterprise_hybrid_rag.main import create_app
from enterprise_hybrid_rag.reranking import LocalReranker

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("RUN_SYSTEM_EVALUATION") != "1", reason="run make eval-system"
    ),
]


async def test_real_models_http_load(
    auth_data: dict[str, Any],
    worker_engine: AsyncEngine,
    integration_url: str,
    worker_url: str,
) -> None:
    output = Path(os.environ["EVALUATION_OUTPUT"])
    assert not await asyncio.to_thread(output.exists), (
        "Use a fresh output path; measurements are never overwritten"
    )
    data = load_dataset(Path("evaluation/datasets/v1"))
    model = os.environ.get("EVALUATION_MODEL", "ehr-eval-generator:v1")
    ollama_url = os.environ.get("EVALUATION_OLLAMA_URL", "http://127.0.0.1:11434")
    provenance = await model_provenance(ollama_url, model)
    embedder, reranker = LocalEmbedder(), LocalReranker()
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=integration_url,
        llm_base_url=f"{ollama_url}/api",
        llm_api_style="ollama",
        llm_model=model,
        llm_api_key=None,
        llm_timeout_seconds=60,
        llm_token_parameter="max_tokens",
        llm_max_output_tokens=1024,
        llm_reasoning_effort="none",
        llm_temperature=0.7,
        llm_seed=20261110,
        answer_min_rerank_score=float(os.environ.get("EVALUATION_THRESHOLD", "0")),
    )
    provenance["answer_settings"] = {
        "api_style": settings.llm_api_style,
        "mode": settings.answer_mode,
        "min_rerank_score": settings.answer_min_rerank_score,
        "reasoning_effort": settings.llm_reasoning_effort,
        "temperature": settings.llm_temperature,
        "seed": settings.llm_seed,
    }
    worker_settings = WorkerSettings(_env_file=None, worker_database_url=worker_url)
    app = create_app(settings, embedder=embedder, reranker=reranker)
    ready = threading.Event()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))

    class Server(uvicorn.Server):
        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets=sockets)
            ready.set()

    server = Server(uvicorn.Config(app, access_log=False, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{listener.getsockname()[1]}"
    accounts = auth_data["accounts"]
    tenant = auth_data["tenant_id"]
    ids: dict[str, str] = {}

    def headers(name: str) -> dict[str, str]:
        return {"Authorization": "Bearer " + accounts[name]["access_token"]}

    try:
        assert await asyncio.to_thread(ready.wait, 10)
        async with httpx2.AsyncClient(base_url=base, timeout=90, trust_env=False) as client:
            # Publish the obsolete backup before its replacement, exercising actual versioning.
            documents = sorted(data.documents, key=lambda d: (d.id != "obsolete-backup", d.id))
            for doc in documents:
                target = tenant if doc.tenant == "acme" else auth_data["other_tenant_id"]
                actor = "admin" if doc.tenant == "acme" else "outsider"
                source = io.BytesIO()
                binary = DocxDocument()
                binary.add_paragraph(doc.text)
                binary.save(source)
                replacing = doc.id == "d10"
                path = f"/v1/tenants/{target}/documents"
                if replacing:
                    path += f"/{ids['obsolete-backup']}/versions"
                response = await client.post(
                    path,
                    headers=headers(actor) | {"Idempotency-Key": str(uuid4())},
                    data={}
                    if replacing
                    else {"title": doc.title, "required_role": doc.required_role.value},
                    files={"file": ("evaluation.docx", source.getvalue(), DOCX)},
                )
                assert response.status_code == 202, "Synthetic upload failed"
                ids[doc.id] = response.json()["document_id"]
                assert await worker.run_once(worker_engine, worker_settings)
                state = await client.get(
                    f"/v1/tenants/{target}/documents/{ids[doc.id]}/versions/{doc.version}",
                    headers=headers(actor),
                )
                assert state.status_code == 200 and state.json()["status"] == "ready"
            while await indexer.run_once(worker_engine, embedder):
                pass
            logical = {ids[d.id]: d for d in data.documents if d.active}
            # Warm both inference engines and the serving connection pool outside measurements.
            warm = await client.post(
                f"/v1/tenants/{tenant}/search",
                headers=headers("viewer"),
                json={"query": "warmup", "rerank": True},
            )
            assert warm.status_code == 200
            denied = await client.post(
                f"/v1/tenants/{tenant}/search",
                headers=headers("outsider"),
                json={"query": "backup"},
            )
            assert denied.status_code == 403
            measurements = []
            for endpoint in ("search", "answers"):
                for mode in MODES if endpoint == "search" else ("hybrid_reranked",):
                    for concurrency in (1, 4) if endpoint == "search" else (1, 2):
                        semaphore = asyncio.Semaphore(concurrency)
                        cases = data.holdout if endpoint == "search" else data.holdout[:8]

                        async def request(
                            case: Any,
                            semaphore: asyncio.Semaphore = semaphore,
                            endpoint: str = endpoint,
                            mode: str = mode,
                        ) -> RequestResult:
                            async with semaphore:
                                body: dict[str, Any] = {"query": case.query, "top_k": 5}
                                if endpoint == "search":
                                    body.update(
                                        mode="hybrid" if mode == "hybrid_reranked" else mode,
                                        rerank=mode == "hybrid_reranked",
                                    )
                                started = perf_counter()
                                try:
                                    response = await client.post(
                                        f"/v1/tenants/{tenant}/{endpoint}",
                                        headers=headers(case.role.value),
                                        json=body,
                                    )
                                    status = response.status_code
                                    if status == 200:
                                        result = response.json()
                                        hits = (
                                            result["results"]
                                            if endpoint == "search"
                                            else [
                                                c
                                                for claim in result["claims"]
                                                for c in claim["citations"]
                                            ]
                                        )
                                        for hit in hits:
                                            document = logical[hit["document_id"]]
                                            assert authorized(document, case), "Authorization leak"
                                            assert hit["version"] == document.version, (
                                                "Obsolete version"
                                            )
                                except httpx2.HTTPError:
                                    status = 0
                                return RequestResult(
                                    case_id=case.id,
                                    status=status,
                                    latency_ms=(perf_counter() - started) * 1000,
                                )

                        started = perf_counter()
                        rows = await asyncio.gather(*(request(case) for case in cases))
                        summary = summarize_requests(rows, perf_counter() - started)
                        measurements.append(
                            {
                                "endpoint": endpoint,
                                "mode": mode,
                                "concurrency": concurrency,
                                "summary": summary,
                                "rows": [r.model_dump() for r in rows],
                            }
                        )
                        print(endpoint, mode, concurrency, summary, flush=True)
            metrics = await client.get(
                f"/v1/tenants/{tenant}/observability", headers=headers("admin")
            )
            assert metrics.status_code == 200
            write_report(
                output,
                {
                    "schema_version": 1,
                    "dataset_sha256": data.fingerprint,
                    "provenance": provenance,
                    "code_commit": (
                        await asyncio.to_thread(
                            subprocess.check_output, ["git", "rev-parse", "HEAD"], text=True
                        )
                    ).strip(),
                    "embedding_model": embedder.model_id,
                    "reranker_model": reranker.model_id,
                    "scope": (
                        "Closed-loop HTTP on loopback, one Uvicorn process, "
                        "disposable PostgreSQL 17, real DOCX extraction/indexing/local models. "
                        "No HTTPS, WAN, OCR or sustained capacity claim."
                    ),
                    "unauthorized_or_obsolete_hits": 0,
                    "cross_tenant_status": denied.status_code,
                    "measurements": measurements,
                    "observability": metrics.json(),
                },
            )
    finally:
        server.should_exit = True
        await asyncio.to_thread(thread.join, 15)
        listener.close()
    assert not thread.is_alive()
