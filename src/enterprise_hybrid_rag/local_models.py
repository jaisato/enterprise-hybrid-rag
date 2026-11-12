"""Explicit, pinned local model provisioning for the complete Docker stack."""

import asyncio
import json
import os
import sys

import httpx2

from enterprise_hybrid_rag.answers import answer_schema
from enterprise_hybrid_rag.prompts import EXTRACTIVE_PROMPT

MODEL = "qwen3:4b"
MODEL_DIGEST = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
ALIAS = "ehr-local:v1"
PARAMETERS = {"temperature": 0.7, "top_p": 0.8, "top_k": 20, "seed": 20261110, "num_ctx": 8192}
# Explicit Qwen3 non-thinking ChatML. The pinned upstream Ollama template leaves
# <think> open even with think=false; JSON-constrained output then echoes input.
# This application sends system/user text only and never offers tools.
TEMPLATE = """{{- range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
<think>

</think>

"""


class ModelSetupError(Exception):
    pass


async def provision(url: str, transport: httpx2.AsyncBaseTransport | None = None) -> None:
    async with httpx2.AsyncClient(
        base_url=url, transport=transport, trust_env=False, timeout=30
    ) as client:

        async def digest() -> str | None:
            response = await client.get("/api/tags")
            response.raise_for_status()
            return next(
                (m["digest"] for m in response.json()["models"] if m["name"] == MODEL), None
            )

        installed = await digest()
        if installed is None:
            print(
                f"Provisioning {MODEL}; this explicit setup step requires network access.",
                flush=True,
            )
            response = await client.post(
                "/api/pull", json={"model": MODEL, "stream": False}, timeout=1800
            )
            response.raise_for_status()
            installed = await digest()
        if installed is None or installed.removeprefix("sha256:") != MODEL_DIGEST:
            raise ModelSetupError(
                "Model digest differs from the reviewed version; refusing startup"
            )
        response = await client.post(
            "/api/create",
            json={
                "model": ALIAS,
                "from": MODEL,
                "parameters": PARAMETERS,
                "template": TEMPLATE,
                "stream": False,
            },
            timeout=120,
        )
        response.raise_for_status()
        response = await client.post(
            "/api/generate",
            json={"model": ALIAS, "prompt": "", "stream": False, "keep_alive": -1},
            timeout=120,
        )
        response.raise_for_status()
        # A small CPU can spend most of the first request budget evaluating the
        # shared system prompt. Warm that prefix before readiness, then keep the
        # model resident so ordinary idle periods do not cause another cold start.
        response = await client.post(
            "/api/chat",
            json={
                "model": ALIAS,
                "messages": [
                    {"role": "system", "content": EXTRACTIVE_PROMPT},
                    {"role": "user", "content": '{"question": "Warmup", "evidence": []}'},
                ],
                "stream": False,
                "think": False,
                "format": answer_schema("extractive"),
                "options": {"num_predict": 128},
                "keep_alive": -1,
            },
            timeout=120,
        )
        response.raise_for_status()
        warmup = response.json()
        if (
            warmup.get("done") is not True
            or warmup.get("done_reason") != "stop"
            or json.loads(warmup["message"]["content"]) != {"abstain": True, "sources": []}
        ):
            raise ModelSetupError("Local model warmup failed; refusing startup")
        print(f"Verified {MODEL}@sha256:{MODEL_DIGEST}; {ALIAS} is ready.", flush=True)


def main() -> None:
    try:
        asyncio.run(provision(os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434")))
    except ModelSetupError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
    except (httpx2.HTTPError, ValueError, KeyError, TypeError):
        print(
            "Local model provisioning failed; check Ollama availability and network access.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
