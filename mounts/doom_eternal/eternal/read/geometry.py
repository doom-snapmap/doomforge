"""Checked Eternal LOD0 geometry resolution from explicit stream databases."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import stat
import struct
from types import MappingProxyType
from typing import Any

from mounts.doom_eternal.eternal.read.resources import ResourceEntry
from mounts.doom_eternal.eternal.read.streamdb import StreamDbError, StreamDbEntry, StreamDbIndex, locate_stream_chunk
from mounts.doom_eternal.eternal.read.eternal_md6 import (
    calculate_streamdb_index as _calculate_streamdb_index,
    parse_mesh_stub as _parse_mesh_stub,
)


class GeometrySourceError(ValueError):
    """A model stub or stream chunk could not be resolved exactly."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def _fail(code: str, message: str) -> GeometrySourceError:
    return GeometrySourceError(code, message)


@dataclass(frozen=True)
class StreamDbIdentity:
    """Portable full-file identity for one bound stream database."""

    identity: str
    filename: str
    bytes: int
    sha256: str

    def archive_row(self) -> dict[str, str]:
        return {"identity": self.identity, "sha256": self.sha256}

    def receipt(self) -> dict[str, object]:
        return {
            "identity": self.identity,
            "filename": self.filename,
            "bytes": self.bytes,
            "sha256": self.sha256,
        }


def _stream_identity(value: object, label: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or "/" in value
        or "\\" in value
        or "\x00" in value
    ):
        raise _fail(
            "geometry_stream_identity_invalid",
            f"{label} must be a portable nonempty identity",
        )
    return value


def _stat_identity(info: os.stat_result) -> tuple[int, int, int, int]:
    return (
        info.st_size,
        info.st_dev,
        info.st_ino,
        info.st_mtime_ns,
    )


def _open_stream_descriptor(
    path: Path,
) -> tuple[int, tuple[int, int, int, int]]:
    flags = os.O_RDONLY
    flags |= getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = -1
    try:
        named = os.lstat(path)
        if stat.S_ISLNK(named.st_mode) or not stat.S_ISREG(named.st_mode):
            raise OSError("not a regular non-symlink file")
        descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        if (
            not stat.S_ISREG(opened.st_mode)
            or (opened.st_dev, opened.st_ino)
            != (named.st_dev, named.st_ino)
        ):
            raise OSError("stream database identity differs after open")
        return descriptor, _stat_identity(opened)
    except OSError as exc:
        if descriptor >= 0:
            os.close(descriptor)
        raise _fail(
            "geometry_stream_unavailable",
            "stream database cannot be read as one exact file identity",
        ) from exc


def _read_exact_descriptor(
    descriptor: int,
    size: int,
    *,
    label: str,
) -> bytes:
    chunks = []
    remaining = size
    while remaining:
        chunk = os.read(descriptor, min(remaining, 8 * 1024 * 1024))
        if not chunk:
            raise _fail(
                "geometry_stream_changed",
                f"stream database ended while reading {label}",
            )
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _index_from_descriptor(
    descriptor: int,
    *,
    filename: str,
    archive_size: int,
) -> StreamDbIndex:
    os.lseek(descriptor, 0, os.SEEK_SET)
    header = _read_exact_descriptor(
        descriptor,
        0x20,
        label="its index header",
    )
    entry_count = struct.unpack_from("<I", header, 0x18)[0]
    if (
        entry_count == 0
        or entry_count > (archive_size - 0x20) // 0x10
    ):
        raise _fail(
            "streamdb_layout_invalid",
            "stream database table exceeds its bound archive identity",
        )
    table = _read_exact_descriptor(
        descriptor,
        entry_count * 0x10,
        label="its index table",
    )
    try:
        return StreamDbIndex._from_index_snapshot(
            header + table,
            filename=filename,
            archive_size=archive_size,
        )
    except StreamDbError as exc:
        raise _fail(exc.code, str(exc)) from exc


