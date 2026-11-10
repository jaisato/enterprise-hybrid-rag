"""Full local Docker journey with real OCR, retrieval, generation and streaming."""

import asyncio
import json
from io import BytesIO
from uuid import UUID, uuid4

import httpx2
from docx import Document
from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.admin import seed_demo
from enterprise_hybrid_rag.config import MigrationSettings
from enterprise_hybrid_rag.tokens import token_digest


def original(days: str) -> bytes:
    document = Document()
    document.add_paragraph(f"Las vacaciones son {days} días laborables al año.")
    scan = BytesIO()
    with Image.new("RGB", (1400, 400), "white") as image:
        ImageDraw.Draw(image).text(
            (50, 80),
            "La sala se abre a las nueve.",
            fill="black",
            font=ImageFont.load_default(size=48),
        )
        image.save(scan, format="PNG")
    scan.seek(0)
    document.add_picture(scan)
    result = BytesIO()
    document.save(result)
    return result.getvalue()


async def exercise() -> None:
    engine = create_async_engine(
        MigrationSettings().migration_database_url.get_secret_value(),
        poolclass=NullPool,
        hide_parameters=True,
    )
    data = None
    try:
        async with engine.begin() as connection:
            data = await seed_demo(connection)
        accounts = data["accounts"]
        base = f"/v1/tenants/{data['tenant_id']}"

        def headers(role):
            return {"Authorization": "Bearer " + accounts[role]["access_token"]}

        async with httpx2.AsyncClient(
            base_url="http://api:8000", timeout=70, trust_env=False
        ) as client:
            assert (await client.get("/health/ready")).status_code == 200
            assert 'id="root"' in (await client.get("/app/")).text
            path = base + "/documents"
            for version, days in [(1, "veintiún"), (2, "veintisiete")]:
                response = await client.post(
                    path if version == 1 else path + "/versions",
                    headers=headers("admin") | {"Idempotency-Key": str(uuid4())},
                    data={"title": "Manual local sintético", "required_role": "admin"}
                    if version == 1
                    else {},
                    files={
                        "file": (
                            "manual.docx",
                            original(days),
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                )
                assert response.status_code == 202, "Synthetic document upload failed"
                doc = response.json()["document_id"]
                path = base + "/documents/" + doc
                for _ in range(90):
                    state = await client.get(
                        path + f"/versions/{version}", headers=headers("admin")
                    )
                    assert state.status_code == 200 and state.json()["status"] != "failed"
                    if state.json()["status"] == "ready":
                        break
                    await asyncio.sleep(1)
                else:
                    raise AssertionError("Document worker did not finish")
            chunks = (await client.get(path + "/chunks", headers=headers("admin"))).json()
            assert any(c["locator"]["method"] == "ocr" and "nueve" in c["content"] for c in chunks)
            assert any("veintisiete" in c["content"] for c in chunks)
            query = {"query": "¿Cuántos días de vacaciones hay?", "document_ids": [doc]}
            for _ in range(60):
                result = await client.post(
                    base + "/search", headers=headers("admin"), json=query | {"rerank": True}
                )
                if result.status_code == 200:
                    break
                assert result.status_code == 503
                await asyncio.sleep(1)
            else:
                raise AssertionError("Local indexer did not finish")
            searches = await asyncio.gather(
                *[
                    client.post(
                        base + "/search", headers=headers("admin"), json=query | {"rerank": True}
                    )
                    for _ in range(4)
                ]
            )
            assert all(r.status_code == 200 for r in searches), "Concurrent reranking failed"
            assert all(hit["version"] == 2 for r in searches for hit in r.json()["results"])
            print(
                "UI, version publication, OCR and four concurrent real-model searches passed.",
                flush=True,
            )
            response = await client.post(base + "/answers", headers=headers("admin"), json=query)
            assert response.status_code == 200, "Real local generation request failed"
            answer = response.json()
            assert answer["status"] == "answered" and answer["mode"] == "extractive", (
                f"Expected extractive answer; status={answer['status']} "
                f"reason={answer.get('reason')}"
            )
            assert "veintisiete" in answer["answer"] and "veintiún" not in answer["answer"]
            assert answer["usage"]["total_tokens"] > 0
            for claim in answer["claims"]:
                assert claim["text"] == "\n".join(c["quote"] for c in claim["citations"])
                assert all(
                    c["version"] == 2 and c["document_id"] == doc for c in claim["citations"]
                )
            stream = await client.post(
                base + "/answers/stream",
                headers=headers("admin"),
                json=query | {"query": "¿A qué hora se abre la sala?"},
            )
            assert stream.status_code == 200 and "event: done" in stream.text
            events = [
                json.loads(line[6:])
                for line in stream.text.splitlines()
                if line.startswith("data: ")
            ]
            streamed = next(event for event in events if "claims" in event)
            assert streamed["status"] == "answered" and "nueve" in streamed["answer"]
            assert any(
                c["locator"]["method"] == "ocr"
                for claim in streamed["claims"]
                for c in claim["citations"]
            )
            unknown = await client.post(
                base + "/answers",
                headers=headers("admin"),
                json=query | {"query": "¿Quién ganó el concurso de fotografía?"},
            )
            assert unknown.status_code == 200 and unknown.json()["status"] == "abstained"
            hidden = await client.post(base + "/answers", headers=headers("viewer"), json=query)
            assert hidden.status_code == 200 and hidden.json()["reason"] == "no_evidence"
            assert (
                await client.post(base + "/answers", headers=headers("outsider"), json=query)
            ).status_code == 403
            print(
                "Real local generation, current-version citations, OCR source in SSE, "
                "abstention and tenant/role boundaries passed.",
                flush=True,
            )
    finally:
        if data is not None:
            async with engine.begin() as connection:
                for name, key in [("admin", "tenant_id"), ("outsider", "other_tenant_id")]:
                    await set_credential(
                        connection, token_digest(data["accounts"][name]["access_token"])
                    )
                    await connection.execute(
                        text("DELETE FROM rag.documents WHERE tenant_id=:tenant"),
                        {"tenant": UUID(data[key])},
                    )
                users = [UUID(account["user_id"]) for account in data["accounts"].values()]
                for table in ("api_tokens", "memberships"):
                    await connection.execute(
                        text(f"DELETE FROM private.{table} WHERE user_id=ANY(:users)"),
                        {"users": users},
                    )
                await connection.execute(
                    text("UPDATE private.users SET is_active=false WHERE id=ANY(:users)"),
                    {"users": users},
                )
                await connection.execute(
                    text("DELETE FROM private.tenants WHERE id=ANY(:tenants)"),
                    {"tenants": [UUID(data["tenant_id"]), UUID(data["other_tenant_id"])]},
                )
        await engine.dispose()


asyncio.run(exercise())
