"""Package tracking number detection and carrier tracking URLs."""

from __future__ import annotations

import re

_UPS_RE = re.compile(r"\b(1Z[0-9A-Z]{16})\b", re.IGNORECASE)
_USPS_RE = re.compile(r"\b(9[2345]\d{18,22})\b")
_ONTRAC_RE = re.compile(r"\b([CD]\d{14}|1LS[0-9A-Z]{12,16})\b", re.IGNORECASE)
_AMAZON_TBA_RE = re.compile(r"\b(TBA\d{9,15})\b", re.IGNORECASE)
_DHL_JD_RE = re.compile(r"\b(JD\d{18})\b", re.IGNORECASE)

_FEDEX_CONTEXT_RE = re.compile(r"\bfedex\b", re.IGNORECASE)
_FEDEX_NUM_RE = re.compile(r"\b(\d{12}|\d{15}|\d{20})\b")
_DHL_CONTEXT_RE = re.compile(r"\bdhl\b", re.IGNORECASE)
_DHL_NUM_RE = re.compile(r"\b(\d{10}|[A-Z]{3}\d{7,15})\b", re.IGNORECASE)

_CARRIER_URLS: dict[str, str] = {
    "UPS": "https://www.ups.com/track?tracknum={num}",
    "USPS": "https://tools.usps.com/go/TrackConfirmAction?tLabels={num}",
    "FedEx": "https://www.fedex.com/fedextrack/?trknbr={num}",
    "OnTrac": "https://www.ontrac.com/tracking/?number={num}",
    "DHL": "https://www.dhl.com/us-en/home/tracking.html?tracking-id={num}",
    "Amazon": "https://track.amazon.com/tracking/{num}",
}


def tracking_url(carrier: str, number: str) -> str:
    template = _CARRIER_URLS.get(carrier, "https://www.google.com/search?q={num}")
    return template.format(num=number)


def _compact(text: str) -> str:
    return re.sub(r"[\s-]+", "", text.strip()).upper()


def match_standalone_tracking(text: str) -> dict[str, str] | None:
    """Match when the entire clipboard is a single tracking number (allowing spaces/hyphens)."""
    stripped = text.strip()
    if not stripped or "\n" in stripped or "\r" in stripped:
        return None
    compact = _compact(stripped)
    if not compact.isalnum():
        return None

    for carrier, pattern in (
        ("UPS", _UPS_RE),
        ("USPS", _USPS_RE),
        ("OnTrac", _ONTRAC_RE),
        ("Amazon", _AMAZON_TBA_RE),
        ("DHL", _DHL_JD_RE),
    ):
        if pattern.fullmatch(compact):
            return {"number": compact, "carrier": carrier}

    # Bare 12-digit or 15-digit FedEx tracking number (skip all-zero prefixes)
    if re.fullmatch(r"(?:\d{12}|\d{15})", compact) and not compact.startswith("0000"):
        return {"number": compact, "carrier": "FedEx"}

    return None


def extract_tracking_numbers(text: str) -> list[dict[str, str]]:
    """Extract deduplicated package tracking numbers from clipboard text."""
    standalone = match_standalone_tracking(text)
    if standalone:
        return [standalone]

    results: list[dict[str, str]] = []
    seen: set[str] = set()

    def _add(carrier: str, raw_num: str) -> None:
        num = raw_num.upper()
        if num not in seen:
            seen.add(num)
            results.append({"number": num, "carrier": carrier})

    for carrier, pattern in (
        ("UPS", _UPS_RE),
        ("USPS", _USPS_RE),
        ("OnTrac", _ONTRAC_RE),
        ("Amazon", _AMAZON_TBA_RE),
        ("DHL", _DHL_JD_RE),
    ):
        for m in pattern.finditer(text):
            _add(carrier, m.group(1))

    if _FEDEX_CONTEXT_RE.search(text):
        for m in _FEDEX_NUM_RE.finditer(text):
            if not m.group(1).startswith("0000"):
                _add("FedEx", m.group(1))

    if _DHL_CONTEXT_RE.search(text):
        for m in _DHL_NUM_RE.finditer(text):
            _add("DHL", m.group(1))

    return results
