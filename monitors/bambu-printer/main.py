#!/usr/bin/env python3
"""GenMoX menu bar monitor for Bambu Lab 3D printers over local LAN MQTT."""

from __future__ import annotations

import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

SCRIPT_DIR = Path(__file__).resolve().parent
ENV_FILE = SCRIPT_DIR / ".env"
STATE_FILE = SCRIPT_DIR / ".state.json"

PUSHALL_INTERVAL_SECONDS = 300  # Bambu P1/A1 printers throttle pushall to once per 5 min
DEFAULT_TIMEOUT_SECONDS = 5.0
SSDP_MULTICAST_GROUP = "239.255.255.250"
SSDP_PORT = 2021
SSDP_TIMEOUT_SECONDS = 6.0

SPEED_LEVELS = {
    1: "Silent",
    2: "Standard",
    3: "Sport",
    4: "Ludicrous",
}


def load_env(path: Path = ENV_FILE) -> dict[str, str]:
    env: dict[str, str] = {}
    if path.is_file():
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip().strip('"').strip("'")
    for key in (
        "BAMBU_IP",
        "BAMBU_SERIAL",
        "BAMBU_ACCESS_CODE",
        "BAMBU_NAME",
        "BAMBU_PORT",
        "BAMBU_TIMEOUT",
    ):
        if key in os.environ and os.environ[key]:
            env[key] = os.environ[key]
    return env


def load_state(path: Path = STATE_FILE) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state: dict[str, Any], path: Path = STATE_FILE) -> None:
    try:
        path.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


