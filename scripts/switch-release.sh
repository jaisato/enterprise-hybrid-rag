#!/usr/bin/env bash
# Same-schema application rollout with automatic application rollback. Never downgrades data.
set -euo pipefail
umask 077
if [[ $# != 5 ]]; then
    echo 'Usage: switch-release.sh ENV_FILE PROJECT CANDIDATE_IMAGE BACKUP_BUNDLE TRUSTED_CHECKPOINT' >&2
    exit 2
fi
cd "$(dirname "$0")/.."
env_file=$(realpath -- "$1")
project=$2
candidate=$3
bundle=$(realpath -- "$4")
checkpoint=$(realpath -- "$5")
compose=(docker compose --env-file "$env_file" --project-name "$project" -f "${DEPLOY_COMPOSE_FILE:-compose.production.yaml}")
exec 9> "$env_file.release.lock"
flock -n 9 || { echo 'Another release holds this environment lock.' >&2; exit 1; }
if [[ "${EHR_RELEASE_DRILL:-0}" == 1 ]]; then
    [[ "$project" == ehr-release-drill-* && "$candidate" == enterprise-hybrid-rag:* ]] || exit 2
else
    uv run --locked python -m enterprise_hybrid_rag.deployment check --env-file "$env_file" --image "$candidate"
    docker pull --quiet "$candidate"
fi
previous=$(uv run --locked python - "$env_file" <<'PY'
import sys
from dotenv import dotenv_values
print(dotenv_values(sys.argv[1], interpolate=False)['APP_IMAGE'])
PY
)
container=$("${compose[@]}" ps -q api)
[[ -n "$container" ]] || { echo 'Existing healthy deployment required.' >&2; exit 1; }
actual=$(docker inspect --format '{{.Config.Image}}' "$container")
[[ "$previous" == "$actual" ]] || { echo 'Environment image differs from the running API.' >&2; exit 1; }
temporary=$(mktemp -d)
activated=false
committed=false
write_image() {
    uv run --locked python - "$env_file" "$1" <<'PY'
import os, pathlib, sys, tempfile
path = pathlib.Path(sys.argv[1])
lines = [line for line in path.read_text().splitlines() if not line.startswith('APP_IMAGE=')]
lines.append('APP_IMAGE=' + sys.argv[2])
fd, name = tempfile.mkstemp(dir=path.parent, prefix='.release-env-')
try:
    with os.fdopen(fd, 'w') as output:
        output.write('\n'.join(lines) + '\n')
        output.flush()
        os.fsync(output.fileno())
    os.replace(name, path)
finally:
    if os.path.exists(name): os.unlink(name)
PY
}
cleanup() {
    code=$?
    trap - EXIT
    if [[ "$activated" == true && "$committed" != true ]]; then
        echo 'Candidate failed; restoring previous application image without changing database data.' >&2
        if APP_IMAGE="$previous" "${compose[@]}" up --no-deps --wait --wait-timeout 120 api worker indexer; then
            write_image "$previous"
            echo 'Previous application restored and healthy.' >&2
        else
            echo 'Automatic application rollback failed; inspect the deployment before routing traffic.' >&2
        fi
        code=1
    fi
    rm -rf -- "$temporary"
    exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# This controller changes only the image. Refuse config drift that an image rollback cannot undo.
"${compose[@]}" config --format json > "$temporary/compose.json"
for service in api worker indexer; do
    current_container=$("${compose[@]}" ps -q "$service")
    [[ -n "$current_container" ]] || { echo 'All current services must be running.' >&2; exit 1; }
    docker inspect --format '{{json .Config.Env}}' "$current_container" > "$temporary/$service-env.json"
done
python3 - "$temporary" <<'PYCODE'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
config = json.loads((root / 'compose.json').read_text())
for service in ('api', 'worker', 'indexer'):
    live = dict(item.split('=', 1) for item in json.loads((root / (service + '-env.json')).read_text()))
    expected = config['services'][service]['environment']
    assert all(live.get(key) == str(value) for key, value in expected.items()), 'Runtime configuration differs; use a separate configuration change procedure'
PYCODE
# Read the live schema through the existing runtime identity and its role/readiness guard.
"${compose[@]}" exec -T api python - > "$temporary/current.json" <<'PY'
import asyncio, json
from sqlalchemy import text
from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.database import Database
async def check():
    database = Database(Settings())
    try:
        await database.check()
        async with database.engine.connect() as connection:
            revision = await connection.scalar(text('SELECT version_num FROM public.alembic_version'))
        print(json.dumps({'revision': revision}))
    finally:
        await database.close()
asyncio.run(check())
PY
docker run --rm --network none --read-only --cap-drop ALL --entrypoint python "$candidate" \
    -m enterprise_hybrid_rag.schema_contract > "$temporary/candidate.json"
python3 - "$temporary" "$bundle" "$checkpoint" <<'PY'
import hashlib, json, pathlib, sys
root, bundle, checkpoint = map(pathlib.Path, sys.argv[1:])
current = json.loads((root / 'current.json').read_text())['revision']
contract = json.loads((root / 'candidate.json').read_text())
assert contract['format'] == 1
assert contract['migration_target'] == current, 'Cross-schema rollout requires a separately reviewed expand/contract migration'
assert current in contract['readable'] and current in contract['writable'], 'Incompatible candidate'
assert not checkpoint.is_relative_to(bundle), 'An independently retained checkpoint is required'
assert json.loads(checkpoint.read_text()) == json.loads((bundle / 'checkpoint.json').read_text())
manifest = json.loads((bundle / 'manifest.json').read_text())
assert manifest['format'] == 1
assert set(manifest['sha256']) == {'database.dump.age', 'checkpoint.json', 'images.txt'}
for name, expected in manifest['sha256'].items():
    assert not (bundle / name).is_symlink()
    with (bundle / name).open('rb') as source:
        assert hashlib.file_digest(source, 'sha256').hexdigest() == expected, 'Invalid backup'
PY
"${compose[@]}" run --rm --no-deps -T migrate rag-audit verify --checkpoint /dev/stdin < "$checkpoint"
# The guard above requires the target revision to equal the installed revision (idempotent upgrade).
APP_IMAGE="$candidate" "${compose[@]}" run --rm --no-deps -T migrate rag-migrate upgrade head
activated=true
APP_IMAGE="$candidate" "${compose[@]}" up --no-deps --wait --wait-timeout "${RELEASE_WAIT_SECONDS:-120}" api worker indexer
APP_IMAGE="$candidate" "${compose[@]}" run --rm --no-deps -T migrate python - < scripts/smoke-access.py
if [[ "${EHR_RELEASE_DRILL:-0}" != 1 ]]; then
    uv run --locked python - "$env_file" <<'PY'
import sys, urllib.request
from dotenv import dotenv_values
host = dotenv_values(sys.argv[1], interpolate=False)['PUBLIC_HOST']
for path in ('/health/ready', '/app/'):
    with urllib.request.urlopen('https://' + host + path, timeout=15) as response:
        assert response.status == 200
PY
fi
write_image "$candidate"
committed=true
printf 'Release activated: %s\nPrevious image for application rollback: %s\n' "$candidate" "$previous"
