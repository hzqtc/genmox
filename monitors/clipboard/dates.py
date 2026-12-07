"""Date, time, and datetime extraction and multi-format conversion helpers."""

from __future__ import annotations

import email.utils
import re
from datetime import date, datetime, time, timezone
from typing import Any

# Sensible Unix timestamp bounds: 2000-01-01 to 2100-01-01
_MIN_EPOCH_SEC = 946_684_800
_MAX_EPOCH_SEC = 4_102_444_800

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_MONTH_PAT = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)

_ISO_DATETIME_RE = re.compile(
    r"(?<![0-9A-Za-z])(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)(?![0-9A-Za-z])"
)
_ISO_DATE_RE = re.compile(r"(?<![0-9A-Za-z-])(\d{4}[-/]\d{2}[-/]\d{2})(?![0-9A-Za-z-])")
_US_DATE_RE = re.compile(r"(?<![0-9/.-])(\d{1,2}/\d{1,2}/\d{4})(?![0-9/.-])")
_HUMAN_MDY_RE = re.compile(
    rf"\b({_MONTH_PAT}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,\s*\d{{4}}"
    rf"(?:\s+(?:at\s+)?\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?:\s*[AP]M)?)?)\b",
    re.IGNORECASE,
)
_HUMAN_DMY_RE = re.compile(
    rf"\b(\d{{1,2}}\s+{_MONTH_PAT}\.?\s+\d{{4}}"
    rf"(?:\s+\d{{1,2}}:\d{{2}}(?::\d{{2}})?(?:\s*[AP]M)?)?)\b",
    re.IGNORECASE,
)
_TIME_RE = re.compile(
    r"(?<![0-9A-Za-z:])(\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AP]M)?)(?![0-9A-Za-z:])",
    re.IGNORECASE,
)
_UNIX_RE = re.compile(r"^(\d{10}|\d{13})$")


def _local_tz():
    return datetime.now().astimezone().tzinfo


def _parse_time_parts(text: str) -> tuple[int, int, int, bool] | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AP]M)?", text.strip(), re.IGNORECASE)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2))
    second = int(m.group(3)) if m.group(3) is not None else 0
    has_seconds = m.group(3) is not None
    ampm = m.group(4).upper() if m.group(4) else None

    if not (0 <= minute <= 59 and 0 <= second <= 59):
        return None
    if ampm:
        if not (1 <= hour <= 12):
            return None
        if ampm == "AM":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
    else:
        if not (0 <= hour <= 23):
            return None
    return hour, minute, second, has_seconds


def _parse_iso_datetime(raw: str) -> datetime | None:
    s = raw.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    # Normalize +0800 -> +08:00 for Python <3.11 compatibility
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_local_tz())
    return dt


def _parse_human_date(raw: str) -> tuple[str, str] | None:
    """Parse Month D, YYYY [time] or D Month YYYY [time] -> (kind, iso_value)."""
    s = re.sub(r"\s+", " ", raw.strip())
    time_part = None
    m_time = re.search(r"(?:\s+at)?\s+(\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?)$", s, re.IGNORECASE)
    if m_time:
        time_part = _parse_time_parts(m_time.group(1))
        if time_part is None:
            return None
        s = s[: m_time.start()].strip()

    m_mdy = re.fullmatch(
        rf"({_MONTH_PAT})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,\s*(\d{{4}})",
        s,
        re.IGNORECASE,
    )
    m_dmy = re.fullmatch(
        rf"(\d{{1,2}})\s+({_MONTH_PAT})\.?\s+(\d{{4}})",
        s,
        re.IGNORECASE,
    )
    if m_mdy:
        month = _MONTHS[m_mdy.group(1).lower()]
        day, year = int(m_mdy.group(2)), int(m_mdy.group(3))
    elif m_dmy:
        day, month, year = int(m_dmy.group(1)), _MONTHS[m_dmy.group(2).lower()], int(m_dmy.group(3))
    else:
        return None

    try:
        if time_part is not None:
            h, mi, sec, _ = time_part
            dt = datetime(year, month, day, h, mi, sec, tzinfo=_local_tz())
            return "datetime", dt.isoformat()
        d = date(year, month, day)
        return "date", d.isoformat()
    except ValueError:
        return None


def _mask_span(text: str, start: int, end: int) -> str:
    return text[:start] + (" " * (end - start)) + text[end:]


