"""Strict reader for DOOM Eternal v12 ``.resources`` metadata.

The archive carries an exact dependency table in addition to its resource
inventory.  Doomforge uses that table as the first, source-authored closure
layer: substring matching selects candidates only, then typed dependencies
drive traversal.

This module does not know a game-install path and does not write extracted
bodies.  Callers supply an archive path and, for compressed entries, an Oodle
decoder.  Publication into the ignored SourceBundle object store is owned by
``doomforge.source``.
"""

from __future__ import annotations

from array import array
import dataclasses
import hashlib
import mmap
import os
import stat
import struct
import sys
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from types import MappingProxyType


_HEADER_SIZE = 0x7C
_ENTRY_SIZE = 0x90
_DEPENDENCY_SIZE = 0x20
_ENTRY_STRUCT = struct.Struct("<24xQQ16xQQQQQQI4xH18xH10x")
_DEP_STRUCT = struct.Struct("<QQIIII")
_MAGIC_IDCL = 0x4C434449
_SUPPORTED_VERSIONS = frozenset({12})

RESOURCE_DEPENDENCY = 2
EMBEDDED_DEPENDENCY = 5


class ResourceArchiveError(ValueError):
    """A stable fail-closed archive or dependency-census error."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def _fail(code: str, message: str) -> ResourceArchiveError:
    return ResourceArchiveError(code, message)


def _u16(raw: bytes, offset: int) -> int:
    return struct.unpack_from("<H", raw, offset)[0]


def _u32(raw: bytes, offset: int) -> int:
    return struct.unpack_from("<I", raw, offset)[0]


def _u64(raw: bytes, offset: int) -> int:
    return struct.unpack_from("<Q", raw, offset)[0]


def _checked_region(
    *,
    offset: int,
    size: int,
    limit: int,
    label: str,
) -> tuple[int, int]:
    if offset < 0 or size < 0 or offset > limit or size > limit - offset:
        raise _fail(
            "resource_bounds_invalid",
            f"{label} [{offset}, {offset + size}) is outside {limit} bytes",
        )
    return offset, offset + size


@dataclasses.dataclass(frozen=True, slots=True)
class ResourceEntry:
    """One indexed resource body and its dependency slice."""

    index: int
    asset_type: str
    name: str
    dependency_index: int
    dependency_count: int
    data_offset: int
    data_size: int
    uncompressed_size: int
    data_checksum: int
    timestamp: int
    stream_hash: int
    resource_version: int
    compression: int

    @property
    def key(self) -> tuple[str, str]:
        return self.asset_type, self.name


@dataclasses.dataclass(frozen=True, slots=True)
class ResourceDependency:
    """One typed dependency-table row."""

    index: int
    asset_type: str
    name: str
    kind: int
    marker: int
    resource_id_a: int
    resource_id_b: int

    @property
    def key(self) -> tuple[str, str]:
        return self.asset_type, self.name


@dataclasses.dataclass(frozen=True, slots=True)
class ResourceEdge:
    """A source entry's reference to a resource entry or embedded node."""

    source_index: int
    dependency_index: int
    kind: int
    target_index: int | None


@dataclasses.dataclass(frozen=True, slots=True)
class ResourceClosure:
    """Deterministic result of typed traversal from candidate entries."""

    entries: tuple[ResourceEntry, ...]
    embedded: tuple[ResourceDependency, ...]
    edges: tuple[ResourceEdge, ...]


def _folded_typed_decl_identity(
    entry: ResourceEntry,
) -> tuple[str, str] | None:
    """Return the case-folded type/name for one canonical decl resource."""

    prefix = "generated/decls/"
    suffix = ".decl"
    if (
        entry.asset_type != "rs_streamfile"
        or not entry.name.startswith(prefix)
        or not entry.name.endswith(suffix)
    ):
        return None
    relative = entry.name[len(prefix) : -len(suffix)]
    if "/" not in relative:
        return None
    decl_type, decl_name = relative.split("/", 1)
    if not decl_type or not decl_name:
        return None
    return decl_type.casefold(), decl_name.casefold()


