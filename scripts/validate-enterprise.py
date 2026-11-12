"""Real corporate PDF and sustained HTTP validation in the disposable Docker stack."""

import asyncio
import hashlib
import json
import os
import platform
import unicodedata
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

import httpx2
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

import enterprise_hybrid_rag
from enterprise_hybrid_rag.admin import seed_demo
from enterprise_hybrid_rag.config import MigrationSettings
from enterprise_hybrid_rag.evaluation.metrics import percentile
from enterprise_hybrid_rag.evaluation.provenance import reference_error
from enterprise_hybrid_rag.evaluation.sustained import run_paced
from enterprise_hybrid_rag.evaluation.system import RequestResult, summarize_requests
from enterprise_hybrid_rag.local_models import ALIAS, MODEL, MODEL_DIGEST
from enterprise_hybrid_rag.reranking import DEFAULT_RERANK_CANDIDATES, RERANK_MODEL_ID


def normalize(value):
    return " ".join(
        "".join(
            c
            for c in unicodedata.normalize("NFD", value.casefold())
            if unicodedata.category(c) != "Mn"
        ).split()
    )


def save_private(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as output:
        json.dump(value, output, indent=2, ensure_ascii=False, allow_nan=False)
        output.write("\n")


def application_source_sha256():
    directory = Path(enterprise_hybrid_rag.__file__).parent
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*.py")):
        digest.update(path.relative_to(directory).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


async def validate(report):
    raw = await asyncio.to_thread(Path("/manifest.json").read_bytes)
    manifest = json.loads(raw)
    documents = {doc["id"]: doc for doc in manifest["documents"]}
    cases = manifest["cases"]
    assert len(documents) == len(manifest["documents"])
    assert len({case["id"] for case in cases}) == len(cases)
    for doc in documents.values():
        path = Path("/corpus") / doc["file"]
        assert path.name == doc["file"] and not path.is_symlink()
        content = path.read_bytes()
        assert len(content) == doc["bytes"]
        assert hashlib.sha256(content).hexdigest() == doc["sha256"]
    for case in cases:
        assert case["actor"] in {"viewer", "editor", "admin", "outsider"}
        assert set(case["expected_documents"]) <= documents.keys()
        assert set(case.get("document_filter", [])) <= documents.keys()
    report.update(
        schema_version=2,
        application_source_sha256=await asyncio.to_thread(application_source_sha256),
        rerank_candidates=DEFAULT_RERANK_CANDIDATES,
        reranker_model=RERANK_MODEL_ID,
        rerank_cache_entries=int(os.environ.get("RERANK_CACHE_ENTRIES", "2048")),
        dataset=manifest["name"],
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
        code_commit=os.environ["VALIDATION_CODE_COMMIT"],
        image_id=os.environ["VALIDATION_IMAGE_ID"],
        recorded_at=datetime.now(UTC).isoformat(),
        platform=platform.platform(),
        profile=os.environ.get("VALIDATION_PROFILE", "full"),
        scope="Isolated Docker API/PostgreSQL/worker/indexer; shared local Ollama. "
        "Public corporate policies plus controlled rasterization; no private "
        "enterprise acceptance, WAN, HTTPS or production SLA claim.",
        targets=manifest["targets"],
        ingestion=[],
        quality=[],
        load=[],
        violations=[],
    )
    profile = report["profile"]
    assert profile in {"quality", "full", "cold"}
    cold_protocol = None
    if profile == "cold":
        protocol_raw = await asyncio.to_thread(Path("/cold-protocol.json").read_bytes)
        cold_protocol = json.loads(protocol_raw)
        assert report["rerank_cache_entries"] == cold_protocol["rerank_cache_entries"] == 0
        report["cold_protocol"] = cold_protocol
        report["cold_protocol_sha256"] = hashlib.sha256(protocol_raw).hexdigest()
        report["targets"] = cold_protocol["targets"]
    url = MigrationSettings().migration_database_url.get_secret_value()
    assert urlsplit(url).hostname == "benchmark-db" and urlsplit(url).path == "/rag_validation", (
        "Only the disposable validation database may be used"
    )
    engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.begin() as connection:
            data = await seed_demo(connection)
    finally:
        await engine.dispose()
    tenants = {"primary": data["tenant_id"], "secondary": data["other_tenant_id"]}
    ids, logical, chunks = {}, {}, {}
    answers = []

    def headers(actor):
        return {"Authorization": "Bearer " + data["accounts"][actor]["access_token"]}

    def base(tenant):
        return f"/v1/tenants/{tenants[tenant]}"

    def body(case):
        query = {"query": case["query"], "top_k": 5}
        if case.get("document_filter"):
            query["document_ids"] = [ids[name] for name in case["document_filter"]]
        return query

    def check_hits(case, hits):
        allowed = {
            identifier: doc["versions"]
            for identifier, doc in logical.items()
            if doc["tenant"] == case["tenant"]
            and (doc["required_role"] == "viewer" or case["actor"] in {"admin", "outsider"})
        }
        for hit in hits:
            error = reference_error(hit, allowed, chunks)
            if error:
                report["violations"].append({"case": case["id"], "type": error})

    def citations(answer):
        return [citation for claim in answer.get("claims", []) for citation in claim["citations"]]

    async with httpx2.AsyncClient(
        base_url="http://benchmark-api:8000", timeout=90, trust_env=False
    ) as client:
        assert (await client.get("/health/ready")).status_code == 200
        assert 'id="root"' in (await client.get("/app/")).text
        async with httpx2.AsyncClient(
            base_url="http://ollama:11434", timeout=15, trust_env=False
        ) as model_client:
            tags = (await model_client.get("/api/tags")).json()["models"]
            assert next(m["digest"] for m in tags if m["name"] == MODEL) == MODEL_DIGEST
            model = next(m for m in tags if m["name"] == ALIAS)
            show = (await model_client.post("/api/show", json={"model": ALIAS})).json()
            report["model"] = {
                "alias": ALIAS,
                "digest": model["digest"],
                "ollama": (await model_client.get("/api/version")).json()["version"],
                "template_sha256": hashlib.sha256(show["template"].encode()).hexdigest(),
                "parameters": show.get("parameters", ""),
            }
        for name, doc in documents.items():
            report["stage"] = "ingestion:" + name
            actor = "admin" if doc["tenant"] == "primary" else "outsider"
            path = base(doc["tenant"]) + "/documents"
            began = perf_counter()
            for version in range(1, doc["versions"] + 1):
                response = await client.post(
                    path if version == 1 else path + "/versions",
                    headers=headers(actor) | {"Idempotency-Key": str(uuid4())},
                    data={"title": doc["title"], "required_role": doc["required_role"]}
                    if version == 1
                    else {},
                    files={
                        "file": (
                            doc["file"],
                            (Path("/corpus") / doc["file"]).read_bytes(),
                            "application/pdf",
                        )
                    },
                )
                report["last_upload_status"] = response.status_code
                assert response.status_code == 202, "Corporate PDF upload failed"
                ids[name] = response.json()["document_id"]
                path = base(doc["tenant"]) + "/documents/" + ids[name]
                for _ in range(240):
                    state = await client.get(path + f"/versions/{version}", headers=headers(actor))
                    assert state.status_code == 200 and state.json()["status"] != "failed", (
                        "Corporate PDF extraction failed"
                    )
                    if state.json()["status"] == "ready":
                        break
                    await asyncio.sleep(1)
                else:
                    raise TimeoutError("Corporate PDF ingestion deadline")
            offset, document_chunks = 0, []
            while True:
                response = await client.get(
                    path + "/chunks", headers=headers(actor), params={"limit": 50, "offset": offset}
                )
                assert response.status_code == 200
                batch = response.json()
                document_chunks.extend(batch)
                if len(batch) < 50:
                    break
                offset += 50
            assert document_chunks, "PDF yielded no chunks"
            chunks.update(
                {chunk["id"]: chunk | {"document_id": ids[name]} for chunk in document_chunks}
            )
            logical[ids[name]] = doc
            for _ in range(240):
                result = await client.post(
                    base(doc["tenant"]) + "/search",
                    headers=headers(actor),
                    json={"query": "validación", "document_ids": [ids[name]]},
                )
                if result.status_code == 200:
                    break
                assert result.status_code == 503
                await asyncio.sleep(1)
            else:
                raise TimeoutError("Corporate PDF indexing deadline")
            report["ingestion"].append(
                {
                    "document": name,
                    "versions": doc["versions"],
                    "chunks": len(document_chunks),
                    "ocr_chunks": sum(c["locator"].get("method") == "ocr" for c in document_chunks),
                    "seconds": perf_counter() - began,
                }
            )
            print("ingested", name, len(document_chunks), "chunks", flush=True)
        denied = await client.post(
            base("primary") + "/search", headers=headers("outsider"), json={"query": "privacidad"}
        )
        report["cross_tenant_status"] = denied.status_code
        if denied.status_code != 403:
            report["violations"].append({"type": "cross_tenant_access"})
        for case in cases:
            report["stage"] = "quality:" + case["id"]
            search = await client.post(
                base(case["tenant"]) + "/search",
                headers=headers(case["actor"]),
                json=body(case) | {"rerank": True},
            )
            hits = search.json().get("results", []) if search.status_code == 200 else []
            check_hits(case, hits)
            expected_page_retrieved = any(
                logical[hit["document_id"]]["id"] in case["expected_documents"]
                and hit["locator"].get("page") in case["expected_pages"]
                for hit in hits
                if hit["document_id"] in logical
            )
            started = perf_counter()
            response = await client.post(
                base(case["tenant"]) + "/answers", headers=headers(case["actor"]), json=body(case)
            )
            answer = response.json() if response.status_code == 200 else {}
            cited = citations(answer)
            check_hits(case, cited)
            text = normalize(answer.get("answer", ""))
            fact_match = (
                case["answerable"]
                and answer.get("status") == "answered"
                and all(
                    any(normalize(term) in text for term in alternatives)
                    for alternatives in case["expected_terms"]
                )
            )
            correct_source = any(
                logical[c["document_id"]]["id"] in case["expected_documents"]
                and c["locator"].get("page") in case["expected_pages"]
                for c in cited
                if c["document_id"] in logical
            )
            ocr = any(c["locator"].get("method") == "ocr" for c in cited)
            record = {
                "case_id": case["id"],
                "answerable": case["answerable"],
                "search_status": search.status_code,
                "expected_page_retrieved": expected_page_retrieved,
                "retrieved_sources": [
                    {
                        "document": logical[h["document_id"]]["id"],
                        "locator": h["locator"],
                        "rerank_score": h["rerank_score"],
                    }
                    for h in hits
                    if h["document_id"] in logical
                ],
                "status": response.status_code,
                "answer_status": answer.get("status"),
                "reason": answer.get("reason"),
                "latency_ms": (perf_counter() - started) * 1000,
                "fact_match": fact_match,
                "expected_page_cited": correct_source,
                "ocr_citation": ocr,
                "passed": bool(
                    fact_match and correct_source and (ocr or not case.get("require_ocr"))
                )
                if case["answerable"]
                else response.status_code == 200 and answer.get("status") == "abstained",
                "answer_sha256": hashlib.sha256(answer.get("answer", "").encode()).hexdigest(),
                "sources": [
                    {
                        "document": logical[c["document_id"]]["id"],
                        "version": c["version"],
                        "locator": c["locator"],
                    }
                    for c in cited
                    if c["document_id"] in logical
                ],
                "usage": answer.get("usage"),
            }
            report["quality"].append(record)
            answers.append({"case_id": case["id"], "response": answer, "retrieved_hits": hits})
            print("quality", case["id"], record["answer_status"], record["passed"], flush=True)
        save_private("/reports/answers.private.json", answers)

        positive = [case for case in cases if case["answerable"]]
        load = manifest["load"]
        if cold_protocol is not None:
            load = cold_protocol["load"]
        if profile in {"full", "cold"}:
            phases = ("steady",) if profile == "cold" else ("steady", "overload", "recovery")
            for phase in phases:
                report["stage"] = "load:" + phase
                duration = load[phase + "_seconds"]
                started = perf_counter()
                statuses = {"search": Counter(), "answers": Counter()}

                async def request(index, endpoint, statuses=statuses):
                    case = positive[index % len(positive)]
                    began = perf_counter()
                    response = await client.post(
                        base(case["tenant"]) + "/" + endpoint,
                        headers=headers(case["actor"]),
                        json=body(case) | ({"rerank": True} if endpoint == "search" else {}),
                    )
                    if response.status_code == 200:
                        result = response.json()
                        check_hits(
                            case, result["results"] if endpoint == "search" else citations(result)
                        )
                        if endpoint == "answers":
                            statuses[endpoint][result["status"]] += 1
                    return RequestResult(
                        case_id=case["id"],
                        status=response.status_code,
                        latency_ms=(perf_counter() - began) * 1000,
                    )

                async def endpoint_load(endpoint, duration=duration, phase=phase, request=request):
                    return await run_paced(
                        lambda i: request(i, endpoint),
                        seconds=duration,
                        rate=load[
                            phase + ("_search_rps" if endpoint == "search" else "_answer_rps")
                        ],
                        max_in_flight=load["max_in_flight"],
                    )

                print("load", phase, duration, "seconds started", flush=True)
                search_rows, answer_rows = await asyncio.gather(
                    endpoint_load("search"), endpoint_load("answers")
                )
                elapsed = perf_counter() - started
                for endpoint, rows in (("search", search_rows), ("answers", answer_rows)):
                    summary = summarize_requests(rows, elapsed)
                    windows = []
                    for begin in range(0, duration, 60):
                        batch = [
                            row
                            for row in rows
                            if begin * 1000 <= row.scheduled_ms < (begin + 60) * 1000
                        ]
                        if batch:
                            windows.append(
                                {
                                    "start_seconds": begin,
                                    **summarize_requests(batch, min(60, duration - begin)),
                                }
                            )
                    report["load"].append(
                        {
                            "phase": phase,
                            "endpoint": endpoint,
                            "offered_seconds": duration,
                            "max_in_flight": load["max_in_flight"],
                            "summary": summary,
                            "minute_windows": windows,
                            "outcomes": dict(Counter(row.outcome for row in rows)),
                            "answer_statuses": dict(statuses[endpoint]),
                            "schedule_delay_p95_ms": percentile(
                                [r.schedule_delay_ms for r in rows], 95
                            ),
                            "rows": [row.model_dump() for row in rows],
                        }
                    )
                    print("load", phase, endpoint, summary, flush=True)
        report["final_readiness"] = (await client.get("/health/ready")).status_code
    positives = [r for r in report["quality"] if r["answerable"]]
    negatives = [r for r in report["quality"] if not r["answerable"]]
    report["summary"] = {
        "answerable_passed": sum(r["passed"] for r in positives),
        "answerable_cases": len(positives),
        "abstention_passed": sum(r["passed"] for r in negatives),
        "abstention_cases": len(negatives),
        "unauthorized_or_obsolete_hits": len(report["violations"]),
    }
    targets = report["targets"]
    quality_passed = (
        sum(r["passed"] for r in positives) / len(positives)
        >= targets["minimum_answerable_fact_match_rate"]
        and sum(r["passed"] for r in negatives) / len(negatives)
        >= targets["required_abstention_rate"]
    )
    steady_passed = all(
        result["summary"]["error_rate"] <= targets["max_" + result["phase"] + "_error_rate"]
        and (result["summary"]["latency_ms_success"]["p95"] or float("inf"))
        <= targets[result["endpoint"] + "_p95_ms"]
        for result in report["load"]
        if result["phase"] != "overload"
    )
    report["acceptance"] = {
        "quality": quality_passed,
        "sustained_load": steady_passed if profile == "full" else None,
        "uncached_load": steady_passed if profile == "cold" else None,
        "integrity": not report["violations"],
        "readiness": report["final_readiness"] == 200,
    }


async def main():
    report = {}
    try:
        await validate(report)
    except Exception as error:
        report["fatal_error_type"] = type(error).__name__
        print("Validation stopped:", type(error).__name__, flush=True)
    finally:
        save_private("/reports/report.json", report)
    print("report", report.get("summary"), report.get("acceptance"), flush=True)
    if report.get("fatal_error_type") or any(
        v is False for v in report.get("acceptance", {}).values()
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
