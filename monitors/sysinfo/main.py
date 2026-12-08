#!/usr/bin/env python3
"""GenMoX System Vitals monitor (CPU, memory, disk, network, battery, top processes)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

NET_STATE_FILE = Path("/tmp/genmox-sysinfo-net.json")

CPU_WARN_PCT = 80.0
MEM_WARN_PCT = 85.0
DISK_WARN_PCT = 90.0


def _run(cmd: list[str], timeout: float = 2.0) -> str:
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""


def format_bytes(num_bytes: float) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(max(0.0, num_bytes))
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            if unit in ("B", "KB"):
                return f"{val:.0f} {unit}"
            return f"{val:.1f} {unit}"
        val /= 1024.0
    return f"{val:.1f} TB"


def format_rate(bytes_per_sec: float) -> str:
    if bytes_per_sec < 1024:
        return f"{bytes_per_sec:.0f} B/s"
    if bytes_per_sec < 1024 * 1024:
        return f"{bytes_per_sec / 1024:.0f} KB/s"
    return f"{bytes_per_sec / (1024 * 1024):.1f} MB/s"


def format_uptime(seconds: int) -> str:
    seconds = max(0, seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return f"{days}d {hours}h"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def level_color(pct: float, warn: float, high: float) -> str:
    if pct >= high:
        return "#FF6B6B"
    if pct >= warn:
        return "#F59E0B"
    return "#66CC99"


def parse_sysctl_bundle(raw: str) -> dict[str, Any]:
    """Parse output of `sysctl -n hw.ncpu hw.memsize vm.loadavg vm.swapusage kern.boottime`."""
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    info: dict[str, Any] = {
        "ncpu": 1,
        "memsize": 0,
        "load": (0.0, 0.0, 0.0),
        "swap_used_mb": 0.0,
        "swap_total_mb": 0.0,
        "boot_sec": 0,
    }
    if len(lines) >= 1 and lines[0].isdigit():
        info["ncpu"] = max(1, int(lines[0]))
    if len(lines) >= 2 and lines[1].isdigit():
        info["memsize"] = int(lines[1])
    if len(lines) >= 3:
        nums = re.findall(r"\d+\.\d+", lines[2])
        if len(nums) >= 3:
            info["load"] = (float(nums[0]), float(nums[1]), float(nums[2]))
    if len(lines) >= 4:
        m_tot = re.search(r"total\s*=\s*([\d.]+)M", lines[3])
        m_used = re.search(r"used\s*=\s*([\d.]+)M", lines[3])
        if m_tot:
            info["swap_total_mb"] = float(m_tot.group(1))
        if m_used:
            info["swap_used_mb"] = float(m_used.group(1))
    if len(lines) >= 5:
        m_boot = re.search(r"sec\s*=\s*(\d+)", lines[4])
        if m_boot:
            info["boot_sec"] = int(m_boot.group(1))
    return info


def parse_vm_stat(raw: str, total_bytes: int) -> dict[str, Any]:
    """Parse `vm_stat` into Activity Monitor-style used/total/percent memory."""
    m_page = re.search(r"page size of (\d+) bytes", raw)
    page_size = int(m_page.group(1)) if m_page else 16384

    def _pages(label: str) -> int:
        m = re.search(rf"{re.escape(label)}:\s+(\d+)\.", raw)
        return int(m.group(1)) if m else 0

    active = _pages("Pages active")
    wired = _pages("Pages wired down")
    compressed = _pages("Pages occupied by compressor")
    speculative = _pages("Pages speculative")
    purgeable = _pages("Pages purgeable")

    # Activity Monitor formula: (active + wired + compressed - purgeable) + speculative
    used_pages = max(0, active + wired + compressed + speculative - purgeable)
    used_bytes = used_pages * page_size
    if total_bytes > 0:
        used_bytes = min(used_bytes, total_bytes)
        pct = (used_bytes / total_bytes) * 100.0
    else:
        pct = 0.0

    return {
        "used_bytes": used_bytes,
        "total_bytes": total_bytes,
        "pct": pct,
        "compressed_bytes": compressed * page_size,
    }


def parse_processes(raw: str, ncpu: int) -> tuple[float, list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse `ps -axo pid,pcpu,rss,comm` into `(total_cpu_pct, top_cpu, top_mem)`."""
    procs: list[dict[str, Any]] = []
    sum_cpu = 0.0
    for line in raw.splitlines()[1:]:
        parts = line.strip().split(None, 3)
        if len(parts) < 4:
            continue
        try:
            pid = int(parts[0])
            pcpu = float(parts[1])
            rss_kb = int(parts[2])
        except ValueError:
            continue
        comm = os.path.basename(parts[3].strip()) or parts[3].strip()
        sum_cpu += pcpu
        procs.append(
            {
                "pid": pid,
                "cpu": pcpu,
                "rss_bytes": rss_kb * 1024,
                "name": comm,
            }
        )

    total_cpu_pct = min(100.0, sum_cpu / max(1, ncpu))
    top_cpu = sorted(procs, key=lambda p: p["cpu"], reverse=True)[:5]
    top_mem = sorted(procs, key=lambda p: p["rss_bytes"], reverse=True)[:5]
    return total_cpu_pct, top_cpu, top_mem