@dataclasses.dataclass(frozen=True, slots=True)
class ResourceIndex:
    """Parsed metadata for one v12 resource archive."""

    archive_size: int
    version: int
    entries: tuple[ResourceEntry, ...]
    _strings: tuple[str, ...] = dataclasses.field(repr=False, compare=False)
    _raw_deps: bytes = dataclasses.field(repr=False, compare=False)
    _dep_ids: array = dataclasses.field(repr=False, compare=False)
    _entries_by_key: Mapping[tuple[str, str], tuple[ResourceEntry, ...]] | None = (
        dataclasses.field(default=None, repr=False, compare=False)
    )
    _decl_entries_by_folded_identity: Mapping[
        tuple[str, str], tuple[ResourceEntry, ...]
    ] | None = dataclasses.field(default=None, init=False, repr=False, compare=False)

    def _entries_map(self) -> Mapping[tuple[str, str], tuple[ResourceEntry, ...]]:
        mapping = self._entries_by_key
        if mapping is None:
            grouped: dict[tuple[str, str], list[ResourceEntry]] = defaultdict(list)
            for entry in self.entries:
                grouped[entry.key].append(entry)
            mapping = MappingProxyType(
                {
                    key: tuple(sorted(rows, key=lambda row: row.index))
                    for key, rows in grouped.items()
                }
            )
            object.__setattr__(self, "_entries_by_key", mapping)
        return mapping

    def _decl_entries_map(
        self,
    ) -> Mapping[tuple[str, str], tuple[ResourceEntry, ...]]:
        mapping = self._decl_entries_by_folded_identity
        if mapping is None:
            rows: dict[tuple[str, str], list[ResourceEntry]] = defaultdict(list)
            for entry in self.entries:
                identity = _folded_typed_decl_identity(entry)
                if identity is not None:
                    rows[identity].append(entry)
            mapping = MappingProxyType(
                {
                    key: tuple(sorted(values, key=lambda value: value.index))
                    for key, values in rows.items()
                }
            )
            object.__setattr__(self, "_decl_entries_by_folded_identity", mapping)
        return mapping

    def _decode_dependency(self, index: int) -> ResourceDependency:
        type_index, name_index, kind, marker, id_a, id_b = _DEP_STRUCT.unpack_from(
            self._raw_deps, index * _DEPENDENCY_SIZE
        )
        strings = self._strings
        return ResourceDependency(
            index=index,
            asset_type=sys.intern(strings[type_index]),
            name=strings[name_index],
            kind=kind,
            marker=marker,
            resource_id_a=id_a,
            resource_id_b=id_b,
        )

    @property
    def dependencies(self) -> tuple[ResourceDependency, ...]:
        count = len(self._raw_deps) // _DEPENDENCY_SIZE
        return tuple(self._decode_dependency(i) for i in range(count))

    @property
    def dependency_indexes(self) -> tuple[int, ...]:
        return tuple(self._dep_ids)

    @classmethod
    def from_file(
        cls,
        path: str | os.PathLike[str],
        *,
        tolerate_placeholders: bool = False,
    ) -> "ResourceIndex":
        archive = Path(path)
        try:
            info = archive.stat()
            if not stat.S_ISREG(info.st_mode):
                raise OSError("not a regular file")
            with archive.open("rb") as handle:
                header = handle.read(_HEADER_SIZE)
                if len(header) != _HEADER_SIZE:
                    raise _fail(
                        "resource_header_truncated",
                        "archive does not contain a complete header",
                    )
                metadata_size = _u64(header, 0x68)
                _checked_region(
                    offset=0,
                    size=metadata_size,
                    limit=info.st_size,
                    label="metadata",
                )
                handle.seek(0)
                metadata = handle.read(metadata_size)
                if len(metadata) != metadata_size:
                    raise _fail(
                        "resource_metadata_truncated",
                        "archive metadata changed or ended during read",
                    )
                opened = os.fstat(handle.fileno())
        except ResourceArchiveError:
            raise
        except OSError as exc:
            raise _fail(
                "resource_archive_unavailable",
                "resource archive is unavailable or not a regular file",
            ) from exc
        if (
            opened.st_size != info.st_size
            or opened.st_dev != info.st_dev
            or opened.st_ino != info.st_ino
        ):
            raise _fail(
                "resource_archive_changed",
                "resource archive identity changed while metadata was read",
            )
        return cls.from_metadata(
            metadata,
            archive_size=info.st_size,
            tolerate_placeholders=tolerate_placeholders,
        )

    @classmethod
    def from_metadata(
        cls,
        raw: bytes,
        *,
        archive_size: int | None = None,
        tolerate_placeholders: bool = False,
    ) -> "ResourceIndex":
        """Parse v12 metadata.

        ``tolerate_placeholders`` is for multi-archive census only: patch and
        level archives carry entries with an empty body (a name the archive
        lists but does not hold) and, rarely, an empty string.  Strict mode
        (the default, used by SourceBundle publication) rejects both; the
        tolerant mode keeps such entries with ``data_size == 0`` so a caller
        can resolve them from another archive.
        """
        if type(raw) is not bytes:
            raise _fail(
                "resource_metadata_type",
                "resource metadata must be immutable bytes",
            )
        if len(raw) < _HEADER_SIZE:
            raise _fail(
                "resource_header_truncated",
                "archive does not contain a complete header",
            )
        magic = _u32(raw, 0)
        version = _u32(raw, 4)
        if magic != _MAGIC_IDCL:
            raise _fail(
                "resource_magic_unsupported",
                f"expected IDCL magic, got 0x{magic:08x}",
            )
        if version not in _SUPPORTED_VERSIONS:
            raise _fail(
                "resource_version_unsupported",
                f"resource version {version} is not supported",
            )

        num_entries = _u32(raw, 0x20)
        num_dependencies = _u32(raw, 0x24)
        num_dependency_indexes = _u32(raw, 0x28)
        num_path_indexes = _u32(raw, 0x2C)
        strings_offset = _u64(raw, 0x40)
        entries_offset = _u64(raw, 0x50)
        dependencies_offset = _u64(raw, 0x58)
        dependency_indexes_offset = _u64(raw, 0x60)
        data_offset = _u64(raw, 0x68)
        limit = len(raw)
        if archive_size is None:
            archive_size = max(limit, data_offset)
        if (
            entries_offset != _HEADER_SIZE
            or strings_offset != entries_offset + num_entries * _ENTRY_SIZE
            or not (
                strings_offset
                < dependencies_offset
                <= dependency_indexes_offset
                <= data_offset
                <= archive_size
            )
        ):
            raise _fail(
                "resource_layout_invalid",
                "resource metadata regions are not ordered canonically",
            )
        _checked_region(
            offset=entries_offset,
            size=num_entries * _ENTRY_SIZE,
            limit=limit,
            label="entry table",
        )
        _checked_region(
            offset=dependencies_offset,
            size=num_dependencies * _DEPENDENCY_SIZE,
            limit=limit,
            label="dependency table",
        )
        if (
            dependencies_offset + num_dependencies * _DEPENDENCY_SIZE
            != dependency_indexes_offset
        ):
            raise _fail(
                "resource_layout_invalid",
                "dependency table does not end at its index table",
            )
        _checked_region(
            offset=dependency_indexes_offset,
            size=num_dependency_indexes * 4 + num_path_indexes * 8,
            limit=limit,
            label="dependency/path index tables",
        )
        if (
            dependency_indexes_offset
            + num_dependency_indexes * 4
            + num_path_indexes * 8
            > data_offset
        ):
            raise _fail(
                "resource_layout_invalid",
                "dependency/path indexes overlap resource data",
            )

        num_strings = _u64(raw, strings_offset)
        offsets_start = strings_offset + 8
        _checked_region(
            offset=offsets_start,
            size=num_strings * 8,
            limit=dependencies_offset,
            label="string-offset table",
        )
        strings_start = offsets_start + num_strings * 8
        string_bytes = dependencies_offset - strings_start
        string_offsets = array("Q")
        string_offsets.frombytes(raw[offsets_start:strings_start])
        if sys.byteorder != "little":
            string_offsets.byteswap()
        if (
            not string_offsets
            or string_offsets[0] != 0
            or any(
                left > right
                for left, right in zip(string_offsets, string_offsets[1:])
            )
            or string_offsets[-1] > string_bytes
        ):
            raise _fail(
                "resource_strings_invalid",
                "resource string offsets are empty, unordered, or out of bounds",
            )
        string_ends = [*string_offsets[1:], string_bytes]
        string_blob = raw[strings_start:dependencies_offset]
        strings_list = []
        append_str = strings_list.append
        for index, (start, end) in enumerate(
            zip(string_offsets, string_ends)
        ):
            value = string_blob[start:end]
            separator = value.find(b"\x00")
            if separator < 0 or any(value[separator + 1 :]):
                raise _fail(
                    "resource_strings_invalid",
                    f"resource string {index} is not NUL terminated",
                )
            try:
                decoded = value[:separator].decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _fail(
                    "resource_strings_invalid",
                    f"resource string {index} is not strict UTF-8",
                ) from exc
            if (not decoded and not tolerate_placeholders) or "\x00" in decoded:
                raise _fail(
                    "resource_strings_invalid",
                    f"resource string {index} is empty or contains NUL",
                )
            append_str(decoded)
        strings = tuple(strings_list)

        path_indexes_offset = (
            dependency_indexes_offset + num_dependency_indexes * 4
        )
        dep_ids = array("I")
        dep_ids.frombytes(raw[dependency_indexes_offset:path_indexes_offset])
        if sys.byteorder != "little":
            dep_ids.byteswap()
        if dep_ids and max(dep_ids) >= num_dependencies:
            raise _fail(
                "resource_dependency_index_invalid",
                "dependency index references an unknown dependency row",
            )
        path_indexes = array("Q")
        path_indexes.frombytes(
            raw[path_indexes_offset : path_indexes_offset + num_path_indexes * 8]
        )
        if sys.byteorder != "little":
            path_indexes.byteswap()
        if path_indexes and max(path_indexes) >= num_strings:
            raise _fail(
                "resource_path_index_invalid",
                "path index references an unknown string",
            )

        raw_deps = raw[dependencies_offset:dependency_indexes_offset]
        for index, (type_index, name_index, *_rest) in enumerate(
            _DEP_STRUCT.iter_unpack(raw_deps)
        ):
            if type_index >= num_strings or name_index >= num_strings:
                raise _fail(
                    "resource_dependency_invalid",
                    f"dependency {index} references an unknown string",
                )

        intern = sys.intern
        entries = []
        append_entry = entries.append
        entries_end = entries_offset + num_entries * _ENTRY_SIZE
        for index, (
            dependency_index,
            path_tuple_index,
            body_offset,
            body_size,
            uncompressed_size,
            data_checksum,
            timestamp,
            stream_hash,
            resource_version,
            compression,
            dependency_count,
        ) in enumerate(_ENTRY_STRUCT.iter_unpack(raw[entries_offset:entries_end])):
            if (
                dependency_index > num_dependency_indexes
                or dependency_count
                > num_dependency_indexes - dependency_index
            ):
                raise _fail(
                    "resource_dependency_slice_invalid",
                    f"entry {index} has an out-of-range dependency slice",
                )
            if (
                path_tuple_index >= num_path_indexes
                or path_tuple_index + 1 >= num_path_indexes
            ):
                raise _fail(
                    "resource_path_tuple_invalid",
                    f"entry {index} has an out-of-range path tuple",
                )
            if (
                body_offset < 0
                or body_size < 0
                or body_offset > archive_size
                or body_size > archive_size - body_offset
            ):
                _checked_region(
                    offset=body_offset,
                    size=body_size,
                    limit=archive_size,
                    label=f"entry {index} body",
                )
            if (body_size == 0 or uncompressed_size == 0) and not (
                tolerate_placeholders
            ):
                raise _fail(
                    "resource_body_invalid",
                    f"entry {index} has an empty stored or decoded body",
                )
            append_entry(
                ResourceEntry(
                    index=index,
                    asset_type=intern(strings[path_indexes[path_tuple_index]]),
                    name=strings[path_indexes[path_tuple_index + 1]],
                    dependency_index=dependency_index,
                    dependency_count=dependency_count,
                    data_offset=body_offset,
                    data_size=body_size,
                    uncompressed_size=uncompressed_size,
                    data_checksum=data_checksum,
                    timestamp=timestamp,
                    stream_hash=stream_hash,
                    resource_version=resource_version,
                    compression=compression,
                )
            )

        return cls(
            archive_size=archive_size,
            version=version,
            entries=tuple(entries),
            _strings=strings,
            _raw_deps=raw_deps,
            _dep_ids=dep_ids,
        )

    def dependencies_for(
        self, entry: ResourceEntry
    ) -> tuple[ResourceDependency, ...]:
        if (
            entry.index < 0
            or entry.index >= len(self.entries)
            or self.entries[entry.index] != entry
        ):
            raise _fail(
                "resource_entry_foreign",
                "entry does not belong to this resource index",
            )
        indexes = self._dep_ids[
            entry.dependency_index :
            entry.dependency_index + entry.dependency_count
        ]
        decode = self._decode_dependency
        return tuple(decode(index) for index in indexes)

    def candidate_entries(
        self, aliases: Iterable[str]
    ) -> tuple[ResourceEntry, ...]:
        normalized = []
        for alias in aliases:
            if (
                not isinstance(alias, str)
                or not alias
                or "\x00" in alias
                or alias != alias.strip()
            ):
                raise _fail(
                    "resource_alias_invalid",
                    "candidate aliases must be nonempty trimmed text",
                )
            folded = alias.casefold()
            if folded not in normalized:
                normalized.append(folded)
        if not normalized:
            raise _fail(
                "resource_alias_invalid",
                "at least one candidate alias is required",
            )
        return tuple(
            entry
            for entry in self.entries
            if any(alias in entry.name.casefold() for alias in normalized)
        )

    def exact_entries(
        self,
        pairs: Iterable[tuple[str, str]],
    ) -> tuple[ResourceEntry, ...]:
        """Resolve exact, recipe-authored asset type/name seed identities."""

        if isinstance(pairs, (str, bytes)):
            raise _fail(
                "resource_seed_identity_invalid",
                "exact resource seeds must be asset type/name pairs",
            )
        identities: list[tuple[str, str]] = []
        try:
            supplied = tuple(pairs)
        except TypeError as exc:
            raise _fail(
                "resource_seed_identity_invalid",
                "exact resource seeds must be an iterable of pairs",
            ) from exc
        for pair in supplied:
            if (
                isinstance(pair, (str, bytes))
                or not isinstance(pair, Iterable)
            ):
                raise _fail(
                    "resource_seed_identity_invalid",
                    "each exact resource seed must be an asset type/name pair",
                )
            values = tuple(pair)
            if len(values) != 2:
                raise _fail(
                    "resource_seed_identity_invalid",
                    "each exact resource seed must contain two values",
                )
            asset_type, name = values
            if any(
                not isinstance(value, str)
                or not value
                or "\x00" in value
                or value != value.strip()
                for value in values
            ):
                raise _fail(
                    "resource_seed_identity_invalid",
                    "exact resource seed values must be nonempty trimmed text",
                )
            identity = (asset_type, name)
            if identity in identities:
                raise _fail(
                    "resource_seed_duplicate",
                    f"exact resource seed {asset_type}:{name} is repeated",
                )
            identities.append(identity)
        if not identities:
            raise _fail(
                "resource_seed_empty",
                "exact resource lookup requires at least one seed identity",
            )

        selected = []
        entries_map = self._entries_map()
        for asset_type, name in identities:
            matches = entries_map.get((asset_type, name), ())
            if not matches:
                raise _fail(
                    "resource_seed_missing",
                    f"exact resource seed {asset_type}:{name} is absent",
                )
            if len(matches) != 1:
                raise _fail(
                    "resource_seed_duplicate",
                    "exact resource seed "
                    f"{asset_type}:{name} has {len(matches)} archive entries",
                )
            entry = matches[0]
            if (
                entry.key != (asset_type, name)
                or entry.index < 0
                or entry.index >= len(self.entries)
                or self.entries[entry.index] != entry
            ):
                raise _fail(
                    "resource_entry_foreign",
                    "exact seed entry does not belong to this resource index",
                )
            selected.append(entry)
        return tuple(
            sorted(
                selected,
                key=lambda row: (row.asset_type, row.name, row.index),
            )
        )

    def _resolve_dependency(
        self, dependency: ResourceDependency
    ) -> ResourceEntry | None:
        entries_map = self._entries_map()
        candidates = entries_map.get(dependency.key, ())
        if not candidates:
            decl_key = (
                "rs_streamfile",
                "generated/decls/"
                f"{dependency.asset_type}/{dependency.name}.decl",
            )
            candidates = entries_map.get(decl_key, ())
        if not candidates:
            candidates = self._decl_entries_map().get(
                (
                    dependency.asset_type.casefold(),
                    dependency.name.casefold(),
                ),
                (),
            )
        if len(candidates) > 1:
            raise _fail(
                "resource_dependency_ambiguous",
                "dependency "
                f"{dependency.asset_type}:{dependency.name} resolves to "
                f"{len(candidates)} resource entries",
            )
        return candidates[0] if candidates else None

    def dependency_closure(
        self,
        seeds: Iterable[ResourceEntry],
        *,
        non_transitive_source_asset_types: Iterable[str] = (),
        non_transitive_source_indexes: Iterable[int] = (),
    ) -> ResourceClosure:
        if isinstance(non_transitive_source_asset_types, (str, bytes)):
            raise _fail(
                "resource_source_policy_invalid",
                "non-transitive source asset types must be an iterable",
            )
        try:
            policy_values = tuple(non_transitive_source_asset_types)
        except TypeError as exc:
            raise _fail(
                "resource_source_policy_invalid",
                "non-transitive source asset types must be an iterable",
            ) from exc
        non_transitive_types = set()
        for asset_type in policy_values:
            if (
                not isinstance(asset_type, str)
                or not asset_type
                or "\x00" in asset_type
                or asset_type != asset_type.strip()
                or asset_type in non_transitive_types
            ):
                raise _fail(
                    "resource_source_policy_invalid",
                    "non-transitive source asset types must be unique "
                    "nonempty trimmed text",
                )
            non_transitive_types.add(asset_type)
        if isinstance(non_transitive_source_indexes, (str, bytes)):
            raise _fail(
                "resource_source_policy_invalid",
                "non-transitive source indexes must be an iterable",
            )
        try:
            policy_indexes = tuple(non_transitive_source_indexes)
        except TypeError as exc:
            raise _fail(
                "resource_source_policy_invalid",
                "non-transitive source indexes must be an iterable",
            ) from exc
        non_transitive_indexes = set()
        for entry_index in policy_indexes:
            if (
                isinstance(entry_index, bool)
                or type(entry_index) is not int
                or entry_index < 0
                or entry_index >= len(self.entries)
                or self.entries[entry_index].index != entry_index
                or entry_index in non_transitive_indexes
            ):
                raise _fail(
                    "resource_source_policy_invalid",
                    "non-transitive source indexes must be unique exact "
                    "indexes belonging to this ResourceIndex",
                )
            non_transitive_indexes.add(entry_index)

        seed_rows = sorted(
            tuple(seeds),
            key=lambda row: (row.asset_type, row.name, row.index),
        )
        if not seed_rows:
            raise _fail(
                "resource_seed_empty",
                "dependency traversal requires at least one seed resource",
            )
        for entry in seed_rows:
            if (
                entry.index < 0
                or entry.index >= len(self.entries)
                or self.entries[entry.index] != entry
            ):
                raise _fail(
                    "resource_entry_foreign",
                    "seed entry does not belong to this resource index",
                )

        queue = deque(seed_rows)
        seen = {entry.index for entry in seed_rows}
        edges = []
        embedded: dict[int, ResourceDependency] = {}
        while queue:
            source = queue.popleft()
            dependencies = self.dependencies_for(source)
            if (
                source.asset_type in non_transitive_types
                or source.index in non_transitive_indexes
            ):
                for dependency in dependencies:
                    if dependency.kind not in (
                        RESOURCE_DEPENDENCY,
                        EMBEDDED_DEPENDENCY,
                    ):
                        raise _fail(
                            "resource_dependency_kind_unsupported",
                            "dependency "
                            f"{dependency.index} has unsupported kind "
                            f"{dependency.kind}",
                        )
                continue
            for dependency in dependencies:
                if dependency.kind == EMBEDDED_DEPENDENCY:
                    embedded[dependency.index] = dependency
                    edges.append(
                        ResourceEdge(
                            source_index=source.index,
                            dependency_index=dependency.index,
                            kind=dependency.kind,
                            target_index=None,
                        )
                    )
                    continue
                if dependency.kind != RESOURCE_DEPENDENCY:
                    raise _fail(
                        "resource_dependency_kind_unsupported",
                        "dependency "
                        f"{dependency.index} has unsupported kind "
                        f"{dependency.kind}",
                    )
                target = self._resolve_dependency(dependency)
                if target is None:
                    raise _fail(
                        "resource_dependency_unresolved",
                        "dependency "
                        f"{dependency.asset_type}:{dependency.name} has no "
                        "archive resource",
                    )
                edges.append(
                    ResourceEdge(
                        source_index=source.index,
                        dependency_index=dependency.index,
                        kind=dependency.kind,
                        target_index=target.index,
                    )
                )
                if target.index not in seen:
                    seen.add(target.index)
                    queue.append(target)

        return ResourceClosure(
            entries=tuple(
                sorted(
                    (self.entries[index] for index in seen),
                    key=lambda row: (row.asset_type, row.name, row.index),
                )
            ),
            embedded=tuple(
                embedded[index] for index in sorted(embedded)
            ),
            edges=tuple(
                sorted(
                    edges,
                    key=lambda row: (
                        row.source_index,
                        row.dependency_index,
                        row.kind,
                        -1 if row.target_index is None else row.target_index,
                    ),
                )
            ),
        )


