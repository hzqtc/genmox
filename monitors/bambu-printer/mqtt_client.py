"""Short-lived LAN MQTTS client for polling Bambu Lab printer telemetry."""

from __future__ import annotations

import json
import socket
import ssl
import threading
import time
from typing import Any

import paho.mqtt.client as mqtt

from config import (
    DEFAULT_MQTT_TIMEOUT_SECONDS,
    PUSHALL_INTERVAL_SECONDS,
    TCP_PROBE_TIMEOUT_SECONDS,
    deep_merge_print,
)


def fetch_printer_report(
    ip: str,
    serial: str,
    access_code: str,
    cached_print: dict[str, Any],
    last_pushall: float,
    port: int = 8883,
    timeout: float = DEFAULT_MQTT_TIMEOUT_SECONDS,
) -> tuple[dict[str, Any] | None, float]:
    """Connect to the printer over LAN MQTTS and return `(merged_print, last_pushall)`.

    Design notes:
      - Authenticates locally with username `bblp` and the 8-char LAN Access Code
        over TLS (self-signed printer certificate).
      - Requests a full `pushall` snapshot only when the cache is empty or older
        than 5 minutes to respect P1/A1 firmware rate limits.
      - Idle printers stay silent between `pushall` windows, so if the MQTT
        handshake succeeds (`connected == True`) and we already have cached state,
        we return the cached state rather than falsely reporting `Offline`.
    """
    received_event = threading.Event()
    merged = dict(cached_print)
    connected = False
    got_message = False
    now = time.time()
    need_pushall = (not cached_print) or (now - last_pushall >= PUSHALL_INTERVAL_SECONDS)
    new_pushall_ts = last_pushall

    report_topic = f"device/{serial}/report"
    request_topic = f"device/{serial}/request"

    def on_connect(
        client: mqtt.Client,
        _userdata: Any,
        _flags: Any,
        reason_code: Any,
        _props: Any,
    ) -> None:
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
            # Stop waiting as soon as we have enough state to render the menu.
            if "gcode_state" in merged:
                received_event.set()

    # Fast TCP reachability probe so a powered-off printer fails in <=1s
    # instead of blocking on the OS default TCP connect timeout.
    try:
        with socket.create_connection((ip, port), timeout=min(timeout, TCP_PROBE_TIMEOUT_SECONDS)):
            pass
    except OSError:
        return None, last_pushall

    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set("bblp", access_code)
    client.tls_set(cert_reqs=ssl.CERT_NONE)
    client.tls_insecure_set(True)
    client.on_connect = on_connect
    client.on_message = on_message

    # Between pushalls, wait briefly for any live delta (printing pushes every ~1-2s).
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
