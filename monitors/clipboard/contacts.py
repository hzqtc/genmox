"""Email and phone number extraction and formatting for the clipboard monitor."""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(
    r"(?<![\w.%+-])([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24})(?![\w.-])"
)

# Require phone formatting (parens, separators, or +country code) to avoid matching
# arbitrary numbers, dates, timestamps, or tracking numbers.
_US_PHONE_RE = re.compile(
    r"(?<![\w+])"
    r"(?:(?:\+?1[-.\s])?(?:\(\d{3}\)\s*\d{3}[-.\s]\d{4}|\d{3}[-.\s]\d{3}[-.\s]\d{4}))"
    r"(?![\w-])"
)
_INTL_PHONE_RE = re.compile(
    r"(?<![\w+])"
    r"(\+[1-9]\d{0,2}(?:[-.\s]?\(?\d{1,4}\)?){2,5})"
    r"(?![\w-])"
)
_DATE_LIKE_RE = re.compile(r"^\d{4}[-./]\d{2}[-./]\d{2}$|^\d{2}[-./]\d{2}[-./]\d{4}$")


def normalize_email(raw: str) -> str | None:
    stripped = raw.strip().strip("<>\"'().,;:")
    if not stripped or " " in stripped or "@" not in stripped:
        return None
    m = _EMAIL_RE.fullmatch(stripped)
    if not m:
        return None
    local, domain = m.group(1).rsplit("@", 1)
    if ".." in local or ".." in domain:
        return None
    return f"{local}@{domain.lower()}"


def normalize_phone(raw: str) -> dict[str, str] | None:
    """Normalize a formatted phone number into display + E.164 + digits metadata."""
    stripped = raw.strip()
    if not stripped or _DATE_LIKE_RE.match(stripped):
        return None

    has_plus = stripped.startswith("+")
    digits = re.sub(r"\D", "", stripped)
    if len(digits) < 8 or len(digits) > 15:
        return None

    # US/NANP 10-digit or +1/1 11-digit
    if (not has_plus and len(digits) == 10) or (len(digits) == 11 and digits.startswith("1")):
        ten = digits[-10:]
        # Basic NANP area/exchange sanity check (first digit of area & exchange is 2-9)
        if ten[0] in "01" or ten[3] in "01":
            return None
        display = f"({ten[:3]}) {ten[3:6]}-{ten[6:]}"
        e164 = f"+1{ten}"
        return {
            "kind": "phone",
            "value": e164,
            "display": display,
            "digits": ten,
            "raw": stripped,
        }

    if has_plus:
        e164 = f"+{digits}"
        display = re.sub(r"\s+", " ", stripped)
        return {
            "kind": "phone",
            "value": e164,
            "display": display,
            "digits": digits,
            "raw": stripped,
        }

    return None


def extract_contacts(text: str) -> list[dict[str, str]]:
    """Extract deduplicated email addresses and phone numbers from text."""
    results: list[dict[str, str]] = []
    seen: set[str] = set()

    for match in _EMAIL_RE.finditer(text):
        email = normalize_email(match.group(1))
        if email and email.lower() not in seen:
            seen.add(email.lower())
            results.append(
                {
                    "kind": "email",
                    "value": email,
                    "display": email,
                    "raw": match.group(1),
                }
            )

    for pattern in (_US_PHONE_RE, _INTL_PHONE_RE):
        for match in pattern.finditer(text):
            phone = normalize_phone(match.group(0))
            if phone and phone["value"] not in seen:
                seen.add(phone["value"])
                results.append(phone)

    return results