OodleDecoder = Callable[[bytes, int, int], bytes]


def _decode_resource_body(
    stored: bytes,
    entry: ResourceEntry,
    *,
    oodle_decoder: OodleDecoder | None,
) -> bytes:
    if entry.compression == 0:
        if entry.data_size != entry.uncompressed_size:
            raise _fail(
                "resource_uncompressed_size_mismatch",
                f"entry {entry.index} mode 0 sizes differ",
            )
        decoded = stored
    elif entry.compression == 2:
        if oodle_decoder is None:
            raise _fail(
                "resource_decoder_required",
                "compressed resource requires an explicit Oodle decoder",
            )
        try:
            decoded = oodle_decoder(
                stored, entry.uncompressed_size, entry.compression
            )
        except ResourceArchiveError:
            raise
        except Exception as exc:
            raise _fail(
                "resource_decode_failed",
                f"entry {entry.index} Oodle decoding failed",
            ) from exc
    else:
        raise _fail(
            "resource_compression_unsupported",
            f"entry {entry.index} uses compression mode {entry.compression}",
        )
    if type(decoded) is not bytes or len(decoded) != entry.uncompressed_size:
        raise _fail(
            "resource_decode_size_mismatch",
            f"entry {entry.index} decoded to the wrong byte count",
        )
    return decoded


