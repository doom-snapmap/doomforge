from __future__ import annotations

import dataclasses
import hashlib
import struct
from types import MappingProxyType

import pytest

from mounts.doom_eternal.eternal.read.resources import EMBEDDED_DEPENDENCY, RESOURCE_DEPENDENCY, ResourceArchiveError, ResourceArchive, ResourceIndex, read_resource_body


def _archive(
    *,
    entries,
    dependencies,
    dependency_indexes,
    version=12,
):
    strings = []

    def string_index(value):
        if value not in strings:
            strings.append(value)
        return strings.index(value)

    for row in entries:
        string_index(row["type"])
        string_index(row["name"])
    for row in dependencies:
        string_index(row["type"])
        string_index(row["name"])

    path_indexes = []
    entry_rows = []
    for row in entries:
        tuple_index = len(path_indexes)
        path_indexes.extend(
            [string_index(row["type"]), string_index(row["name"])]
        )
        entry_rows.append((row, tuple_index))

    header_size = 0x7C
    entries_offset = header_size
    strings_offset = entries_offset + len(entries) * 0x90
    encoded = [value.encode("utf-8") + b"\x00" for value in strings]
    offsets = []
    cursor = 0
    for value in encoded:
        offsets.append(cursor)
        cursor += len(value)
    string_section = (
        struct.pack("<Q", len(strings))
        + struct.pack(f"<{len(offsets)}Q", *offsets)
        + b"".join(encoded)
    )
    dependencies_offset = strings_offset + len(string_section)
    dependency_indexes_offset = dependencies_offset + len(dependencies) * 0x20
    indexes = (
        struct.pack(
            f"<{len(dependency_indexes)}I", *dependency_indexes
        )
        if dependency_indexes
        else b""
    )
    paths = struct.pack(f"<{len(path_indexes)}Q", *path_indexes)
    data_offset = dependency_indexes_offset + len(indexes) + len(paths)

    bodies = bytearray()
    raw_entries = bytearray()
    for row, tuple_index in entry_rows:
        body = row.get("body", row["name"].encode("ascii"))
        stored = row.get("stored", body)
        offset = data_offset + len(bodies)
        bodies.extend(stored)
        packed = bytearray(0x90)
        struct.pack_into("<Q", packed, 0x18, row["dependency_index"])
        struct.pack_into("<Q", packed, 0x20, tuple_index)
        struct.pack_into("<Q", packed, 0x38, offset)
        struct.pack_into("<Q", packed, 0x40, len(stored))
        struct.pack_into("<Q", packed, 0x48, len(body))
        struct.pack_into("<I", packed, 0x68, row.get("version", 1))
        struct.pack_into("<H", packed, 0x70, row.get("compression", 0))
        struct.pack_into("<H", packed, 0x84, row["dependency_count"])
        raw_entries.extend(packed)

    raw_dependencies = bytearray()
    for row in dependencies:
        raw_dependencies.extend(
            struct.pack(
                "<QQIIII",
                string_index(row["type"]),
                string_index(row["name"]),
                row["kind"],
                1,
                row.get("id_a", 0),
                row.get("id_b", 0),
            )
        )

    header = bytearray(header_size)
    struct.pack_into("<I", header, 0, 0x4C434449)
    struct.pack_into("<I", header, 4, version)
    struct.pack_into("<I", header, 0x20, len(entries))
    struct.pack_into("<I", header, 0x24, len(dependencies))
    struct.pack_into("<I", header, 0x28, len(dependency_indexes))
    struct.pack_into("<I", header, 0x2C, len(path_indexes))
    struct.pack_into("<Q", header, 0x40, strings_offset)
    struct.pack_into("<Q", header, 0x50, entries_offset)
    struct.pack_into("<Q", header, 0x58, dependencies_offset)
    struct.pack_into("<Q", header, 0x60, dependency_indexes_offset)
    struct.pack_into("<Q", header, 0x68, data_offset)
    return bytes(
        header
        + raw_entries
        + string_section
        + raw_dependencies
        + indexes
        + paths
        + bodies
    )


