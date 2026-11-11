#!/usr/bin/env bash
# Usage: backup.sh ENV_FILE COMPOSE_PROJECT NEW_BUNDLE_DIRECTORY AGE_RECIPIENT
set -euo pipefail
umask 077
if [[ $# != 4 ]]; then
    echo 'Usage: backup.sh ENV_FILE COMPOSE_PROJECT NEW_BUNDLE_DIRECTORY AGE_RECIPIENT' >&2
    exit 2
fi
cd "$(dirname "$0")/.."
command -v age >/dev/null
env_file=$(realpath -- "$1")
project=$2
bundle=$3
recipient=$4
compose=(docker compose --env-file "$env_file" --project-name "$project" -f "${DEPLOY_COMPOSE_FILE:-compose.production.yaml}")
source scripts/deploy-compose.sh
# mkdir is exclusive: cleanup can only remove the directory created by this invocation.
mkdir -- "$bundle"
complete=false
cleanup() { if [[ "$complete" != true ]]; then rm -rf -- "$bundle"; fi; }
trap cleanup EXIT
# Anchor first: the subsequent consistent pg_dump snapshot must include this prefix.
"${compose[@]}" run --rm --no-deps -T migrate rag-audit verify > "$bundle/checkpoint-envelope.json"
python3 - "$bundle" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
data = json.loads((root / 'checkpoint-envelope.json').read_text())
assert data.pop('valid') is True
assert set(data) == {'format', 'chain_id', 'sequence', 'hash'}
(root / 'checkpoint.json').write_text(json.dumps(data, indent=2) + '\n')
(root / 'checkpoint-envelope.json').unlink()
PY
"${compose[@]}" exec -T db sh -c 'export PGPASSWORD="$POSTGRES_PASSWORD"; exec pg_dump --no-password --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format=custom' \
    | age --encrypt --recipient "$recipient" --output "$bundle/database.dump.age"
"${compose[@]}" config --images > "$bundle/images.txt"
python3 - "$bundle" <<'PY'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
hashes = {}
for name in ('database.dump.age', 'checkpoint.json', 'images.txt'):
    with (root / name).open('rb') as source:
        hashes[name] = hashlib.file_digest(source, 'sha256').hexdigest()
(root / 'manifest.json').write_text(json.dumps({'format': 1, 'sha256': hashes}, indent=2) + '\n')
PY
complete=true
printf 'Encrypted backup created. Retain checkpoint AND manifest independently; copy the encrypted bundle off-host.\n'
