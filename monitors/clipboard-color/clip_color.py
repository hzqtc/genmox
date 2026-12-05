#!/usr/bin/env python3
"""GenMoX menu bar monitor that extracts color strings from the macOS clipboard."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from abc import ABC, abstractmethod

from css_colors import CSS_COLORS

HISTORY_FILE = ".clip-color-history"
MAX_RESULT_NUM = 15
# Avoid running regexes over multi-megabyte clipboard buffers every second.
MAX_CLIPBOARD_CHARS = 8192


def _parse_alpha(raw: str | None) -> float | None:
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return None
    try:
        if raw.endswith("%"):
            val = float(raw[:-1]) / 100.0
        else:
            val = float(raw)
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
    # Matches both legacy comma-separated `rgba(255, 0, 0, 0.5)` and modern
    # space-separated `rgb(255 0 0 / 50%)` syntax.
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
        r, g, b = 0.0, 0.0, 0.0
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


def get_clipboard_text() -> str:
    try:
        text = subprocess.check_output("pbpaste", text=True)
        return text[:MAX_CLIPBOARD_CHARS]
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def extract_color(original_string: str) -> dict[str, str]:
    extractors: list[ColorExtractor] = [
        HexColorExtractor(),
        RgbColorExtractor(),
        HslColorExtractor(),
        CssColorNameExtractor(),
    ]
    results: dict[str, str] = {}
    for extractor in extractors:
        results.update(extractor.extractColor(original_string))
    return results


def _history_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), HISTORY_FILE)


def get_history() -> dict[str, str]:
    history_file = _history_path()
    if not os.path.exists(history_file):
        return {}

    try:
        with open(history_file, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        if not raw:
            return {}
        if raw.startswith("{"):
            data = json.loads(raw)
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error reading history file: {exc}", file=sys.stderr)
        return {}

    # Fallback for legacy comma-separated history format
    history: dict[str, str] = {}
    for line in raw.splitlines():
        parts = line.strip().rsplit(",", 1)
        if len(parts) != 2:
            print(f"Error: malformed history line {line}.", file=sys.stderr)
            continue
        history[parts[0]] = parts[1]
    return history


def write_to_history(results: dict[str, str]) -> None:
    with open(_history_path(), "w", encoding="utf-8") as f:
        json.dump(results, f)


def clear_history() -> None:
    try:
        os.remove(_history_path())
    except FileNotFoundError:
        pass


def format_results(results: dict[str, str]) -> str:
    if not results:
        return json.dumps(
            {
                "text": "",
                "imagesymbol": "paintpalette",
                "tooltip": "Clipboard colors: empty",
                "menus": [{"text": "No colors copied yet"}],
            }
        )

    menu_items: list[dict[str, object]] = []
    for color_str, hex_str in results.items():
        hex_code = hex_str.removeprefix("#")[:6]
        rgb_str = format_rgb(hex_str)
        hsl_str = format_hsl(hex_str)
        # Show normalized hex as subtext, or rgb() if the copied string is already that hex.
        subtext = rgb_str if color_str.lower() == hex_str.lower() else hex_str
        menu_items.append(
            {
                "text": color_str,
                "imagecolor": hex_str,
                "subtext": subtext,
                "submenus": [
                    {"text": "Copy HEX", "subtext": hex_str, "copy": hex_str},
                    {"text": "Copy RGB", "subtext": rgb_str, "copy": rgb_str},
                    {"text": "Copy HSL", "subtext": hsl_str, "copy": hsl_str},
                    {"text": "-"},
                    {
                        "text": "Open on color-hex.com",
                        "click": [
                            "/usr/bin/open",
                            f"https://www.color-hex.com/color/{hex_code}",
                        ],
                    },
                ],
            }
        )

    menu_items.append({"text": "-"})
    menu_items.append(
        {
            "text": "Clear history",
            "click": [sys.executable, os.path.abspath(__file__), "--clear"],
            "refresh": True,
        }
    )

    count = len(results)
    return json.dumps(
        {
            "text": "",
            "imagesymbol": "paintpalette",
            "tooltip": f"Clipboard colors: {count}",
            "menus": menu_items,
        }
    )


def main() -> None:
    if "--clear" in sys.argv:
        clear_history()
        return

    history = get_history()
    results: dict[str, str] = {}

    # Add results from the current clipboard content
    text = get_clipboard_text()
    if text:
        for color_str, hex_str in extract_color(text).items():
            if len(results) >= MAX_RESULT_NUM:
                break
            results[color_str] = hex_str

    # Fill remaining entries from history
    for color_str, hex_str in history.items():
        if len(results) >= MAX_RESULT_NUM:
            break
        results.setdefault(color_str, hex_str)

    # Only touch disk when the ordered color list actually changed.
    if list(results.items()) != list(history.items()):
        write_to_history(results)

    print(format_results(results))


if __name__ == "__main__":
    main()