def _graph_archive():
    dependencies = [
        {
            "type": "material2",
            "name": "models/shared/cycle",
            "kind": RESOURCE_DEPENDENCY,
        },
        {
            "type": "entitydef",
            "name": "ai/arachnotron",
            "kind": RESOURCE_DEPENDENCY,
        },
        {
            "type": "rs_emb_sfile",
            "name": "image#arachnotron#0",
            "kind": EMBEDDED_DEPENDENCY,
        },
    ]
    entries = [
        {
            "type": "rs_streamfile",
            "name": "generated/decls/entitydef/ai/arachnotron.decl",
            "dependency_index": 0,
            "dependency_count": 2,
        },
        {
            "type": "rs_streamfile",
            "name": "generated/decls/material2/models/shared/cycle.decl",
            "dependency_index": 2,
            "dependency_count": 1,
        },
    ]
    return _archive(
        entries=entries,
        dependencies=dependencies,
        dependency_indexes=[0, 2, 1],
    )


def test_candidate_census_then_typed_shared_cyclic_closure():
    index = ResourceIndex.from_metadata(_graph_archive())
    candidates = index.candidate_entries(["arachnotron"])
    assert [row.index for row in candidates] == [0]

    closure = index.dependency_closure(candidates)
    assert [row.index for row in closure.entries] == [0, 1]
    assert [row.index for row in closure.embedded] == [2]
    assert [
        (
            row.source_index,
            row.dependency_index,
            row.kind,
            row.target_index,
        )
        for row in closure.edges
    ] == [
        (0, 0, RESOURCE_DEPENDENCY, 1),
        (0, 2, EMBEDDED_DEPENDENCY, None),
        (1, 1, RESOURCE_DEPENDENCY, 0),
    ]


def test_missing_dependency_fails_closed():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "arachnotron",
                "dependency_index": 0,
                "dependency_count": 1,
            }
        ],
        dependencies=[
            {
                "type": "material2",
                "name": "missing",
                "kind": RESOURCE_DEPENDENCY,
            }
        ],
        dependency_indexes=[0],
    )
    index = ResourceIndex.from_metadata(raw)
    with pytest.raises(
        ResourceArchiveError, match="resource_dependency_unresolved"
    ) as raised:
        index.dependency_closure(index.entries)
    assert raised.value.code == "resource_dependency_unresolved"


def test_unknown_dependency_kind_fails_closed():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "arachnotron",
                "dependency_index": 0,
                "dependency_count": 1,
            }
        ],
        dependencies=[
            {"type": "mystery", "name": "opaque", "kind": 99}
        ],
        dependency_indexes=[0],
    )
    index = ResourceIndex.from_metadata(raw)
    with pytest.raises(
        ResourceArchiveError,
        match="resource_dependency_kind_unsupported",
    ):
        index.dependency_closure(index.entries)


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        (lambda raw: struct.pack_into("<I", raw, 0, 0), "resource_magic_unsupported"),
        (
            lambda raw: struct.pack_into("<I", raw, 4, 13),
            "resource_version_unsupported",
        ),
        (
            lambda raw: struct.pack_into("<Q", raw, 0x58, len(raw) + 1),
            "resource_layout_invalid",
        ),
        (
            lambda raw: struct.pack_into("<I", raw, 0x7C + 0x84, 999),
            "resource_dependency_slice_invalid",
        ),
    ],
)
def test_malformed_metadata_fails_closed(mutation, code):
    raw = bytearray(_graph_archive())
    mutation(raw)
    with pytest.raises(ResourceArchiveError) as raised:
        ResourceIndex.from_metadata(bytes(raw))
    assert raised.value.code == code


