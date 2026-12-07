"""GenMoX JSON menu rendering for the multi-section clipboard monitor."""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any
from urllib.parse import urlsplit

from colors import format_hsl, format_rgb
from dates import format_datetime_choices

MAX_PREVIEW_LEN = 44
MAX_SUBTEXT_LEN = 44


def _truncate(text: str, max_len: int = MAX_PREVIEW_LEN) -> str:
    single_line = re.sub(r"\s+", " ", text).strip()
    if len(single_line) <= max_len:
        return single_line
    return single_line[: max_len - 1].rstrip() + "…"


def _truncate_middle(text: str, max_len: int = MAX_SUBTEXT_LEN) -> str:
    single_line = re.sub(r"\s+", " ", text).strip()
    if len(single_line) <= max_len:
        return single_line
    head = (max_len - 1) // 2
    tail = max_len - 1 - head
    return f"{single_line[:head]}…{single_line[-tail:]}"


def _shorten_home(path: str) -> str:
    home = os.path.expanduser("~")
    if path == home:
        return "~"
    if path.startswith(home + os.sep):
        return "~" + path[len(home) :]
    return path


def _delete_submenu_item(script_path: str, section: str, key: str) -> dict[str, Any]:
    return {
        "text": "Delete",
        "click": [sys.executable, script_path, "--delete", section, key],
        "refresh": True,
    }


def _url_display(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    host = parts.netloc.removeprefix("www.")
    tail = (parts.path or "") + (f"?{parts.query}" if parts.query else "")
    title = _truncate(f"{host}{tail}" if tail else host, MAX_PREVIEW_LEN)
    return title, _truncate(url, MAX_SUBTEXT_LEN)


def build_menu(history: dict[str, Any], script_path: str) -> str:
    colors: dict[str, str] = history.get("colors") or {}
    datetimes: list[dict[str, str]] = history.get("datetimes") or []
    urls: list[str] = history.get("urls") or []
    paths: list[str] = history.get("paths") or []
    texts: list[str] = history.get("texts") or []

    sections: list[list[dict[str, Any]]] = []

    if colors:
        items: list[dict[str, Any]] = [{"text": "Colors", "sectionheader": True}]
        for color_str, hex_str in colors.items():
            hex_code = hex_str.removeprefix("#")[:6]
            rgb_str = format_rgb(hex_str)
            hsl_str = format_hsl(hex_str)
            subtext = rgb_str if color_str.lower() == hex_str.lower() else hex_str
            items.append(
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
                        {"text": "-"},
                        _delete_submenu_item(script_path, "colors", color_str),
                    ],
                }
            )
        sections.append(items)

    if datetimes:
        items = [{"text": "Date & Time", "sectionheader": True}]
        for dt_item in datetimes:
            raw = dt_item.get("raw", "")
            subtext, choices = format_datetime_choices(dt_item)
            submenus: list[dict[str, Any]] = [
                {"text": label, "subtext": _truncate(val, MAX_SUBTEXT_LEN), "copy": val}
                for label, val in choices
            ]
            submenus.append({"text": "-"})
            submenus.append(_delete_submenu_item(script_path, "datetimes", raw))
            items.append(
                {
                    "text": _truncate(raw, MAX_PREVIEW_LEN),
                    "subtext": _truncate(subtext, MAX_SUBTEXT_LEN),
                    "submenus": submenus,
                }
            )
        sections.append(items)

    if urls:
        items = [{"text": "URLs", "sectionheader": True}]
        for url in urls:
            title, subtext = _url_display(url)
            copy_sub = _truncate(url, MAX_SUBTEXT_LEN)
            copy_item: dict[str, Any] = {"text": "Copy URL", "subtext": copy_sub, "copy": url}
            if copy_sub != url:
                copy_item["tooltip"] = url
            items.append(
                {
                    "text": title,
                    "subtext": subtext,
                    "submenus": [
                        {"text": "Open", "click": ["/usr/bin/open", url]},
                        copy_item,
                        {"text": "-"},
                        _delete_submenu_item(script_path, "urls", url),
                    ],
                }
            )
        sections.append(items)

    if paths:
        items = [{"text": "Paths", "sectionheader": True}]
        for path in paths:
            short_full = _shorten_home(path)
            short = _truncate_middle(short_full, MAX_SUBTEXT_LEN)
            base = _truncate(os.path.basename(path.rstrip("/")) or path, MAX_PREVIEW_LEN)
            is_dir = os.path.isdir(path)
            finder_cmd = ["/usr/bin/open", path] if is_dir else ["/usr/bin/open", "-R", path]
            finder_label = "Open in Finder" if is_dir else "Reveal in Finder"
            copy_item = {"text": "Copy path", "subtext": short, "copy": path}
            if short != short_full:
                copy_item["tooltip"] = path
            items.append(
                {
                    "text": base,
                    "subtext": short,
                    "submenus": [
                        {"text": finder_label, "click": finder_cmd},
                        copy_item,
                        {"text": "-"},
                        _delete_submenu_item(script_path, "paths", path),
                    ],
                }
            )
        sections.append(items)

    if texts:
        items = [{"text": "Text", "sectionheader": True}]
        for txt in texts:
            preview = _truncate(txt, MAX_PREVIEW_LEN)
            copy_item = {"text": "Copy", "copy": txt}
            if preview != txt:
                copy_item["tooltip"] = txt
            items.append(
                {
                    "text": preview,
                    "submenus": [
                        copy_item,
                        {"text": "-"},
                        _delete_submenu_item(script_path, "texts", txt),
                    ],
                }
            )
        sections.append(items)

    menus: list[dict[str, Any]] = []
    for idx, section in enumerate(sections):
        if idx > 0:
            menus.append({"text": "-"})
        menus.extend(section)

    total = len(colors) + len(datetimes) + len(urls) + len(paths) + len(texts)
    if total == 0:
        menus = [{"text": "Clipboard history is empty"}]
    else:
        menus.append({"text": "-"})
        menus.append(
            {
                "text": "Clear all",
                "click": [sys.executable, script_path, "--clear"],
                "refresh": True,
            }
        )

    return json.dumps(
        {
            "text": "",
            "imagesymbol": "doc.on.clipboard",
            "tooltip": f"Clipboard: {total} item{'s' if total != 1 else ''}",
            "menus": menus,
        }
    )
