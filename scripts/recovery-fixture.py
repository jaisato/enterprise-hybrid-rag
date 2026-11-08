"""Synthetic recovery drill data. Seed output contains credentials; redirect to a private file."""

import asyncio
import hashlib
import io
import json
import sys
from uuid import UUID, uuid4

import httpx2
from docx import Document
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from enterprise_hybrid_rag.access import set_credential
from enterprise_hybrid_rag.admin import seed_demo
from enterprise_hybrid_rag.config import MigrationSettings
from enterprise_hybrid_rag.ingestion_models import DOCX
from enterprise_hybrid_rag.tokens import token_digest


async def exercise(seed: bool) -> None:
    engine = create_async_engine(
        MigrationSettings().migration_database_url.get_secret_value(), hide_parameters=True
    )
    try:
        if seed:
            async with engine.begin() as connection:
                payload = await seed_demo(connection)
            payload["versions"] = []
        else:
            payload = json.load(sys.stdin)
        accounts = payload["accounts"]
        tenant = payload["tenant_id"]
        admin = {"Authorization": "Bearer " + accounts["admin"]["access_token"]}
        base = f"http://api:8000/v1/tenants/{tenant}"
        async with httpx2.AsyncClient(timeout=10, trust_env=False) as client:
            if seed:
                public_id = None
                for number, role, content in (
                    (1, "viewer", "Versión antigua: quince días de vacaciones."),
                    (2, "viewer", "Versión vigente: treinta días de vacaciones."),
                    (1, "admin", "Plan confidencial sintético: proyecto recuperación."),
                ):
                    source = io.BytesIO()
                    document = Document()
                    document.add_paragraph(content)
                    document.save(source)
                    raw = source.getvalue()
                    path = base + "/documents"
                    if number == 2:
                        path += f"/{public_id}/versions"
                    response = await client.post(
                        path,
                        headers=admin | {"Idempotency-Key": str(uuid4())},
                        data={}
                        if number == 2
                        else {"title": "Recovery " + role, "required_role": role},
                        files={"file": ("recovery.docx", raw, DOCX)},
                    )
                    assert response.status_code == 202, "Recovery fixture upload failed"
                    version = response.json()
                    if role == "viewer":
                        public_id = version["document_id"]
                    payload["versions"].append(
                        {
                            "id": version["id"],
                            "document_id": version["document_id"],
                            "version": number,
                            "sha256": hashlib.sha256(raw).hexdigest(),
                            "content": content,
                            "role": role,
                        }
                    )
                    for _ in range(100):
                        state = await client.get(
                            base + f"/documents/{version['document_id']}/versions/{number}",
                            headers=admin,
                        )
                        assert state.status_code == 200
                        if state.json()["status"] == "ready":
                            break
                        assert state.json()["status"] != "failed"
                        await asyncio.sleep(0.2)
                    else:
                        raise AssertionError("Recovery fixture extraction timed out")
            async with engine.begin() as connection:
                await set_credential(connection, token_digest(accounts["admin"]["access_token"]))
                for expected in payload["versions"]:
                    raw = await connection.scalar(
                        text("SELECT source FROM rag.document_versions WHERE id=:id"),
                        {"id": UUID(expected["id"])},
                    )
                    assert hashlib.sha256(raw).hexdigest() == expected["sha256"], (
                        "Original bytes changed"
                    )
            public = next(v for v in payload["versions"] if v["version"] == 2)
            private = next(v for v in payload["versions"] if v["role"] == "admin")
            for actor, document, status in (
                ("viewer", public, 200),
                ("viewer", private, 404),
                ("admin", private, 200),
                ("outsider", public, 404),
            ):
                response = await client.get(
                    base + f"/documents/{document['document_id']}/chunks",
                    headers={"Authorization": "Bearer " + accounts[actor]["access_token"]},
                )
                assert response.status_code == status, "Recovered authorization boundary failed"
                if status == 200:
                    assert any(document["content"] in c["content"] for c in response.json())
                    assert all(c["version_id"] == document["id"] for c in response.json())
            for _ in range(100):
                response = await client.post(
                    base + "/search", headers=admin, json={"query": "vacaciones", "rerank": True}
                )
                if response.status_code == 200:
                    break
                assert response.status_code == 503
                await asyncio.sleep(0.2)
            else:
                raise AssertionError("Recovery index unavailable")
            assert any(
                h["document_id"] == public["document_id"] and h["version"] == 2
                for h in response.json()["results"]
            )
        if seed:
            print(json.dumps(payload))
        else:
            print(
                "Recovery fixture: original bytes, both versions, roles, RLS "
                "and real search passed."
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(exercise(sys.argv[1] == "seed"))
    except Exception:
        raise SystemExit(
            "Synthetic recovery fixture failed; inspect service health without printing credentials"
        ) from None
