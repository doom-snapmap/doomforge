from pathlib import Path
from struct import pack, pack_into

import pytest
from farmhash import Fingerprint64

from mounts.doom_dark_ages.darkages.read.resources import ResourceArchive, ResourceArchiveError


def resource_file(path: Path, mode: int = 0, body: bytes = b"sample") -> bytearray:
    labels = (b"model", b"characters/example", b"material", b"skin/example")
    offsets = []
    text = bytearray()
    for label in labels:
        offsets.append(len(text))
        text.extend(label + b"\0")
    names = pack("<5Q", len(labels), *offsets) + text
    name_offset = 112 + 144
    deps = name_offset + len(names)
    indexes = deps + 32
    marker = indexes + 4 + 16
    bodies = marker + 16
    raw = bytearray(bodies) + body
    raw[:8] = b"IDCL\r\0\0\0"
    pack_into("<4I", raw, 32, 1, 1, 1, 2)
    pack_into("<7Q", raw, 56, len(names), name_offset, deps, 112, deps, indexes, bodies)
    pack_into("<3Q", raw, 112 + 56, bodies, len(body), len(body) if mode == 0 else 12)
    pack_into("<QI", raw, 112 + 96, 123, 7)
    pack_into("<H", raw, 112 + 112, mode)
    pack_into("<H", raw, 112 + 132, 1)
    raw[name_offset:deps] = names
    pack_into("<QQ", raw, deps, 2, 3)
    pack_into("<IQQ", raw, indexes, 0, 0, 1)
    raw[marker:marker + 4] = b"IDCL"
    path.write_bytes(raw)
    return raw


def test_typed_body_and_dependencies(tmp_path):
    path = tmp_path / "fake.resources"
    resource_file(path)
    archive = ResourceArchive.from_file(path)
    entry, = archive.entries
    assert (entry.asset_type, entry.name, entry.stream_hash, entry.resource_version) == (
        "model", "characters/example", 123, 7,
    )
    assert (entry.index, entry.compression, entry.size, entry.stored_size) == (0, 0, 6, 6)
    assert archive.read(entry) == b"sample"
    dep, = archive.dependencies_for(entry)
    assert (dep.asset_type, dep.name) == ("material", "skin/example")


def test_compressed_body(tmp_path):
    path = tmp_path / "fake.resources"
    resource_file(path, mode=2)
    archive = ResourceArchive.from_file(path)
    entry, = archive.entries

    def decode(stored, size, mode):
        assert (stored, size, mode) == (b"sample", 12, 2)
        return b"x" * size

    assert archive.read(entry, decode) == b"x" * 12
    with pytest.raises(ResourceArchiveError, match="requires an Oodle"):
        archive.read(entry)
    with pytest.raises(ResourceArchiveError, match="unexpected size"):
        archive.read(entry, lambda *_: b"")


def test_mask_hash_includes_metadata_marker_and_excludes_padding_and_body(tmp_path):
    path = tmp_path / "fake.resources"
    raw = resource_file(path)
    marker = raw.rindex(b"IDCL")
    expected = Fingerprint64(bytes(raw[112:marker + 4]))
    raw[marker + 4:] = b"z" * (len(raw) - marker - 4)
    path.write_bytes(raw)
    assert ResourceArchive.from_file(path).mask_hash == expected
    raw[marker] = ord("X")
    path.write_bytes(raw)
    with pytest.raises(ResourceArchiveError, match="missing IDCL metadata marker"):
        ResourceArchive.from_file(path)
    pack_into("<Q", raw, 104, marker + 3)
    path.write_bytes(raw)
    with pytest.raises(ResourceArchiveError, match="truncated IDCL metadata marker"):
        ResourceArchive.from_file(path)


def test_mode_four_is_indexable_and_fails_on_read(tmp_path):
    path = tmp_path / "fake.resources"
    resource_file(path, mode=4)
    archive = ResourceArchive.from_file(path)
    entry, = archive.entries
    assert entry.compression == 4
    with pytest.raises(ResourceArchiveError, match="compression mode 4"):
        archive.read(entry)


def test_empty_inline_body(tmp_path):
    path = tmp_path / "fake.resources"
    resource_file(path, body=b"")
    archive = ResourceArchive.from_file(path)
    assert archive.read(archive.entries[0]) == b""


@pytest.mark.parametrize(("offset", "fmt", "value", "message"), [
    (4, "<I", 12, "IDCL v13"),
    (32, "<I", 9999, "table extents"),
    (112 + 32, "<Q", 1, "missing index"),
    (112 + 56, "<Q", 0, "body outside"),
    (112 + 64, "<Q", 2**40, "body outside"),
    (112 + 72, "<Q", 2**40, "raw sizes"),
    (112 + 132, "<H", 2, "missing index"),
    (256 + 8, "<Q", 7, "initial string offset"),
    (256 + 16, "<Q", 2**40, "string extent"),
])
def test_invalid_archive_extents(tmp_path, offset, fmt, value, message):
    path = tmp_path / "fake.resources"
    raw = resource_file(path)
    pack_into(fmt, raw, offset, value)
    path.write_bytes(raw)
    with pytest.raises(ResourceArchiveError, match=message):
        ResourceArchive.from_file(path)


def test_changed_archive_and_foreign_entry(tmp_path):
    path = tmp_path / "fake.resources"
    raw = resource_file(path)
    archive = ResourceArchive.from_file(path)
    other = ResourceArchive.from_file(path)
    with pytest.raises(ResourceArchiveError, match="different archive"):
        other.read(archive.entries[0])
    path.write_bytes(raw[:-1])
    with pytest.raises(ResourceArchiveError, match="changed since indexing"):
        archive.read(archive.entries[0])
