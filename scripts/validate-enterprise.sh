#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -n $(git status --porcelain) ]]; then
    echo 'Commit the evaluation code and protocol before measuring.' >&2
    exit 2
fi
export VALIDATION_MODEL_NETWORK="${VALIDATION_MODEL_NETWORK:-enterprise-hybrid-rag-local_default}"
docker network inspect "$VALIDATION_MODEL_NETWORK" >/dev/null
export VALIDATION_PROFILE="${VALIDATION_PROFILE:-full}"
[[ "$VALIDATION_PROFILE" == quality || "$VALIDATION_PROFILE" == full || "$VALIDATION_PROFILE" == cold ]] || exit 2
export RERANK_CACHE_ENTRIES=2048
if [[ "$VALIDATION_PROFILE" == cold ]]; then export RERANK_CACHE_ENTRIES=0; fi
validation_dataset="${VALIDATION_DATASET:-enterprise-public-v1}"
case "$validation_dataset" in
    enterprise-public-v1) export VALIDATION_CORPUS_DIRECTORY="$PWD/data/enterprise-public/documents" ;;
    enterprise-independent-v1) export VALIDATION_CORPUS_DIRECTORY="$PWD/data/enterprise-independent/documents" ;;
    enterprise-supplier-v1) export VALIDATION_CORPUS_DIRECTORY="$PWD/data/enterprise-supplier/documents" ;;
    *) echo 'Unsupported validation dataset; review and freeze it first.' >&2; exit 2 ;;
esac
export VALIDATION_MANIFEST="$PWD/evaluation/datasets/$validation_dataset/manifest.json"
export VALIDATION_CODE_COMMIT=$(git rev-parse HEAD)
export VALIDATION_UID=$(id -u) VALIDATION_GID=$(id -g)
export VALIDATION_IMAGE="enterprise-hybrid-rag-validation:$VALIDATION_CODE_COMMIT"
mkdir -p data/enterprise-runs "$VALIDATION_CORPUS_DIRECTORY"
validation_directory=$(mktemp -d "data/enterprise-runs/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
export VALIDATION_OUTPUT_DIRECTORY="$PWD/$validation_directory"
validation_project="ehr-validation-$(date -u +%s)-$$"
unset POSTGRES_PASSWORD RAG_APP_PASSWORD RAG_MIGRATOR_PASSWORD RAG_WORKER_PASSWORD
docker run --rm -i --network none --user "$VALIDATION_UID:$VALIDATION_GID" \
    -v "$VALIDATION_OUTPUT_DIRECTORY:/out" \
    python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df \
    python - <<'PY'
import os, secrets
fd = os.open('/out/config.env', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, 'w') as output:
    for key in ('POSTGRES_PASSWORD','RAG_APP_PASSWORD','RAG_MIGRATOR_PASSWORD','RAG_WORKER_PASSWORD'):
        output.write(key + '=' + secrets.token_hex(24) + '\n')
PY
compose=(docker compose --env-file "$VALIDATION_OUTPUT_DIRECTORY/config.env" \
    -p "$validation_project" -f compose.enterprise.yaml)
monitor_pid=''
cleanup() {
    validation_exit=$?
    trap - EXIT
    if [[ -n "$monitor_pid" ]]; then
        kill "$monitor_pid" 2>/dev/null || true
        wait "$monitor_pid" 2>/dev/null || true
    fi
    if [[ -n ${VALIDATION_IMAGE_ID:-} ]]; then
        "${compose[@]}" logs --no-color --tail 80 > "$VALIDATION_OUTPUT_DIRECTORY/containers.log" 2>&1 || true
        "${compose[@]}" ps --all --format json > "$VALIDATION_OUTPUT_DIRECTORY/services.json" || true
        # This invocation owns this random project and its sole database volume.
        # The model network is external and the user's model volume is never attached.
        "${compose[@]}" down --volumes --remove-orphans || true
    fi
    rm -f "$VALIDATION_OUTPUT_DIRECTORY/config.env"
    printf 'Validation artifacts: %s\n' "$VALIDATION_OUTPUT_DIRECTORY"
    exit "$validation_exit"
}
trap cleanup EXIT
docker build --label "org.opencontainers.image.revision=$VALIDATION_CODE_COMMIT" \
    --tag "$VALIDATION_IMAGE" .
export VALIDATION_IMAGE_ID=$(docker image inspect "$VALIDATION_IMAGE" --format '{{.Id}}')
docker run --rm --user "$VALIDATION_UID:$VALIDATION_GID" \
    -v "$PWD/scripts/fetch-public-corpus.py:/fetch.py:ro" \
    -v "$VALIDATION_MANIFEST:/manifest.json:ro" \
    -v "$VALIDATION_CORPUS_DIRECTORY:/corpus" \
    "$VALIDATION_IMAGE" python /fetch.py
"${compose[@]}" up --wait --wait-timeout 180
(
    while true; do
        printf '{"sampled_at":"%s"}\n' "$(date -u +%FT%TZ)"
        mapfile -t validation_containers < <("${compose[@]}" ps --quiet)
        if [[ ${#validation_containers[@]} -gt 0 ]]; then
            docker stats --no-stream --format '{{json .}}' "${validation_containers[@]}"
        fi
        sleep 60
    done
) > "$VALIDATION_OUTPUT_DIRECTORY/resources.jsonl" &
monitor_pid=$!
"${compose[@]}" run --rm --no-deps -T benchmark-runner
