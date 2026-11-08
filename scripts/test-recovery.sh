#!/usr/bin/env bash
# Real encrypted backup/restore drill; both projects and all volumes are disposable.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
command -v age >/dev/null
command -v age-keygen >/dev/null
drill_dir=$(mktemp -d)
source_project="ehr-recovery-source-$$"
target_project="ehr-recovery-target-$$"
compose_file=$(realpath compose.production.yaml)
source_compose=(docker compose --env-file "$drill_dir/source.env" --project-name "$source_project" -f "$compose_file")
target_compose=(docker compose --env-file "$drill_dir/target.env" --project-name "$target_project" -f "$compose_file")
cleanup() {
    "${source_compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
    "${target_compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -rf -- "$drill_dir"
}
trap cleanup EXIT
for target in source target; do
    uv run --locked python -m enterprise_hybrid_rag.deployment init --env-file "$drill_dir/$target.env" \
        --image "ghcr.io/jaisato/enterprise-hybrid-rag@sha256:$(printf 'a%.0s' {1..64})" --host localhost --allow-local
    # Only this isolated drill substitutes a locally built image for a registry digest.
    sed -i 's|^APP_IMAGE=.*|APP_IMAGE=enterprise-hybrid-rag:recovery-smoke|' "$drill_dir/$target.env"
done
docker build --tag enterprise-hybrid-rag:recovery-smoke .
"${source_compose[@]}" up --wait --wait-timeout 180
"${target_compose[@]}" up --wait --wait-timeout 90 db
fixture=$(realpath scripts/recovery-fixture.py)
"${source_compose[@]}" run --rm --no-deps -T --volume "$fixture:/tmp/recovery-fixture.py:ro" migrate \
    python /tmp/recovery-fixture.py seed > "$drill_dir/fixture.token.json"
age-keygen -o "$drill_dir/identity" 2>/dev/null
recipient=$(age-keygen -y "$drill_dir/identity")
age-keygen -o "$drill_dir/wrong-identity" 2>/dev/null
bash scripts/backup.sh "$drill_dir/source.env" "$source_project" "$drill_dir/bundle" "$recipient"
# Represents separate checkpoint custody; never use the bundled anchor as independent trust.
cp "$drill_dir/bundle/checkpoint.json" "$drill_dir/trusted-checkpoint.json"
cp "$drill_dir/bundle/manifest.json" "$drill_dir/trusted-checkpoint.json.manifest.json"
cp -r "$drill_dir/bundle" "$drill_dir/corrupted"
python3 - "$drill_dir/corrupted" <<'PYCODE'
import hashlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
archive = root / 'database.dump.age'
raw = bytearray(archive.read_bytes())
raw[-1] ^= 1
archive.write_bytes(raw)
manifest = json.loads((root / 'manifest.json').read_text())
manifest['sha256']['database.dump.age'] = hashlib.sha256(raw).hexdigest()
(root / 'manifest.json').write_text(json.dumps(manifest))
PYCODE
if bash scripts/restore.sh "$drill_dir/target.env" "$target_project" "$drill_dir/corrupted" "$drill_dir/identity" "$drill_dir/trusted-checkpoint.json" > "$drill_dir/expected-failure.log" 2>&1; then
    echo 'Trusted manifest accepted a replaced backup' >&2
    exit 1
fi
grep -qF "Trusted backup manifest mismatch" "$drill_dir/expected-failure.log"

if bash scripts/restore.sh "$drill_dir/target.env" "$target_project" "$drill_dir/bundle" "$drill_dir/wrong-identity" "$drill_dir/trusted-checkpoint.json" > "$drill_dir/expected-failure.log" 2>&1; then
    echo 'Wrong-key restore unexpectedly succeeded' >&2
    exit 1
fi
bash scripts/restore.sh "$drill_dir/target.env" "$target_project" "$drill_dir/bundle" "$drill_dir/identity" "$drill_dir/trusted-checkpoint.json"
if bash scripts/restore.sh "$drill_dir/target.env" "$target_project" "$drill_dir/bundle" "$drill_dir/identity" "$drill_dir/trusted-checkpoint.json" > "$drill_dir/expected-failure.log" 2>&1; then
    echo 'Nonempty-target restore unexpectedly succeeded' >&2
    exit 1
fi
"${target_compose[@]}" up --wait --wait-timeout 180
"${target_compose[@]}" run --rm --no-deps -T --volume "$fixture:/tmp/recovery-fixture.py:ro" migrate \
    python /tmp/recovery-fixture.py check < "$drill_dir/fixture.token.json"
"${target_compose[@]}" run --rm --no-deps -T migrate rag-audit verify --checkpoint /dev/stdin < "$drill_dir/trusted-checkpoint.json"
echo 'Encrypted recovery drill passed, including tamper, wrong-key and nonempty-target rejection.'
