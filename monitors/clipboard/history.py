"""Persistent multi-section clipboard history with per-section caps and deletion."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from typing import Any

from images import prune_unused_images

HISTORY_FILE = ".clipboard-history"
MAX_PER_SECTION = 6


def _history_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), HISTORY_FILE)


def empty_history() -> dict[str, Any]:
    return {
        "images": [],
        "colors": {},
        "datetimes": [],
        "contacts": [],
        "tracking": [],
        "urls": [],
        "paths": [],
        "texts": [],
        "last_clipboard_hash": "",
        "last_pasteboard_change_count": None,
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

        raw_paths = data.get("paths") if "paths" in data else data.get("directories")
        raw_dts = data.get("datetimes") or []
        datetimes = [
            {"raw": str(d["raw"]), "kind": str(d["kind"]), "value": str(d["value"])}
            for d in raw_dts[:MAX_PER_SECTION]
            if isinstance(d, dict) and d.get("raw") and d.get("kind") and d.get("value")
        ]
        raw_contacts = data.get("contacts") or []
        contacts = [
            {
                "kind": str(c["kind"]),
                "value": str(c["value"]),
                "display": str(c.get("display") or c["value"]),
                **({"digits": str(c["digits"])} if c.get("digits") else {}),
            }
            for c in raw_contacts[:MAX_PER_SECTION]
            if isinstance(c, dict) and c.get("kind") in ("email", "phone") and c.get("value")
        ]
        raw_tracking = data.get("tracking") or []
        tracking = [
            {"number": str(t["number"]), "carrier": str(t["carrier"])}
            for t in raw_tracking[:MAX_PER_SECTION]
            if isinstance(t, dict) and t.get("number") and t.get("carrier")
        ]
        raw_images = data.get("images") or []
        images = [
            {
                "id": str(img["id"]),
                "path": str(img["path"]),
                "width": int(img.get("width") or 0),
                "height": int(img.get("height") or 0),
                "size": int(img.get("size") or 0),
                "created": str(img.get("created") or ""),
            }
            for img in raw_images[:MAX_PER_SECTION]
            if isinstance(img, dict) and img.get("id") and img.get("path")
        ]
        raw_cc = data.get("last_pasteboard_change_count")
        last_cc = int(raw_cc) if isinstance(raw_cc, int) else None

        return {
            "images": images,
            "colors": {
                str(k): str(v)
                for k, v in list((data.get("colors") or {}).items())[:MAX_PER_SECTION]
            },
            "datetimes": datetimes,
            "contacts": contacts,
            "tracking": tracking,
            "urls": [str(u) for u in (data.get("urls") or [])[:MAX_PER_SECTION]],
            "paths": [str(p) for p in (raw_paths or [])[:MAX_PER_SECTION]],
            "texts": [str(t) for t in (data.get("texts") or [])[:MAX_PER_SECTION]],
            "last_clipboard_hash": str(data.get("last_clipboard_hash") or ""),
            "last_pasteboard_change_count": last_cc,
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


def _prepend_unique_dicts(
    items: list[dict[str, Any]],
    new_items: list[dict[str, Any]],
    limit: int,
    key_field: str = "raw",
    case_insensitive: bool = False,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in new_items + items:
        raw_key = str(item.get(key_field, ""))
        key = raw_key.lower() if case_insensitive else raw_key
        if key and key not in seen:
            seen.add(key)
            result.append(item)
        if len(result) >= limit:
            break
    return result


def merge_classified(
    history: dict[str, Any],
    classified: dict[str, Any],
    clip_hash: str,
) -> tuple[dict[str, Any], bool]:
    """Merge newly classified clipboard text into history; returns `(new_history, changed)`."""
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

    new_datetimes = _prepend_unique_dicts(
        list(history.get("datetimes") or []),
        list(classified.get("datetimes") or []),
        MAX_PER_SECTION,
        key_field="raw",
    )

    new_contacts = _prepend_unique_dicts(
        list(history.get("contacts") or []),
        list(classified.get("contacts") or []),
        MAX_PER_SECTION,
        key_field="value",
        case_insensitive=True,
    )

    new_tracking = _prepend_unique_dicts(
        list(history.get("tracking") or []),
        list(classified.get("tracking") or []),
        MAX_PER_SECTION,
        key_field="number",
        case_insensitive=True,
    )

    new_urls = _prepend_unique(
        list(history.get("urls") or []),
        list(classified.get("urls") or []),
        MAX_PER_SECTION,
    )

    new_paths = _prepend_unique(
        list(history.get("paths") or []),
        list(classified.get("paths") or []),
        MAX_PER_SECTION,
    )

    text_item = classified.get("text")
    new_texts = _prepend_unique(
        list(history.get("texts") or []),
        [text_item] if isinstance(text_item, str) else [],
        MAX_PER_SECTION,
    )

    updated = {
        "images": list(history.get("images") or []),
        "colors": new_colors,
        "datetimes": new_datetimes,
        "contacts": new_contacts,
        "tracking": new_tracking,
        "urls": new_urls,
        "paths": new_paths,
        "texts": new_texts,
        "last_clipboard_hash": clip_hash,
        "last_pasteboard_change_count": history.get("last_pasteboard_change_count"),
    }
    return updated, updated != history


def merge_image(
    history: dict[str, Any],
    image_entry: dict[str, Any] | None,
    change_count: int | None,
    cache_dir: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Merge a newly captured clipboard image and update `last_pasteboard_change_count`."""
    existing_images = list(history.get("images") or [])
    new_images = (
        _prepend_unique_dicts(existing_images, [image_entry], MAX_PER_SECTION, key_field="id")
        if image_entry
        else existing_images
    )

    updated = {
        **history,
        "images": new_images,
        "last_pasteboard_change_count": change_count,
    }
    if image_entry:
        prune_unused_images({str(img["id"]) for img in new_images}, cache_dir=cache_dir)
    return updated, updated != history