def test_body_read_requires_decoder_and_verifies_decoded_size(tmp_path):
    body = b"decoded-body"
    stored = b"compressed"
    raw = _archive(
        entries=[
            {
                "type": "anim",
                "name": "arachnotron.md6anim",
                "dependency_index": 0,
                "dependency_count": 0,
                "body": body,
                "stored": stored,
                "compression": 2,
            }
        ],
        dependencies=[],
        dependency_indexes=[],
    )
    archive = tmp_path / "fixture.resources"
    archive.write_bytes(raw)
    index = ResourceIndex.from_file(archive)

    with pytest.raises(
        ResourceArchiveError, match="resource_decoder_required"
    ):
        read_resource_body(archive, index.entries[0])

    calls = []

    def decode(value, size, compression):
        calls.append((value, size, compression))
        return body

    assert read_resource_body(
        archive, index.entries[0], oodle_decoder=decode
    ) == body
    assert calls == [(stored, len(body), 2)]

    with pytest.raises(
        ResourceArchiveError, match="resource_decode_size_mismatch"
    ):
        read_resource_body(
            archive,
            index.entries[0],
            oodle_decoder=lambda *_args: b"wrong",
        )


def test_compression_mode_two_requires_decoder_even_when_sizes_are_equal(
    tmp_path,
):
    raw = _archive(
        entries=[
            {
                "type": "anim",
                "name": "equal-size.md6anim",
                "dependency_index": 0,
                "dependency_count": 0,
                "body": b"same-size",
                "stored": b"same-size",
                "compression": 2,
            }
        ],
        dependencies=[],
        dependency_indexes=[],
    )
    archive = tmp_path / "fixture.resources"
    archive.write_bytes(raw)
    entry = ResourceIndex.from_file(archive).entries[0]

    with pytest.raises(ResourceArchiveError) as raised:
        read_resource_body(archive, entry)
    assert raised.value.code == "resource_decoder_required"
    assert read_resource_body(
        archive,
        entry,
        oodle_decoder=lambda stored, size, mode: stored,
    ) == b"same-size"


def test_hash_bound_archive_session_rejects_foreign_entries_and_attests_bytes():
    first_raw = _archive(
        entries=[
            {
                "type": "image",
                "name": "bound",
                "dependency_index": 0,
                "dependency_count": 0,
                "body": b"AAAA",
            }
        ],
        dependencies=[],
        dependency_indexes=[],
    )
    second_raw = _archive(
        entries=[
            {
                "type": "image",
                "name": "bound",
                "dependency_index": 0,
                "dependency_count": 0,
                "body": b"BBBB",
            }
        ],
        dependencies=[],
        dependency_indexes=[],
    )
    first = ResourceArchive.from_bytes(
        first_raw,
        identity="first.resources",
        filename="first.resources",
    )
    second = ResourceArchive.from_bytes(
        second_raw,
        identity="second.resources",
        filename="second.resources",
    )

    assert first.read_body(first.index.entries[0]) == b"AAAA"
    assert first.identity.archive_row() == {
        "identity": "first.resources",
        "sha256": hashlib.sha256(first_raw).hexdigest(),
    }
    # Even an equal metadata row from a different archive cannot redirect the
    # bound read to that archive's body.
    assert first.read_body(second.index.entries[0]) == b"AAAA"
    first.verify_unchanged()


def test_duplicate_dependency_resolution_is_rejected():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "arachnotron",
                "dependency_index": 0,
                "dependency_count": 1,
            },
            {
                "type": "material2",
                "name": "duplicate",
                "dependency_index": 1,
                "dependency_count": 0,
            },
            {
                "type": "material2",
                "name": "duplicate",
                "dependency_index": 1,
                "dependency_count": 0,
            },
        ],
        dependencies=[
            {
                "type": "material2",
                "name": "duplicate",
                "kind": RESOURCE_DEPENDENCY,
            }
        ],
        dependency_indexes=[0],
    )
    index = ResourceIndex.from_metadata(raw)
    with pytest.raises(
        ResourceArchiveError, match="resource_dependency_ambiguous"
    ):
        index.dependency_closure([index.entries[0]])


