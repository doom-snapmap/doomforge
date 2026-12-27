"""Canonical Doomforge audio-event identity grammar."""

from __future__ import annotations

import re


EVENT_IDENTITY_RE = re.compile(r"^[a-z0-9_]+(?:/[a-z0-9_]+)*$")
MAX_EVENT_IDENTITY_BYTES = 256


def canonical_event_identity(value: object) -> str | None:
    """Return the canonical lowercase identity, or ``None`` if invalid."""

    if (
        not isinstance(value, str)
        or not value
        or "\x00" in value
        or value != value.strip()
    ):
        return None
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    if len(encoded) > MAX_EVENT_IDENTITY_BYTES:
        return None
    canonical = value.casefold()
    if EVENT_IDENTITY_RE.fullmatch(canonical) is None:
        return None
    return canonical


__all__ = [
    "EVENT_IDENTITY_RE",
    "MAX_EVENT_IDENTITY_BYTES",
    "canonical_event_identity",
]