def read_resource_body(
    archive_path: str | os.PathLike[str],
    entry: ResourceEntry,
    *,
    oodle_decoder: OodleDecoder | None = None,
) -> bytes:
    """Read and decode one indexed body with exact size checks.

    Eternal v12 uses compression mode 2 (Oodle Kraken) for compressed bodies
    in the currently supported archive.  The decoder is injected so this
    maintained parser never discovers a machine-local DLL on its own.
    """

    if not isinstance(entry, ResourceEntry):
        raise _fail(
            "resource_entry_invalid",
            "resource body read requires a parsed ResourceEntry",
        )
    archive = Path(archive_path)
    try:
        with archive.open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode):
                raise OSError("not a regular file")
            _checked_region(
                offset=entry.data_offset,
                size=entry.data_size,
                limit=opened.st_size,
                label=f"entry {entry.index} body",
            )
            handle.seek(entry.data_offset)
            stored = handle.read(entry.data_size)
            after = os.fstat(handle.fileno())
    except ResourceArchiveError:
        raise
    except OSError as exc:
        raise _fail(
            "resource_archive_unavailable",
            "resource body cannot be read from the archive",
        ) from exc
    if len(stored) != entry.data_size or (
        opened.st_size,
        opened.st_dev,
        opened.st_ino,
    ) != (after.st_size, after.st_dev, after.st_ino):
        raise _fail(
            "resource_archive_changed",
            "resource archive changed or ended while a body was read",
        )

    return _decode_resource_body(
        stored,
        entry,
        oodle_decoder=oodle_decoder,
    )


