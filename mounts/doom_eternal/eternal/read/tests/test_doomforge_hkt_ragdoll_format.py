"""Corpus contract for the DOOM Eternal havokragdoll (.hkt) container.

DELIVERABLE NOTE: delivered in the drafter workspace because ``tests/`` is
outside this drafter's write scope.  The manager moves it to
``tests/test_doomforge_hkt_ragdoll_format.py`` unchanged.

Every figure asserted here is derived from the WHOLE 79-file ragdoll corpus in
``gameresources.resources``, never from the two demons we happen to own.  No
game bytes are committed: the corpus tests resolve ``$ETERNAL_INSTALL`` and
SKIP (never fail) when the game content is absent, matching the convention in
``test_doomforge_bmodel_codec.py``.

The container is NOT a Havok tagfile or packfile -- there is no ``TAG0`` and no
``0xCAB00D1E`` magic and no type registry.  It is an id-authored flat record
stream; ``test_container_is_not_a_havok_tagfile_or_packfile`` pins that.
"""

from __future__ import annotations

import collections
import math
import os
import struct

import pytest

from mounts.doom_eternal.eternal.read.ragdoll import BODY_JOINT_GAP, BODY_NAME_GAP, BODY_RECORD_GAP, HEADER_SIZE, TRAILER_SIZE, HktFormatError, parse

pytestmark = pytest.mark.mounted

ARCHIVE_BASENAME = "gameresources.resources"
DECODER_FILENAME = "oo2core_8_win64.dll"

# Corpus-derived, from the census in the campaign workspace.
EXPECTED_FILES = 79
EXPECTED_BODIES = 1480
EXPECTED_CONSTRAINTS = 1401
EXPECTED_BODY_COUNT_RANGE = (9, 28)
EXPECTED_SHAPE_ENUMS = {1, 11, 12}

# Body record ``span_before_name`` field offsets.
OFF_SCALAR = 0
OFF_ROTATION = 4
OFF_SECOND_FRAME = 40
OFF_ORDINAL = 76
OFF_MASS = 80
OFF_POSITION = 84
OFF_SHAPE_ENUM = 100


def _ragdolls():
    """Yield (name, bytes) for every havokragdoll in the archive, or skip."""

    from mounts.doom_eternal.eternal.read.oodle import OodleKrakenDecoder
    from mounts.doom_eternal.eternal.read.resources import ResourceArchive
    from mounts.sdk.local_paths import resolve_local_path

    try:
        install = resolve_local_path("ETERNAL_INSTALL")
    except Exception:  # noqa: BLE001
        pytest.skip("$ETERNAL_INSTALL is not configured")
    archive_path = os.path.join(install, "base", ARCHIVE_BASENAME)
    decoder_path = os.path.join(install, DECODER_FILENAME)
    if not (os.path.isfile(archive_path) and os.path.isfile(decoder_path)):
        pytest.skip("the Eternal archive or its decoder is absent")

    decoder = OodleKrakenDecoder(decoder_path)
    try:
        archive = ResourceArchive(
            archive_path, identity=ARCHIVE_BASENAME, oodle_decoder=decoder
        )
        try:
            for entry in archive.index.entries:
                if entry.asset_type == "havokragdoll":
                    yield entry.name, archive.read_body(entry)
        finally:
            archive.close()
    finally:
        decoder.close()


@pytest.fixture(scope="module")
def corpus():
    rows = [(name, parse(body), body) for name, body in _ragdolls()]
    if not rows:
        pytest.skip("no havokragdoll entries were found")
    return rows


def test_container_is_not_a_havok_tagfile_or_packfile(corpus):
    """No Havok magic anywhere: the first u32 is a body count, not a tag."""

    for name, ragdoll, body in corpus:
        assert not body.startswith(b"TAG0"), name
        assert struct.unpack_from("<I", body, 0)[0] == ragdoll.body_count, name
        assert struct.unpack_from("<I", body, 4)[0] == 0x80000000, name
        # 0xCAB00D1E is the Havok packfile magic, in either byte order.
        assert b"\x1e\x0d\xb0\xca" not in body[:64], name
        assert b"\xca\xb0\x0d\x1e" not in body[:64], name


def test_every_shipped_ragdoll_parses_and_is_consumed_exactly(corpus):
    """The strongest structural claim: byte-exact consumption of all 79."""

    assert len(corpus) == EXPECTED_FILES
    assert sum(len(r.bodies) for _n, r, _b in corpus) == EXPECTED_BODIES
    assert sum(len(r.constraints) for _n, r, _b in corpus) == EXPECTED_CONSTRAINTS
    counts = [len(r.bodies) for _n, r, _b in corpus]
    assert (min(counts), max(counts)) == EXPECTED_BODY_COUNT_RANGE


def test_header_body_count_equals_the_body_records_present(corpus):
    for name, ragdoll, _body in corpus:
        assert ragdoll.body_count == len(ragdoll.bodies), name


def test_constraint_graph_is_a_single_rooted_tree(corpus):
    for name, ragdoll, _body in corpus:
        names = {b.name for b in ragdoll.bodies}
        parents = collections.Counter(c.child for c in ragdoll.constraints)
        roots = [b.name for b in ragdoll.bodies if parents[b.name] == 0]

        assert len(ragdoll.constraints) == len(ragdoll.bodies) - 1, name
        assert all(count == 1 for count in parents.values()), name
        assert len(roots) == 1, name
        for constraint in ragdoll.constraints:
            assert constraint.child in names, name
            assert constraint.parent in names, name
            assert constraint.name == (
                f"{constraint.parent}_to_{constraint.child}"
            ), name


