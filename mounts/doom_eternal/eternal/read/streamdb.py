"""Strict reader for Eternal model-stream ``.streamdb`` indexes and chunks."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat
import struct
from types import MappingProxyType
from typing import Mapping, Sequence


_HEADER_SIZE = 0x20
_ENTRY_SIZE = 0x10
_MAGIC = 0x61C7F32E29C2A550


class StreamDbError(ValueError):
    """A stream index or exact chunk resolution failed closed."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def _fail(code: str, message: str) -> StreamDbError:
    return StreamDbError(code, message)


@dataclass(frozen=True)
class StreamDbEntry:
    index: int
    file_id: int
    offset_units: int
    compressed_size: int

    @property
    def offset(self) -> int:
        return self.offset_units * 16


@dataclass(frozen=True)
class StreamDbIndex:
    """Validated immutable projection of one stream database index."""

    filename: str
    archive_size: int
    data_offset: int
    flags: int
    index_sha256: str
    entries: tuple[StreamDbEntry, ...]
    _by_identity: Mapping[tuple[int, int], tuple[StreamDbEntry, ...]]

    @classmethod
    def _from_index_snapshot(
        cls,
        index_bytes: bytes,
        *,
        filename: str,
        archive_size: int,
    ) -> "StreamDbIndex":
        if type(index_bytes) is not bytes:
            raise _fail(
                "streamdb_bytes_invalid",
                "stream database index snapshot must be exact bytes",
            )
        if (
            not isinstance(filename, str)
            or not filename
            or filename != filename.strip()
            or "/" in filename
            or "\\" in filename
            or "\x00" in filename
        ):
            raise _fail(
                "streamdb_filename_invalid",
                "stream database filename must be a portable basename",
            )
        if (
            isinstance(archive_size, bool)
            or not isinstance(archive_size, int)
            or archive_size < _HEADER_SIZE
        ):
            raise _fail(
                "streamdb_layout_invalid",
                "stream database archive size is invalid",
            )
        if len(index_bytes) < _HEADER_SIZE:
            raise _fail(
                "streamdb_header_truncated",
                "stream database has no complete header",
            )
        header = index_bytes[:_HEADER_SIZE]
        (
            magic,
            data_offset,
            reserved_a,
            reserved_b,
            reserved_c,
            entry_count,
            flags,
        ) = struct.unpack("<QIIIIII", header)
        if magic != _MAGIC:
            raise _fail(
                "streamdb_magic_unsupported",
                f"unexpected stream database magic 0x{magic:016x}",
            )
        if any((reserved_a, reserved_b, reserved_c)):
            raise _fail(
                "streamdb_header_unsupported",
                "reserved stream database header fields are nonzero",
            )
        table_size = entry_count * _ENTRY_SIZE
        table_end = _HEADER_SIZE + table_size
        if (
            entry_count == 0
            or data_offset < table_end
            or data_offset > archive_size
        ):
            raise _fail(
                "streamdb_layout_invalid",
                "stream database table/data boundary is invalid",
            )
        table = index_bytes[_HEADER_SIZE:table_end]
        if len(table) != table_size:
            raise _fail(
                "streamdb_index_truncated",
                "stream database entry table is truncated",
            )

        entries = []
        by_identity: dict[
            tuple[int, int], list[StreamDbEntry]
        ] = {}
        ranges = []
        for entry_index, (file_id, offset_units, compressed_size) in enumerate(
            struct.iter_unpack("<QII", table)
        ):
            offset = offset_units * 16
            if (
                file_id == 0
                or offset < data_offset
                or offset > archive_size
                or compressed_size > archive_size - offset
            ):
                raise _fail(
                    "streamdb_entry_invalid",
                    f"stream entry {entry_index} has invalid identity or bounds",
                )
            entry = StreamDbEntry(
                index=entry_index,
                file_id=file_id,
                offset_units=offset_units,
                compressed_size=compressed_size,
            )
            entries.append(entry)
            by_identity.setdefault(
                (file_id, compressed_size), []
            ).append(entry)
            if compressed_size:
                ranges.append((offset, offset + compressed_size, entry_index))
        ranges.sort()
        for left, right in zip(ranges, ranges[1:]):
            if right[0] < left[1]:
                raise _fail(
                    "streamdb_chunk_overlap",
                    f"stream entries {left[2]} and {right[2]} overlap",
                )
        return cls(
            filename=filename,
            archive_size=archive_size,
            data_offset=data_offset,
            flags=flags,
            index_sha256=hashlib.sha256(header + table).hexdigest(),
            entries=tuple(entries),
            _by_identity=MappingProxyType(
                {
                    key: tuple(rows)
                    for key, rows in sorted(by_identity.items())
                }
            ),
        )

    @classmethod
    def from_index_snapshot(
        cls,
        index_bytes: bytes,
        *,
        filename: str,
        archive_size: int,
    ) -> "StreamDbIndex":
        """Parse one exact header-plus-entry-table index snapshot."""

        parsed = cls._from_index_snapshot(
            index_bytes,
            filename=filename,
            archive_size=archive_size,
        )
        expected_bytes = _HEADER_SIZE + len(parsed.entries) * _ENTRY_SIZE
        if (
            len(index_bytes) != expected_bytes
            or hashlib.sha256(index_bytes).hexdigest()
            != parsed.index_sha256
        ):
            raise _fail(
                "streamdb_index_snapshot_invalid",
                "stream database index snapshot is not the exact "
                "header-plus-entry-table authority",
            )
        return parsed

    @classmethod
    def from_bytes(
        cls,
        raw: bytes,
        *,
        filename: str,
    ) -> "StreamDbIndex":
        """Parse an index and its bounds from one exact archive snapshot."""

        if type(raw) is not bytes:
            raise _fail(
                "streamdb_bytes_invalid",
                "stream database snapshot must be exact bytes",
            )
        return cls._from_index_snapshot(
            raw,
            filename=filename,
            archive_size=len(raw),
        )

    @classmethod
    def from_file(
        cls, path: str | os.PathLike[str]
    ) -> "StreamDbIndex":
        archive = Path(path)
        try:
            info = archive.stat()
            if not stat.S_ISREG(info.st_mode):
                raise OSError("not a regular file")
            with archive.open("rb") as handle:
                header = handle.read(_HEADER_SIZE)
                if len(header) != _HEADER_SIZE:
                    raise _fail(
                        "streamdb_header_truncated",
                        "stream database has no complete header",
                    )
                (
                    magic,
                    data_offset,
                    reserved_a,
                    reserved_b,
                    reserved_c,
                    entry_count,
                    flags,
                ) = struct.unpack("<QIIIIII", header)
                if magic != _MAGIC:
                    raise _fail(
                        "streamdb_magic_unsupported",
                        f"unexpected stream database magic 0x{magic:016x}",
                    )
                if any((reserved_a, reserved_b, reserved_c)):
                    raise _fail(
                        "streamdb_header_unsupported",
                        "reserved stream database header fields are nonzero",
                    )
                table_size = entry_count * _ENTRY_SIZE
                table_end = _HEADER_SIZE + table_size
                if (
                    entry_count == 0
                    or data_offset < table_end
                    or data_offset > info.st_size
                ):
                    raise _fail(
                        "streamdb_layout_invalid",
                        "stream database table/data boundary is invalid",
                    )
                table = handle.read(table_size)
                if len(table) != table_size:
                    raise _fail(
                        "streamdb_index_truncated",
                        "stream database entry table is truncated",
                    )
                opened = os.fstat(handle.fileno())
        except StreamDbError:
            raise
        except (OSError, OverflowError) as exc:
            raise _fail(
                "streamdb_unavailable",
                "stream database is unavailable or not a regular file",
            ) from exc
        if (
            opened.st_size != info.st_size
            or opened.st_dev != info.st_dev
            or opened.st_ino != info.st_ino
        ):
            raise _fail(
                "streamdb_changed",
                "stream database identity changed while its index was read",
            )

        entries = []
        by_identity: dict[
            tuple[int, int], list[StreamDbEntry]
        ] = {}
        ranges = []
        for entry_index, (file_id, offset_units, compressed_size) in enumerate(
            struct.iter_unpack("<QII", table)
        ):
            offset = offset_units * 16
            if (
                file_id == 0
                or offset < data_offset
                or offset > info.st_size
                or compressed_size > info.st_size - offset
            ):
                raise _fail(
                    "streamdb_entry_invalid",
                    f"stream entry {entry_index} has invalid identity or bounds",
                )
            entry = StreamDbEntry(
                index=entry_index,
                file_id=file_id,
                offset_units=offset_units,
                compressed_size=compressed_size,
            )
            entries.append(entry)
            by_identity.setdefault(
                (file_id, compressed_size), []
            ).append(entry)
            if compressed_size:
                ranges.append((offset, offset + compressed_size, entry_index))
        ranges.sort()
        for left, right in zip(ranges, ranges[1:]):
            if right[0] < left[1]:
                raise _fail(
                    "streamdb_chunk_overlap",
                    f"stream entries {left[2]} and {right[2]} overlap",
                )
        return cls(
            filename=archive.name,
            archive_size=info.st_size,
            data_offset=data_offset,
            flags=flags,
            index_sha256=hashlib.sha256(header + table).hexdigest(),
            entries=tuple(entries),
            _by_identity=MappingProxyType(
                {
                    key: tuple(rows)
                    for key, rows in sorted(by_identity.items())
                }
            ),
        )

    def matching(
        self, file_id: int, compressed_size: int
    ) -> tuple[StreamDbEntry, ...]:
        if (
            isinstance(file_id, bool)
            or not isinstance(file_id, int)
            or not 0 < file_id <= 0xFFFFFFFFFFFFFFFF
            or isinstance(compressed_size, bool)
            or not isinstance(compressed_size, int)
            or compressed_size <= 0
        ):
            raise _fail(
                "streamdb_identity_invalid",
                "stream identity requires a nonzero uint64 id and positive size",
            )
        return self._by_identity.get((file_id, compressed_size), ())

    def receipt(self) -> dict[str, object]:
        return {
            "filename": self.filename,
            "archive_bytes": self.archive_size,
            "data_offset": self.data_offset,
            "flags": self.flags,
            "entry_count": len(self.entries),
            "empty_entry_count": sum(
                entry.compressed_size == 0 for entry in self.entries
            ),
            "index_sha256": self.index_sha256,
        }


