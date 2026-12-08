#!/usr/bin/env python3
"""GenMoX menu bar monitor entrypoint for Bambu Lab 3D printers over LAN MQTT."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

from config import (
    DEFAULT_MQTT_TIMEOUT_SECONDS,
    OFFLINE_CACHE_SECONDS,
    OFFLINE_FAILURE_THRESHOLD,
    load_env,
    load_state,
    save_state,
)
from discovery import discover_printer
from mqtt_client import fetch_printer_report
from render import (
    build_config_error_output,
    build_output,
    clean_job_name,
    notify_status_transition,
)


def poll_printer(
    *,
    env: dict[str, str],
    state: dict[str, Any],
    now: float,
    discover_fn=discover_printer,
    fetch_fn=fetch_printer_report,
) -> tuple[dict[str, Any], dict[str, Any] | None, str]:
    """Run one poll cycle; returns `(new_state, merged_print_or_none, printer_name)`."""
    serial = env.get("BAMBU_SERIAL", "")
    access_code = env.get("BAMBU_ACCESS_CODE", "")
    port = int(env.get("BAMBU_PORT", "8883"))
    timeout = float(env.get("BAMBU_TIMEOUT", str(DEFAULT_MQTT_TIMEOUT_SECONDS)))

    cached_print = state.get("print") if isinstance(state.get("print"), dict) else {}
    last_pushall = float(state.get("last_pushall") or 0.0)
    offline_since = float(state.get("offline_since") or 0.0)
    consecutive_failures = int(state.get("consecutive_failures") or 0)
    prev_notified = str(state.get("last_notified_state") or "")
    discovered_ip = str(state.get("discovered_ip") or "")
    discovered_name = str(state.get("discovered_name") or "")

    explicit_ip = env.get("BAMBU_IP", "")
    printer_name = env.get("BAMBU_NAME") or discovered_name or "Bambu Lab"

    # 1. If printer is currently cached as offline and the 30-min window hasn't expired,
    #    return Offline immediately without touching the network.
    if offline_since > 0.0 and (now - offline_since) < OFFLINE_CACHE_SECONDS:
        return state, None, printer_name

    # 2. Determine whether to do a fresh LAN discovery (never reusing a stale cached IP):
    #    - offline cache just expired (`offline_since > 0`), OR
    #    - no IP cached yet (`--rediscover` or first run).
    need_fresh_discovery = (not explicit_ip) and (offline_since > 0.0 or not discovered_ip)

    merged_print: dict[str, Any] | None = None
    new_pushall = last_pushall
    active_ip = explicit_ip

    if need_fresh_discovery:
        found_ip = discover_fn(serial)
        if found_ip:
            active_ip = found_ip
            merged_print, new_pushall = fetch_fn(
                ip=active_ip,
                serial=serial,
                access_code=access_code,
                cached_print=cached_print,
                last_pushall=last_pushall,
                port=port,
                timeout=timeout,
            )
    else:
        active_ip = explicit_ip or discovered_ip
        merged_print, new_pushall = fetch_fn(
            ip=active_ip,
            serial=serial,
            access_code=access_code,
            cached_print=cached_print,
            last_pushall=last_pushall,
            port=port,
            timeout=timeout,
        )
        # Transient single-poll blip while online: keep showing cached state until
        # OFFLINE_FAILURE_THRESHOLD consecutive failures occur.
        if merged_print is None:
            next_failures = consecutive_failures + 1
            if cached_print and next_failures < OFFLINE_FAILURE_THRESHOLD:
                new_state = {
                    **state,
                    "consecutive_failures": next_failures,
                    "discovered_ip": active_ip,
                    "discovered_name": discovered_name,
                }
                return new_state, cached_print, printer_name

            # Reached failure threshold: try fresh LAN discovery (including same IP if alive).
            if not explicit_ip:
                found_ip = discover_fn(serial)
                if found_ip:
                    active_ip = found_ip
                    merged_print, new_pushall = fetch_fn(
                        ip=active_ip,
                        serial=serial,
                        access_code=access_code,
                        cached_print=cached_print,
                        last_pushall=last_pushall,
                        port=port,
                        timeout=timeout,
                    )

    if merged_print is None:
        new_state = {
            "print": cached_print,
            "last_pushall": last_pushall,
            "offline_since": now,
            "consecutive_failures": 0,
            "last_notified_state": prev_notified,
            "discovered_ip": "",
            "discovered_name": discovered_name,
        }
        return new_state, None, printer_name

    gcode_state = str(merged_print.get("gcode_state") or "IDLE").upper()
    job_name = clean_job_name(merged_print)
    new_notified = notify_status_transition(printer_name, gcode_state, job_name, prev_notified)

    new_state = {
        "print": merged_print,
        "last_pushall": new_pushall,
        "offline_since": 0.0,
        "consecutive_failures": 0,
        "last_notified_state": new_notified,
        "discovered_ip": active_ip,
        "discovered_name": discovered_name,
    }
    return new_state, merged_print, printer_name


def main() -> None:
    script_path = str(Path(__file__).resolve())
    env = load_env()
    if not env.get("BAMBU_SERIAL") or not env.get("BAMBU_ACCESS_CODE"):
        print(json.dumps(build_config_error_output()))
        return

    state = load_state()
    if "--rediscover" in sys.argv:
        state["offline_since"] = 0.0
        state["consecutive_failures"] = 0
        state["last_pushall"] = 0.0
        state["discovered_ip"] = ""
        save_state(state)

    new_state, merged_print, printer_name = poll_printer(
        env=env,
        state=state,
        now=time.time(),
    )
    if new_state != state:
        save_state(new_state)

    online = merged_print is not None
    print(json.dumps(build_output(printer_name, merged_print, online=online, script_path=script_path)))


if __name__ == "__main__":
    main()
