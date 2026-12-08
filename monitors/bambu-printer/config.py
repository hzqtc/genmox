"""Configuration loading and local JSON state persistence for the Bambu monitor."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
ENV_FILE = SCRIPT_DIR / ".env"
STATE_FILE = SCRIPT_DIR / ".state.json"

# Bambu P1/A1 firmware throttles full `pushall` snapshots to once every 5 minutes.
PUSHALL_INTERVAL_SECONDS = 300
DEFAULT_MQTT_TIMEOUT_SECONDS = 5.0
TCP_PROBE_TIMEOUT_SECONDS = 1.0

# Bambu LAN SSDP discovery broadcasts NOTIFY packets on UDP 2021 (not standard 1900).
SSDP_MULTICAST_GROUP = "239.255.255.250"
SSDP_PORT = 2021
SSDP_TIMEOUT_SECONDS = 6.0
# Once offline, cache offline status for 30 minutes before re-discovering on LAN.
OFFLINE_CACHE_SECONDS = 1800

_ENV_KEYS = (
    "BAMBU_IP",
    "BAMBU_SERIAL",
    "BAMBU_ACCESS_CODE",
    "BAMBU_NAME",
    "BAMBU_PORT",
    "BAMBU_TIMEOUT",
)


def load_env(path: Path = ENV_FILE) -> dict[str, str]:
    """Load key=value settings from `.env`, allowing process env vars to override."""
    env: dict[str, str] = {}
    if path.is_file():
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")

    for key in _ENV_KEYS:
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def load_state(path: Path = STATE_FILE) -> dict[str, Any]:
    """Read the persisted state cache (merged MQTT print fields, discovered IP, etc.)."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state: dict[str, Any], path: Path = STATE_FILE) -> None:
    """Best-effort write of the state cache to disk."""
    try:
        path.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


def deep_merge_print(base: dict[str, Any], delta: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge an incoming MQTT `print` delta into the cached snapshot.

    P1/A1 printers often publish partial updates (only fields that changed), so
    merging preserves fields like `subtask_name` and `total_layer_num` across polls.
    """
    merged = dict(base)
    for key, val in delta.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge_print(merged[key], val)
        else:
            merged[key] = val
    return merged