def delete_item(
    history: dict[str, Any],
    section: str,
    key: str,
    cache_dir: str | None = None,
) -> dict[str, Any]:
    """Remove a single entry from `section`."""
    updated = {
        "images": list(history.get("images") or []),
        "colors": dict(history.get("colors") or {}),
        "datetimes": list(history.get("datetimes") or []),
        "contacts": list(history.get("contacts") or []),
        "tracking": list(history.get("tracking") or []),
        "urls": list(history.get("urls") or []),
        "paths": list(history.get("paths") or []),
        "texts": list(history.get("texts") or []),
        "last_clipboard_hash": str(history.get("last_clipboard_hash") or ""),
        "last_pasteboard_change_count": history.get("last_pasteboard_change_count"),
    }
    if section == "images":
        updated["images"] = [img for img in updated["images"] if img.get("id") != key]
        prune_unused_images({str(img["id"]) for img in updated["images"]}, cache_dir=cache_dir)
    elif section == "colors":
        updated["colors"].pop(key, None)
    elif section == "datetimes":
        updated["datetimes"] = [d for d in updated["datetimes"] if d.get("raw") != key]
    elif section == "contacts":
        updated["contacts"] = [c for c in updated["contacts"] if c.get("value") != key]
    elif section == "tracking":
        updated["tracking"] = [t for t in updated["tracking"] if t.get("number") != key]
    elif section in ("urls", "paths", "texts"):
        updated[section] = [item for item in updated[section] if item != key]
    return updated


def clear_section(
    history: dict[str, Any],
    section: str,
    cache_dir: str | None = None,
) -> dict[str, Any]:
    """Remove all entries from `section` and prune any associated cache files."""
    updated = {
        "images": list(history.get("images") or []),
        "colors": dict(history.get("colors") or {}),
        "datetimes": list(history.get("datetimes") or []),
        "contacts": list(history.get("contacts") or []),
        "tracking": list(history.get("tracking") or []),
        "urls": list(history.get("urls") or []),
        "paths": list(history.get("paths") or []),
        "texts": list(history.get("texts") or []),
        "last_clipboard_hash": str(history.get("last_clipboard_hash") or ""),
        "last_pasteboard_change_count": history.get("last_pasteboard_change_count"),
    }
    if section == "images":
        updated["images"] = []
        prune_unused_images(set(), cache_dir=cache_dir)
    elif section == "colors":
        updated["colors"] = {}
    elif section in ("datetimes", "contacts", "tracking", "urls", "paths", "texts"):
        updated[section] = []
    return updated


def clear_all_history(
    current_clip_hash: str = "",
    current_change_count: int | None = None,
    path: str | None = None,
    cache_dir: str | None = None,
) -> None:
    """Clear all sections while preserving clipboard markers so current clipboard isn't re-added."""
    cleared = empty_history()
    cleared["last_clipboard_hash"] = current_clip_hash
    cleared["last_pasteboard_change_count"] = current_change_count
    prune_unused_images(set(), cache_dir=cache_dir)
    save_history(cleared, path=path)