def parse_gpu(ioreg_raw: str) -> dict[str, Any] | None:
    """Parse `ioreg -r -d 1 -w 0 -c IOAccelerator` for Apple Silicon / macOS GPU stats."""
    m_util = re.search(r'"Device Utilization %"\s*=\s*(\d+)', ioreg_raw)
    if not m_util:
        return None
    util_pct = float(m_util.group(1))
    m_model = re.search(r'"model"\s*=\s*"([^"]+)"', ioreg_raw)
    m_cores = re.search(r'"gpu-core-count"\s*=\s*(\d+)', ioreg_raw)
    m_mem = re.search(r'"In use system memory"\s*=\s*(\d+)', ioreg_raw)
    return {
        "pct": util_pct,
        "model": m_model.group(1) if m_model else "",
        "cores": int(m_cores.group(1)) if m_cores else 0,
        "in_use_bytes": int(m_mem.group(1)) if m_mem else 0,
    }


def parse_battery(pmset_raw: str, ioreg_raw: str = "") -> dict[str, Any] | None:
    """Parse `pmset -g batt` (+ optional `ioreg`) into battery info, or None on desktop Macs."""
    m = re.search(r"(\d+)%;\s*([^;]+);\s*([^\n]+)", pmset_raw)
    if not m:
        return None
    pct = int(m.group(1))
    state = m.group(2).strip()
    remaining = m.group(3).split("present:")[0].strip()

    info: dict[str, Any] = {
        "pct": pct,
        "state": state,
        "remaining": remaining,
    }
    if ioreg_raw:
        m_cyc = re.search(r'"CycleCount"\s*=\s*(\d+)', ioreg_raw)
        m_max = re.search(r'"AppleRawMaxCapacity"\s*=\s*(\d+)', ioreg_raw)
        m_des = re.search(r'"DesignCapacity"\s*=\s*(\d+)', ioreg_raw)
        m_watts = re.search(r'"Watts"\s*=\s*(\d+)', ioreg_raw)
        if m_cyc:
            info["cycles"] = int(m_cyc.group(1))
        if m_max and m_des and int(m_des.group(1)) > 0:
            info["health_pct"] = min(100, round(int(m_max.group(1)) / int(m_des.group(1)) * 100))
        if m_watts:
            info["watts"] = int(m_watts.group(1))
    return info


def get_disk_usage(path: str = "/") -> dict[str, Any]:
    st = os.statvfs(path)
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    used = max(0, total - free)
    pct = (used / total * 100.0) if total > 0 else 0.0
    return {"used_bytes": used, "free_bytes": free, "total_bytes": total, "pct": pct}


def get_network_stats(now_ts: float, state_path: Path = NET_STATE_FILE) -> dict[str, Any] | None:
    """Detect active default interface, local IP, and RX/TX bytes/sec from `netstat -ibn`."""
    route_out = _run(["/sbin/route", "-n", "get", "default"])
    m_iface = re.search(r"interface:\s*(\S+)", route_out)
    iface = m_iface.group(1) if m_iface else "en0"

    ip = _run(["/usr/sbin/ipconfig", "getifaddr", iface]).strip()
    net_out = _run(["/usr/sbin/netstat", "-ibn"])
    rx_bytes = 0
    tx_bytes = 0
    for line in net_out.splitlines():
        parts = line.split()
        if len(parts) >= 10 and parts[0] == iface and "<Link#" in parts[2]:
            try:
                rx_bytes = int(parts[6])
                tx_bytes = int(parts[9])
                break
            except ValueError:
                pass

    rx_rate = 0.0
    tx_rate = 0.0
    try:
        prev = json.loads(state_path.read_text(encoding="utf-8"))
        dt = now_ts - float(prev.get("ts") or 0)
        if prev.get("iface") == iface and 0.5 <= dt <= 120:
            rx_rate = max(0.0, (rx_bytes - int(prev.get("rx", rx_bytes))) / dt)
            tx_rate = max(0.0, (tx_bytes - int(prev.get("tx", tx_bytes))) / dt)
    except (OSError, json.JSONDecodeError, ValueError):
        pass

    try:
        state_path.write_text(
            json.dumps({"ts": now_ts, "iface": iface, "rx": rx_bytes, "tx": tx_bytes}),
            encoding="utf-8",
        )
    except OSError:
        pass

    if not ip and rx_bytes == 0 and tx_bytes == 0:
        return None
    return {
        "iface": iface,
        "ip": ip,
        "rx_rate": rx_rate,
        "tx_rate": tx_rate,
    }


