#!/usr/bin/env bash
set -euo pipefail
api_url="${API_URL:-http://127.0.0.1:8000}"
for endpoint in live ready; do
    curl --fail --silent --show-error --max-time 10 "${api_url}/health/${endpoint}"
    printf '\n'
done
