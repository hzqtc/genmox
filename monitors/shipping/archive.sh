#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

script_dir="$(cd "$(dirname "$0")" && pwd)"
env_file="$script_dir/.env"

if [[ -f "$env_file" ]]; then
  # shellcheck disable=SC1090
  source "$env_file"
fi

if [[ -n "${WORKER_URL:-}" && -n "${API_TOKEN:-}" ]]; then
  curl -sS -X POST \
    -H "Authorization: Bearer $API_TOKEN" \
    "${WORKER_URL%/}/shipments/archive-delivered" >/dev/null 2>&1 || true
fi
