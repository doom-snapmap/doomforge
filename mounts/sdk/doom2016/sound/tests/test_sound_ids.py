from __future__ import annotations

import pytest

from mounts.sdk.doom2016.sound.fnv import fnv1_32
from mounts.sdk.doom2016.sound.ids import IdCollision, NamespaceEntry, canonical_id, validate_namespace


def test_canonical_ids_are_stable_and_kind_namespaced():
    first = canonical_id("sound", "doom_tyrant", "media/footstep_left_01")

    assert first == canonical_id("sound", "doom_tyrant", "media/footstep_left_01")
    assert first != canonical_id("wem", "doom_tyrant", "media/footstep_left_01")
    assert first != canonical_id(
        "fx_custom", "doom_tyrant", "media/footstep_left_01"
    )
    assert first != canonical_id("sound", "doom_marauder", "media/footstep_left_01")


def test_explicit_salt_is_persisted_in_the_hash_input():
    plain = canonical_id("sound", "doom_tyrant", "source")
    salted = canonical_id("sound", "doom_tyrant", "source", explicit_salt="collision-1")

    assert salted != plain
    assert salted == fnv1_32("doom_tyrant::hirc::sound::source::salt::collision-1")


def test_unknown_kind_and_empty_identity_fail_closed():
    with pytest.raises(ValueError, match="unsupported id kind"):
        canonical_id("mystery", "doom_tyrant", "source")
    with pytest.raises(ValueError, match="bank_stem"):
        canonical_id("sound", "", "source")
    with pytest.raises(ValueError, match="source_key"):
        canonical_id("sound", "doom_tyrant", "")


def test_namespace_order_does_not_change_validation():
    entries = [
        NamespaceEntry("sound", "doom_tyrant::hirc::sound::a", 1),
        NamespaceEntry("action", "doom_tyrant::hirc::action::b", 2),
        NamespaceEntry("wem", "doom_tyrant::wem::c", 3),
    ]

    assert validate_namespace(entries) == validate_namespace(reversed(entries))


def test_distinct_keys_with_one_id_are_rejected_instead_of_incremented():
    entries = [
        NamespaceEntry("sound", "doom_tyrant::hirc::sound::a", 0x1234),
        NamespaceEntry("sound", "doom_tyrant::hirc::sound::b", 0x1234),
    ]

    with pytest.raises(IdCollision, match="0x00001234"):
        validate_namespace(entries)


def test_same_key_and_id_may_be_repeated_as_the_same_declaration():
    entry = NamespaceEntry("sound", "doom_tyrant::hirc::sound::a", 0x1234)

    assert validate_namespace([entry, entry]) == (entry,)
