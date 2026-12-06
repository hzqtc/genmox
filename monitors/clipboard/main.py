#!/usr/bin/env python3
"""GenMoX general clipboard monitor (colors, URLs, directories, and text)."""

from __future__ import annotations

import os
import subprocess
import sys

from extractors import classify_clipboard
from history import (
    clear_all_history,
    clipboard_hash,
    delete_item,
    load_history,
    merge_classified,
    save_history,
)
from render import build_menu

# Avoid running regexes over multi-megabyte clipboard buffers every second.
MAX_CLIPBOARD_CHARS = 8192


def get_clipboard_text() -> str:
    try:
        text = subprocess.check_output("pbpaste", text=True)
        return text[:MAX_CLIPBOARD_CHARS]
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def main() -> None:
    script_path = os.path.abspath(__file__)

    if "--clear" in sys.argv:
        current = get_clipboard_text()
        clear_all_history(clipboard_hash(current) if current else "")
        return

    if "--delete" in sys.argv:
        idx = sys.argv.index("--delete")
        if idx + 2 < len(sys.argv):
            section = sys.argv[idx + 1]
            key = sys.argv[idx + 2]
            history = load_history()
            updated = delete_item(history, section, key)
            save_history(updated)
        return

    history = load_history()
    text = get_clipboard_text()
    if text:
        clip_hash = clipboard_hash(text)
        if clip_hash != history.get("last_clipboard_hash"):
            classified = classify_clipboard(text)
            history, changed = merge_classified(history, classified, clip_hash)
            if changed:
                save_history(history)

    print(build_menu(history, script_path))


if __name__ == "__main__":
    main()
