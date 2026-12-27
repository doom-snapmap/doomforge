"""Canonical identity rules for isolated Doomforge sound banks."""

from __future__ import annotations

import re

from mounts.sdk.doom2016.sound.fnv import fnv1_32


_BANK_STEM_RE = re.compile(r"^[a-z0-9_]+$")
_FILTERED_TOKENS = ("initial", "_snapmaps", "_sp")


def is_filtered_bank_stem(stem: str) -> bool:
    lowered = stem.casefold()
    return any(token in lowered for token in _FILTERED_TOKENS)


def validate_bank_stem(stem: str) -> str:
    if not isinstance(stem, str) or not _BANK_STEM_RE.fullmatch(stem):
        raise ValueError("sound bank_stem must match [a-z0-9_]+")
    if is_filtered_bank_stem(stem):
        raise ValueError("sound bank_stem contains an engine-filtered token")
    return stem


def default_bank_stem(owner: str) -> str:
    """Choose a readable, deterministic stem that avoids engine-filtered names."""

    candidate = f"doom_{owner}"
    if not is_filtered_bank_stem(candidate):
        return validate_bank_stem(candidate)

    compact = "doom" + owner.replace("_", "")
    if not is_filtered_bank_stem(compact):
        return validate_bank_stem(compact)

    return validate_bank_stem(f"dfb{fnv1_32(owner):08x}")
