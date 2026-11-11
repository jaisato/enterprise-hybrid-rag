#!/usr/bin/env bash
# Prove the actual production healthcheck waits for TCP, not the temporary init socket.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
startup_dir=$(mktemp -d)
startup_project="ehr-postgres-startup-$$"
compose=(docker compose --env-file "$startup_dir/env" -p "$startup_project" \
    -f compose.production.yaml -f "$startup_dir/override.yaml")
cleanup() {
    result=$?
    trap - EXIT
    "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -rf -- "$startup_dir"
    exit "$result"
}
trap cleanup EXIT
uv run --locked python -m enterprise_hybrid_rag.deployment init \
    --env-file "$startup_dir/env" \
    --image "ghcr.io/jaisato/enterprise-hybrid-rag@sha256:$(printf 'a%.0s' {1..64})" \
    --host localhost --allow-local
cat > "$startup_dir/wait.sh" <<'SH'
echo EHR_TEMPORARY_POSTGRES_INITIALIZING
sleep 10
SH
chmod 644 "$startup_dir/wait.sh"
cat > "$startup_dir/override.yaml" <<YAML
services:
  db:
    volumes:
      - $startup_dir/wait.sh:/docker-entrypoint-initdb.d/000-wait.sh:ro
YAML
"${compose[@]}" up -d db
observed=false
for ((attempt=0; attempt<60; attempt++)); do
    if "${compose[@]}" logs --no-color db | grep -q EHR_TEMPORARY_POSTGRES_INITIALIZING; then
        observed=true
        break
    fi
    sleep 0.5
done
[[ "$observed" == true ]] || { echo 'Initialization marker was not observed.' >&2; exit 1; }
# Leave time for the configured two-second healthcheck while the init socket is live.
sleep 3
container=$("${compose[@]}" ps --quiet db)
health=$(docker inspect --format '{{.State.Health.Status}}' "$container")
[[ "$health" != healthy ]] || {
    echo 'PostgreSQL reported healthy before its TCP server was available.' >&2
    exit 1
}
"${compose[@]}" up --wait --wait-timeout 90 db
"${compose[@]}" exec -T db pg_isready -h 127.0.0.1 -U rag -d rag
echo 'PostgreSQL startup passed: temporary init socket was not ready; final TCP server is ready.'
