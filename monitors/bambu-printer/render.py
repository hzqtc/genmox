"""Formatting, GenMoX JSON rendering, and macOS notifications for Bambu status."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SPEED_LEVELS = {
    1: "Silent",
    2: "Standard",
    3: "Sport",
    4: "Ludicrous",
}

# Maps Bambu `gcode_state` -> (SF Symbol, status badge, indicator hex color).
STATE_META = {
    "RUNNING": ("cube.fill", "Printing", "#F2C94C"),
    "PREPARE": ("cube.fill", "Preparing", "#F2C94C"),
    "PAUSE": ("pause.circle.fill", "Paused", "#F2C94C"),
    "FINISH": ("checkmark.circle.fill", "Finished", "#66CC99"),
    "FAILED": ("exclamationmark.triangle.fill", "Failed", "#FF9E6D"),
    "IDLE": ("cube.transparent", "Idle", "#66CC99"),
}


def format_remaining_minutes(minutes: Any) -> str:
    """Format remaining print time in minutes (e.g. `72` -> `'1h 12m'`)."""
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
    """Format current/target temperature (shows target only when heating > 0°C)."""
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
    """Extract a clean print job title without directory paths or `.gcode/.3mf` suffixes."""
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
    """Extract loaded AMS filament slots and flag the currently active slot (`tray_now`)."""
    ams = print_data.get("ams")
    if not isinstance(ams, dict):
        return []
    units = ams.get("ams")
    if not isinstance(units, list):
        return []

    # `tray_now` is a global 0-based slot index (unit_id * 4 + tray_id);
    # 254 = external spool, 255 = unloaded.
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
            # Bambu reports RRGGBBAA hex strings; take RGB for GenMoX indicator squares.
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


def notify_status_transition(
    printer_name: str,
    gcode_state: str,
    job_name: str,
    prev_notified: str,
) -> str:
    """Fire a one-shot macOS notification when entering FINISH, FAILED, or PAUSE."""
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
        subprocess.run(
            [
                notifier,
                "-group",
                f"genmox-bambu-{printer_name}",
                "-title",
                titles[gcode_state],
                "-message",
                job_name or "Check your 3D printer",
                "-sound",
                "Glass",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    return gcode_state


def build_config_error_output() -> dict[str, Any]:
    """Return a GenMoX error payload when required `.env` settings are missing."""
    return {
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


def _rediscover_item(script_path: str) -> dict[str, Any]:
    return {
        "text": "Rediscover & Refresh",
        "click": [sys.executable, script_path, "--rediscover"],
        "refresh": True,
    }


def build_output(
    printer_name: str,
    print_data: dict[str, Any] | None,
    online: bool,
    script_path: str | None = None,
) -> dict[str, Any]:
    """Build the GenMoX menu bar JSON payload from merged printer telemetry."""
    if not online or print_data is None:
        offline_menus: list[dict[str, Any]] = [
            {
                "text": printer_name,
                "badge": "Offline",
                "imagecolor": "#636366",
                "subtext": "Printer unreachable on LAN",
            },
        ]
        if script_path:
            offline_menus.append({"text": "-"})
            offline_menus.append(_rediscover_item(script_path))
        return {
            "imagesymbol": "cube.transparent",
            "text": "",
            "tooltip": f"{printer_name}: Offline",
            "menus": offline_menus,
        }

    state = str(print_data.get("gcode_state") or "IDLE").upper()
    percent = print_data.get("mc_percent")
    pct_int = int(percent) if isinstance(percent, (int, float)) else 0
    rem_str = format_remaining_minutes(print_data.get("mc_remaining_time"))
    layer_num = print_data.get("layer_num")
    total_layers = print_data.get("total_layer_num")
    job_name = clean_job_name(print_data)

    symbol, badge, color = STATE_META.get(state, ("cube.transparent", state.title(), "#636366"))

    # Keep the menu bar compact: show progress only when actively printing or alerting.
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
        {"text": printer_name, "badge": badge, "imagecolor": color}
    ]

    # Active/last job progress row
    if state != "IDLE" and (job_name or pct_int > 0):
        sub_parts: list[str] = []
        if (
            isinstance(layer_num, (int, float))
            and isinstance(total_layers, (int, float))
            and total_layers > 0
        ):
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

    # Temperatures section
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

    # AMS filaments section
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

    # HMS alerts & speed mode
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
    spd = SPEED_LEVELS.get(print_data.get("spd_lvl"))
    if spd and state in ("RUNNING", "PAUSE"):
        menus.append({"text": "-"})
        menus.append({"text": f"Speed: {spd}"})

    # Quick actions
    action_items: list[dict[str, Any]] = []
    if Path("/Applications/BambuStudio.app").exists():
        action_items.append(
            {"text": "Open Bambu Studio", "click": ["/usr/bin/open", "-a", "BambuStudio"]}
        )
    if script_path:
        action_items.append(_rediscover_item(script_path))
    if action_items:
        menus.append({"text": "-"})
        menus.extend(action_items)

    return {
        "imagesymbol": symbol,
        "text": bar_text,
        "tooltip": " · ".join(tooltip_parts),
        "menus": menus,
    }
