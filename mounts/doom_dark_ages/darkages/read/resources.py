"""Read the typed index and inline bodies of Dark Ages IDCL v13 archives."""

from __future__ import annotations

from array import array
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from struct import Struct

from farmhash import Fingerprint64


_HEADER_SIZE = 0x70
_SIGNATURE = Struct("<4sI")
_COUNTS = Struct("<4I")
_REGIONS = Struct("<7Q")
_ROW = Struct("<24xQQ16xQQQ16xQI4xH18xH10x")
_DEPENDENCY = Struct("<QQ16x")
_U32 = Struct("<I")
_U64 = Struct("<Q")

BodyDecoder = Callable[[bytes, int, int], bytes]


class ResourceArchiveError(ValueError):
    """The archive or the requested body could not be read."""


@dataclass(frozen=True, slots=True)
class ResourceEntry:
    index: int
    asset_type: str
    name: str
    data_offset: int
    stored_size: int
    size: int
    stream_hash: int
    resource_version: int
    compression: int
    _first_dependency: int
    _dependency_count: int


@dataclass(frozen=True, slots=True)
class ResourceDependency:
    asset_type: str
    name: str


def _identity(stat: os.stat_result) -> tuple[int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _strings(raw: memoryview) -> tuple[str, ...]:
    if len(raw) < 8:
        raise ResourceArchiveError("truncated string table")
    count = _U64.unpack_from(raw)[0]
    start = 8 + count * 8
    if start > len(raw):
        raise ResourceArchiveError("truncated string offsets")
    offsets = [offset for (offset,) in _U64.iter_unpack(raw[8:start])]
    body = bytes(raw[start:])
    offsets.append(len(body))
    if offsets[0] != 0:
        raise ResourceArchiveError("invalid initial string offset")
    values = []
    for left, right in zip(offsets, offsets[1:]):
        if not left < right <= len(body):
            raise ResourceArchiveError("invalid string extent")
        value, separator, padding = body[left:right].partition(b"\0")
        if not separator or padding.strip(b"\0"):
            raise ResourceArchiveError("invalid string terminator")
        try:
            values.append(value.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise ResourceArchiveError("invalid UTF-8 string") from exc
    return tuple(values)


@dataclass(frozen=True, slots=True)
class ResourceArchive:
    path: Path
    mask_hash: int
    entries: tuple[ResourceEntry, ...]
    _strings: tuple[str, ...]
    _raw_deps: bytes
    _dependency_indexes: array
    _identity: tuple[int, int, int, int]

    @classmethod
    def from_file(cls, path: str | Path) -> ResourceArchive:
        path = Path(path).resolve()
        with path.open("rb") as archive:
            identity = _identity(os.fstat(archive.fileno()))
            header = archive.read(_HEADER_SIZE)
            if len(header) != _HEADER_SIZE or _SIGNATURE.unpack_from(header) != (b"IDCL", 13):
                raise ResourceArchiveError("expected a Dark Ages IDCL v13 header")
            count, dep_count, dep_indexes, name_indexes = _COUNTS.unpack_from(header, 0x20)
            names_size, names, names_end, rows, deps, indexes, bodies = _REGIONS.unpack_from(header, 0x38)
            paths = indexes + dep_indexes * 4
            end = paths + name_indexes * 8
            if not (
                rows == _HEADER_SIZE
                and names == rows + count * _ROW.size
                and names_end == names + names_size
                and deps == names_end
                and indexes == deps + dep_count * _DEPENDENCY.size
                and end <= bodies <= identity[2]
            ):
                raise ResourceArchiveError("invalid archive table extents")
            marker_end = end + 4
            if marker_end > bodies:
                raise ResourceArchiveError("truncated IDCL metadata marker")
            archive.seek(0)
            raw = memoryview(archive.read(marker_end))
            if len(raw) != marker_end or raw[end:marker_end] != b"IDCL":
                raise ResourceArchiveError("missing IDCL metadata marker")
            if _identity(os.fstat(archive.fileno())) != identity:
                raise ResourceArchiveError("archive changed during indexing")

        strings = _strings(raw[names:deps])
        n_strings = len(strings)
        raw_deps = bytes(raw[deps:indexes])
        for asset_type, name in _DEPENDENCY.iter_unpack(raw_deps):
            if asset_type >= n_strings or name >= n_strings:
                raise ResourceArchiveError("dependency references an unknown string")
        dep_ids = array("I")
        dep_ids.frombytes(raw[indexes:paths])
        if sys.byteorder != "little":
            dep_ids.byteswap()
        path_ids = array("Q")
        path_ids.frombytes(raw[paths:end])
        if sys.byteorder != "little":
            path_ids.byteswap()
        if (dep_ids and max(dep_ids) >= dep_count) or (path_ids and max(path_ids) >= n_strings):
            raise ResourceArchiveError("archive index outside its table")
        intern = sys.intern
        n_path_ids = len(path_ids)
        file_size = identity[2]
        entries = []
        append = entries.append
        for index, row in enumerate(_ROW.iter_unpack(raw[rows:names])):
            first_dep, pair, offset, stored, size, stream_hash, version, mode, num_deps = row
            if pair + 1 >= n_path_ids or first_dep + num_deps > dep_indexes:
                raise ResourceArchiveError(f"entry {index} references a missing index")
            if offset < bodies or offset + stored > file_size:
                raise ResourceArchiveError(f"entry {index} body outside archive")
            if mode == 0 and stored != size:
                raise ResourceArchiveError(f"entry {index} has inconsistent raw sizes")
            append(ResourceEntry(
                index, intern(strings[path_ids[pair]]), strings[path_ids[pair + 1]], offset, stored,
                size, stream_hash, version, mode, first_dep, num_deps,
            ))
        mask_hash = Fingerprint64(raw[rows:marker_end])
        return cls(path, mask_hash, tuple(entries), strings, raw_deps, dep_ids, identity)

    def _check_entry(self, entry: ResourceEntry) -> None:
        if not 0 <= entry.index < len(self.entries) or self.entries[entry.index] is not entry:
            raise ResourceArchiveError("entry belongs to a different archive")

    def dependencies_for(self, entry: ResourceEntry) -> tuple[ResourceDependency, ...]:
        self._check_entry(entry)
        first = entry._first_dependency
        ids = self._dependency_indexes[first:first + entry._dependency_count]
        strings = self._strings
        raw_deps = self._raw_deps
        stride = _DEPENDENCY.size
        unpack = _DEPENDENCY.unpack_from
        intern = sys.intern
        out = []
        for idx in ids:
            asset_type, name = unpack(raw_deps, idx * stride)
            out.append(ResourceDependency(intern(strings[asset_type]), strings[name]))
        return tuple(out)

    def read(self, entry: ResourceEntry, decoder: BodyDecoder | None = None) -> bytes:
        self._check_entry(entry)
        if entry.compression not in (0, 2):
            raise ResourceArchiveError(f"unsupported inline compression mode {entry.compression}")
        if entry.compression == 2 and decoder is None:
            raise ResourceArchiveError("mode 2 body requires an Oodle decoder")
        with self.path.open("rb") as archive:
            if _identity(os.fstat(archive.fileno())) != self._identity:
                raise ResourceArchiveError("archive changed since indexing")
            archive.seek(entry.data_offset)
            stored = archive.read(entry.stored_size)
            if _identity(os.fstat(archive.fileno())) != self._identity:
                raise ResourceArchiveError("archive changed during body read")
        if len(stored) != entry.stored_size:
            raise ResourceArchiveError("truncated resource body")
        if entry.compression == 0:
            return stored
        assert decoder is not None
        decoded = decoder(stored, entry.size, entry.compression)
        if not isinstance(decoded, bytes) or len(decoded) != entry.size:
            raise ResourceArchiveError("decoded body has an unexpected size")
        return decoded
