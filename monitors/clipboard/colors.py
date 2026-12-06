"""Color extraction and HEX/RGB/HSL conversion helpers."""

from __future__ import annotations

import colorsys
import re

from css_colors import CSS_COLORS

# Require `#` in free text (with hex boundaries) to avoid matching Git SHAs,
# UUIDs, tracking numbers, or words like "decade".
_HEX_RE = re.compile(
    r"(?<![0-9a-fA-F])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![0-9a-fA-F])"
)
# Allow a bare 6-digit hex ONLY when it's the entire clipboard and has at least one a-f letter.
_STANDALONE_BARE_HEX_RE = re.compile(r"^[0-9a-fA-F]{6}$")
_RGB_RE = re.compile(
    r"rgba?\(\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})"
    r"(?:\s*[,/]\s*(\d*\.?\d+%?))?\s*\)",
    re.IGNORECASE,
)
_HSL_RE = re.compile(
    r"hsla?\(\s*(\d{1,3})(?:deg)?\s*[,\s]\s*(\d{1,3})%\s*[,\s]\s*(\d{1,3})%"
    r"(?:\s*[,/]\s*(\d*\.?\d+%?))?\s*\)",
    re.IGNORECASE,
)
_CSS_NAME_RE = re.compile(
    r"\b(?:" + "|".join(CSS_COLORS.keys()) + r")\b", re.IGNORECASE
)


def _parse_alpha(raw: str | None) -> float | None:
    if raw is None or not raw.strip():
        return None
    s = raw.strip()
    try:
        val = float(s[:-1]) / 100.0 if s.endswith("%") else float(s)
    except ValueError:
        return None
    return val if 0.0 <= val <= 1.0 else None


def to_hex(r: int, g: int, b: int, a: float | None = None) -> str:
    if a is None or a >= 0.999:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"#{r:02x}{g:02x}{b:02x}{round(a * 255):02x}"


def hex_to_rgba(hex_str: str) -> tuple[int, int, int, float]:
    code = hex_str.lstrip("#")
    r, g, b = int(code[0:2], 16), int(code[2:4], 16), int(code[4:6], 16)
    a = int(code[6:8], 16) / 255.0 if len(code) == 8 else 1.0
    return r, g, b, a


def format_rgb(hex_str: str) -> str:
    r, g, b, a = hex_to_rgba(hex_str)
    return f"rgba({r}, {g}, {b}, {a:.2f})" if a < 0.999 else f"rgb({r}, {g}, {b})"


def format_hsl(hex_str: str) -> str:
    r, g, b, a = hex_to_rgba(hex_str)
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    hi, si, li = round(h * 360) % 360, round(s * 100), round(l * 100)
    return f"hsla({hi}, {si}%, {li}%, {a:.2f})" if a < 0.999 else f"hsl({hi}, {si}%, {li}%)"


def extract_hex_colors(text: str) -> dict[str, str]:
    results: dict[str, str] = {}
    for match in _HEX_RE.finditer(text):
        raw = match.group(0)
        body = raw[1:].lower()
        if len(body) == 3:
            hex_str = f"#{body[0]*2}{body[1]*2}{body[2]*2}"
        elif len(body) == 4:
            expanded = f"{body[0]*2}{body[1]*2}{body[2]*2}{body[3]*2}"
            hex_str = f"#{expanded[:6]}" if expanded[6:] == "ff" else f"#{expanded}"
        elif len(body) == 8 and body[6:] == "ff":
            hex_str = f"#{body[:6]}"
        else:
            hex_str = f"#{body}"
        results[raw] = hex_str

    stripped = text.strip()
    if (
        not results
        and _STANDALONE_BARE_HEX_RE.match(stripped)
        and re.search(r"[a-fA-F]", stripped)
    ):
        results[stripped] = f"#{stripped.lower()}"
    return results


def extract_rgb_colors(text: str) -> dict[str, str]:
    results: dict[str, str] = {}
    for match in _RGB_RE.finditer(text):
        r, g, b = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if not (0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255):
            continue
        a = _parse_alpha(match.group(4))
        if match.group(4) is not None and a is None:
            continue
        results[match.group(0)] = to_hex(r, g, b, a)
    return results


def extract_hsl_colors(text: str) -> dict[str, str]:
    results: dict[str, str] = {}
    for match in _HSL_RE.finditer(text):
        h, s, l = int(match.group(1)), int(match.group(2)), int(match.group(3))
        if not (0 <= h <= 360 and 0 <= s <= 100 and 0 <= l <= 100):
            continue
        a = _parse_alpha(match.group(4))
        if match.group(4) is not None and a is None:
            continue
        rf, gf, bf = colorsys.hls_to_rgb((h % 360) / 360.0, l / 100.0, s / 100.0)
        results[match.group(0)] = to_hex(round(rf * 255), round(gf * 255), round(bf * 255), a)
    return results


def extract_css_colors(text: str) -> dict[str, str]:
    results: dict[str, str] = {}
    for match in _CSS_NAME_RE.finditer(text):
        raw = match.group(0)
        hex_str = CSS_COLORS.get(raw.lower())
        if hex_str:
            results[raw] = hex_str
    return results


def extract_colors(text: str) -> dict[str, str]:
    results: dict[str, str] = {}
    for fn in (extract_hex_colors, extract_rgb_colors, extract_hsl_colors, extract_css_colors):
        results.update(fn(text))
    return results
