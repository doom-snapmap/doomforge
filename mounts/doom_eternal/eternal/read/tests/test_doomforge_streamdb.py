from __future__ import annotations

import hashlib
import struct

import pytest

from mounts.doom_eternal.eternal.read.streamdb import StreamDbError, StreamDbIndex, locate_stream_chunk, read_stream_chunk


def _streamdb(path, rows, *, flags=3):
    table_end = 0x20 + len(rows) * 0x10
    data_offset = (table_end + 15) & ~15
    chunks = bytearray()
    table = bytearray()
    cursor = data_offset
    for file_id, body in rows:
        if cursor % 16:
            padding = 16 - cursor % 16
            chunks.extend(b"\x00" * padding)
            cursor += padding
        table.extend(struct.pack("<QII", file_id, cursor // 16, len(body)))
        chunks.extend(body)
        cursor += len(body)
    header = struct.pack(
        "<QIIIIII",
        0x61C7F32E29C2A550,
        data_offset,
        0,
        0,
        0,
        len(rows),
        flags,
    )
    raw = header + table + b"\x00" * (data_offset - table_end) + chunks
    path.write_bytes(raw)
    return raw


def test_exact_index_locate_read_and_receipt(tmp_path):
    first_path = tmp_path / "gameresources_0_1.streamdb"
    second_path = tmp_path / "gameresources_0_2.streamdb"
    first_raw = _streamdb(
        first_path,
        [(0x1234, b"compressed model"), (0x5678, b"other")],
    )
    _streamdb(second_path, [(0x9999, b"second")])
    first = StreamDbIndex.from_file(first_path)
    second = StreamDbIndex.from_file(second_path)

    located = locate_stream_chunk(
        [first, second],
        file_id=0x1234,
        compressed_size=len(b"compressed model"),
    )

    assert located.streamdb is first
    assert read_stream_chunk(first_path, first, located.entry) == (
        b"compressed model"
    )
    assert first.receipt() == {
        "filename": first_path.name,
        "archive_bytes": len(first_raw),
        "data_offset": first.data_offset,
        "flags": 3,
        "entry_count": 2,
        "empty_entry_count": 0,
        "index_sha256": hashlib.sha256(first_raw[: 0x20 + 2 * 0x10]).hexdigest(),
    }


def test_missing_and_ambiguous_exact_identity_fail(tmp_path):
    first_path = tmp_path / "one.streamdb"
    second_path = tmp_path / "two.streamdb"
    _streamdb(first_path, [(1, b"same")])
    _streamdb(second_path, [(1, b"same")])
    first = StreamDbIndex.from_file(first_path)
    second = StreamDbIndex.from_file(second_path)

    with pytest.raises(StreamDbError, match="streamdb_chunk_missing"):
        locate_stream_chunk([first], file_id=2, compressed_size=4)
    with pytest.raises(StreamDbError, match="streamdb_chunk_ambiguous"):
        locate_stream_chunk([first, second], file_id=1, compressed_size=4)


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (
            lambda raw: struct.pack_into("<Q", raw, 0, 0),
            "streamdb_magic_unsupported",
        ),
        (
            lambda raw: struct.pack_into("<I", raw, 0x0C, 1),
            "streamdb_header_unsupported",
        ),
        (
            lambda raw: struct.pack_into("<I", raw, 0x08, 1),
            "streamdb_layout_invalid",
        ),
        (
            lambda raw: struct.pack_into("<Q", raw, 0x20, 0),
            "streamdb_entry_invalid",
        ),
    ],
)
def test_malformed_index_fails_closed(tmp_path, mutate, code):
    path = tmp_path / "bad.streamdb"
    raw = bytearray()
    _streamdb(path, [(1, b"body")])
    raw.extend(path.read_bytes())
    mutate(raw)
    path.write_bytes(raw)

    with pytest.raises(StreamDbError) as raised:
        StreamDbIndex.from_file(path)
    assert raised.value.code == code


def test_index_change_and_foreign_entry_block_chunk_read(tmp_path):
    path = tmp_path / "one.streamdb"
    _streamdb(path, [(1, b"body"), (2, b"next")])
    index = StreamDbIndex.from_file(path)
    raw = bytearray(path.read_bytes())
    raw[0x20] ^= 1
    path.write_bytes(raw)

    with pytest.raises(StreamDbError, match="streamdb_index_changed"):
        read_stream_chunk(path, index, index.entries[0])

    other_path = tmp_path / "other.streamdb"
    _streamdb(other_path, [(3, b"body")])
    other = StreamDbIndex.from_file(other_path)
    with pytest.raises(StreamDbError, match="streamdb_entry_foreign"):
        read_stream_chunk(other_path, other, index.entries[0])
