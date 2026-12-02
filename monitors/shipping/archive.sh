#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

script_dir="$(cd "$(dirname "$0")" && pwd)"
env_file="$script_dir/.env"

if [[ -f "$env_file" ]]; then
  # shellcheck disable=SC1090
  source "$env_file"
fi

SHIP24_API_BASE="${SHIP24_API_BASE:-https://api.ship24.com}"

archive_amazon=false
for id in "$@"; do
  if [[ "$id" == amz:* ]]; then
    archive_amazon=true
  elif [[ -n "${SHIP24_API_KEY:-}" ]]; then
    curl -sS -X PATCH \
      -H "Authorization: Bearer $SHIP24_API_KEY" \
      -H "Content-Type: application/json" \
      -d '{"isSubscribed": false}' \
      "$SHIP24_API_BASE/public/v1/trackers/$id" >/dev/null 2>&1 || true
  fi
done

if [[ "$archive_amazon" == "true" && -n "${WORKER_URL:-}" && -n "${API_TOKEN:-}" ]]; then
  curl -sS -X POST \
    -H "Authorization: Bearer $API_TOKEN" \
    "${WORKER_URL%/}/amazon/archive-delivered" >/dev/null 2>&1 || true
fi