def test_typed_decl_dependency_allows_case_only_identity_fallback():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "seed",
                "dependency_index": 0,
                "dependency_count": 1,
            },
            {
                "type": "rs_streamfile",
                "name": (
                    "generated/decls/renderparm/"
                    "EditorShadingMultiplier.decl"
                ),
                "dependency_index": 1,
                "dependency_count": 0,
            },
        ],
        dependencies=[
            {
                "type": "renderParm",
                "name": "editorshadingmultiplier",
                "kind": RESOURCE_DEPENDENCY,
            }
        ],
        dependency_indexes=[0],
    )

    index = ResourceIndex.from_metadata(raw)
    closure = index.dependency_closure([index.entries[0]])
    assert [entry.index for entry in closure.entries] == [0, 1]
    assert [edge.target_index for edge in closure.edges] == [1]


def test_typed_decl_casefold_fallback_rejects_ambiguous_matches():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "seed",
                "dependency_index": 0,
                "dependency_count": 1,
            },
            {
                "type": "rs_streamfile",
                "name": (
                    "generated/decls/renderparm/"
                    "EditorShadingMultiplier.decl"
                ),
                "dependency_index": 1,
                "dependency_count": 0,
            },
            {
                "type": "rs_streamfile",
                "name": (
                    "generated/decls/RENDERPARM/"
                    "editorshadingmultiplier.decl"
                ),
                "dependency_index": 1,
                "dependency_count": 0,
            },
        ],
        dependencies=[
            {
                "type": "RenderParm",
                "name": "EDITORSHADINGMULTIPLIER",
                "kind": RESOURCE_DEPENDENCY,
            }
        ],
        dependency_indexes=[0],
    )
    index = ResourceIndex.from_metadata(raw)

    with pytest.raises(ResourceArchiveError) as raised:
        index.dependency_closure([index.entries[0]])
    assert raised.value.code == "resource_dependency_ambiguous"


def test_typed_decl_casefold_fallback_ignores_foreign_non_decl_matches():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "seed",
                "dependency_index": 0,
                "dependency_count": 1,
            },
            {
                "type": "renderparm",
                "name": "EditorShadingMultiplier",
                "dependency_index": 1,
                "dependency_count": 0,
            },
            {
                "type": "rs_streamfile",
                "name": "generated/not-decls/renderparm/"
                "editorshadingmultiplier.decl",
                "dependency_index": 1,
                "dependency_count": 0,
            },
        ],
        dependencies=[
            {
                "type": "renderParm",
                "name": "editorshadingmultiplier",
                "kind": RESOURCE_DEPENDENCY,
            }
        ],
        dependency_indexes=[0],
    )
    index = ResourceIndex.from_metadata(raw)

    with pytest.raises(ResourceArchiveError) as raised:
        index.dependency_closure([index.entries[0]])
    assert raised.value.code == "resource_dependency_unresolved"


def test_exact_entries_resolve_only_full_type_name_pairs_deterministically():
    raw = _archive(
        entries=[
            {
                "type": "renderProgResource",
                "name": "characteropaque",
                "dependency_index": 0,
                "dependency_count": 0,
            },
            {
                "type": "entitydef",
                "name": "ai/arachnotron",
                "dependency_index": 0,
                "dependency_count": 0,
            },
            {
                "type": "entitydef",
                "name": "prefix/ai/arachnotron/suffix",
                "dependency_index": 0,
                "dependency_count": 0,
            },
        ],
        dependencies=[],
        dependency_indexes=[],
    )
    index = ResourceIndex.from_metadata(raw)
    pairs = (
        ("renderProgResource", "characteropaque"),
        ("entitydef", "ai/arachnotron"),
    )

    assert index.exact_entries(pairs) == index.exact_entries(reversed(pairs))
    assert [entry.index for entry in index.exact_entries(pairs)] == [1, 0]
    for identity in (
        ("entitydef", "arachnotron"),
        ("entitydef", "AI/arachnotron"),
        ("renderprogresource", "characteropaque"),
    ):
        with pytest.raises(ResourceArchiveError) as raised:
            index.exact_entries((identity,))
        assert raised.value.code == "resource_seed_missing"


