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
    DISCOVERY_INTERVAL_SECONDS,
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


def main() -> None:
    script_path = str(Path(__file__).resolve())
    if "--rediscover" in sys.argv:
        state = load_state()
        state["last_discovery"] = 0.0
        state["last_pushall"] = 0.0
        state["discovered_ip"] = ""
        save_state(state)
        return

    env = load_env()
    serial = env.get("BAMBU_SERIAL", "")
    access_code = env.get("BAMBU_ACCESS_CODE", "")
    port = int(env.get("BAMBU_PORT", "8883"))
    timeout = float(env.get("BAMBU_TIMEOUT", str(DEFAULT_MQTT_TIMEOUT_SECONDS)))

    if not serial or not access_code:
        print(json.dumps(build_config_error_output()))
        return

    state = load_state()
    cached_print = state.get("print") if isinstance(state.get("print"), dict) else {}
    last_pushall = float(state.get("last_pushall") or 0.0)
    last_discovery = float(state.get("last_discovery") or 0.0)
    prev_notified = str(state.get("last_notified_state") or "")
    discovered_ip = str(state.get("discovered_ip") or "")
    discovered_name = str(state.get("discovered_name") or "")

    # Prefer explicit env overrides, falling back to SSDP-discovered values.
    ip = env.get("BAMBU_IP") or discovered_ip
    printer_name = env.get("BAMBU_NAME") or discovered_name or "Bambu Lab"

    # First-run discovery when no IP has been cached yet.
    if not ip and (time.time() - last_discovery >= DISCOVERY_INTERVAL_SECONDS):
        last_discovery = time.time()
        found_ip, found_name = discover_printer(serial)
        if found_ip:
            ip = found_ip
            discovered_ip = found_ip
            if found_name:
                discovered_name = found_name
                printer_name = env.get("BAMBU_NAME") or found_name

    merged_print: dict[str, Any] | None = None
    new_pushall = last_pushall
    if ip:
        merged_print, new_pushall = fetch_printer_report(
            ip=ip,
            serial=serial,
            access_code=access_code,
            cached_print=cached_print,
            last_pushall=last_pushall,
            port=port,
            timeout=timeout,
        )

    # Fallback: if the cached IP stopped responding (e.g. DHCP change), re-discover via SSDP
    # at most once per DISCOVERY_INTERVAL_SECONDS so offline polls stay fast.
    if merged_print is None and (time.time() - last_discovery >= DISCOVERY_INTERVAL_SECONDS):
        last_discovery = time.time()
        found_ip, found_name = discover_printer(serial)
        if found_name:
            discovered_name = found_name
            printer_name = env.get("BAMBU_NAME") or found_name
        if found_ip and found_ip != ip:
            ip = found_ip
            discovered_ip = found_ip
            merged_print, new_pushall = fetch_printer_report(
                ip=ip,
                serial=serial,
                access_code=access_code,
                cached_print=cached_print,
                last_pushall=last_pushall,
                port=port,
                timeout=timeout,
            )

    if merged_print is None:
        if last_discovery != float(state.get("last_discovery") or 0.0) or (
            discovered_name and discovered_name != str(state.get("discovered_name") or "")
        ):
            save_state(
                {
                    "print": cached_print,
                    "last_pushall": last_pushall,
                    "last_discovery": last_discovery,
                    "last_notified_state": prev_notified,
                    "discovered_ip": discovered_ip or ip,
                    "discovered_name": discovered_name,
                }
            )
        print(json.dumps(build_output(printer_name, None, online=False, script_path=script_path)))
        return

    gcode_state = str(merged_print.get("gcode_state") or "IDLE").upper()
    job_name = clean_job_name(merged_print)
    new_notified = notify_status_transition(printer_name, gcode_state, job_name, prev_notified)

    save_state(
        {
            "print": merged_print,
            "last_pushall": new_pushall,
            "last_discovery": last_discovery,
            "last_notified_state": new_notified,
            "discovered_ip": discovered_ip or ip,
            "discovered_name": discovered_name,
        }
    )

    print(json.dumps(build_output(printer_name, merged_print, online=True, script_path=script_path)))


if __name__ == "__main__":
    main()