@dataclasses.dataclass(frozen=True)
class ResourceArchiveIdentity:
    """Portable identity of the exact archive backing one open session."""

    identity: str
    filename: str
    bytes: int
    sha256: str
    metadata_sha256: str

    def archive_row(self) -> dict[str, str]:
        return {"identity": self.identity, "sha256": self.sha256}

    def receipt(self) -> dict[str, object]:
        return {
            "identity": self.identity,
            "filename": self.filename,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "metadata_sha256": self.metadata_sha256,
        }


class ResourceArchive:
    """One hash-bound open archive used for both metadata and body reads."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        identity: str,
        oodle_decoder: OodleDecoder | None = None,
    ) -> None:
        if (
            not isinstance(identity, str)
            or not identity
            or "\x00" in identity
            or identity != identity.strip()
        ):
            raise _fail(
                "resource_archive_identity_invalid",
                "archive identity must be nonempty trimmed NUL-free text",
            )
        archive = Path(path)
        flags = os.O_RDONLY
        flags |= getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_CLOEXEC", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = -1
        mapping = None
        try:
            final_info = os.lstat(archive)
            if stat.S_ISLNK(final_info.st_mode) or not stat.S_ISREG(
                final_info.st_mode
            ):
                raise OSError("not a regular non-symlink file")
            descriptor = os.open(archive, flags)
            opened = os.fstat(descriptor)
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_size < _HEADER_SIZE
                or (opened.st_dev, opened.st_ino)
                != (final_info.st_dev, final_info.st_ino)
            ):
                raise OSError("archive identity differs after open")
            mapping = mmap.mmap(descriptor, 0, access=mmap.ACCESS_READ)
            header = mapping[:_HEADER_SIZE]
            metadata_size = _u64(header, 0x68)
            _checked_region(
                offset=0,
                size=metadata_size,
                limit=opened.st_size,
                label="metadata",
            )
            metadata = bytes(mapping[:metadata_size])
            index = ResourceIndex.from_metadata(
                metadata,
                archive_size=opened.st_size,
            )
            archive_sha256 = hashlib.sha256(mapping).hexdigest()
        except ResourceArchiveError:
            if mapping is not None:
                mapping.close()
            if descriptor >= 0:
                os.close(descriptor)
            raise
        except (OSError, ValueError) as exc:
            if mapping is not None:
                mapping.close()
            if descriptor >= 0:
                os.close(descriptor)
            raise _fail(
                "resource_archive_unavailable",
                "resource archive cannot be opened as one immutable session",
            ) from exc

        decoder_receipt = None
        if oodle_decoder is not None:
            decoder_identity = getattr(oodle_decoder, "identity", None)
            receipt_method = getattr(decoder_identity, "receipt", None)
            if not callable(receipt_method):
                mapping.close()
                os.close(descriptor)
                raise _fail(
                    "resource_decoder_identity_required",
                    "archive session decoder has no structured binary identity",
                )
            decoder_receipt = receipt_method()
            if not isinstance(decoder_receipt, dict):
                mapping.close()
                os.close(descriptor)
                raise _fail(
                    "resource_decoder_identity_required",
                    "archive decoder identity receipt is invalid",
                )

        self._path = archive
        self._descriptor = descriptor
        self._mapping = mapping
        self._opened_stat = opened
        self._oodle_decoder = oodle_decoder
        self._decoder_receipt = decoder_receipt
        self._closed = False
        self.index = index
        self.identity = ResourceArchiveIdentity(
            identity=identity,
            filename=archive.name,
            bytes=opened.st_size,
            sha256=archive_sha256,
            metadata_sha256=hashlib.sha256(metadata).hexdigest(),
        )

    @classmethod
    def from_bytes(
        cls,
        raw: bytes,
        *,
        identity: str,
        filename: str,
        oodle_decoder: OodleDecoder | None = None,
    ) -> "ResourceArchive":
        """Bind an immutable in-memory archive, primarily for fixtures."""

        if type(raw) is not bytes or len(raw) < _HEADER_SIZE:
            raise _fail(
                "resource_archive_bytes_invalid",
                "in-memory archive must be nonempty exact bytes",
            )
        if (
            not isinstance(identity, str)
            or not identity
            or "\x00" in identity
            or identity != identity.strip()
            or not isinstance(filename, str)
            or not filename
            or "/" in filename
            or "\\" in filename
            or "\x00" in filename
        ):
            raise _fail(
                "resource_archive_identity_invalid",
                "in-memory archive identity and filename are invalid",
            )
        metadata_size = _u64(raw, 0x68)
        _checked_region(
            offset=0,
            size=metadata_size,
            limit=len(raw),
            label="metadata",
        )
        metadata = raw[:metadata_size]
        index = ResourceIndex.from_metadata(raw, archive_size=len(raw))
        decoder_receipt = None
        if oodle_decoder is not None:
            decoder_identity = getattr(oodle_decoder, "identity", None)
            receipt_method = getattr(decoder_identity, "receipt", None)
            if not callable(receipt_method):
                raise _fail(
                    "resource_decoder_identity_required",
                    "archive session decoder has no structured binary identity",
                )
            decoder_receipt = receipt_method()
            if not isinstance(decoder_receipt, dict):
                raise _fail(
                    "resource_decoder_identity_required",
                    "archive decoder identity receipt is invalid",
                )
        result = object.__new__(cls)
        result._path = None
        result._descriptor = None
        result._mapping = raw
        result._opened_stat = None
        result._oodle_decoder = oodle_decoder
        result._decoder_receipt = decoder_receipt
        result._closed = False
        result.index = index
        result.identity = ResourceArchiveIdentity(
            identity=identity,
            filename=filename,
            bytes=len(raw),
            sha256=hashlib.sha256(raw).hexdigest(),
            metadata_sha256=hashlib.sha256(metadata).hexdigest(),
        )
        return result

    @property
    def decoder_receipt(self) -> dict[str, object] | None:
        return (
            None
            if self._decoder_receipt is None
            else dict(self._decoder_receipt)
        )

    @property
    def metadata_snapshot(self) -> bytes:
        """Return the exact hash-bound metadata prefix used to build the index."""

        self._require_open()
        metadata_size = _u64(self._mapping, 0x68)
        metadata = bytes(self._mapping[:metadata_size])
        if (
            len(metadata) != metadata_size
            or hashlib.sha256(metadata).hexdigest()
            != self.identity.metadata_sha256
        ):
            raise _fail(
                "resource_archive_changed",
                "resource metadata snapshot differs from the bound archive identity",
            )
        return metadata

    def _require_open(self) -> None:
        if self._closed:
            raise _fail(
                "resource_archive_closed",
                "resource archive session is already closed",
            )

    def read_body(self, entry: ResourceEntry) -> bytes:
        self._require_open()
        if (
            not isinstance(entry, ResourceEntry)
            or entry.index < 0
            or entry.index >= len(self.index.entries)
            or self.index.entries[entry.index] != entry
        ):
            raise _fail(
                "resource_entry_foreign",
                "resource entry does not belong to this archive session",
            )
        stored = bytes(
            self._mapping[
                entry.data_offset : entry.data_offset + entry.data_size
            ]
        )
        if len(stored) != entry.data_size:
            raise _fail(
                "resource_archive_changed",
                "resource archive ended during a bound body read",
            )
        decoded = _decode_resource_body(
            stored,
            entry,
            oodle_decoder=self._oodle_decoder,
        )
        if self._descriptor is not None:
            current = os.fstat(self._descriptor)
            if (
                current.st_size,
                current.st_dev,
                current.st_ino,
                current.st_mtime_ns,
            ) != (
                self._opened_stat.st_size,
                self._opened_stat.st_dev,
                self._opened_stat.st_ino,
                self._opened_stat.st_mtime_ns,
            ):
                raise _fail(
                    "resource_archive_changed",
                    "resource archive identity changed during a bound body read",
                )
        return decoded

    def verify_unchanged(self) -> None:
        """Rehash the same mapping and verify the path still names that file."""

        self._require_open()
        if self._descriptor is None:
            if hashlib.sha256(self._mapping).hexdigest() != self.identity.sha256:
                raise _fail(
                    "resource_archive_changed",
                    "in-memory resource archive bytes changed",
                )
            return
        try:
            current = os.fstat(self._descriptor)
            named = os.lstat(self._path)
        except OSError as exc:
            raise _fail(
                "resource_archive_changed",
                "resource archive path or handle changed before finalization",
            ) from exc
        expected = self._opened_stat
        expected_identity = (
            expected.st_size,
            expected.st_dev,
            expected.st_ino,
            expected.st_mtime_ns,
        )
        if (
            (
                current.st_size,
                current.st_dev,
                current.st_ino,
                current.st_mtime_ns,
            )
            != expected_identity
            or (
                named.st_size,
                named.st_dev,
                named.st_ino,
                named.st_mtime_ns,
            )
            != expected_identity
            or hashlib.sha256(self._mapping).hexdigest()
            != self.identity.sha256
        ):
            raise _fail(
                "resource_archive_changed",
                "resource archive bytes or identity changed during extraction",
            )

    def close(self) -> None:
        if not self._closed:
            close_mapping = getattr(self._mapping, "close", None)
            if callable(close_mapping):
                close_mapping()
            if self._descriptor is not None:
                os.close(self._descriptor)
            self._closed = True

    def __enter__(self) -> "ResourceArchive":
        self._require_open()
        return self

    def __exit__(self, _exc_type, _exc, _traceback) -> None:
        self.close()
