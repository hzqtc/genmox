#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

script_dir="$(cd "$(dirname "$0")" && pwd)"
env_file="$script_dir/.env"

if [[ -f "$env_file" ]]; then
  # shellcheck disable=SC1090
  source "$env_file"
fi

if [[ -n "${WORKER_URL:-}" && -n "${API_TOKEN:-}" ]]; then
  if [[ $# -ge 2 ]]; then
    payload=$(jq -n --arg source "$1" --arg id "$2" '{source: $source, id: $id}')
    curl -sS --max-time 15 -X POST \
      -H "Authorization: Bearer $API_TOKEN" \
      -H "Content-Type: application/json" \
      -d "$payload" \
      "${WORKER_URL%/}/shipments/archive" >/dev/null 2>&1 || true
  else
    curl -sS --max-time 15 -X POST \
      -H "Authorization: Bearer $API_TOKEN" \
      "${WORKER_URL%/}/shipments/archive-delivered" >/dev/null 2>&1 || true
  fi
fi
