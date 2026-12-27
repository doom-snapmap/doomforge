from __future__ import annotations

import dataclasses
import hashlib
import struct

import pytest

import mounts.doom_eternal.eternal.read.geometry as geometry_module
from mounts.doom_eternal.eternal.read.geometry import GeometrySourceError, StreamDbSource, resolve_lod0_geometry
from mounts.doom_eternal.eternal.read.oodle import OodleLibraryIdentity
from mounts.doom_eternal.eternal.read.resources import ResourceEntry
from mounts.doom_eternal.eternal.read.eternal_md6 import calculate_streamdb_index


def _streamdb(path, file_id, stored):
    data_offset = 0x30
    raw = (
        struct.pack(
            "<QIIIIII",
            0x61C7F32E29C2A550,
            data_offset,
            0,
            0,
            0,
            1,
            3,
        )
        + struct.pack("<QII", file_id, data_offset // 16, len(stored))
        + stored
    )
    path.write_bytes(raw)


def _entry(stream_hash=0x123456789ABCDEF0):
    return ResourceEntry(
        index=17,
        asset_type="baseModel",
        name=(
            "md6/characters/monsters/arachnotron/base/assets/"
            "mesh/arachnotron.md6mesh"
        ),
        dependency_index=0,
        dependency_count=0,
        data_offset=100,
        data_size=7,
        uncompressed_size=7,
        data_checksum=0,
        timestamp=0,
        stream_hash=stream_hash,
        resource_version=1,
        compression=0,
    )


def _identified(callback):
    callback.identity = OodleLibraryIdentity(
        filename="oo2core_fixture.dll",
        bytes=123,
        sha256="a" * 64,
    )
    return callback


def test_exact_lod0_resolution_and_payload_free_receipt(tmp_path, monkeypatch):
    entry = _entry()
    file_id = calculate_streamdb_index(entry.stream_hash)
    stored = b"compressed"
    decoded = b"decoded geometry"
    path = (tmp_path / "gameresources_0_1.streamdb").resolve()
    _streamdb(path, file_id, stored)
    source = StreamDbSource.from_file(path)
    monkeypatch.setattr(
        geometry_module,
        "_parse_mesh_stub",
        lambda _body: {
            "skl": "md6/characters/monsters/arachnotron.md6skl",
            "meshes": [{"name": "body"}, {"name": "turret"}],
            "layout": [{"comp": len(stored), "decomp": len(decoded)}],
        },
    )
    calls = []

    def decoder(body, size, compression):
        calls.append((body, size, compression))
        return decoded
    _identified(decoder)

    result = resolve_lod0_geometry(
        entry,
        b"stub",
        [source],
        oodle_decoder=decoder,
    )

    assert result.body == decoded
    assert calls == [(stored, len(decoded), 2)]
    assert result.receipt["mesh_resource"]["mesh_group_count"] == 2
    assert result.receipt["stream"]["file_id"] == f"{file_id:016x}"
    assert result.receipt["stream"]["decoded_sha256"] == hashlib.sha256(
        decoded
    ).hexdigest()
    assert result.receipt["stream"]["archive"] == {
        "identity": path.name,
        "filename": path.name,
        "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    assert str(tmp_path).casefold() not in str(
        dict(result.receipt)
    ).casefold()
    index_bytes = 0x20 + 0x10 * len(source.index.entries)
    assert result.index_snapshot == path.read_bytes()[:index_bytes]
    assert decoded not in repr(dict(result.receipt)).encode("utf-8")


def test_lod0_resolution_requires_identified_decoder(tmp_path):
    entry = _entry()
    path = (tmp_path / "one.streamdb").resolve()
    _streamdb(path, calculate_streamdb_index(entry.stream_hash), b"stored")
    source = StreamDbSource.from_file(path)

    with pytest.raises(
        GeometrySourceError,
        match="geometry_decoder_identity_invalid",
    ):
        resolve_lod0_geometry(
            entry,
            b"stub",
            [source],
            oodle_decoder=lambda *_args: b"decoded",
        )


def test_missing_stream_and_wrong_decode_size_fail_closed(tmp_path, monkeypatch):
    entry = _entry()
    path = (tmp_path / "one.streamdb").resolve()
    _streamdb(path, 0x9999, b"stored")
    source = StreamDbSource.from_file(path)
    monkeypatch.setattr(
        geometry_module,
        "_parse_mesh_stub",
        lambda _body: {
            "skl": "x",
            "meshes": [{}],
            "layout": [{"comp": 6, "decomp": 8}],
        },
    )
    with pytest.raises(GeometrySourceError, match="streamdb_chunk_missing"):
        resolve_lod0_geometry(
            entry,
            b"stub",
            [source],
            oodle_decoder=_identified(lambda *_args: b"12345678"),
        )

    file_id = calculate_streamdb_index(entry.stream_hash)
    path = (tmp_path / "matching.streamdb").resolve()
    _streamdb(path, file_id, b"stored")
    matching = StreamDbSource.from_file(path)
    with pytest.raises(
        GeometrySourceError,
        match="geometry_stream_decode_size_mismatch",
    ):
        resolve_lod0_geometry(
            entry,
            b"stub",
            [matching],
            oodle_decoder=_identified(lambda *_args: b"short"),
        )


def test_non_mesh_entry_and_malformed_stub_fail_closed(tmp_path, monkeypatch):
    entry = _entry()
    bad_entry = dataclasses.replace(entry, asset_type="image")
    with pytest.raises(GeometrySourceError, match="geometry_mesh_entry_invalid"):
        resolve_lod0_geometry(
            bad_entry,
            b"stub",
            [],
            oodle_decoder=_identified(lambda *_args: b"x"),
        )

    path = (tmp_path / "one.streamdb").resolve()
    _streamdb(path, calculate_streamdb_index(entry.stream_hash), b"stored")
    source = StreamDbSource.from_file(path)
    monkeypatch.setattr(
        geometry_module,
        "_parse_mesh_stub",
        lambda _body: {"skl": "x", "meshes": [], "layout": []},
    )
    with pytest.raises(GeometrySourceError, match="geometry_stub_layout_invalid"):
        resolve_lod0_geometry(
            entry,
            b"stub",
            [source],
            oodle_decoder=_identified(lambda *_args: b"x"),
        )


def test_same_layout_foreign_stream_body_cannot_replace_bound_source(
    tmp_path,
    monkeypatch,
):
    entry = _entry()
    file_id = calculate_streamdb_index(entry.stream_hash)
    path = (tmp_path / "gameresources_0_1.streamdb").resolve()
    first = b"first-body"
    foreign = b"other-body"
    assert len(first) == len(foreign)
    _streamdb(path, file_id, first)
    source = StreamDbSource.from_file(path, identity="model-stream")
    expected_identity = source.identity.receipt()

    _streamdb(path, file_id, foreign)
    monkeypatch.setattr(
        geometry_module,
        "_parse_mesh_stub",
        lambda _body: {
            "skl": "x",
            "meshes": [{}],
            "layout": [{"comp": len(first), "decomp": 4}],
        },
    )

    with pytest.raises(GeometrySourceError) as raised:
        resolve_lod0_geometry(
            entry,
            b"stub",
            [source],
            oodle_decoder=_identified(
                lambda body, *_args: (
                    b"good" if body == first else b"evil"
                )
            ),
        )
    assert raised.value.code == "geometry_stream_changed"
    assert source.identity.receipt() == expected_identity
    assert source.identity.sha256 != hashlib.sha256(path.read_bytes()).hexdigest()


def test_file_backed_stream_hashing_is_bounded_and_retains_no_archive_body(
    tmp_path,
    monkeypatch,
):
    path = (tmp_path / "large.streamdb").resolve()
    _streamdb(path, 0x1234, b"small chunk")
    with path.open("ab") as handle:
        handle.write(b"\x00" * (8 * 1024 * 1024 + 1))

    requested = []
    real_read = geometry_module.os.read

    def bounded_read(descriptor, size):
        requested.append(size)
        return real_read(descriptor, size)

    monkeypatch.setattr(geometry_module.os, "read", bounded_read)
    source = StreamDbSource.from_file(path)

    assert source._body is None
    assert source.identity.bytes == path.stat().st_size
    assert source.identity.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert max(requested) <= 8 * 1024 * 1024
    assert requested.count(8 * 1024 * 1024) >= 1
    assert source.read_chunk(source.index.entries[0]) == b"small chunk"
