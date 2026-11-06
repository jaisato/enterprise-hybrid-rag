#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
test_port="${TEST_DATABASE_PORT:-55433}"
test_project="${TEST_COMPOSE_PROJECT_NAME:-enterprise-hybrid-rag-tests}"
export TEST_DATABASE_PORT="$test_port"
TEST_POSTGRES_PASSWORD=$(uv run --locked python -c 'import secrets; print(secrets.token_hex(24))')
TEST_APP_PASSWORD=$(uv run --locked python -c 'import secrets; print(secrets.token_hex(24))')
TEST_MIGRATOR_PASSWORD=$(uv run --locked python -c 'import secrets; print(secrets.token_hex(24))')
TEST_WORKER_PASSWORD=$(uv run --locked python -c 'import secrets; print(secrets.token_hex(24))')
export TEST_POSTGRES_PASSWORD TEST_APP_PASSWORD TEST_MIGRATOR_PASSWORD TEST_WORKER_PASSWORD
export TEST_DATABASE_URL="postgresql+asyncpg://rag_app:${TEST_APP_PASSWORD}@127.0.0.1:${test_port}/rag_test"
export TEST_MIGRATION_DATABASE_URL="postgresql+asyncpg://rag_migrator:${TEST_MIGRATOR_PASSWORD}@127.0.0.1:${test_port}/rag_test"
export TEST_ADMIN_DATABASE_URL="postgresql+asyncpg://rag_test:${TEST_POSTGRES_PASSWORD}@127.0.0.1:${test_port}/rag_test"
export TEST_WORKER_DATABASE_URL="postgresql+asyncpg://rag_worker:${TEST_WORKER_PASSWORD}@127.0.0.1:${test_port}/rag_test"
cleanup() {
    docker compose --project-name "$test_project" -f compose.test.yaml down --remove-orphans
}
trap cleanup EXIT
docker compose --project-name "$test_project" -f compose.test.yaml up --wait --wait-timeout 90
MIGRATION_DATABASE_URL="$TEST_MIGRATION_DATABASE_URL" uv run --locked rag-migrate upgrade head
uv run --locked pytest "$@"