def test_exact_entries_reject_repeated_and_ambiguous_seed_identities():
    duplicate_raw = _archive(
        entries=[
            {
                "type": "material2",
                "name": "models/shared/body",
                "dependency_index": 0,
                "dependency_count": 0,
            },
            {
                "type": "material2",
                "name": "models/shared/body",
                "dependency_index": 0,
                "dependency_count": 0,
            },
        ],
        dependencies=[],
        dependency_indexes=[],
    )
    duplicate_index = ResourceIndex.from_metadata(duplicate_raw)
    with pytest.raises(ResourceArchiveError) as raised:
        duplicate_index.exact_entries(
            (("material2", "models/shared/body"),)
        )
    assert raised.value.code == "resource_seed_duplicate"

    unique_raw = _archive(
        entries=[
            {
                "type": "material2",
                "name": "models/shared/body",
                "dependency_index": 0,
                "dependency_count": 0,
            }
        ],
        dependencies=[],
        dependency_indexes=[],
    )
    unique_index = ResourceIndex.from_metadata(unique_raw)
    with pytest.raises(ResourceArchiveError) as raised:
        unique_index.exact_entries(
            (
                ("material2", "models/shared/body"),
                ("material2", "models/shared/body"),
            )
        )
    assert raised.value.code == "resource_seed_duplicate"


def test_exact_entries_reject_foreign_index_rows():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "ai/arachnotron",
                "dependency_index": 0,
                "dependency_count": 0,
            }
        ],
        dependencies=[],
        dependency_indexes=[],
    )
    index = ResourceIndex.from_metadata(raw)
    foreign = dataclasses.replace(index.entries[0], name="ai/foreign")
    corrupted = dataclasses.replace(
        index,
        _entries_by_key=MappingProxyType(
            {("entitydef", "ai/arachnotron"): (foreign,)}
        ),
    )

    with pytest.raises(ResourceArchiveError) as raised:
        corrupted.exact_entries((("entitydef", "ai/arachnotron"),))
    assert raised.value.code == "resource_entry_foreign"


def test_non_transitive_source_policy_bounds_archive_closure():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "ai/arachnotron",
                "dependency_index": 0,
                "dependency_count": 1,
            },
            {
                "type": "renderProgResource",
                "name": "characteropaque",
                "dependency_index": 1,
                "dependency_count": 2,
            },
            {
                "type": "material2",
                "name": "global/render-program-input",
                "dependency_index": 3,
                "dependency_count": 0,
            },
        ],
        dependencies=[
            {
                "type": "renderProgResource",
                "name": "characteropaque",
                "kind": RESOURCE_DEPENDENCY,
            },
            {
                "type": "material2",
                "name": "global/render-program-input",
                "kind": RESOURCE_DEPENDENCY,
            },
            {
                "type": "rs_emb_sfile",
                "name": "global/render-program-binary",
                "kind": EMBEDDED_DEPENDENCY,
            },
        ],
        dependency_indexes=[0, 1, 2],
    )
    index = ResourceIndex.from_metadata(raw)
    seeds = index.exact_entries((("entitydef", "ai/arachnotron"),))

    unbounded = index.dependency_closure(seeds)
    assert [entry.index for entry in unbounded.entries] == [0, 2, 1]
    assert [dependency.index for dependency in unbounded.embedded] == [2]
    assert len(unbounded.edges) == 3

    bounded = index.dependency_closure(
        seeds,
        non_transitive_source_asset_types=("renderProgResource",),
    )
    assert [entry.index for entry in bounded.entries] == [0, 1]
    assert bounded.embedded == ()
    assert [
        (
            edge.source_index,
            edge.dependency_index,
            edge.target_index,
        )
        for edge in bounded.edges
    ] == [(0, 0, 1)]
    assert bounded == index.dependency_closure(
        reversed(seeds),
        non_transitive_source_asset_types=iter(
            ("renderProgResource",)
        ),
    )


