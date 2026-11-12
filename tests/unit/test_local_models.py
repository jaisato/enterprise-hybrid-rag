import json

import httpx2
import pytest

from enterprise_hybrid_rag.answers import answer_schema
from enterprise_hybrid_rag.local_models import (
    ALIAS,
    MODEL,
    MODEL_DIGEST,
    TEMPLATE,
    ModelSetupError,
    provision,
)


@pytest.mark.parametrize("cached", [False, True])
async def test_provision_verifies_base_and_preloads_alias_without_redundant_download(cached):
    calls = []
    installed = cached

    def handler(request):
        nonlocal installed
        calls.append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx2.Response(
                200, json={"models": [{"name": MODEL, "digest": MODEL_DIGEST}] if installed else []}
            )
        data = json.loads(request.content)
        if request.url.path == "/api/pull":
            assert data == {"model": MODEL, "stream": False}
            installed = True
        else:
            assert data["model"] == ALIAS
        if request.url.path == "/api/create":
            assert data["from"] == MODEL and data["parameters"]["num_ctx"] == 8192
            assert data["template"] == TEMPLATE and "</think>" in TEMPLATE
        if request.url.path in {"/api/generate", "/api/chat"}:
            assert data["keep_alive"] == -1
        if request.url.path == "/api/chat":
            assert data["think"] is False and data["format"] == answer_schema("extractive")
            assert "Topic overlap" in data["messages"][0]["content"]
            return httpx2.Response(
                200,
                json={
                    "done": True,
                    "done_reason": "stop",
                    "message": {"content": '{"abstain":true,"sources":[]}'},
                },
            )
        return httpx2.Response(200, json={"status": "success"})

    await provision("http://ollama:11434", httpx2.MockTransport(handler))
    assert ("/api/pull" in calls) is (not cached)
    assert calls[-3:] == ["/api/create", "/api/generate", "/api/chat"]


@pytest.mark.parametrize(
    "warmup",
    [
        {"done": False},
        {"done": True, "done_reason": "length"},
        {"done": True, "done_reason": "stop", "message": {"content": '{"abstain":false}'}},
    ],
)
async def test_incomplete_or_unusable_warmup_cannot_enable_api(warmup):
    def handler(request):
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": [{"name": MODEL, "digest": MODEL_DIGEST}]})
        return httpx2.Response(200, json=warmup if request.url.path == "/api/chat" else {})

    with pytest.raises(ModelSetupError, match="warmup"):
        await provision("http://ollama:11434", httpx2.MockTransport(handler))


async def test_unreviewed_model_digest_cannot_start_alias():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx2.Response(200, json={"models": [{"name": MODEL, "digest": "different"}]})

    with pytest.raises(ModelSetupError, match="digest"):
        await provision("http://ollama:11434", httpx2.MockTransport(handler))
    assert calls == ["/api/tags"]


async def test_download_failure_does_not_create_alias():
    def handler(request):
        if request.url.path == "/api/tags":
            return httpx2.Response(200, json={"models": []})
        assert request.url.path == "/api/pull"
        return httpx2.Response(500)

    with pytest.raises(httpx2.HTTPStatusError):
        await provision("http://ollama:11434", httpx2.MockTransport(handler))