def _process_submenu(proc: dict[str, Any]) -> list[dict[str, Any]]:
    pid_str = str(proc["pid"])
    return [
        {"text": "Copy PID", "subtext": pid_str, "copy": pid_str},
        {"text": "-"},
        {"text": "Terminate (SIGTERM)", "click": ["/bin/kill", "-TERM", pid_str], "refresh": True},
        {"text": "Force Kill (SIGKILL)", "click": ["/bin/kill", "-KILL", pid_str], "refresh": True},
    ]


def build_output(
    *,
    cpu_pct: float,
    ncpu: int,
    load: tuple[float, float, float],
    gpu: dict[str, Any] | None = None,
    mem: dict[str, Any],
    swap_used_mb: float,
    swap_total_mb: float,
    disk: dict[str, Any],
    uptime_sec: int,
    battery: dict[str, Any] | None,
    network: dict[str, Any] | None,
    top_cpu: list[dict[str, Any]],
    top_mem: list[dict[str, Any]],
) -> dict[str, Any]:
    # Quiet icon-only menu bar unless a vital crosses a warning threshold.
    alerts: list[str] = []
    if cpu_pct >= CPU_WARN_PCT:
        alerts.append(f"CPU {cpu_pct:.0f}%")
    if mem["pct"] >= MEM_WARN_PCT:
        alerts.append(f"RAM {mem['pct']:.0f}%")
    if disk["pct"] >= DISK_WARN_PCT:
        alerts.append(f"Disk {disk['pct']:.0f}%")

    if alerts:
        symbol = "exclamationmark.triangle"
        bar_text = " · ".join(alerts)
    elif cpu_pct >= 45.0 or mem["pct"] >= 70.0:
        symbol = "gauge.with.dots.needle.67percent"
        bar_text = ""
    else:
        symbol = "gauge.with.dots.needle.33percent"
        bar_text = ""

    tooltip = (
        f"CPU {cpu_pct:.0f}% · RAM {mem['pct']:.0f}% · "
        f"Disk {disk['pct']:.0f}% ({format_bytes(disk['free_bytes'])} free)"
    )

    swap_str = (
        f" · Swap {swap_used_mb:.0f} MB"
        if swap_total_mb > 0 and swap_used_mb >= 1.0
        else ""
    )

    menus: list[dict[str, Any]] = [
        {"text": "System", "sectionheader": True},
        {
            "text": "CPU",
            "subtext": f"Load {load[0]:.2f} / {load[1]:.2f} / {load[2]:.2f} · {ncpu} cores",
            "badge": f"{cpu_pct:.0f}%",
            "imagecolor": level_color(cpu_pct, 60.0, CPU_WARN_PCT),
        },
    ]

    if gpu is not None:
        gpu_parts: list[str] = []
        if gpu.get("model"):
            gpu_parts.append(str(gpu["model"]))
        if gpu.get("cores"):
            gpu_parts.append(f"{gpu['cores']} cores")
        if gpu.get("in_use_bytes"):
            gpu_parts.append(f"{format_bytes(gpu['in_use_bytes'])} in use")
        menus.append(
            {
                "text": "GPU",
                "subtext": " · ".join(gpu_parts) if gpu_parts else "Accelerator",
                "badge": f"{gpu['pct']:.0f}%",
                "imagecolor": level_color(gpu["pct"], 60.0, 85.0),
            }
        )

    menus.extend(
        [
            {
                "text": "Memory",
                "subtext": f"{format_bytes(mem['used_bytes'])} / {format_bytes(mem['total_bytes'])}{swap_str}",
                "badge": f"{mem['pct']:.0f}%",
                "imagecolor": level_color(mem["pct"], 70.0, MEM_WARN_PCT),
            },
            {
                "text": "Disk (/)",
                "subtext": f"{format_bytes(disk['free_bytes'])} free of {format_bytes(disk['total_bytes'])}",
                "badge": f"{disk['pct']:.0f}%",
                "imagecolor": level_color(disk["pct"], 75.0, DISK_WARN_PCT),
            },
            {
                "text": "Uptime",
                "badge": format_uptime(uptime_sec),
            },
        ]
    )

    if battery is not None:
        batt_parts = [battery["state"].capitalize()]
        if battery.get("remaining") and "(no estimate)" not in battery["remaining"]:
            batt_parts.append(battery["remaining"])
        if "cycles" in battery:
            batt_parts.append(f"{battery['cycles']} cycles")
        if "health_pct" in battery:
            batt_parts.append(f"{battery['health_pct']}% health")
        if "watts" in battery:
            batt_parts.append(f"{battery['watts']}W")
        batt_pct = battery["pct"]
        batt_color = "#FF6B6B" if batt_pct <= 15 else ("#F59E0B" if batt_pct <= 30 else "#66CC99")
        menus.extend(
            [
                {"text": "-"},
                {"text": "Battery", "sectionheader": True},
                {
                    "text": "Power",
                    "subtext": " · ".join(batt_parts),
                    "badge": f"{batt_pct}%",
                    "imagecolor": batt_color,
                },
            ]
        )

    if network is not None:
        net_sub = f"↓ {format_rate(network['rx_rate'])}  ↑ {format_rate(network['tx_rate'])}"
        ip_str = network["ip"] or "No IP"
        net_item: dict[str, Any] = {
            "text": f"{network['iface']} · {ip_str}",
            "subtext": net_sub,
        }
        if network["ip"]:
            net_item["submenus"] = [
                {"text": "Copy local IP", "subtext": network["ip"], "copy": network["ip"]}
            ]
        menus.extend(
            [
                {"text": "-"},
                {"text": "Network", "sectionheader": True},
                net_item,
            ]
        )

    if top_cpu:
        menus.append({"text": "-"})
        menus.append({"text": "Top CPU", "sectionheader": True})
        for p in top_cpu:
            menus.append(
                {
                    "text": p["name"],
                    "subtext": f"PID {p['pid']} · {format_bytes(p['rss_bytes'])}",
                    "badge": f"{p['cpu']:.1f}%",
                    "submenus": _process_submenu(p),
                }
            )

    if top_mem:
        menus.append({"text": "-"})
        menus.append({"text": "Top Memory", "sectionheader": True})
        for p in top_mem:
            menus.append(
                {
                    "text": p["name"],
                    "subtext": f"PID {p['pid']} · {p['cpu']:.1f}% CPU",
                    "badge": format_bytes(p["rss_bytes"]),
                    "submenus": _process_submenu(p),
                }
            )

    menus.extend(
        [
            {"text": "-"},
            {"text": "Open Activity Monitor", "click": ["/usr/bin/open", "-a", "Activity Monitor"]},
            {"text": "Open System Settings", "click": ["/usr/bin/open", "x-apple.systempreferences:"]},
        ]
    )

    return {
        "text": bar_text,
        "imagesymbol": symbol,
        "tooltip": tooltip,
        "menus": menus,
    }


