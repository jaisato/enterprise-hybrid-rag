#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
test_port="${TEST_DATABASE_PORT:-55433}"
test_project="${TEST_COMPOSE_PROJECT_NAME:-enterprise-hybrid-rag-tests}"
export TEST_DATABASE_PORT="$test_port"
export TEST_DATABASE_URL="postgresql+asyncpg://rag_test:rag_test_only@127.0.0.1:${test_port}/rag_test"
cleanup() {
    docker compose --project-name "$test_project" -f compose.test.yaml down --remove-orphans
}
trap cleanup EXIT
docker compose --project-name "$test_project" -f compose.test.yaml up --wait --wait-timeout 90
uv run --locked pytest "$@"