@dataclass(frozen=True)
class LocatedStreamChunk:
    streamdb: StreamDbIndex
    entry: StreamDbEntry


def locate_stream_chunk(
    indexes: Sequence[StreamDbIndex],
    *,
    file_id: int,
    compressed_size: int,
) -> LocatedStreamChunk:
    """Resolve one exact model stream identity across explicit indexes."""

    if isinstance(indexes, (str, bytes, bytearray)) or not isinstance(
        indexes, Sequence
    ):
        raise _fail(
            "streamdb_index_set_invalid",
            "stream database indexes must be an explicit ordered sequence",
        )
    matches: list[LocatedStreamChunk] = []
    filenames = set()
    for index in indexes:
        if not isinstance(index, StreamDbIndex):
            raise _fail(
                "streamdb_index_set_invalid",
                "stream database index set contains a foreign value",
            )
        if index.filename.casefold() in filenames:
            raise _fail(
                "streamdb_filename_duplicate",
                f"stream database filename is duplicated: {index.filename}",
            )
        filenames.add(index.filename.casefold())
        matches.extend(
            LocatedStreamChunk(index, entry)
            for entry in index.matching(file_id, compressed_size)
        )
    if not matches:
        raise _fail(
            "streamdb_chunk_missing",
            f"no stream chunk matches FileID 0x{file_id:016x} "
            f"and {compressed_size} bytes",
        )
    if len(matches) != 1:
        raise _fail(
            "streamdb_chunk_ambiguous",
            f"{len(matches)} stream chunks match FileID 0x{file_id:016x} "
            f"and {compressed_size} bytes",
        )
    return matches[0]


