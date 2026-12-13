#!/usr/bin/env python3
"""GenMoX general clipboard monitor (images, colors, dates, contacts, tracking, URLs, paths, text)."""

from __future__ import annotations

import os
import subprocess
import sys

from extractors import classify_clipboard
from history import (
    clear_all_history,
    clear_section,
    clipboard_hash,
    delete_item,
    load_history,
    merge_classified,
    merge_image,
    save_history,
)
from images import (
    capture_clipboard_image,
    clear_system_clipboard,
    copy_image_to_clipboard,
    save_image_to_desktop,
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
        new_cc = clear_system_clipboard()
        clear_all_history("", current_change_count=new_cc)
        return

    if "--clear-section" in sys.argv:
        idx = sys.argv.index("--clear-section")
        if idx + 1 < len(sys.argv):
            section = sys.argv[idx + 1]
            history = load_history()
            updated = clear_section(history, section)
            save_history(updated)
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

    if "--copy-image" in sys.argv:
        idx = sys.argv.index("--copy-image")
        if idx + 1 < len(sys.argv):
            new_cc = copy_image_to_clipboard(sys.argv[idx + 1])
            if new_cc is not None:
                history = load_history()
                history["last_pasteboard_change_count"] = new_cc
                save_history(history)
        return

    if "--save-image" in sys.argv:
        idx = sys.argv.index("--save-image")
        if idx + 1 < len(sys.argv):
            saved = save_image_to_desktop(sys.argv[idx + 1])
            if saved:
                subprocess.run(["/usr/bin/open", "-R", saved], check=False)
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
    else:
        img_entry, new_cc = capture_clipboard_image(history.get("last_pasteboard_change_count"))
        history, changed = merge_image(history, img_entry, new_cc)
        if changed:
            save_history(history)

    print(build_menu(history, script_path))


if __name__ == "__main__":
    main()
