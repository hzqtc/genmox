"""Color extraction and HEX/RGB/HSL conversion helpers."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from css_colors import CSS_COLORS


def _parse_alpha(raw: str | None) -> float | None:
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return None
    try:
        val = float(raw[:-1]) / 100.0 if raw.endswith("%") else float(raw)
    except ValueError:
        return None
    if not (0.0 <= val <= 1.0):
        return None
    return val


def hex_to_rgba(hex_str: str) -> tuple[int, int, int, float]:
    code = hex_str.lstrip("#")
    r = int(code[0:2], 16)
    g = int(code[2:4], 16)
    b = int(code[4:6], 16)
    a = int(code[6:8], 16) / 255.0 if len(code) == 8 else 1.0
    return r, g, b, a


def rgb_to_hsl(r: int, g: int, b: int) -> tuple[int, int, int]:
    rf, gf, bf = r / 255.0, g / 255.0, b / 255.0
    cmax = max(rf, gf, bf)
    cmin = min(rf, gf, bf)
    delta = cmax - cmin
    l = (cmax + cmin) / 2.0
    if delta == 0:
        h = 0.0
        s = 0.0
    else:
        s = delta / (1.0 - abs(2.0 * l - 1.0))
        if cmax == rf:
            h = 60.0 * (((gf - bf) / delta) % 6)
        elif cmax == gf:
            h = 60.0 * (((bf - rf) / delta) + 2)
        else:
            h = 60.0 * (((rf - gf) / delta) + 4)
    return round(h) % 360, round(s * 100), round(l * 100)


def format_rgb(hex_str: str) -> str:
    r, g, b, a = hex_to_rgba(hex_str)
    if a < 0.999:
        return f"rgba({r}, {g}, {b}, {a:.2f})"
    return f"rgb({r}, {g}, {b})"


def format_hsl(hex_str: str) -> str:
    r, g, b, a = hex_to_rgba(hex_str)
    h, s, l = rgb_to_hsl(r, g, b)
    if a < 0.999:
        return f"hsla({h}, {s}%, {l}%, {a:.2f})"
    return f"hsl({h}, {s}%, {l}%)"


class ColorExtractor(ABC):
    @abstractmethod
    def extractColor(self, text: str) -> dict[str, str]:
        pass

    @staticmethod
    def to_hex(r: int, g: int, b: int, a: float | None = None) -> str:
        if a is None or a >= 0.999:
            return f"#{r:02x}{g:02x}{b:02x}"
        return f"#{r:02x}{g:02x}{b:02x}{round(a * 255):02x}"


class HexColorExtractor(ColorExtractor):
    # Require `#` in free text (with hex boundaries) to avoid matching Git SHAs,
    # UUIDs, tracking numbers, or words like "decade".
    _pattern = re.compile(
        r"(?<![0-9a-fA-F])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![0-9a-fA-F])"
    )
    # Allow a bare 6-digit hex ONLY when it's the entire clipboard and has at least one a-f letter.
    _standalone_bare = re.compile(r"^[0-9a-fA-F]{6}$")

    def extractColor(self, text: str) -> dict[str, str]:
        results: dict[str, str] = {}
        for match in self._pattern.finditer(text):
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
            and self._standalone_bare.match(stripped)
            and re.search(r"[a-fA-F]", stripped)
        ):
            results[stripped] = f"#{stripped.lower()}"
        return results


class RgbColorExtractor(ColorExtractor):
    # Matches both comma-separated `rgba(255, 0, 0, 0.5)` and space-separated `rgb(255 0 0 / 50%)`.
    _pattern = re.compile(
        r"rgba?\(\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})"
        r"(?:\s*[,/]\s*(\d*\.?\d+%?))?\s*\)",
        re.IGNORECASE,
    )

    def extractColor(self, text: str) -> dict[str, str]:
        results: dict[str, str] = {}
        for match in self._pattern.finditer(text):
            r, g, b = int(match.group(1)), int(match.group(2)), int(match.group(3))
            if not (0 <= r <= 255 and 0 <= g <= 255 and 0 <= b <= 255):
                continue
            a = _parse_alpha(match.group(4))
            if match.group(4) is not None and a is None:
                continue
            results[match.group(0)] = self.to_hex(r, g, b, a)
        return results


class HslColorExtractor(ColorExtractor):
    # Matches both `hsla(120, 100%, 50%, 0.5)` and `hsl(120 100% 50% / 50%)`.
    _pattern = re.compile(
        r"hsla?\(\s*(\d{1,3})(?:deg)?\s*[,\s]\s*(\d{1,3})%\s*[,\s]\s*(\d{1,3})%"
        r"(?:\s*[,/]\s*(\d*\.?\d+%?))?\s*\)",
        re.IGNORECASE,
    )

    def extractColor(self, text: str) -> dict[str, str]:
        results: dict[str, str] = {}
        for match in self._pattern.finditer(text):
            h, s, l = int(match.group(1)), int(match.group(2)), int(match.group(3))
            if not (0 <= h <= 360 and 0 <= s <= 100 and 0 <= l <= 100):
                continue
            a = _parse_alpha(match.group(4))
            if match.group(4) is not None and a is None:
                continue
            r, g, b = self.hsl_to_rgb(h, s, l)
            results[match.group(0)] = self.to_hex(r, g, b, a)
        return results

    @staticmethod
    def hsl_to_rgb(h: int, s: int, l: int) -> tuple[int, int, int]:
        h = h % 360
        sf = s / 100.0
        lf = l / 100.0
        c = (1.0 - abs(2.0 * lf - 1.0)) * sf
        x = c * (1.0 - abs((h / 60.0) % 2 - 1.0))
        m = lf - c / 2.0
        if 0 <= h < 60:
            r, g, b = c, x, 0.0
        elif 60 <= h < 120:
            r, g, b = x, c, 0.0
        elif 120 <= h < 180:
            r, g, b = 0.0, c, x
        elif 180 <= h < 240:
            r, g, b = 0.0, x, c
        elif 240 <= h < 300:
            r, g, b = x, 0.0, c
        else:
            r, g, b = c, 0.0, x
        return round((r + m) * 255), round((g + m) * 255), round((b + m) * 255)


class CssColorNameExtractor(ColorExtractor):
    _pattern = re.compile(
        r"\b(?:" + "|".join(CSS_COLORS.keys()) + r")\b", re.IGNORECASE
    )

    def extractColor(self, text: str) -> dict[str, str]:
        results: dict[str, str] = {}
        for match in self._pattern.finditer(text):
            color_string = match.group(0)
            hex_str = CSS_COLORS.get(color_string.lower())
            if hex_str:
                results[color_string] = hex_str
        return results


def extract_colors(text: str) -> dict[str, str]:
    extractors: list[ColorExtractor] = [
        HexColorExtractor(),
        RgbColorExtractor(),
        HslColorExtractor(),
        CssColorNameExtractor(),
    ]
    results: dict[str, str] = {}
    for extractor in extractors:
        results.update(extractor.extractColor(text))
    return results
