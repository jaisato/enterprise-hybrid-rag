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
if [[ ! -e .env ]]; then
    (umask 077; set -o noclobber; cat .env.example > .env)
fi
uv sync --locked
printf 'Ready. Run make dev to start the API and PostgreSQL.\n'
