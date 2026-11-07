#!/usr/bin/env bash
set -euo pipefail
api_url="${API_URL:-http://127.0.0.1:8000}"
for endpoint in live ready; do
    curl --fail --silent --show-error --max-time 10 "${api_url}/health/${endpoint}"
    printf '\n'
done
# The production image must include the compiled same-origin browser app.
curl --fail --silent --show-error --max-time 10 "${api_url}/app/" | python3 -c 'import sys; assert "id=\"root\"" in sys.stdin.read()'
