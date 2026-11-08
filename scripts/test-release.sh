#!/usr/bin/env bash
# Usage: test-release.sh PATH_TO_PREVIOUS_CHECKOUT
set -euo pipefail
umask 077
if [[ $# != 1 ]]; then echo 'Provide the previous revision checkout path' >&2; exit 2; fi
previous_source=$(realpath -- "$1")
cd "$(dirname "$0")/.."
command -v age >/dev/null
command -v age-keygen >/dev/null
drill_dir=$(mktemp -d)
project="ehr-release-drill-$$"
compose=(docker compose --env-file "$drill_dir/env" --project-name "$project" -f compose.production.yaml)
cleanup() {
    "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -rf -- "$drill_dir"
}
trap cleanup EXIT
docker build --tag enterprise-hybrid-rag:release-previous "$previous_source"
docker build --tag enterprise-hybrid-rag:release-candidate .
cat > "$drill_dir/Dockerfile" <<'DOCKER'
FROM enterprise-hybrid-rag:release-candidate
CMD ["python", "-c", "import time; time.sleep(3600)"]
DOCKER
docker build --tag enterprise-hybrid-rag:release-broken "$drill_dir"
cat > "$drill_dir/Dockerfile" <<'DOCKER'
FROM enterprise-hybrid-rag:release-candidate
USER root
RUN sed -i 's/0007_usage_controls/0999_incompatible/' /app/.venv/lib/python3.12/site-packages/enterprise_hybrid_rag/schema_contract.py
USER app
DOCKER
docker build --tag enterprise-hybrid-rag:release-incompatible "$drill_dir"
uv run --locked python -m enterprise_hybrid_rag.deployment init --env-file "$drill_dir/env" \
    --image "ghcr.io/jaisato/enterprise-hybrid-rag@sha256:$(printf 'a%.0s' {1..64})" --host localhost --allow-local
sed -i 's|^APP_IMAGE=.*|APP_IMAGE=enterprise-hybrid-rag:release-previous|' "$drill_dir/env"
printf 'ANSWER_MIN_RERANK_SCORE=0.8\n' >> "$drill_dir/env"
"${compose[@]}" up --wait --wait-timeout 180
fixture=$(realpath scripts/recovery-fixture.py)
"${compose[@]}" run --rm --no-deps -T --volume "$fixture:/tmp/recovery-fixture.py:ro" migrate \
    python /tmp/recovery-fixture.py seed > "$drill_dir/fixture.token.json"
age-keygen -o "$drill_dir/identity" 2>/dev/null
recipient=$(age-keygen -y "$drill_dir/identity")
bash scripts/backup.sh "$drill_dir/env" "$project" "$drill_dir/backup" "$recipient"
cp "$drill_dir/backup/checkpoint.json" "$drill_dir/trusted-checkpoint.json"
cp "$drill_dir/backup/manifest.json" "$drill_dir/trusted-checkpoint.json.manifest.json"
printf 'LLM_TIMEOUT_SECONDS=45\n' >> "$drill_dir/env"
if EHR_RELEASE_DRILL=1 bash scripts/switch-release.sh "$drill_dir/env" "$project" enterprise-hybrid-rag:release-candidate "$drill_dir/backup" "$drill_dir/trusted-checkpoint.json" > "$drill_dir/rejected.log" 2>&1; then
    echo 'Configuration drift was accepted' >&2
    exit 1
fi
grep -qF 'Runtime configuration differs' "$drill_dir/rejected.log"
sed -i '/^LLM_TIMEOUT_SECONDS=/d' "$drill_dir/env"
sed '/^      ANSWER_MIN_RERANK_SCORE:/d' compose.production.yaml > "$drill_dir/removed-override.yaml"
if EHR_RELEASE_DRILL=1 DEPLOY_COMPOSE_FILE="$drill_dir/removed-override.yaml" bash scripts/switch-release.sh "$drill_dir/env" "$project" enterprise-hybrid-rag:release-candidate "$drill_dir/backup" "$drill_dir/trusted-checkpoint.json" > "$drill_dir/rejected.log" 2>&1; then
    echo 'Removed runtime override was accepted' >&2
    exit 1
fi
grep -qF 'Runtime configuration differs' "$drill_dir/rejected.log"
sed 's/command: \[rag-worker\]/command: [nonexistent-worker]/' compose.production.yaml > "$drill_dir/changed-command.yaml"
if EHR_RELEASE_DRILL=1 DEPLOY_COMPOSE_FILE="$drill_dir/changed-command.yaml" bash scripts/switch-release.sh "$drill_dir/env" "$project" enterprise-hybrid-rag:release-candidate "$drill_dir/backup" "$drill_dir/trusted-checkpoint.json" > "$drill_dir/rejected.log" 2>&1; then
    echo 'Changed worker command was accepted' >&2
    exit 1
fi
grep -qF 'Runtime configuration differs' "$drill_dir/rejected.log"

for rejected in incompatible broken; do
    if EHR_RELEASE_DRILL=1 RELEASE_WAIT_SECONDS=25 bash scripts/switch-release.sh \
        "$drill_dir/env" "$project" "enterprise-hybrid-rag:release-$rejected" \
        "$drill_dir/backup" "$drill_dir/trusted-checkpoint.json" > "$drill_dir/rejected.log" 2>&1; then
        echo 'Invalid candidate was activated' >&2
        exit 1
    fi
    if [[ "$rejected" == broken ]]; then
        grep -qF 'Previous application restored and healthy.' "$drill_dir/rejected.log"
    else
        grep -qF 'Cross-schema rollout requires' "$drill_dir/rejected.log"
    fi
    echo "Verified failure path: $rejected"
    image=$(docker inspect --format '{{.Config.Image}}' "$("${compose[@]}" ps -q api)")
    [[ "$image" == enterprise-hybrid-rag:release-previous ]]
    "${compose[@]}" run --rm --no-deps -T --volume "$fixture:/tmp/recovery-fixture.py:ro" migrate \
        python /tmp/recovery-fixture.py check < "$drill_dir/fixture.token.json"
done
EHR_RELEASE_DRILL=1 bash scripts/switch-release.sh "$drill_dir/env" "$project" \
    enterprise-hybrid-rag:release-candidate "$drill_dir/backup" "$drill_dir/trusted-checkpoint.json"
image=$(docker inspect --format '{{.Config.Image}}' "$("${compose[@]}" ps -q api)")
[[ "$image" == enterprise-hybrid-rag:release-candidate ]]
"${compose[@]}" run --rm --no-deps -T --volume "$fixture:/tmp/recovery-fixture.py:ro" migrate \
    python /tmp/recovery-fixture.py check < "$drill_dir/fixture.token.json"
"${compose[@]}" run --rm --no-deps -T migrate rag-audit verify --checkpoint /dev/stdin < "$drill_dir/trusted-checkpoint.json"
echo 'Release drill passed: schema rejection, unhealthy candidate rollback to previous revision, successful update and preserved data.'