def test_body_naming_and_contained_joint_conventions(corpus):
    """1,480/1,480 bodies are ``ragdoll_<joint>``; only the root's contained
    list starts with something other than its own joint (it starts ``*origin``,
    the same convention DOOM 2016 uses in ``containedJoints``)."""

    exceptions = 0
    for name, ragdoll, _body in corpus:
        for body in ragdoll.bodies:
            assert body.name == f"ragdoll_{body.joint}", f"{name}:{body.name}"
            assert body.contained_joints.startswith("*"), name
            first = body.contained_joints.split()[0].lstrip("*")
            if first != body.joint:
                exceptions += 1
    assert exceptions == EXPECTED_FILES  # exactly one per file: the root


def test_body_record_typed_fields_hold_corpus_wide(corpus):
    """Ordinal / mass / position / shape enum, pinned over all 1,480 bodies."""

    enums = collections.Counter()
    scalars = collections.Counter()
    masses = []
    for name, ragdoll, raw in corpus:
        for body in ragdoll.bodies:
            lo, hi = body.span_before_name
            blob = raw[lo:hi]
            assert hi - lo == BODY_NAME_GAP

            ordinal = struct.unpack_from("<I", blob, OFF_ORDINAL)[0]
            assert ordinal == body.index, f"{name}:{body.name}"

            mass = struct.unpack_from("<f", blob, OFF_MASS)[0]
            assert math.isfinite(mass) and mass > 0, f"{name}:{body.name}"
            masses.append(mass)

            position = struct.unpack_from("<3f", blob, OFF_POSITION)
            assert all(
                math.isfinite(v) and abs(v) < 100 for v in position
            ), f"{name}:{body.name}"

            enums[struct.unpack_from("<I", blob, OFF_SHAPE_ENUM)[0]] += 1
            scalars[round(struct.unpack_from("<f", blob, OFF_SCALAR)[0], 4)] += 1

    assert set(enums) == EXPECTED_SHAPE_ENUMS
    # A small closed set, consistent with a friction-like parameter.
    assert set(scalars) == {0.2988, 0.5, 0.7969}
    assert min(masses) >= 0.8
    assert max(masses) <= 1000.0


def test_body_rotation_field_is_orthonormal_corpus_wide(corpus):
    """9 floats at +4 form a proper rotation for every one of 1,480 bodies."""

    for name, ragdoll, raw in corpus:
        for body in ragdoll.bodies:
            lo, _hi = body.span_before_name
            values = struct.unpack_from("<9f", raw, lo + OFF_ROTATION)
            rows = [values[0:3], values[3:6], values[6:9]]
            for i in range(3):
                for j in range(3):
                    dot = sum(rows[i][k] * rows[j][k] for k in range(3))
                    expected = 1.0 if i == j else 0.0
                    assert abs(dot - expected) < 1e-3, f"{name}:{body.name}"


def test_left_right_bodies_mirror_on_the_lateral_axis(corpus):
    """Independent confirmation that +84 is a position triple.

    ``_Lf``/``_Rt`` siblings carry equal mass and a position differing only in
    the sign of axis 1.  Not every pair is symmetric in the art, so this is a
    floor, not an equality.
    """

    mirrored = axis1 = 0
    for _name, ragdoll, raw in corpus:
        table = {}
        for body in ragdoll.bodies:
            lo, _hi = body.span_before_name
            table[body.name] = (
                struct.unpack_from("<f", raw, lo + OFF_MASS)[0],
                struct.unpack_from("<3f", raw, lo + OFF_POSITION),
            )
        for body_name, (mass, position) in table.items():
            if not body_name.endswith("_Lf"):
                continue
            other = table.get(body_name[:-3] + "_Rt")
            if other is None:
                continue
            other_mass, other_position = other
            flipped = [
                i
                for i in range(3)
                if abs(position[i] + other_position[i]) < 1e-4
                and abs(position[i]) > 1e-4
            ]
            same = [
                i for i in range(3)
                if abs(position[i] - other_position[i]) < 1e-4
            ]
            if abs(mass - other_mass) < 1e-4 and len(flipped) == 1 and len(same) == 2:
                mirrored += 1
                axis1 += flipped[0] == 1

    assert mirrored >= 106
    assert axis1 == mirrored  # the mirrored axis is always index 1


def test_parser_fails_closed_on_a_corrupt_container():
    with pytest.raises(HktFormatError, match="hkt_truncated"):
        parse(b"\x01\x00\x00\x00")
    with pytest.raises(HktFormatError, match="hkt_flag_unexpected"):
        parse(b"\x01\x00\x00\x00" + b"\x00" * (HEADER_SIZE + TRAILER_SIZE))


def test_record_gap_constants_are_the_documented_layout():
    assert (HEADER_SIZE, BODY_JOINT_GAP, BODY_NAME_GAP, BODY_RECORD_GAP) == (
        0x36,
        69,
        104,
        123,
    )
    assert TRAILER_SIZE == 48
