"""LAN SSDP auto-discovery (UDP 2021) with TCP 8883 fallback for Bambu Lab printers."""

from __future__ import annotations

import ipaddress
import socket
import ssl
import struct
import time
from concurrent.futures import ThreadPoolExecutor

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


def _local_lan_ip() -> str | None:
    """Return the active outbound LAN IPv4 address without sending any packets."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        ip = sock.getsockname()[0]
        return ip if ip and not ip.startswith("127.") else None
    except OSError:
        return None
    finally:
        sock.close()


def _discover_via_ssdp(
    serial: str,
    timeout: float = SSDP_TIMEOUT_SECONDS,
) -> tuple[str | None, str | None]:
    """Listen on UDP 2021 for a Bambu SSDP NOTIFY packet matching `serial`."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.bind(("", SSDP_PORT))

        local_ip = _local_lan_ip()
        iface_bytes = socket.inet_aton(local_ip) if local_ip else struct.pack("=L", socket.INADDR_ANY)
        mreq = struct.pack("4s4s", socket.inet_aton(SSDP_MULTICAST_GROUP), iface_bytes)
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


def _tcp_port_open(ip: str, port: int, timeout: float = 1.0) -> str | None:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return ip
    except OSError:
        return None


def _tls_cert_matches_serial(ip: str, port: int, target_serial: str, timeout: float = 3.0) -> bool:
    """Verify the self-signed Bambu TLS certificate contains `target_serial`."""
    try:
        with socket.create_connection((ip, port), timeout=timeout) as raw_sock:
            raw_sock.settimeout(timeout)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with ctx.wrap_socket(raw_sock, server_hostname=ip) as tls_sock:
                cert_der = tls_sock.getpeercert(binary_form=True) or b""
                return target_serial.encode("ascii", errors="ignore") in cert_der
    except OSError:
        return False


def _discover_via_lan_scan(
    serial: str,
    port: int = 8883,
    tcp_timeout: float = 1.0,
) -> tuple[str | None, str | None]:
    """Fallback LAN `/24` scan on TCP 8883 (works even when Bambu Studio holds UDP 2021)."""
    local_ip = _local_lan_ip()
    if not local_ip:
        return None, None
    try:
        net = ipaddress.ip_network(f"{local_ip}/24", strict=False)
    except ValueError:
        return None, None

    candidates = [str(host) for host in net.hosts() if str(host) != local_ip]
    with ThreadPoolExecutor(max_workers=64) as pool:
        open_ips = [ip for ip in pool.map(lambda ip: _tcp_port_open(ip, port, tcp_timeout), candidates) if ip]

    if not open_ips:
        return None, None

    target_serial = serial.strip().upper()
    for ip in open_ips:
        if _tls_cert_matches_serial(ip, port, target_serial):
            return ip, None

    return open_ips[0], None


def discover_printer(
    serial: str,
    timeout: float = SSDP_TIMEOUT_SECONDS,
) -> tuple[str | None, str | None]:
    """Discover a Bambu printer's LAN IP via SSDP (UDP 2021), falling back to a LAN TCP 8883 scan."""
    ip, name = _discover_via_ssdp(serial, timeout=timeout)
    if ip:
        return ip, name
    return _discover_via_lan_scan(serial)