def read_stream_chunk(
    path: str | os.PathLike[str],
    index: StreamDbIndex,
    entry: StreamDbEntry,
) -> bytes:
    """Read a chunk only after revalidating its exact index identity."""

    if not isinstance(index, StreamDbIndex) or not isinstance(
        entry, StreamDbEntry
    ):
        raise _fail(
            "streamdb_read_identity_invalid",
            "chunk read requires exact parsed index and entry values",
        )
    if (
        entry.index < 0
        or entry.index >= len(index.entries)
        or index.entries[entry.index] != entry
    ):
        raise _fail(
            "streamdb_entry_foreign",
            "stream entry does not belong to the supplied index",
        )
    archive = Path(path)
    if archive.name != index.filename:
        raise _fail(
            "streamdb_filename_mismatch",
            "stream database filename differs from the parsed index",
        )
    try:
        with archive.open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_size != index.archive_size
            ):
                raise OSError("stream database size or type differs")
            index_length = index.data_offset
            index_bytes = handle.read(index_length)
            if len(index_bytes) != index_length:
                raise OSError("stream database index changed or truncated")
            table_length = _HEADER_SIZE + len(index.entries) * _ENTRY_SIZE
            if (
                hashlib.sha256(index_bytes[:table_length]).hexdigest()
                != index.index_sha256
            ):
                raise _fail(
                    "streamdb_index_changed",
                    "stream database index digest differs",
                )
            handle.seek(entry.offset)
            chunk = handle.read(entry.compressed_size)
            after = os.fstat(handle.fileno())
    except StreamDbError:
        raise
    except OSError as exc:
        raise _fail(
            "streamdb_chunk_unavailable",
            "stream chunk cannot be read from the indexed file",
        ) from exc
    if (
        len(chunk) != entry.compressed_size
        or opened.st_size != after.st_size
        or opened.st_dev != after.st_dev
        or opened.st_ino != after.st_ino
    ):
        raise _fail(
            "streamdb_changed",
            "stream database changed while its chunk was read",
        )
    return chunk


__all__ = [
    "LocatedStreamChunk",
    "StreamDbEntry",
    "StreamDbError",
    "StreamDbIndex",
    "locate_stream_chunk",
    "read_stream_chunk",
]
