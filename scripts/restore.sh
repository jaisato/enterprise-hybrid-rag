#!/usr/bin/env bash
# Restore only to an already provisioned EMPTY database; never runs migrations or starts API.
set -euo pipefail
umask 077
if [[ $# != 5 ]]; then
    echo 'Usage: restore.sh TARGET_ENV TARGET_PROJECT BUNDLE AGE_IDENTITY TRUSTED_CHECKPOINT' >&2
    exit 2
fi
cd "$(dirname "$0")/.."
command -v age >/dev/null
env_file=$(realpath -- "$1")
project=$2
bundle=$(realpath -- "$3")
identity=$(realpath -- "$4")
checkpoint=$(realpath -- "$5")
compose=(docker compose --env-file "$env_file" --project-name "$project" -f "${DEPLOY_COMPOSE_FILE:-compose.production.yaml}")
python3 - "$bundle" "$identity" "$checkpoint" <<'PY'
import hashlib, json, pathlib, sys
root, identity, checkpoint = map(pathlib.Path, sys.argv[1:])
assert identity.is_file() and not identity.stat().st_mode & 0o077, 'Identity must be private'
assert checkpoint.is_file(), 'An independently retained checkpoint is required'
assert not checkpoint.is_relative_to(root), 'Use an independently retained checkpoint outside the bundle'
manifest = json.loads((root / 'manifest.json').read_text())
assert manifest['format'] == 1
assert set(manifest['sha256']) == {'database.dump.age', 'checkpoint.json', 'images.txt'}
for name, expected in manifest['sha256'].items():
    assert not (root / name).is_symlink(), 'Backup entries cannot be symlinks'
    with (root / name).open('rb') as source:
        assert hashlib.file_digest(source, 'sha256').hexdigest() == expected, 'Backup checksum mismatch'
PY
empty=$("${compose[@]}" exec -T db sh -c 'export PGPASSWORD="$POSTGRES_PASSWORD"; exec psql --no-psqlrc --no-password --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --tuples-only --no-align --command="SELECT to_regnamespace('\''rag'\'') IS NULL AND to_regnamespace('\''private'\'') IS NULL AND to_regclass('\''public.alembic_version'\'') IS NULL"')
if [[ "$empty" != t ]]; then
    echo 'Restore refused: destination contains application data or schema.' >&2
    exit 1
fi
# Authenticate the complete ciphertext before PostgreSQL sees any plaintext.
# Prefer TMPDIR on encrypted storage or tmpfs; cleanup is not a secure-erasure guarantee.
temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
age --decrypt --identity "$identity" --output "$temporary/database.dump" "$bundle/database.dump.age"
"${compose[@]}" exec -T db sh -c 'export PGPASSWORD="$POSTGRES_PASSWORD"; exec pg_restore --no-password --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --exit-on-error --single-transaction' < "$temporary/database.dump"
# Owner/ACL information is preserved; source and destination use the same provisioned role names.
"${compose[@]}" run --rm --no-deps -T migrate \
    rag-audit verify --checkpoint /dev/stdin < "$checkpoint"
printf 'Restore and trusted audit verification passed. Services remain stopped; run release smoke before routing traffic.\n'
