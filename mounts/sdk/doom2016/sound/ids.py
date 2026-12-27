"""Deterministic Doomforge Wwise identity derivation and collision checks."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable

from mounts.sdk.doom2016.sound.fnv import fnv1_32


_KIND_NAMESPACE = {
    "action": "hirc::action",
    "sound": "hirc::sound",
    "container": "hirc::container",
    "attenuation": "hirc::attenuation",
    "fx_custom": "hirc::fx_custom",
    "envelope": "hirc::envelope",
    "wem": "wem",
}


class IdCollision(ValueError):
    pass


@dataclasses.dataclass(frozen=True, order=True)
class NamespaceEntry:
    kind: str
    canonical_key: str
    object_id: int

    def __post_init__(self):
        if not self.kind:
            raise ValueError("namespace kind is required")
        if not self.canonical_key:
            raise ValueError("namespace canonical_key is required")
        if not 0 < self.object_id <= 0xFFFFFFFF:
            raise ValueError("namespace object_id must be a nonzero uint32")


def canonical_key(
    kind: str,
    bank_stem: str,
    source_key: str,
    explicit_salt: str | None = None,
) -> str:
    try:
        namespace = _KIND_NAMESPACE[kind]
    except KeyError as exc:
        raise ValueError(f"unsupported id kind: {kind!r}") from exc
    if not bank_stem:
        raise ValueError("bank_stem is required")
    if not source_key:
        raise ValueError("source_key is required")
    if explicit_salt is not None and not explicit_salt:
        raise ValueError("explicit_salt cannot be empty")
    value = f"{bank_stem}::{namespace}::{source_key}"
    if explicit_salt is not None:
        value += f"::salt::{explicit_salt}"
    return value


def canonical_id(
    kind: str,
    bank_stem: str,
    source_key: str,
    explicit_salt: str | None = None,
) -> int:
    return fnv1_32(canonical_key(kind, bank_stem, source_key, explicit_salt))


def validate_namespace(entries: Iterable[NamespaceEntry]) -> tuple[NamespaceEntry, ...]:
    by_id: dict[int, NamespaceEntry] = {}
    by_key: dict[tuple[str, str], NamespaceEntry] = {}
    for entry in entries:
        prior_id = by_id.get(entry.object_id)
        if prior_id is not None and prior_id != entry:
            raise IdCollision(
                f"ID 0x{entry.object_id:08x} belongs to both "
                f"{prior_id.canonical_key!r} and {entry.canonical_key!r}"
            )
        key = (entry.kind, entry.canonical_key)
        prior_key = by_key.get(key)
        if prior_key is not None and prior_key.object_id != entry.object_id:
            raise IdCollision(
                f"canonical key {entry.canonical_key!r} has IDs "
                f"0x{prior_key.object_id:08x} and 0x{entry.object_id:08x}"
            )
        by_id[entry.object_id] = entry
        by_key[key] = entry
    return tuple(sorted(by_key.values(), key=lambda item: (item.object_id, item.kind, item.canonical_key)))
