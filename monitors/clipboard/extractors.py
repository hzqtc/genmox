"""Clipboard content extractors and normalizers for URLs, directories, and text."""

from __future__ import annotations

import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from colors import extract_colors

_URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.IGNORECASE)
_TRAILING_PUNCT = ".,;:!?)]}>'\""
_TRACKING_PARAMS = {
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "si",
    "ref",
    "ref_src",
    "ref_url",
}


def normalize_url(raw_url: str) -> str | None:
    """Trim trailing punctuation, lowercase scheme/host, and strip tracking query params."""
    cleaned = raw_url.strip()
    while cleaned and cleaned[-1] in _TRAILING_PUNCT:
        # Keep balanced closing paren (e.g. Wikipedia URLs like `Foo_(bar)`).
        if cleaned[-1] == ")" and cleaned.count("(") >= cleaned.count(")"):
            break
        cleaned = cleaned[:-1]

    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return None

    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    # Drop default ports
    if (scheme == "http" and netloc.endswith(":80")) or (
        scheme == "https" and netloc.endswith(":443")
    ):
        netloc = netloc.rsplit(":", 1)[0]

    # Drop common marketing/tracking query parameters
    query_items = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    query = urlencode(query_items, doseq=True)
    path = parts.path
    if path == "/":
        path = ""

    return urlunsplit((scheme, netloc, path, query, parts.fragment))


def extract_urls(text: str) -> list[str]:
    """Extract and deduplicate normalized HTTP/HTTPS URLs from clipboard text."""
    seen: set[str] = set()
    urls: list[str] = []
    for match in _URL_RE.finditer(text):
        norm = normalize_url(match.group(0))
        if norm and norm not in seen:
            seen.add(norm)
            urls.append(norm)
    return urls


_DIR_TOKEN_RE = re.compile(
    r"(?:^|(?<=[\s\"'`(\[=]))((?:~|file://)?/[^\s\"'`<>()\[\]]+|~(?:/[^\s\"'`<>()\[\]]*)?)"
)


_LINE_SUFFIX_RE = re.compile(r"(?::\d+(?:-\d+)?(?::\d+)?|#L\d+(?:-L?\d+)?)$", re.IGNORECASE)


def normalize_directory(raw_text: str) -> str | None:
    """Resolve an existing local directory path (or an existing file's parent directory)."""
    stripped = raw_text.strip()
    if not stripped or "\n" in stripped or "\r" in stripped:
        return None

    # Strip surrounding quotes or file:// prefix if copied from terminal/Finder
    if (stripped.startswith('"') and stripped.endswith('"')) or (
        stripped.startswith("'") and stripped.endswith("'")
    ):
        stripped = stripped[1:-1].strip()
    if stripped.startswith("file://"):
        stripped = stripped[len("file://") :]

    # Strip editor/terminal line-number suffixes like `:47-53` or `#L10-L20`
    stripped = _LINE_SUFFIX_RE.sub("", stripped)

    if not (stripped.startswith("/") or stripped.startswith("~")):
        return None

    expanded = os.path.normpath(os.path.expanduser(stripped))
    if expanded == "/":
        return None
    if os.path.isdir(expanded):
        return expanded
    if os.path.isfile(expanded):
        parent = os.path.dirname(expanded)
        return parent if parent and parent != "/" else None
    return None


def extract_directories(text: str) -> list[str]:
    """Extract and deduplicate normalized existing local directory paths from text."""
    whole = normalize_directory(text)
    if whole:
        return [whole]

    # Mask URLs so URL path segments aren't mistaken for local directories
    scrubbed = _URL_RE.sub(" ", text)
    seen: set[str] = set()
    dirs: list[str] = []
    for match in _DIR_TOKEN_RE.finditer(scrubbed):
        candidate = match.group(1).rstrip(_TRAILING_PUNCT)
        norm = normalize_directory(candidate)
        if norm and norm not in seen:
            seen.add(norm)
            dirs.append(norm)
    return dirs


def classify_clipboard(text: str) -> dict[str, object]:
    """Classify clipboard text into colors, urls, directories, and/or general text."""
    stripped = text.strip()
    if not stripped:
        return {"colors": {}, "urls": [], "directories": [], "text": None}

    colors = extract_colors(stripped)
    urls = extract_urls(stripped)
    directories = extract_directories(stripped)

    # Only add to the general `text` section if the clipboard isn't solely a
    # single color token, a single URL, or a single directory path.
    is_only_directory = len(directories) == 1 and normalize_directory(stripped) == directories[0]
    is_only_url = len(urls) == 1 and normalize_url(stripped) == urls[0]
    is_only_color = len(colors) == 1 and next(iter(colors.keys())).strip() == stripped

    other_text = None if (is_only_directory or is_only_url or is_only_color) else stripped
    return {
        "colors": colors,
        "urls": urls,
        "directories": directories,
        "text": other_text,
    }
