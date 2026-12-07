"""Clipboard content extractors and normalizers for URLs, directories, and text."""

from __future__ import annotations

import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from colors import extract_colors
from contacts import extract_contacts, normalize_email, normalize_phone
from dates import extract_datetimes
from tracking import extract_tracking_numbers, match_standalone_tracking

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


def normalize_path(raw_text: str) -> str | None:
    """If `raw_text` is an existing local file or directory path, return its normalized path."""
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
    if os.path.exists(expanded):
        return expanded
    return None


def extract_paths(text: str) -> list[str]:
    """Extract and deduplicate normalized existing local file/directory paths from text."""
    whole = normalize_path(text)
    if whole:
        return [whole]

    # Mask URLs so URL path segments aren't mistaken for local paths
    scrubbed = _URL_RE.sub(" ", text)
    seen: set[str] = set()
    paths: list[str] = []
    for match in _DIR_TOKEN_RE.finditer(scrubbed):
        candidate = match.group(1).rstrip(_TRAILING_PUNCT)
        norm = normalize_path(candidate)
        if norm and norm not in seen:
            seen.add(norm)
            paths.append(norm)
    return paths


def classify_clipboard(text: str) -> dict[str, object]:
    """Classify clipboard text into colors, datetimes, contacts, tracking, urls, paths, and/or text."""
    stripped = text.strip()
    if not stripped:
        return {
            "colors": {},
            "datetimes": [],
            "contacts": [],
            "tracking": [],
            "urls": [],
            "paths": [],
            "text": None,
        }

    colors = extract_colors(stripped)
    urls = extract_urls(stripped)
    paths = extract_paths(stripped)
    # Scrub URLs before scanning for dates/times, contacts, and tracking numbers so URL segments don't falsely match.
    scrubbed = _URL_RE.sub(" ", stripped)
    datetimes = extract_datetimes(scrubbed)
    contacts = extract_contacts(scrubbed)
    tracking = extract_tracking_numbers(scrubbed)

    # Do not add to the general `text` section when the entire clipboard is a
    # single structured item (color, date/time, contact, tracking number, URL, or local path).
    is_only_path = len(paths) == 1 and normalize_path(stripped) == paths[0]
    is_only_url = len(urls) == 1 and normalize_url(stripped) == urls[0]
    is_only_color = len(colors) == 1 and next(iter(colors.keys())).strip() == stripped
    is_only_datetime = len(datetimes) == 1 and datetimes[0]["raw"].strip() == stripped
    is_only_contact = len(contacts) == 1 and (
        (contacts[0]["kind"] == "email" and normalize_email(stripped) == contacts[0]["value"])
        or (
            contacts[0]["kind"] == "phone"
            and (p := normalize_phone(stripped)) is not None
            and p["value"] == contacts[0]["value"]
        )
    )
    is_only_tracking = len(tracking) == 1 and match_standalone_tracking(stripped) is not None

    other_text = (
        None
        if (
            is_only_path
            or is_only_url
            or is_only_color
            or is_only_datetime
            or is_only_contact
            or is_only_tracking
        )
        else stripped
    )
    return {
        "colors": colors,
        "datetimes": datetimes,
        "contacts": contacts,
        "tracking": tracking,
        "urls": urls,
        "paths": paths,
        "text": other_text,
    }
