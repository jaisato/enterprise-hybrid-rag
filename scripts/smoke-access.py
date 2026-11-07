"""Exercise Docker HTTP authorization with disposable identities; never print credentials."""

import asyncio
import json
import time
import urllib.error
import urllib.request
from io import BytesIO
from uuid import UUID, uuid4

from docx import Document
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.admin import seed_demo
from enterprise_hybrid_rag.config import MigrationSettings
from enterprise_hybrid_rag.tokens import token_digest


def fetch(request: urllib.request.Request) -> tuple[int, object]:
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, None


async def exercise() -> None:
    settings = MigrationSettings()
    engine = create_async_engine(
        settings.migration_database_url.get_secret_value(), poolclass=NullPool, hide_parameters=True
    )
    payload = None
    try:
        async with engine.begin() as connection:
            payload = await seed_demo(connection)
        accounts = payload["accounts"]
        base = f"http://api:8000/v1/tenants/{payload['tenant_id']}"
        for name, expected_status, expected_count in (
            ("viewer", 200, 1),
            ("editor", 200, 2),
            ("admin", 200, 3),
            ("outsider", 403, None),
        ):
            request = urllib.request.Request(
                base + "/documents",
                headers={"Authorization": "Bearer " + accounts[name]["access_token"]},
            )
            status, documents = await asyncio.to_thread(fetch, request)
            assert status == expected_status, f"Unexpected authorization status for {name}"
            if expected_count is not None:
                assert isinstance(documents, list)
                assert len(documents) == expected_count, f"Unexpected document scope for {name}"
            print(f"{name}: HTTP {status}; authorization smoke passed")
        # Exercise the actual long-running container worker and its packaged parsers.
        source = BytesIO()
        document = Document()
        document.add_heading("Smoke test", 1)
        document.add_paragraph("Synthetic ingestion through the Docker worker.")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text, table.cell(0, 1).text = "Column", "Value"
        scan = BytesIO()
        with Image.new("RGB", (1400, 500), "white") as image:
            ImageDraw.Draw(image).text(
                (60, 80),
                "Politica de vacaciones: veinte dias laborales.",
                font=ImageFont.load_default(size=48),
                fill="black",
            )
            image.save(scan, format="PNG")
        scan.seek(0)
        document.add_picture(scan)
        document.save(source)
        boundary = uuid4().hex
        body = (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\n'
                f"Ingestion smoke\r\n--{boundary}\r\n"
                'Content-Disposition: form-data; name="required_role"\r\n\r\n'
                f"editor\r\n--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="smoke.docx"\r\n'
                "Content-Type: application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document\r\n\r\n"
            ).encode()
            + source.getvalue()
            + f"\r\n--{boundary}--\r\n".encode()
        )
        editor = {"Authorization": "Bearer " + accounts["editor"]["access_token"]}
        request = urllib.request.Request(
            base + "/documents",
            data=body,
            headers=editor
            | {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Idempotency-Key": str(uuid4()),
            },
        )
        status, version = await asyncio.to_thread(fetch, request)
        assert status == 202 and isinstance(version, dict), "Upload smoke failed"
        path = base + f"/documents/{version['document_id']}"
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            status, result = await asyncio.to_thread(
                fetch, urllib.request.Request(path + "/versions/1", headers=editor)
            )
            assert status == 200 and isinstance(result, dict)
            assert result["status"] != "failed", "Worker rejected synthetic document"
            if result["status"] == "ready":
                break
            await asyncio.sleep(0.5)
        else:
            raise AssertionError("Worker did not publish the document within 45 seconds")
        status, chunks = await asyncio.to_thread(
            fetch, urllib.request.Request(path + "/chunks", headers=editor)
        )
        assert status == 200 and isinstance(chunks, list)
        assert {chunk["kind"] for chunk in chunks} == {"text", "table"}
        assert any(
            chunk["locator"]["method"] == "ocr" and "vacaciones" in chunk["content"].lower()
            for chunk in chunks
        ), "Packaged OCR did not extract the embedded scan"
        for name in ("viewer", "outsider"):
            status, _ = await asyncio.to_thread(
                fetch,
                urllib.request.Request(
                    path + "/chunks",
                    headers={"Authorization": "Bearer " + accounts[name]["access_token"]},
                ),
            )
            assert status == 404, "Ingestion leaked restricted chunks"
        print("ingestion: DOCX, table references, worker publication and chunk permissions passed")
        deadline = time.monotonic() + 60
        search = urllib.request.Request(
            base + "/search",
            data=json.dumps({"query": "vacaciones"}).encode(),
            headers=editor | {"Content-Type": "application/json"},
        )
        while time.monotonic() < deadline:
            status, result = await asyncio.to_thread(fetch, search)
            if status == 200:
                break
            assert status == 503, "Search returned an unexpected status"
            await asyncio.sleep(0.5)
        else:
            raise AssertionError("Indexer did not finish within 60 seconds")
        for mode in ("dense", "bm25", "hybrid"):
            search.data = json.dumps({"query": "vacaciones", "mode": mode}).encode()
            status, result = await asyncio.to_thread(fetch, search)
            assert status == 200 and isinstance(result, dict) and result["results"]
            assert result["results"][0]["locator"]["method"] == "ocr"
        for name, expected in (("viewer", 200), ("outsider", 403)):
            status, result = await asyncio.to_thread(
                fetch,
                urllib.request.Request(
                    base + "/search",
                    data=json.dumps({"query": "vacaciones"}).encode(),
                    headers={
                        "Authorization": "Bearer " + accounts[name]["access_token"],
                        "Content-Type": "application/json",
                    },
                ),
            )
            assert status == expected
            if status == 200:
                assert isinstance(result, dict) and result["results"] == []
        search.data = json.dumps({"query": "vacaciones", "rerank": True}).encode()
        status, result = await asyncio.to_thread(fetch, search)
        assert status == 200 and isinstance(result, dict) and result["reranker_model_id"]
        assert result["results"][0]["locator"]["method"] == "ocr"
        assert result["results"][0]["rerank_score"] is not None
        print("retrieval: real local embeddings, BM25, RRF, OCR references and permissions passed")
        for name, expected in (("viewer", 200), ("outsider", 403)):
            status, answer = await asyncio.to_thread(
                fetch,
                urllib.request.Request(
                    base + "/answers",
                    data=json.dumps(
                        {"query": "vacaciones", "document_ids": [version["document_id"]]}
                    ).encode(),
                    headers={
                        "Authorization": "Bearer " + accounts[name]["access_token"],
                        "Content-Type": "application/json",
                    },
                ),
            )
            assert status == expected
            if status == 200:
                assert isinstance(answer, dict) and answer["reason"] == "no_evidence"
        print("answers: permission-scoped abstention without a configured LLM passed")
        stream = urllib.request.Request(
            base + "/answers/stream",
            data=json.dumps(
                {"query": "vacaciones", "document_ids": [version["document_id"]]}
            ).encode(),
            headers={
                "Authorization": "Bearer " + accounts["viewer"]["access_token"],
                "Content-Type": "application/json",
            },
        )

        def read_stream() -> str:
            with urllib.request.urlopen(stream, timeout=10) as response:
                assert response.headers["Content-Type"].startswith("text/event-stream")
                return response.read().decode()

        frames = await asyncio.to_thread(read_stream)
        assert "event: progress" in frames and "event: done" in frames
        data = [json.loads(line[6:]) for line in frames.splitlines() if line.startswith("data: ")]
        assert data[1]["reason"] == "no_evidence"
        print("streaming: permission-scoped SSE abstention and completion passed")
    finally:
        if payload is not None:
            async with engine.begin() as connection:
                for name, tenant_key in (("admin", "tenant_id"), ("outsider", "other_tenant_id")):
                    await set_credential(
                        connection, token_digest(payload["accounts"][name]["access_token"])
                    )
                    await connection.execute(
                        text("DELETE FROM rag.documents WHERE tenant_id=:tenant"),
                        {"tenant": UUID(payload[tenant_key])},
                    )
                users = [UUID(account["user_id"]) for account in payload["accounts"].values()]
                for table, column in (
                    ("api_tokens", "user_id"),
                    ("memberships", "user_id"),
                ):
                    await connection.execute(
                        text(f"DELETE FROM private.{table} WHERE {column}=ANY(:users)"),
                        {"users": users},
                    )
                # Preserve actors referenced by append-only history; all synthetic credentials
                # were deleted above, and disabling the accounts prevents future token issuance.
                await connection.execute(
                    text("UPDATE private.users SET is_active=false WHERE id=ANY(:users)"),
                    {"users": users},
                )
                await connection.execute(
                    text("DELETE FROM private.tenants WHERE id=ANY(:tenants)"),
                    {"tenants": [UUID(payload["tenant_id"]), UUID(payload["other_tenant_id"])]},
                )
        await engine.dispose()


asyncio.run(exercise())