def deep_merge_print(base: dict[str, Any], delta: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for k, v in delta.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = deep_merge_print(merged[k], v)
        else:
            merged[k] = v
    return merged


def format_remaining_minutes(minutes: Any) -> str:
    try:
        mins = int(minutes)
    except (TypeError, ValueError):
        return ""
    if mins <= 0:
        return ""
    hours, rem = divmod(mins, 60)
    if hours > 0 and rem > 0:
        return f"{hours}h {rem}m"
    if hours > 0:
        return f"{hours}h"
    return f"{rem}m"


def format_temp(current: Any, target: Any = None) -> str:
    try:
        cur = round(float(current))
    except (TypeError, ValueError):
        return ""
    try:
        tgt = round(float(target)) if target is not None else 0
    except (TypeError, ValueError):
        tgt = 0
    if tgt > 0:
        return f"{cur}°C / {tgt}°C"
    return f"{cur}°C"


def clean_job_name(print_data: dict[str, Any]) -> str:
    raw = str(print_data.get("subtask_name") or print_data.get("gcode_file") or "").strip()
    if not raw:
        return ""
    name = raw.rsplit("/", 1)[-1]
    for suffix in (".gcode.3mf", ".3mf", ".gcode"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name.strip()


def extract_ams_trays(print_data: dict[str, Any]) -> list[dict[str, Any]]:
    ams = print_data.get("ams")
    if not isinstance(ams, dict):
        return []
    units = ams.get("ams")
    if not isinstance(units, list):
        return []

    tray_now_raw = ams.get("tray_now")
    try:
        active_global_slot = int(tray_now_raw) if tray_now_raw is not None else -1
    except (TypeError, ValueError):
        active_global_slot = -1
    if active_global_slot >= 254:
        active_global_slot = -1

    trays: list[dict[str, Any]] = []
    for unit_idx, unit in enumerate(units):
        if not isinstance(unit, dict):
            continue
        try:
            unit_id = int(unit.get("id", unit_idx))
        except (TypeError, ValueError):
            unit_id = unit_idx
        unit_letter = chr(ord("A") + unit_id)
        for tray in unit.get("tray") or []:
            if not isinstance(tray, dict):
                continue
            material = str(tray.get("tray_sub_brands") or tray.get("tray_type") or "").strip()
            if not material:
                continue
            try:
                tray_id = int(tray.get("id", 0))
            except (TypeError, ValueError):
                tray_id = 0
            slot_num = tray_id + 1
            global_slot = unit_id * 4 + tray_id
            raw_color = str(tray.get("tray_color") or "").strip()
            color = f"#{raw_color[:6]}" if len(raw_color) >= 6 else "#636366"
            trays.append(
                {
                    "label": f"{unit_letter}{slot_num} · {material}",
                    "color": color,
                    "active": global_slot == active_global_slot,
                }
            )
    return trays


def parse_ssdp_notify(payload: str) -> dict[str, str]:
    """Parse HTTP-style headers from a Bambu SSDP NOTIFY UDP packet."""
    headers: dict[str, str] = {}
    for line in payload.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        headers[k.strip().lower()] = v.strip()
    return headers


def discover_printer(
    serial: str,
    timeout: float = SSDP_TIMEOUT_SECONDS,
) -> tuple[str | None, str | None]:
    """Listen on UDP 2021 for Bambu SSDP NOTIFY packets matching `serial`.

    Returns (ip, dev_name) if found, otherwise (None, None).
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.bind(("", SSDP_PORT))
        mreq = struct.pack(
            "4sl", socket.inet_aton(SSDP_MULTICAST_GROUP), socket.INADDR_ANY
        )
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        except OSError:
            pass

        deadline = time.time() + timeout
        target_serial = serial.strip().upper()
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            sock.settimeout(remaining)
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                break
            except OSError:
                break
            headers = parse_ssdp_notify(data.decode("utf-8", errors="replace"))
            usn = headers.get("usn", "").strip().upper()
            if usn != target_serial:
                continue
            ip = headers.get("location") or addr[0]
            name = headers.get("devname.bambu.com") or None
            if ip:
                return ip, name
    except OSError:
        return None, None
    finally:
        sock.close()
    return None, None


def fetch_printer_report(
    ip: str,
    serial: str,
    access_code: str,
    cached_print: dict[str, Any],
    last_pushall: float,
    port: int = 8883,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[dict[str, Any] | None, float]:
    """Connect to the printer over LAN MQTTS and return (merged_print_data, last_pushall)."""
    received_event = threading.Event()
    merged = dict(cached_print)
    connected = False
    got_message = False
    now = time.time()
    need_pushall = (not cached_print) or (now - last_pushall >= PUSHALL_INTERVAL_SECONDS)
    new_pushall_ts = last_pushall

    report_topic = f"device/{serial}/report"
    request_topic = f"device/{serial}/request"

    def on_connect(client: mqtt.Client, _userdata: Any, _flags: Any, reason_code: Any, _props: Any) -> None:
        nonlocal connected, new_pushall_ts
        if getattr(reason_code, "is_failure", False):
            received_event.set()
            return
        connected = True
        client.subscribe(report_topic)
        if need_pushall:
            payload = json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}})
            client.publish(request_topic, payload)
            new_pushall_ts = time.time()

    def on_message(_client: mqtt.Client, _userdata: Any, msg: mqtt.MQTTMessage) -> None:
        nonlocal merged, got_message
        try:
            data = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            return
        print_obj = data.get("print")
        if isinstance(print_obj, dict) and print_obj:
            merged = deep_merge_print(merged, print_obj)
            got_message = True
            # If we have gcode_state, we have enough to render immediately
            if "gcode_state" in merged:
                received_event.set()

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set("bblp", access_code)
    client.tls_set(cert_reqs=ssl.CERT_NONE)
    client.tls_insecure_set(True)
    client.on_connect = on_connect
    client.on_message = on_message

    # When cached and not requesting pushall, wait briefly for any live delta;
    # an idle printer is quiet between pushalls even while online.
    wait_seconds = timeout if need_pushall else min(timeout, 2.0)

    try:
        client.connect(ip, port, keepalive=15)
        client.loop_start()
        received_event.wait(timeout=wait_seconds)
    except OSError:
        return None, last_pushall
    finally:
        try:
            client.loop_stop()
            client.disconnect()
        except Exception:
            pass

    if not connected:
        return None, last_pushall
    if not got_message and not cached_print:
        return None, last_pushall
    return merged, new_pushall_ts


def notify_status_transition(
    printer_name: str,
    gcode_state: str,
    job_name: str,
    prev_notified: str,
) -> str:
    """Send a macOS notification once when transitioning to FINISH, FAILED, or PAUSE."""
    if gcode_state not in ("FINISH", "FAILED", "PAUSE"):
        return ""
    if gcode_state == prev_notified:
        return prev_notified

    notifier = shutil.which("terminal-notifier")
    if notifier:
        titles = {
            "FINISH": f"{printer_name}: Print Finished",
            "FAILED": f"{printer_name}: Print Failed",
            "PAUSE": f"{printer_name}: Print Paused",
        }
        msg = job_name or "Check your 3D printer"
        subprocess.run(
            [
                notifier,
                "-group",
                f"genmox-bambu-{printer_name}",
                "-title",
                titles[gcode_state],
                "-message",
                msg,
                "-sound",
                "Glass",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    return gcode_state


def build_output(
    printer_name: str,
    print_data: dict[str, Any] | None,
    online: bool,
) -> dict[str, Any]:
    if not online or print_data is None:
        return {
            "imagesymbol": "printer",
            "text": "",
            "tooltip": f"{printer_name}: Offline",
            "menus": [
                {
                    "text": printer_name,
                    "badge": "Offline",
                    "imagecolor": "#636366",
                    "subtext": "Printer unreachable on LAN",
                },
            ],
        }

    state = str(print_data.get("gcode_state") or "IDLE").upper()
    percent = print_data.get("mc_percent")
    pct_int = int(percent) if isinstance(percent, (int, float)) else 0
    rem_str = format_remaining_minutes(print_data.get("mc_remaining_time"))
    layer_num = print_data.get("layer_num")
    total_layers = print_data.get("total_layer_num")
    job_name = clean_job_name(print_data)

    state_meta = {
        "RUNNING": ("printer.fill", "Printing", "#F2C94C"),
        "PREPARE": ("printer.fill", "Preparing", "#F2C94C"),
        "PAUSE": ("pause.circle.fill", "Paused", "#F2C94C"),
        "FINISH": ("checkmark.circle.fill", "Finished", "#66CC99"),
        "FAILED": ("exclamationmark.triangle.fill", "Failed", "#FF9E6D"),
        "IDLE": ("printer", "Idle", "#66CC99"),
    }
    symbol, badge, color = state_meta.get(state, ("printer", state.title(), "#909090"))

    if state == "RUNNING":
        bar_text = f"{pct_int}% · {rem_str}" if rem_str else f"{pct_int}%"
    elif state == "PREPARE":
        bar_text = f"Prep {pct_int}%" if pct_int > 0 else "Preparing…"
    elif state == "PAUSE":
        bar_text = f"Paused {pct_int}%"
    elif state == "FINISH":
        bar_text = "Done"
    elif state == "FAILED":
        bar_text = "Failed"
    else:
        bar_text = ""

    tooltip_parts = [f"{printer_name}: {badge}"]
    if job_name and state != "IDLE":
        tooltip_parts.append(job_name)
    if state in ("RUNNING", "PAUSE", "PREPARE"):
        tooltip_parts.append(f"{pct_int}%")
        if rem_str:
            tooltip_parts.append(f"{rem_str} left")

    menus: list[dict[str, Any]] = [
        {
            "text": printer_name,
            "badge": badge,
            "imagecolor": color,
        }
    ]

    # Job & progress details
    if state != "IDLE" and (job_name or pct_int > 0):
        sub_parts: list[str] = []
        if isinstance(layer_num, (int, float)) and isinstance(total_layers, (int, float)) and total_layers > 0:
            sub_parts.append(f"Layer {int(layer_num)}/{int(total_layers)}")
        if rem_str and state in ("RUNNING", "PAUSE", "PREPARE"):
            sub_parts.append(f"{rem_str} left")
        job_item: dict[str, Any] = {
            "text": job_name or "Active Print",
            "badge": f"{pct_int}%",
        }
        if sub_parts:
            job_item["subtext"] = " · ".join(sub_parts)
        menus.append(job_item)

    # Temperatures
    temp_items: list[dict[str, Any]] = []
    nozzle_str = format_temp(print_data.get("nozzle_temper"), print_data.get("nozzle_target_temper"))
    if nozzle_str:
        temp_items.append({"text": "Nozzle", "badge": nozzle_str})
    bed_str = format_temp(print_data.get("bed_temper"), print_data.get("bed_target_temper"))
    if bed_str:
        temp_items.append({"text": "Bed", "badge": bed_str})
    chamber_val = print_data.get("chamber_temper")
    if isinstance(chamber_val, (int, float)) and chamber_val > 0:
        temp_items.append({"text": "Chamber", "badge": f"{round(chamber_val)}°C"})

    if temp_items:
        menus.append({"text": "-"})
        menus.append({"text": "Temperatures", "sectionheader": True})
        menus.extend(temp_items)

    # AMS filaments
    trays = extract_ams_trays(print_data)
    if trays:
        menus.append({"text": "-"})
        menus.append({"text": "AMS Filaments", "sectionheader": True})
        active_badge = "Printing" if state in ("RUNNING", "PREPARE") else "Loaded"
        for tray in trays:
            item: dict[str, Any] = {"text": tray["label"], "imagecolor": tray["color"]}
            if tray["active"]:
                item["badge"] = active_badge
            menus.append(item)

    # Speed & HMS alerts
    spd = SPEED_LEVELS.get(print_data.get("spd_lvl"))
    hms = print_data.get("hms")
    if isinstance(hms, list) and len(hms) > 0:
        menus.append({"text": "-"})
        menus.append(
            {
                "text": f"HMS Warnings ({len(hms)})",
                "imagecolor": "#FF9E6D",
                "subtext": "Check printer screen or Bambu Studio",
            }
        )
    if spd and state in ("RUNNING", "PAUSE"):
        menus.append({"text": "-"})
        menus.append({"text": f"Speed: {spd}"})

    # Actions
    if Path("/Applications/BambuStudio.app").exists():
        menus.append({"text": "-"})
        menus.append(
            {
                "text": "Open Bambu Studio",
                "click": ["/usr/bin/open", "-a", "BambuStudio"],
            }
        )

    return {
        "imagesymbol": symbol,
        "text": bar_text,
        "tooltip": " · ".join(tooltip_parts),
        "menus": menus,
    }


def main() -> None:
    env = load_env()
    serial = env.get("BAMBU_SERIAL", "")
    access_code = env.get("BAMBU_ACCESS_CODE", "")
    port = int(env.get("BAMBU_PORT", "8883"))
    timeout = float(env.get("BAMBU_TIMEOUT", str(DEFAULT_TIMEOUT_SECONDS)))

    if not serial or not access_code:
        print(
            json.dumps(
                {
                    "imagesymbol": "exclamationmark.triangle",
                    "text": "",
                    "tooltip": "Bambu printer not configured",
                    "menus": [
                        {
                            "text": "Set BAMBU_SERIAL and BAMBU_ACCESS_CODE in monitors/bambu-printer/.env",
                            "imagecolor": "#FF9E6D",
                        }
                    ],
                }
            )
        )
        return

    state = load_state()
    cached_print = state.get("print") if isinstance(state.get("print"), dict) else {}
    last_pushall = float(state.get("last_pushall") or 0.0)
    prev_notified = str(state.get("last_notified_state") or "")
    discovered_ip = str(state.get("discovered_ip") or "")
    discovered_name = str(state.get("discovered_name") or "")

    ip = env.get("BAMBU_IP") or discovered_ip
    printer_name = env.get("BAMBU_NAME") or discovered_name or "Bambu Lab"

    if not ip:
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

    # If the cached/configured IP failed, try SSDP discovery in case DHCP changed it
    if merged_print is None:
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
        print(json.dumps(build_output(printer_name, None, online=False)))
        return

    gcode_state = str(merged_print.get("gcode_state") or "IDLE").upper()
    job_name = clean_job_name(merged_print)
    new_notified = notify_status_transition(printer_name, gcode_state, job_name, prev_notified)

    save_state(
        {
            "print": merged_print,
            "last_pushall": new_pushall,
            "last_notified_state": new_notified,
            "discovered_ip": discovered_ip or ip,
            "discovered_name": discovered_name,
        }
    )

    print(json.dumps(build_output(printer_name, merged_print, online=True)))


if __name__ == "__main__":
    main()
