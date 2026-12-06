#!/usr/bin/env python3
"""GenMoX stock price monitor using Finnhub quote & profile2 APIs (stdlib only)."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
API_KEY_FILE = SCRIPT_DIR / ".finnhub-key"
LOGO_DIR = Path("/tmp/genmox-stock-logos")
CACHE_FILE = Path("/tmp/genmox-stock-cache.json")
HTTP_TIMEOUT = 10

EXCHANGE_MAP = (
    ("NASDAQ", "NASDAQ"),
    ("NEW YORK STOCK EXCHANGE", "NYSE"),
    ("NYSE ARCA", "ARCA"),
    ("ARCA", "ARCA"),
    ("NYSE AMERICAN", "AMEX"),
    ("AMEX", "AMEX"),
    ("NYSE", "NYSE"),
    ("LONDON STOCK EXCHANGE", "LSE"),
    ("LSE", "LSE"),
    ("TORONTO", "TSX"),
    ("TSX", "TSX"),
    ("HONG KONG", "HKEX"),
    ("HKEX", "HKEX"),
    ("TOKYO", "TSE"),
    ("TSE", "TSE"),
    ("SHANGHAI", "SSE"),
    ("SHENZHEN", "SZSE"),
)


def short_exchange(raw: str) -> str:
    upper = raw.upper()
    for needle, label in EXCHANGE_MAP:
        if needle in upper:
            return label
    parts = raw.split()
    return parts[0] if parts else ""


def http_get_json(url: str, api_key: str) -> dict[str, Any] | None:
    req = urllib.request.Request(url, headers={"X-Finnhub-Token": api_key})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, dict) else None
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return None


def ensure_profile(symbol: str, api_key: str) -> tuple[str, str]:
    """Fetch and cache (logo_path, short_exchange) once per ticker."""
    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    logo_file = LOGO_DIR / f"{symbol}.png"
    exch_file = LOGO_DIR / f"{symbol}.exchange"

    if logo_file.is_file() and logo_file.stat().st_size > 0 and exch_file.is_file():
        return str(logo_file), exch_file.read_text(encoding="utf-8").strip()

    profile = http_get_json(f"https://finnhub.io/api/v1/stock/profile2?symbol={symbol}", api_key) or {}
    exchange = ""
    raw_exch = str(profile.get("exchange") or "").strip()
    if raw_exch:
        exchange = short_exchange(raw_exch)
        exch_file.write_text(exchange, encoding="utf-8")
    elif exch_file.is_file():
        exchange = exch_file.read_text(encoding="utf-8").strip()

    logo_path = str(logo_file) if (logo_file.is_file() and logo_file.stat().st_size > 0) else ""
    logo_url = str(profile.get("logo") or "").strip()
    if not logo_path and logo_url.startswith(("http://", "https://")):
        try:
            with urllib.request.urlopen(logo_url, timeout=HTTP_TIMEOUT) as resp:
                img_bytes = resp.read()
            if img_bytes:
                logo_file.write_bytes(img_bytes)
                logo_path = str(logo_file)
        except (OSError, urllib.error.URLError):
            pass

    return logo_path, exchange


def fetch_quote(symbol: str, api_key: str) -> dict[str, Any]:
    data = http_get_json(f"https://finnhub.io/api/v1/quote?symbol={symbol}", api_key)
    logo, exchange = ensure_profile(symbol, api_key)
    if data and isinstance(data.get("c"), (int, float)) and data["c"] > 0:
        return {
            "ok": True,
            "symbol": symbol,
            "logo": logo,
            "exchange": exchange,
            "price": float(data["c"]),
            "change": float(data.get("d") or 0),
            "change_percent": float(data.get("dp") or 0),
            "open": float(data.get("o") or 0),
            "prev_close": float(data.get("pc") or 0),
        }
    return {"ok": False, "symbol": symbol, "logo": logo, "exchange": exchange}


def build_menu_item(q: dict[str, Any]) -> dict[str, Any]:
    symbol = q["symbol"]
    logo = q.get("logo") or ""
    exchange = q.get("exchange") or ""
    url = f"https://www.google.com/search?q={symbol}+stock"

    if not q["ok"]:
        item: dict[str, Any] = {
            "click": ["/usr/bin/open", url],
            "text": f"{symbol} —",
            "subtext": "Quote unavailable",
        }
        if logo:
            item["image"] = logo
        if exchange:
            item["badge"] = exchange
        return item

    price = q["price"]
    change = q["change"]
    pct = q["change_percent"]
    is_down = change < 0
    arrow = "↓" if is_down else "↑"
    color = "#E04F4F" if is_down else "#2E9E5B"
    change_str = f"{arrow}${abs(change):.2f} ({abs(pct):.2f}%)"

    if logo:
        quote_str = f"${price:.2f} "
        subtext = f"{symbol} · Prev close: ${q['prev_close']:.2f} Open: ${q['open']:.2f}"
    else:
        quote_str = f"{symbol} ${price:.2f} "
        subtext = f"Previous close: ${q['prev_close']:.2f} Open: ${q['open']:.2f}"

    item = {
        "click": ["/usr/bin/open", url],
        "text": [{"text": quote_str}, {"text": change_str, "color": color}],
        "subtext": subtext,
    }
    if logo:
        item["image"] = logo
    if exchange:
        item["badge"] = exchange
    return item


def main() -> None:
    if not API_KEY_FILE.is_file():
        print(json.dumps({"text": "API key file not found"}))
        sys.exit(1)

    symbols = sys.argv[1:]
    if not symbols:
        print(json.dumps({"text": "No tickers specified"}))
        sys.exit(1)

    api_key = API_KEY_FILE.read_text(encoding="utf-8").strip()
    with ThreadPoolExecutor(max_workers=min(len(symbols), 8)) as pool:
        quotes = list(pool.map(lambda s: fetch_quote(s, api_key), symbols))

    if not any(q["ok"] for q in quotes):
        if CACHE_FILE.is_file():
            try:
                cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and "menus" in cached:
                    cached["tooltip"] = "Stock prices (cached — offline)"
                    print(json.dumps(cached))
                    return
            except (OSError, json.JSONDecodeError):
                pass
        print(
            json.dumps(
                {
                    "imagesymbol": "exclamationmark.triangle",
                    "text": "Stocks error",
                    "menus": [{"text": "Failed to fetch quotes", "imagecolor": "#FF9E6D"}],
                }
            )
        )
        sys.exit(1)

    menus = [build_menu_item(q) for q in quotes]
    first = quotes[0]
    bar_text = f"{first['symbol']} ${first['price']:.2f}" if first["ok"] else f"{first['symbol']} —"
    first_change = menus[0]["text"][1]["text"] if isinstance(menus[0]["text"], list) else ""
    tooltip = f"{bar_text} {first_change}".strip()

    output = {"menus": menus, "text": bar_text, "tooltip": tooltip}
    rendered = json.dumps(output)
    try:
        CACHE_FILE.write_text(rendered, encoding="utf-8")
    except OSError:
        pass
    print(rendered)


if __name__ == "__main__":
    main()
