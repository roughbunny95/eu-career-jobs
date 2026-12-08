"""Small helpers: HTML to text, contact scrubbing, date normalisation."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

_TAG_BREAK = re.compile(r"<\s*(br|/p|/div|/li|/h[1-6]|/tr)\s*/?>", re.I)
_TAG_LI = re.compile(r"<\s*li[^>]*>", re.I)
_TAG = re.compile(r"<[^>]+>")
_SPACES = re.compile(r"[ \t ]+")
_NEWLINES = re.compile(r"\n\s*\n+")

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Phone numbers: a + or digit, then 7+ digits possibly separated by spaces, dots, dashes or brackets.
_PHONE = re.compile(r"(?<![\w/])(?:\+|00)?\d[\d\s().-]{7,}\d(?![\w/])")


def html_to_text(value: str | None) -> str | None:
    """Turn an HTML fragment into readable plain text."""
    if not value:
        return None
    text = html.unescape(value)
    # Some feeds (Greenhouse content=true) double-escape their HTML.
    if "&lt;" in text or "&gt;" in text:
        text = html.unescape(text)
    text = _TAG_LI.sub("\n- ", text)
    text = _TAG_BREAK.sub("\n", text)
    text = _TAG.sub("", text)
    text = _SPACES.sub(" ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    text = _NEWLINES.sub("\n\n", text).strip()
    return text or None


def scrub_contacts(value: str | None) -> str | None:
    """Remove e-mail addresses and phone numbers, so no personal contact data is stored."""
    if not value:
        return value
    value = _EMAIL.sub("[email removed]", value)
    value = _PHONE.sub(_phone_or_keep, value)
    return value


def _phone_or_keep(match: re.Match[str]) -> str:
    raw = match.group(0)
    digits = re.sub(r"\D", "", raw)
    stripped = raw.strip()
    # Years, ranges (2024-2026, 48000 - 58000) and long plain figures are not phone numbers.
    if len(digits) < 9 or len(digits) > 15:
        return raw
    if re.fullmatch(r"\d[\d.,]*\s*[-–]\s*\d[\d.,]*", stripped):
        return raw
    if not stripped.startswith(("+", "00", "(")) and not re.search(r"\d[\s.-]\d", stripped):
        return raw
    return "[phone removed]"


def to_iso(value: object) -> str | None:
    """Normalise dates (ISO strings, RFC 822 strings, epoch milliseconds) to ISO 8601 UTC."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            seconds = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        text = str(value).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return text + "T00:00:00Z"
        if re.match(r"\d{4}-\d{2}-\d{2}T", text):
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        else:
            dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except (ValueError, TypeError, OverflowError):
        return None


def clean(value: object) -> str | None:
    """Strip a value to a non-empty string or None."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None
