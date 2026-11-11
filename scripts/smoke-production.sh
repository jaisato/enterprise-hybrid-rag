#!/usr/bin/env bash
# Disposable production topology and verified local TLS; never targets a remote deployment.
set -euo pipefail
cd "$(dirname "$0")/.."
smoke_dir=$(mktemp -d)
smoke_project="ehr-production-smoke-$$"
smoke_image="enterprise-hybrid-rag:production-smoke"
compose=(docker compose --project-name "$smoke_project" --env-file "$smoke_dir/env" -f compose.production.yaml -f compose.edge.yaml)
wait_seconds=180
if [[ "${SMOKE_LOCAL_MODEL:-0}" == 1 ]]; then
    compose+=(-f compose.model.yaml)
    wait_seconds=1800
fi
compose+=(-f "$smoke_dir/override.yaml")
cleanup() {
    code=$?
    trap - EXIT
    if [[ "$code" != 0 ]]; then
        "${compose[@]}" logs --no-color --tail 60 || true
    fi
    "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -rf "$smoke_dir"
    exit "$code"
}
trap cleanup EXIT
uv run --locked python -m enterprise_hybrid_rag.deployment init --env-file "$smoke_dir/env" \
    --image "ghcr.io/jaisato/enterprise-hybrid-rag@sha256:$(printf 'a%.0s' {1..64})" --host localhost --allow-local
# Only the disposable test overrides the release digest and requests a local CA.
cat > "$smoke_dir/override.yaml" <<YAML
services:
  api: {image: "$smoke_image", pull_policy: never}
  worker: {image: "$smoke_image", pull_policy: never}
  indexer: {image: "$smoke_image", pull_policy: never}
  migrate: {image: "$smoke_image", pull_policy: never}
  gateway:
    environment: {CADDY_GLOBAL_OPTIONS: local_certs}
    ports: !override
      - "127.0.0.1::443"
      - "127.0.0.1::80"
YAML
if [[ "${SMOKE_LOCAL_MODEL:-0}" == 1 ]]; then
    cat >> "$smoke_dir/override.yaml" <<YAML
  model-init: {image: "$smoke_image", pull_policy: never}
YAML
fi
docker build --tag "$smoke_image" .
"${compose[@]}" up --wait --wait-timeout "$wait_seconds"
"${compose[@]}" run --rm --no-deps -T api python -c 'import importlib.util; assert all(importlib.util.find_spec(name) is None for name in ("ragas", "diskcache", "pytest"))'
"${compose[@]}" cp gateway:/data/caddy/pki/authorities/local/root.crt "$smoke_dir/root.crt"
https_port=$("${compose[@]}" port gateway 443 | sed 's/.*://')
http_port=$("${compose[@]}" port gateway 80 | sed 's/.*://')
uv run --locked python - "$smoke_dir/root.crt" "$https_port" "$http_port" <<'PY'
import ssl, sys, urllib.request, urllib.error
context = ssl.create_default_context(cafile=sys.argv[1])
base = f'https://localhost:{sys.argv[2]}'
for path in ('/health/live', '/health/ready', '/app/'):
    with urllib.request.urlopen(base + path, context=context, timeout=10) as response:
        assert response.status == 200
        assert response.headers['Strict-Transport-Security'] == 'max-age=31536000'
for path, expected in (('/docs', 404), ('/openapi.json', 404), ('/v1/me', 401)):
    try:
        urllib.request.urlopen(base + path, context=context, timeout=10)
        raise AssertionError('Unexpected public endpoint')
    except urllib.error.HTTPError as error:
        assert error.code == expected
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None
try:
    urllib.request.build_opener(NoRedirect).open(f'http://localhost:{sys.argv[3]}/app/')
except urllib.error.HTTPError as error:
    assert error.code == 308 and error.headers['Location'].startswith('https://localhost/')
else:
    raise AssertionError('HTTP must redirect to HTTPS')
print('Production topology: verified TLS, HTTP redirect, UI, readiness and hidden development docs passed.')
PY
"${compose[@]}" run --rm --no-deps -T migrate python - < scripts/smoke-access.py
if [[ "${SMOKE_LOCAL_MODEL:-0}" == 1 ]]; then
    "${compose[@]}" run --rm --no-deps -T migrate python - < scripts/smoke-local.py
fi
