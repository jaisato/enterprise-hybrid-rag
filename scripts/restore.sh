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
source scripts/deploy-compose.sh
python3 scripts/verify_backup.py "$bundle" "$checkpoint"
python3 - "$identity" <<'PYCODE'
import pathlib, sys
identity = pathlib.Path(sys.argv[1])
assert identity.is_file() and not identity.stat().st_mode & 0o077, 'Identity must be private'
PYCODE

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
