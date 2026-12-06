"""Persistent multi-section clipboard history with per-section caps and deletion."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from typing import Any

HISTORY_FILE = ".clip-color-history"
MAX_PER_SECTION = 6


def _history_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), HISTORY_FILE)


def empty_history() -> dict[str, Any]:
    return {
        "colors": {},
        "urls": [],
        "directories": [],
        "texts": [],
        "last_clipboard_hash": "",
    }


def clipboard_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:16]


def load_history(path: str | None = None) -> dict[str, Any]:
    history_file = path or _history_path()
    if not os.path.exists(history_file):
        return empty_history()

    try:
        with open(history_file, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        if not raw:
            return empty_history()
        data = json.loads(raw)
        if not isinstance(data, dict):
            return empty_history()

        # Migrate legacy flat `{color_str: hex_str}` history format
        if "colors" not in data and "urls" not in data:
            colors = {
                str(k): str(v)
                for k, v in list(data.items())[:MAX_PER_SECTION]
                if isinstance(v, str) and v.startswith("#")
            }
            migrated = empty_history()
            migrated["colors"] = colors
            return migrated

        return {
            "colors": {
                str(k): str(v)
                for k, v in list((data.get("colors") or {}).items())[:MAX_PER_SECTION]
            },
            "urls": [str(u) for u in (data.get("urls") or [])[:MAX_PER_SECTION]],
            "directories": [
                str(d) for d in (data.get("directories") or [])[:MAX_PER_SECTION]
            ],
            "texts": [str(t) for t in (data.get("texts") or [])[:MAX_PER_SECTION]],
            "last_clipboard_hash": str(data.get("last_clipboard_hash") or ""),
        }
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error reading history file: {exc}", file=sys.stderr)
        return empty_history()


def save_history(history: dict[str, Any], path: str | None = None) -> None:
    history_file = path or _history_path()
    with open(history_file, "w", encoding="utf-8") as f:
        json.dump(history, f)


def _prepend_unique(items: list[str], new_items: list[str], limit: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in new_items + items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
        if len(result) >= limit:
            break
    return result


def merge_classified(
    history: dict[str, Any],
    classified: dict[str, Any],
    clip_hash: str,
) -> tuple[dict[str, Any], bool]:
    """Merge newly classified clipboard data into history; returns `(new_history, changed)`."""
    if not clip_hash or clip_hash == history.get("last_clipboard_hash"):
        return history, False

    new_colors: dict[str, str] = {}
    for k, v in (classified.get("colors") or {}).items():
        if len(new_colors) >= MAX_PER_SECTION:
            break
        new_colors[k] = v
    for k, v in (history.get("colors") or {}).items():
        if len(new_colors) >= MAX_PER_SECTION:
            break
        new_colors.setdefault(k, v)

    new_urls = _prepend_unique(
        list(history.get("urls") or []),
        list(classified.get("urls") or []),
        MAX_PER_SECTION,
    )

    dir_item = classified.get("directory")
    new_dirs = _prepend_unique(
        list(history.get("directories") or []),
        [dir_item] if isinstance(dir_item, str) else [],
        MAX_PER_SECTION,
    )

    text_item = classified.get("text")
    new_texts = _prepend_unique(
        list(history.get("texts") or []),
        [text_item] if isinstance(text_item, str) else [],
        MAX_PER_SECTION,
    )

    updated = {
        "colors": new_colors,
        "urls": new_urls,
        "directories": new_dirs,
        "texts": new_texts,
        "last_clipboard_hash": clip_hash,
    }
    return updated, updated != history


def delete_item(
    history: dict[str, Any],
    section: str,
    key: str,
) -> dict[str, Any]:
    """Remove a single entry from `section` (`colors`, `urls`, `directories`, or `texts`)."""
    updated = {
        "colors": dict(history.get("colors") or {}),
        "urls": list(history.get("urls") or []),
        "directories": list(history.get("directories") or []),
        "texts": list(history.get("texts") or []),
        "last_clipboard_hash": str(history.get("last_clipboard_hash") or ""),
    }
    if section == "colors":
        updated["colors"].pop(key, None)
    elif section in ("urls", "directories", "texts"):
        updated[section] = [item for item in updated[section] if item != key]
    return updated


def clear_all_history(current_clip_hash: str = "", path: str | None = None) -> None:
    """Clear all sections while preserving `last_clipboard_hash` so current clipboard isn't re-added."""
    cleared = empty_history()
    cleared["last_clipboard_hash"] = current_clip_hash
    save_history(cleared, path=path)
