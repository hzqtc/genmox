"""LAN auto-discovery for Bambu Lab printers via TCP 8883 + TLS certificate serial match."""

from __future__ import annotations

import ipaddress
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor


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


def discover_printer(
    serial: str,
    port: int = 8883,
    tcp_timeout: float = 1.0,
) -> str | None:
    """Scan the local `/24` subnet on TCP `port` and match the printer's TLS cert serial."""
    local_ip = _local_lan_ip()
    if not local_ip:
        return None
    try:
        net = ipaddress.ip_network(f"{local_ip}/24", strict=False)
    except ValueError:
        return None

    candidates = [str(host) for host in net.hosts() if str(host) != local_ip]
    with ThreadPoolExecutor(max_workers=64) as pool:
        open_ips = [ip for ip in pool.map(lambda ip: _tcp_port_open(ip, port, tcp_timeout), candidates) if ip]

    if not open_ips:
        return None

    target_serial = serial.strip().upper()
    for ip in open_ips:
        if _tls_cert_matches_serial(ip, port, target_serial):
            return ip

    return open_ips[0]