def test_non_transitive_source_index_policy_bounds_archive_closure():
    raw = _archive(
        entries=[
            {
                "type": "entitydef",
                "name": "ai/arachnotron",
                "dependency_index": 0,
                "dependency_count": 1,
            },
            {
                "type": "entitydef",
                "name": "ai/shared/gameplay",
                "dependency_index": 1,
                "dependency_count": 1,
            },
            {
                "type": "material2",
                "name": "global/shared-input",
                "dependency_index": 2,
                "dependency_count": 0,
            },
        ],
        dependencies=[
            {
                "type": "entitydef",
                "name": "ai/shared/gameplay",
                "kind": RESOURCE_DEPENDENCY,
            },
            {
                "type": "material2",
                "name": "global/shared-input",
                "kind": RESOURCE_DEPENDENCY,
            },
        ],
        dependency_indexes=[0, 1],
    )
    index = ResourceIndex.from_metadata(raw)
    seeds = index.exact_entries((("entitydef", "ai/arachnotron"),))

    bounded = index.dependency_closure(
        seeds,
        non_transitive_source_indexes=(1,),
    )

    assert [entry.index for entry in bounded.entries] == [0, 1]
    assert [
        (edge.source_index, edge.dependency_index, edge.target_index)
        for edge in bounded.edges
    ] == [(0, 0, 1)]
    assert bounded == index.dependency_closure(
        reversed(seeds),
        non_transitive_source_indexes=iter((1,)),
    )


def test_non_transitive_source_policies_form_a_union():
    index = ResourceIndex.from_metadata(_graph_archive())
    seed = index.entries[0]

    by_type = index.dependency_closure(
        (seed,),
        non_transitive_source_asset_types=(seed.asset_type,),
    )
    by_index = index.dependency_closure(
        (seed,),
        non_transitive_source_indexes=(seed.index,),
    )
    both = index.dependency_closure(
        (seed,),
        non_transitive_source_asset_types=(seed.asset_type,),
        non_transitive_source_indexes=(seed.index,),
    )

    assert by_type == by_index == both


def test_non_transitive_source_policy_still_rejects_unknown_edge_kinds():
    raw = _archive(
        entries=[
            {
                "type": "renderProgResource",
                "name": "characteropaque",
                "dependency_index": 0,
                "dependency_count": 1,
            }
        ],
        dependencies=[
            {
                "type": "opaque",
                "name": "unsupported",
                "kind": 99,
            }
        ],
        dependency_indexes=[0],
    )
    index = ResourceIndex.from_metadata(raw)

    with pytest.raises(ResourceArchiveError) as raised:
        index.dependency_closure(
            index.entries,
            non_transitive_source_asset_types=("renderProgResource",),
        )
    assert raised.value.code == "resource_dependency_kind_unsupported"


@pytest.mark.parametrize(
    "policy",
    [
        None,
        "renderProgResource",
        b"renderProgResource",
        ("",),
        (" renderProgResource",),
        ("renderProgResource\x00",),
        (17,),
        ("renderProgResource", "renderProgResource"),
    ],
)
def test_non_transitive_source_policy_rejects_invalid_values(policy):
    index = ResourceIndex.from_metadata(_graph_archive())

    with pytest.raises(ResourceArchiveError) as raised:
        index.dependency_closure(
            (index.entries[0],),
            non_transitive_source_asset_types=policy,
        )
    assert raised.value.code == "resource_source_policy_invalid"


@pytest.mark.parametrize(
    "policy",
    [
        None,
        "1",
        b"1",
        (True,),
        ("1",),
        (-1,),
        (3,),
        (1, 1),
    ],
)
def test_non_transitive_source_index_policy_rejects_invalid_values(policy):
    index = ResourceIndex.from_metadata(_graph_archive())

    with pytest.raises(ResourceArchiveError) as raised:
        index.dependency_closure(
            (index.entries[0],),
            non_transitive_source_indexes=policy,
        )
    assert raised.value.code == "resource_source_policy_invalid"
