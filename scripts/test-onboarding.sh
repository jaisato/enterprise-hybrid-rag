#!/usr/bin/env bash
# Test the committed snapshot from a separate clone, with a fresh environment and volume.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
source_root=$(pwd)
revision=$(git rev-parse HEAD)
temporary=$(mktemp -d)
checkout="$temporary/checkout"
project="ehr-onboarding-$(basename "$temporary" | tr '[:upper:].' '[:lower:]-')"
cleanup() {
    code=$?
    trap - EXIT
    if [[ -f "$checkout/.env" ]]; then
        docker compose --project-directory "$checkout" --env-file "$checkout/.env" \
            --project-name "$project" -f "$checkout/compose.yaml" \
            down --volumes --remove-orphans >/dev/null 2>&1 || code=1
    fi
    docker image rm "$project-api:local" >/dev/null 2>&1 || true
    rm -rf -- "$temporary"
    exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Versioned init scripts are mounted into PostgreSQL, whose uid must read them.
# The enclosing mktemp directory remains private; generated credentials stay 0600.
(
    umask 022
    git clone --quiet --local --no-hardlinks "$source_root" "$checkout"
    git -C "$checkout" checkout --quiet --detach "$revision"
)
for path in .env .venv node_modules frontend/node_modules data; do
    [[ ! -e "$checkout/$path" ]] || { echo 'Clone contains unexpected local state.' >&2; exit 1; }
done
# Reserve distinct free loopback ports for selection; Docker owns them after startup.
read -r api_port database_port < <(python3 - <<'PY'
import socket
with socket.socket() as api, socket.socket() as database:
    api.bind(('127.0.0.1', 0))
    database.bind(('127.0.0.1', 0))
    print(api.getsockname()[1], database.getsockname()[1])
PY
)
printf 'Onboarding committed revision %s in isolated project %s\n' "$revision" "$project"
# Keep only host tool/daemon configuration. Never inherit application credentials,
# provider settings, project names, model paths or virtual environments.
env -i HOME="$HOME" PATH="$PATH" LANG=C.UTF-8 \
    DOCKER_HOST="${DOCKER_HOST:-}" DOCKER_CONTEXT="${DOCKER_CONTEXT:-}" \
    DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}" \
    COMPOSE_PROJECT_NAME="$project" API_PORT="$api_port" DATABASE_PORT="$database_port" \
    API_URL="http://127.0.0.1:$api_port" \
    bash -s -- "$checkout" <<'SH'
set -euo pipefail
umask 077
cd "$1"
make bootstrap
[[ $(stat -c '%a' .env) == 600 ]]
before=$(sha256sum .env)
make bootstrap
[[ "$before" == "$(sha256sum .env)" ]] || { echo 'Bootstrap changed existing credentials.' >&2; exit 1; }
make dev
make smoke
uv run --locked rag-admin demo --output onboarding.token.json
uv run --locked python - <<'PY'
import json, os, tomllib, urllib.error, urllib.request
from pathlib import Path
data = json.loads(Path('onboarding.token.json').read_text())
assert Path('onboarding.token.json').stat().st_mode & 0o777 == 0o600
url = os.environ['API_URL']
for role, count in [('viewer', 1), ('editor', 2), ('admin', 3)]:
    request = urllib.request.Request(
        f"{url}/v1/tenants/{data['tenant_id']}/documents",
        headers={'Authorization': 'Bearer ' + data['accounts'][role]['access_token']},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        assert len(json.load(response)) == count
with urllib.request.urlopen(url + '/openapi.json', timeout=10) as response:
    assert json.load(response)['info']['version'] == tomllib.loads(Path('pyproject.toml').read_text())['project']['version']
print('Fresh credentials, role visibility, API version, UI and full real-model smoke verified.')
PY
SH
printf 'Clean-clone onboarding passed; removing only its temporary project and data.\n'
