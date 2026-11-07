#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
for command_name in uv docker make; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
        printf 'Missing prerequisite: %s (see docs/development.md)\n' "$command_name" >&2
        exit 1
    fi
done
docker compose version >/dev/null
docker info >/dev/null
uv sync --locked
uv run --locked rag-assets
uv run --locked python - <<'PY'
from pathlib import Path
from enterprise_hybrid_rag.local_config import configure_local_environment

configure_local_environment(Path(".env.example"), Path(".env"))
PY
printf 'Ready. Run make dev to start the API and PostgreSQL.\n'
