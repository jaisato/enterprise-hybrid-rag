#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command_name=${1:-up}
export COMPOSE_PROJECT_NAME="${LOCAL_PROJECT:-enterprise-hybrid-rag-local}"
# This stack owns its credentials and ports in .env.local. Do not accidentally
# inherit database secrets or ports from another project's shell environment.
unset POSTGRES_USER POSTGRES_DB POSTGRES_PASSWORD RAG_APP_PASSWORD RAG_MIGRATOR_PASSWORD RAG_WORKER_PASSWORD
unset API_PORT DATABASE_PORT OLLAMA_PORT
[[ "$COMPOSE_PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]+$ ]] || { echo 'Invalid LOCAL_PROJECT.' >&2; exit 2; }
compose=(docker compose --env-file .env.local -f compose.yaml -f compose.local.yaml)
if [[ "$command_name" == up ]]; then
    docker info >/dev/null
    available_cpus=$(docker info --format '{{.NCPU}}')
    export LOCAL_OLLAMA_CPUS=$((available_cpus < 4 ? available_cpus : 4))
    docker run --rm -i --user "$(id -u):$(id -g)" --network none \
        -v "$PWD:/workspace" -w /workspace \
        -e LOCAL_API_PORT="${LOCAL_API_PORT:-8000}" \
        -e LOCAL_DATABASE_PORT="${LOCAL_DATABASE_PORT:-55432}" \
        -e LOCAL_OLLAMA_PORT="${LOCAL_OLLAMA_PORT:-11435}" \
        python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df \
        python - < scripts/init-local-env.py
    accelerator=${LOCAL_ACCELERATOR:-auto}
    if [[ "$accelerator" == auto ]]; then
        accelerator=cpu
        if [[ $(docker info --format '{{if index .Runtimes "nvidia"}}yes{{end}}') == yes ]]; then
            accelerator=gpu
        fi
    fi
    case "$accelerator" in
        gpu) compose+=(-f compose.local-gpu.yaml) ;;
        cpu) ;;
        *) echo 'LOCAL_ACCELERATOR must be auto, cpu or gpu.' >&2; exit 2 ;;
    esac
    echo "Starting the complete local stack ($accelerator). First provisioning downloads the pinned model."
    "${compose[@]}" up --build --wait --wait-timeout 1800
    address=$("${compose[@]}" port api 8000)
    printf 'Ready: http://%s/app/ — run make local-demo for private access credentials.\n' "$address"
else
    [[ -f .env.local ]] || { echo 'Run make local-up first.' >&2; exit 1; }
    case "$command_name" in
        down) "${compose[@]}" down --remove-orphans ;;
        logs) "${compose[@]}" logs --tail 80 -f api worker indexer ollama model-init ;;
        status) "${compose[@]}" ps --all ;;
        demo)
            mkdir -p data/local
            chmod 700 data/local
            if [[ -e data/local/demo.token.json ]]; then
                echo 'Existing data/local/demo.token.json preserved; use rag-admin token for renewal.'
            else
                "${compose[@]}" run --rm --no-deps -T --user "$(id -u):$(id -g)" \
                    -v "$PWD/data/local:/credentials" migrate \
                    rag-admin demo --output /credentials/demo.token.json
            fi
            if [[ ! -d data/local/documents ]]; then
                "${compose[@]}" run --rm --no-deps -T --user "$(id -u):$(id -g)" \
                    -v "$PWD/data/local:/credentials" migrate \
                    python - /credentials/documents < scripts/demo-documents.py
            fi
            ;;
        check) "${compose[@]}" run --rm --no-deps -T migrate python - < scripts/smoke-local.py ;;
        *) echo 'Usage: local-stack.sh up|down|logs|status|demo|check' >&2; exit 2 ;;
    esac
fi
