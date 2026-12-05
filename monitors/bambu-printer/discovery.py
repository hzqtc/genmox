"""LAN SSDP auto-discovery for Bambu Lab printers (UDP port 2021)."""

from __future__ import annotations

import socket
import struct
import time

from config import SSDP_MULTICAST_GROUP, SSDP_PORT, SSDP_TIMEOUT_SECONDS


def parse_ssdp_notify(payload: str) -> dict[str, str]:
    """Parse HTTP-style `Key: Value` headers from a Bambu SSDP NOTIFY packet."""
    headers: dict[str, str] = {}
    for line in payload.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        headers[key.strip().lower()] = val.strip()
    return headers


def discover_printer(
    serial: str,
    timeout: float = SSDP_TIMEOUT_SECONDS,
) -> tuple[str | None, str | None]:
    """Listen on UDP 2021 for a Bambu SSDP NOTIFY packet matching `serial`.

    Bambu printers broadcast a NOTIFY packet roughly every 5 seconds containing:
      - `USN`: printer serial number
      - `Location`: current LAN IP address
      - `DevName.bambu.com`: friendly printer name

    Returns `(ip, dev_name)` if found within `timeout` seconds, else `(None, None)`.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.bind(("", SSDP_PORT))

        # Join the SSDP multicast group so packets reach us on Wi-Fi/Ethernet.
        mreq = struct.pack(
            "4sl", socket.inet_aton(SSDP_MULTICAST_GROUP), socket.INADDR_ANY
        )
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        except OSError:
            # Proceed anyway; some setups deliver broadcasts without multicast join.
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
            except (socket.timeout, OSError):
                break

            headers = parse_ssdp_notify(data.decode("utf-8", errors="replace"))
            if headers.get("usn", "").strip().upper() != target_serial:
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