def main() -> None:
    now_ts = time.time()
    with ThreadPoolExecutor(max_workers=6) as pool:
        f_sys = pool.submit(
            _run,
            ["/usr/sbin/sysctl", "-n", "hw.ncpu", "hw.memsize", "vm.loadavg", "vm.swapusage", "kern.boottime"],
        )
        f_vm = pool.submit(_run, ["/usr/bin/vm_stat"])
        f_ps = pool.submit(_run, ["/bin/ps", "-axo", "pid,pcpu,rss,comm"])
        f_batt = pool.submit(_run, ["/usr/bin/pmset", "-g", "batt"])
        f_gpu = pool.submit(_run, ["/usr/sbin/ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"])
        f_net = pool.submit(get_network_stats, now_ts)

        sys_info = parse_sysctl_bundle(f_sys.result())
        vm_raw = f_vm.result()
        ps_raw = f_ps.result()
        batt_raw = f_batt.result()
        gpu = parse_gpu(f_gpu.result())
        network = f_net.result()

    ioreg_raw = (
        _run(["/usr/sbin/ioreg", "-rn", "AppleSmartBattery"])
        if "%" in batt_raw
        else ""
    )
    battery = parse_battery(batt_raw, ioreg_raw)
    mem = parse_vm_stat(vm_raw, sys_info["memsize"])
    cpu_pct, top_cpu, top_mem = parse_processes(ps_raw, sys_info["ncpu"])
    disk = get_disk_usage("/")
    uptime_sec = int(now_ts - sys_info["boot_sec"]) if sys_info["boot_sec"] else 0

    out = build_output(
        cpu_pct=cpu_pct,
        ncpu=sys_info["ncpu"],
        load=sys_info["load"],
        gpu=gpu,
        mem=mem,
        swap_used_mb=sys_info["swap_used_mb"],
        swap_total_mb=sys_info["swap_total_mb"],
        disk=disk,
        uptime_sec=uptime_sec,
        battery=battery,
        network=network,
        top_cpu=top_cpu,
        top_mem=top_mem,
    )
    print(json.dumps(out))


if __name__ == "__main__":
    main()
