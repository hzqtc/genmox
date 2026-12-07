"""macOS NSPasteboard image capture, caching, re-copying, and cleanup."""

from __future__ import annotations

import datetime
import hashlib
import os
import shutil
import subprocess
import tempfile
from typing import Any

IMAGES_DIR_NAME = ".clipboard-images"

_CAPTURE_JXA = r"""
ObjC.import("AppKit");
function run(argv) {
  var lastChange = parseInt(argv[0], 10);
  var outPath = argv[1];
  var pb = $.NSPasteboard.generalPasteboard;
  var cc = pb.changeCount;
  if (!isNaN(lastChange) && cc === lastChange) {
    return "UNCHANGED " + cc;
  }
  var pngData = pb.dataForType("public.png");
  if (!pngData || pngData.isNil()) {
    var tiffData = pb.dataForType("public.tiff");
    if (tiffData && !tiffData.isNil()) {
      var rep = $.NSBitmapImageRep.imageRepWithData(tiffData);
      if (rep && !rep.isNil()) {
        pngData = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $({}));
      }
    }
  }
  if (!pngData || pngData.isNil() || pngData.length === 0) {
    return "NONE " + cc;
  }
  var ok = pngData.writeToFileAtomically(outPath, true);
  if (!ok) {
    return "NONE " + cc;
  }
  var repOut = $.NSBitmapImageRep.imageRepWithData(pngData);
  var w = repOut && !repOut.isNil() ? repOut.pixelsWide : 0;
  var h = repOut && !repOut.isNil() ? repOut.pixelsHigh : 0;
  return "IMAGE " + cc + " " + w + " " + h;
}
"""

_COPY_IMAGE_JXA = r"""
ObjC.import("AppKit");
function run(argv) {
  var filePath = argv[0];
  var img = $.NSImage.alloc.initWithContentsOfFile(filePath);
  if (!img || img.isNil()) {
    return "ERR";
  }
  var pb = $.NSPasteboard.generalPasteboard;
  pb.clearContents;
  pb.writeObjects($([img]));
  return String(pb.changeCount);
}
"""

_CLEAR_CLIPBOARD_JXA = r"""
ObjC.import("AppKit");
var pb = $.NSPasteboard.generalPasteboard;
pb.clearContents;
String(pb.changeCount);
"""


def images_dir(base_dir: str | None = None) -> str:
    root = base_dir or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(root, IMAGES_DIR_NAME)


def capture_clipboard_image(
    last_change_count: int | None,
    cache_dir: str | None = None,
) -> tuple[dict[str, Any] | None, int | None]:
    """Check NSPasteboard for a new image; save PNG to cache_dir and return `(entry, change_count)`."""
    target_dir = cache_dir or images_dir()
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp-", suffix=".png", dir=target_dir)
    os.close(fd)

    try:
        arg_cc = "" if last_change_count is None else str(last_change_count)
        out = subprocess.check_output(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", _CAPTURE_JXA, arg_cc, tmp_path],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        _safe_remove(tmp_path)
        return None, last_change_count

    parts = out.split()
    if not parts:
        _safe_remove(tmp_path)
        return None, last_change_count

    status = parts[0]
    new_cc = int(parts[1]) if len(parts) >= 2 and parts[1].lstrip("-").isdigit() else last_change_count

    if status != "IMAGE" or not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
        _safe_remove(tmp_path)
        return None, new_cc

    width = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 0
    height = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else 0

    try:
        with open(tmp_path, "rb") as f:
            raw_bytes = f.read()
        img_id = hashlib.sha256(raw_bytes).hexdigest()[:16]
        final_path = os.path.join(target_dir, f"{img_id}.png")
        os.replace(tmp_path, final_path)
        entry = {
            "id": img_id,
            "path": final_path,
            "width": width,
            "height": height,
            "size": len(raw_bytes),
            "created": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        }
        return entry, new_cc
    except OSError:
        _safe_remove(tmp_path)
        return None, new_cc


def copy_image_to_clipboard(image_path: str) -> int | None:
    """Write a cached PNG image back to NSPasteboard; returns the new pasteboard changeCount."""
    if not os.path.exists(image_path):
        return None
    try:
        out = subprocess.check_output(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", _COPY_IMAGE_JXA, image_path],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return int(out) if out.lstrip("-").isdigit() else None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def clear_system_clipboard() -> int | None:
    """Clear all contents from the macOS system clipboard; returns the new changeCount."""
    try:
        out = subprocess.check_output(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", _CLEAR_CLIPBOARD_JXA],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return int(out) if out.lstrip("-").isdigit() else None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def save_image_to_desktop(image_path: str, desktop_dir: str | None = None) -> str | None:
    """Copy a cached image to ~/Desktop with a timestamped filename and return the new path."""
    if not os.path.exists(image_path):
        return None
    dest_dir = desktop_dir or os.path.expanduser("~/Desktop")
    os.makedirs(dest_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d at %H.%M.%S")
    dest = os.path.join(dest_dir, f"Clipboard {stamp}.png")
    counter = 2
    while os.path.exists(dest):
        dest = os.path.join(dest_dir, f"Clipboard {stamp} ({counter}).png")
        counter += 1
    shutil.copy2(image_path, dest)
    return dest


def format_image_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def prune_unused_images(keep_ids: set[str], cache_dir: str | None = None) -> None:
    """Delete cached PNG files in cache_dir that are no longer referenced in history."""
    target_dir = cache_dir or images_dir()
    if not os.path.isdir(target_dir):
        return
    try:
        for name in os.listdir(target_dir):
            if not name.endswith(".png"):
                continue
            stem = name[:-4]
            if stem not in keep_ids:
                _safe_remove(os.path.join(target_dir, name))
    except OSError:
        pass


def _safe_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