def extract_datetimes(text: str) -> list[dict[str, str]]:
    """Extract normalized date, time, and datetime items from clipboard text."""
    stripped = text.strip()
    if not stripped:
        return []

    # 1. Standalone Unix timestamp (10-digit sec or 13-digit ms)
    m_unix = _UNIX_RE.match(stripped)
    if m_unix:
        val = int(m_unix.group(1))
        sec = val / 1000.0 if len(m_unix.group(1)) == 13 else float(val)
        if _MIN_EPOCH_SEC <= sec <= _MAX_EPOCH_SEC:
            dt = datetime.fromtimestamp(sec, tz=_local_tz())
            return [{"raw": stripped, "kind": "datetime", "value": dt.isoformat()}]

    # 2. Standalone RFC 2822 email date (e.g. "Sun, 06 Dec 2026 21:24:03 -0800")
    if "\n" not in stripped and "," in stripped and len(stripped) <= 45:
        try:
            dt = email.utils.parsedate_to_datetime(stripped)
            if dt is not None:
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=_local_tz())
                return [{"raw": stripped, "kind": "datetime", "value": dt.isoformat()}]
        except (TypeError, ValueError):
            pass

    results: list[dict[str, str]] = []
    seen: set[str] = set()
    working = text

    def add(raw: str, kind: str, value: str) -> None:
        key = f"{kind}:{value}"
        if key not in seen:
            seen.add(key)
            results.append({"raw": raw, "kind": kind, "value": value})

    # 3. ISO datetimes first (mask matched spans so date/time regexes don't double-match)
    for m in list(_ISO_DATETIME_RE.finditer(working)):
        dt = _parse_iso_datetime(m.group(1))
        if dt is not None:
            add(m.group(1), "datetime", dt.isoformat())
            working = _mask_span(working, m.start(1), m.end(1))

    # 4. Human-readable dates (with optional time)
    for pattern in (_HUMAN_MDY_RE, _HUMAN_DMY_RE):
        for m in list(pattern.finditer(working)):
            parsed = _parse_human_date(m.group(1))
            if parsed is not None:
                kind, value = parsed
                add(m.group(1), kind, value)
                working = _mask_span(working, m.start(1), m.end(1))

    # 5. ISO/slash dates (YYYY-MM-DD / YYYY/MM/DD)
    for m in list(_ISO_DATE_RE.finditer(working)):
        parts = re.split(r"[-/]", m.group(1))
        try:
            d = date(int(parts[0]), int(parts[1]), int(parts[2]))
            add(m.group(1), "date", d.isoformat())
            working = _mask_span(working, m.start(1), m.end(1))
        except ValueError:
            pass

    # 6. US dates (MM/DD/YYYY)
    for m in list(_US_DATE_RE.finditer(working)):
        parts = m.group(1).split("/")
        try:
            d = date(int(parts[2]), int(parts[0]), int(parts[1]))
            add(m.group(1), "date", d.isoformat())
            working = _mask_span(working, m.start(1), m.end(1))
        except ValueError:
            pass

    # 7. Standalone times (HH:MM[:SS] [AM/PM])
    for m in _TIME_RE.finditer(working):
        raw = m.group(1).strip()
        parsed_t = _parse_time_parts(raw)
        if parsed_t is not None:
            h, mi, sec, has_sec = parsed_t
            val = f"{h:02d}:{mi:02d}:{sec:02d}" if has_sec else f"{h:02d}:{mi:02d}"
            add(raw, "time", val)

    return results


def format_datetime_choices(item: dict[str, str]) -> tuple[str, list[tuple[str, str]]]:
    """Return `(subtext, [(label, formatted_value), ...])` for a detected date/time item."""
    kind = item.get("kind", "")
    value = item.get("value", "")
    raw = item.get("raw", "")

    if kind == "datetime":
        dt = _parse_iso_datetime(value)
        if dt is None:
            return value, [("Copy", raw)]
        local_dt = dt.astimezone(_local_tz())
        utc_dt = dt.astimezone(timezone.utc)
        iso_local = local_dt.isoformat(timespec="seconds")
        iso_utc = utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        readable = local_dt.strftime("%b %-d, %Y %-I:%M %p")
        date_only = local_dt.strftime("%Y-%m-%d")
        unix_ts = str(int(dt.timestamp()))
        subtext = readable if raw != readable else iso_local
        return subtext, [
            ("Copy ISO 8601", iso_local),
            ("Copy UTC", iso_utc),
            ("Copy Readable", readable),
            ("Copy Date", date_only),
            ("Copy Unix", unix_ts),
        ]

    if kind == "date":
        try:
            d = date.fromisoformat(value)
        except ValueError:
            return value, [("Copy", raw)]
        iso_str = d.isoformat()
        us_str = d.strftime("%m/%d/%Y")
        readable = d.strftime("%b %-d, %Y")
        long_str = d.strftime("%A, %B %-d, %Y")
        midnight = datetime(d.year, d.month, d.day, tzinfo=_local_tz())
        unix_ts = str(int(midnight.timestamp()))
        subtext = readable if raw == iso_str else iso_str
        return subtext, [
            ("Copy ISO", iso_str),
            ("Copy US", us_str),
            ("Copy Readable", readable),
            ("Copy Long", long_str),
            ("Copy Unix", unix_ts),
        ]

    if kind == "time":
        parsed_t = _parse_time_parts(value)
        if parsed_t is None:
            return value, [("Copy", raw)]
        h, mi, sec, has_sec = parsed_t
        t_obj = time(h, mi, sec)
        t24 = t_obj.strftime("%H:%M:%S" if has_sec else "%H:%M")
        t12 = t_obj.strftime("%-I:%M:%S %p" if has_sec else "%-I:%M %p")
        subtext = t12 if raw == t24 else t24
        return subtext, [
            ("Copy 24-hour", t24),
            ("Copy 12-hour", t12),
        ]

    return value, [("Copy", raw)]