def _hash_descriptor(descriptor: int, size: int) -> str:
    os.lseek(descriptor, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    remaining = size
    while remaining:
        chunk = os.read(descriptor, min(remaining, 8 * 1024 * 1024))
        if not chunk:
            raise _fail(
                "geometry_stream_changed",
                "stream database ended during its full-file hash",
            )
        digest.update(chunk)
        remaining -= len(chunk)
    return digest.hexdigest()


def _verify_file_identity(
    path: Path,
    descriptor: int,
    expected: tuple[int, int, int, int],
) -> None:
    try:
        opened = os.fstat(descriptor)
        named = os.lstat(path)
    except OSError as exc:
        raise _fail(
            "geometry_stream_changed",
            "stream database path or opened identity became unavailable",
        ) from exc
    if (
        stat.S_ISLNK(named.st_mode)
        or not stat.S_ISREG(named.st_mode)
        or _stat_identity(opened) != expected
        or _stat_identity(named) != expected
    ):
        raise _fail(
            "geometry_stream_changed",
            "stream database identity changed during its bound operation",
        )


@dataclass(frozen=True, init=False)
class StreamDbSource:
    """One bounded-memory, full-hash-bound stream database source."""

    path: Path | None
    index: StreamDbIndex
    identity: StreamDbIdentity
    _body: bytes | None = field(repr=False, compare=False)
    _file_identity: tuple[int, int, int, int] | None = field(
        repr=False,
        compare=False,
    )

    def _validate_binding(self) -> None:
        if (
            type(self.index) is not StreamDbIndex
            or type(self.identity) is not StreamDbIdentity
            or self.identity.filename != self.index.filename
            or self.index.archive_size != self.identity.bytes
        ):
            raise _fail(
                "geometry_stream_binding_invalid",
                "stream source index, body, and full-file identity differ",
            )
        _stream_identity(self.identity.identity, "stream archive identity")
        _stream_identity(self.identity.filename, "stream archive filename")
        if (
            (self.path is None) != (self._file_identity is None)
            or (self.path is None) != (self._body is not None)
        ):
            raise _fail(
                "geometry_stream_binding_invalid",
                "stream source path and filesystem identity are inconsistent",
            )
        if self._body is not None and (
            type(self._body) is not bytes
            or not self._body
            or self.identity.bytes != len(self._body)
            or self.identity.sha256 != hashlib.sha256(self._body).hexdigest()
            or StreamDbIndex.from_bytes(
                self._body,
                filename=self.identity.filename,
            )
            != self.index
        ):
            raise _fail(
                "geometry_stream_binding_invalid",
                "in-memory stream source index, body, and identity differ",
            )
        if self.path is not None and (
            not self.path.is_absolute() or ".." in self.path.parts
        ):
            raise _fail(
                "geometry_stream_path_invalid",
                "stream database path must be absolute and traversal-free",
            )

    @classmethod
    def from_file(
        cls,
        path: str | os.PathLike[str],
        *,
        identity: str | None = None,
    ) -> "StreamDbSource":
        absolute = Path(os.path.abspath(os.fspath(path)))
        if not absolute.is_absolute() or ".." in absolute.parts:
            raise _fail(
                "geometry_stream_path_invalid",
                "stream database path must be absolute and traversal-free",
            )
        canonical_identity = _stream_identity(
            absolute.name if identity is None else identity,
            "stream archive identity",
        )
        descriptor, file_identity = _open_stream_descriptor(absolute)
        try:
            index = _index_from_descriptor(
                descriptor,
                filename=absolute.name,
                archive_size=file_identity[0],
            )
            digest = _hash_descriptor(descriptor, file_identity[0])
            _verify_file_identity(
                absolute,
                descriptor,
                file_identity,
            )
        finally:
            os.close(descriptor)
        result = object.__new__(cls)
        object.__setattr__(result, "path", absolute)
        object.__setattr__(result, "index", index)
        object.__setattr__(
            result,
            "identity",
            StreamDbIdentity(
                identity=canonical_identity,
                filename=absolute.name,
                bytes=file_identity[0],
                sha256=digest,
            ),
        )
        object.__setattr__(result, "_body", None)
        object.__setattr__(result, "_file_identity", file_identity)
        result._validate_binding()
        return result

    @classmethod
    def from_bytes(
        cls,
        raw: bytes,
        *,
        identity: str,
        filename: str,
    ) -> "StreamDbSource":
        if type(raw) is not bytes or not raw:
            raise _fail(
                "geometry_stream_body_invalid",
                "stream database fixture must be nonempty exact bytes",
            )
        canonical_identity = _stream_identity(
            identity, "stream archive identity"
        )
        canonical_filename = _stream_identity(
            filename, "stream archive filename"
        )
        index = StreamDbIndex.from_bytes(raw, filename=canonical_filename)
        result = object.__new__(cls)
        object.__setattr__(result, "path", None)
        object.__setattr__(result, "index", index)
        object.__setattr__(
            result,
            "identity",
            StreamDbIdentity(
                identity=canonical_identity,
                filename=canonical_filename,
                bytes=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
            ),
        )
        object.__setattr__(result, "_body", raw)
        object.__setattr__(result, "_file_identity", None)
        result._validate_binding()
        return result

    def read_chunk(self, entry: StreamDbEntry) -> bytes:
        if (
            not isinstance(entry, StreamDbEntry)
            or entry.index < 0
            or entry.index >= len(self.index.entries)
            or self.index.entries[entry.index] != entry
        ):
            raise _fail(
                "geometry_stream_entry_foreign",
                "stream entry does not belong to this bound source",
            )
        if self._body is not None:
            chunk = self._body[
                entry.offset : entry.offset + entry.compressed_size
            ]
        else:
            assert self.path is not None
            assert self._file_identity is not None
            descriptor, current_identity = _open_stream_descriptor(self.path)
            try:
                if current_identity != self._file_identity:
                    raise _fail(
                        "geometry_stream_changed",
                        "stream database identity differs before chunk read",
                    )
                current_index = _index_from_descriptor(
                    descriptor,
                    filename=self.identity.filename,
                    archive_size=self.identity.bytes,
                )
                if current_index != self.index:
                    raise _fail(
                        "geometry_stream_changed",
                        "stream database index differs before chunk read",
                    )
                os.lseek(descriptor, entry.offset, os.SEEK_SET)
                chunk = _read_exact_descriptor(
                    descriptor,
                    entry.compressed_size,
                    label=f"stream entry {entry.index}",
                )
                _verify_file_identity(
                    self.path,
                    descriptor,
                    self._file_identity,
                )
            finally:
                os.close(descriptor)
        if len(chunk) != entry.compressed_size:
            raise _fail(
                "geometry_stream_changed",
                "bound stream snapshot ended during a chunk read",
            )
        return chunk

    def index_snapshot(self) -> bytes:
        """Return the exact hash-bound stream index authority bytes."""

        snapshot_size = 0x20 + len(self.index.entries) * 0x10
        if self._body is not None:
            snapshot = self._body[:snapshot_size]
        else:
            assert self.path is not None
            assert self._file_identity is not None
            descriptor, current_identity = _open_stream_descriptor(self.path)
            try:
                if current_identity != self._file_identity:
                    raise _fail(
                        "geometry_stream_changed",
                        "stream database identity differs before index read",
                    )
                os.lseek(descriptor, 0, os.SEEK_SET)
                snapshot = _read_exact_descriptor(
                    descriptor,
                    snapshot_size,
                    label="its exact index snapshot",
                )
                _verify_file_identity(
                    self.path,
                    descriptor,
                    self._file_identity,
                )
            finally:
                os.close(descriptor)
        try:
            parsed = StreamDbIndex.from_index_snapshot(
                snapshot,
                filename=self.identity.filename,
                archive_size=self.identity.bytes,
            )
        except StreamDbError as exc:
            raise _fail(exc.code, str(exc)) from exc
        if parsed != self.index:
            raise _fail(
                "geometry_stream_changed",
                "stream database index snapshot differs from its binding",
            )
        return snapshot

    def verify_unchanged(self) -> None:
        if self._body is not None:
            if (
                len(self._body) != self.identity.bytes
                or hashlib.sha256(self._body).hexdigest()
                != self.identity.sha256
            ):
                raise _fail(
                    "geometry_stream_changed",
                    "bound stream snapshot no longer matches its full-file identity",
                )
            return
        assert self.path is not None
        assert self._file_identity is not None
        descriptor, current_identity = _open_stream_descriptor(self.path)
        try:
            if current_identity != self._file_identity:
                raise _fail(
                    "geometry_stream_changed",
                    "stream database identity differs before final verification",
                )
            current_index = _index_from_descriptor(
                descriptor,
                filename=self.identity.filename,
                archive_size=self.identity.bytes,
            )
            digest = _hash_descriptor(descriptor, self.identity.bytes)
            _verify_file_identity(
                self.path,
                descriptor,
                self._file_identity,
            )
        finally:
            os.close(descriptor)
        if current_index != self.index or digest != self.identity.sha256:
            raise _fail(
                "geometry_stream_changed",
                "stream database index or full-file hash changed",
            )


@dataclass(frozen=True)
class ResolvedGeometry:
    """Decoded LOD0 body plus exact retained cold-replay authorities."""

    body: bytes
    index_snapshot: bytes
    receipt: Mapping[str, Any]
    stored_body: bytes = b""
    decoder_body: bytes = b""
    stream_index_snapshots: Mapping[str, bytes] = field(
        default_factory=lambda: MappingProxyType({})
    )


OodleDecoder = Callable[[bytes, int, int], bytes]


def _positive_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _fail(
            "geometry_stub_layout_invalid",
            f"{label} must be a positive integer",
        )
    return value


def resolve_lod0_geometry(
    mesh_entry: ResourceEntry,
    mesh_stub_body: bytes,
    stream_sources: Sequence[StreamDbSource],
    *,
    oodle_decoder: OodleDecoder,
) -> ResolvedGeometry:
    """Resolve one source mesh's exact LOD0 stream payload."""

    if (
        not isinstance(mesh_entry, ResourceEntry)
        or mesh_entry.asset_type != "baseModel"
        or not mesh_entry.name.casefold().endswith(".md6mesh")
    ):
        raise _fail(
            "geometry_mesh_entry_invalid",
            "LOD0 resolution requires one baseModel .md6mesh entry",
        )
    if type(mesh_stub_body) is not bytes or not mesh_stub_body:
        raise _fail(
            "geometry_stub_body_invalid",
            "mesh stub must be nonempty exact bytes",
        )
    if isinstance(stream_sources, (str, bytes, bytearray)) or not isinstance(
        stream_sources, Sequence
    ) or not stream_sources:
        raise _fail(
            "geometry_stream_set_invalid",
            "at least one explicit StreamDbSource is required",
        )
    if not callable(oodle_decoder):
        raise _fail(
            "geometry_decoder_invalid",
            "LOD0 resolution requires an explicit Oodle decoder",
        )
    decoder_identity = getattr(oodle_decoder, "identity", None)
    receipt_method = getattr(decoder_identity, "receipt", None)
    if not callable(receipt_method):
        raise _fail(
            "geometry_decoder_identity_invalid",
            "Oodle decoder must expose its exact library identity",
        )
    candidate_receipt = receipt_method()
    if (
        type(candidate_receipt) is not dict
        or set(candidate_receipt) != {"filename", "bytes", "sha256"}
        or not isinstance(candidate_receipt["filename"], str)
        or not candidate_receipt["filename"]
        or type(candidate_receipt["bytes"]) is not int
        or candidate_receipt["bytes"] <= 0
        or not isinstance(candidate_receipt["sha256"], str)
        or len(candidate_receipt["sha256"]) != 64
        or any(
            character not in "0123456789abcdef"
            for character in candidate_receipt["sha256"]
        )
    ):
        raise _fail(
            "geometry_decoder_identity_invalid",
            "Oodle decoder identity receipt has an invalid shape",
        )
    decoder_receipt = dict(candidate_receipt)
    sources: dict[str, StreamDbSource] = {}
    indexes = []
    for source in stream_sources:
        if type(source) is not StreamDbSource:
            raise _fail(
                "geometry_stream_set_invalid",
                "stream source set contains a foreign value",
            )
        folded = source.index.filename.casefold()
        if folded in sources:
            raise _fail(
                "geometry_stream_filename_duplicate",
                f"duplicate stream filename {source.index.filename}",
            )
        if source.identity.filename != source.index.filename:
            raise _fail(
                "geometry_stream_filename_mismatch",
                "stream source identity and parsed index filename differ",
            )
        sources[folded] = source
        indexes.append(source.index)

    try:
        stub = _parse_mesh_stub(mesh_stub_body)
    except Exception as exc:
        raise _fail(
            "geometry_stub_parse_failed",
            "maintained Eternal mesh-stub parser rejected the source body",
        ) from exc
    if not isinstance(stub, dict):
        raise _fail(
            "geometry_stub_parse_failed",
            "mesh-stub parser returned an unsupported value",
        )
    layouts = stub.get("layout")
    meshes = stub.get("meshes")
    if (
        not isinstance(layouts, list)
        or not layouts
        or not isinstance(layouts[0], dict)
        or not isinstance(meshes, list)
        or not meshes
    ):
        raise _fail(
            "geometry_stub_layout_invalid",
            "mesh stub has no LOD0 layout or mesh inventory",
        )
    layout = layouts[0]
    compressed_size = _positive_int(
        layout.get("comp"), "LOD0 compressed size"
    )
    decoded_size = _positive_int(
        layout.get("decomp"), "LOD0 decoded size"
    )
    file_id = _calculate_streamdb_index(mesh_entry.stream_hash)
    try:
        located = locate_stream_chunk(
            indexes,
            file_id=file_id,
            compressed_size=compressed_size,
        )
    except StreamDbError as exc:
        raise _fail(exc.code, str(exc)) from exc
    source = sources[located.streamdb.filename.casefold()]
    stream_index_snapshots = {
        candidate.identity.identity: candidate.index_snapshot()
        for candidate in stream_sources
    }
    index_snapshot = stream_index_snapshots[source.identity.identity]
    try:
        stored = source.read_chunk(located.entry)
    except GeometrySourceError:
        raise
    except StreamDbError as exc:
        raise _fail(exc.code, str(exc)) from exc
    try:
        body = oodle_decoder(stored, decoded_size, 2)
    except Exception as exc:
        raise _fail(
            "geometry_stream_decode_failed",
            "Oodle decoder rejected the exact LOD0 stream chunk",
        ) from exc
    if type(body) is not bytes or len(body) != decoded_size:
        raise _fail(
            "geometry_stream_decode_size_mismatch",
            f"decoded LOD0 body is not exactly {decoded_size} bytes",
        )
    skeleton_name = stub.get("skl")
    if not isinstance(skeleton_name, str) or not skeleton_name:
        raise _fail(
            "geometry_stub_skeleton_invalid",
            "mesh stub has no source skeleton identity",
        )
    for candidate in stream_sources:
        candidate.verify_unchanged()
    read_decoder_body = getattr(
        oodle_decoder,
        "read_library_body",
        None,
    )
    decoder_body = (
        read_decoder_body()
        if callable(read_decoder_body)
        else b""
    )
    receipt = {
        "schema": "doomforge.eternal-lod0-resolution.v1",
        "decoder": decoder_receipt,
        "mesh_resource": {
            "archive_entry_index": mesh_entry.index,
            "asset_type": mesh_entry.asset_type,
            "name": mesh_entry.name,
            "stream_hash": f"{mesh_entry.stream_hash:016x}",
            "stub_sha256": hashlib.sha256(mesh_stub_body).hexdigest(),
            "skeleton_name": skeleton_name,
            "mesh_group_count": len(meshes),
        },
        "stream": {
            "archive": source.identity.receipt(),
            **located.streamdb.receipt(),
            "index_snapshot": {
                "node_id": (
                    f"streamdb:{source.identity.identity}:index-snapshot"
                ),
                "logical_path": (
                    "streamdb-indexes/"
                    f"{source.identity.identity}.index"
                ),
                "bytes": len(index_snapshot),
                "sha256": hashlib.sha256(index_snapshot).hexdigest(),
            },
            "entry_index": located.entry.index,
            "file_id": f"{file_id:016x}",
            "compressed_bytes": compressed_size,
            "decoded_bytes": decoded_size,
            "stored_sha256": hashlib.sha256(stored).hexdigest(),
            "decoded_sha256": hashlib.sha256(body).hexdigest(),
            "compression": 2,
        },
    }
    return ResolvedGeometry(
        body=body,
        index_snapshot=index_snapshot,
        receipt=MappingProxyType(receipt),
        stored_body=stored,
        decoder_body=decoder_body,
        stream_index_snapshots=MappingProxyType(
            dict(sorted(stream_index_snapshots.items()))
        ),
    )


__all__ = [
    "GeometrySourceError",
    "ResolvedGeometry",
    "StreamDbIdentity",
    "StreamDbSource",
    "resolve_lod0_geometry",
]
