"""Multi-archive view of a DOOM Eternal install.

The single-archive SourceBundle extractor reads one ``.resources`` file.  A
demon's complete closure is spread across the shared ``gameresources`` family,
the level archives and their patches, and the ``.streamdb`` stream databases.
This module indexes every ``.resources`` archive under ``<install>/base``
(tolerating patch placeholders), selects one authoritative copy per
``(asset_type, name)`` and reads bodies and stream chunks from wherever they
live.

Copy selection: among copies that carry a body, the content of the newest
archive timestamp wins (patch and DLC archives are built later than the
archives they supersede; on this install the newest content of a decl is the
one shared by the level patch archives, the unpatched ``gameresources`` copy
the oldest).  Among copies holding that same content the ``gameresources``
family is preferred, then the lexically first archive path.  Every alternative copy and whether its checksum
differs is kept so callers can report it.

The module never writes; callers own publication.
"""

from __future__ import annotations

import dataclasses
import hashlib
import os
from collections import defaultdict
from pathlib import Path

from mounts.doom_eternal.eternal.read.oodle import OodleKrakenDecoder
from mounts.doom_eternal.eternal.read.resources import ResourceDependency, ResourceEntry, ResourceIndex, _decode_resource_body
from mounts.doom_eternal.eternal.read.streamdb import StreamDbEntry, StreamDbIndex


@dataclasses.dataclass(frozen=True, slots=True)
class ArchiveCopy:
    archive: str  # path relative to <install>/base, forward slashes
    entry: ResourceEntry

    @property
    def placeholder(self) -> bool:
        return self.entry.data_size == 0 or self.entry.uncompressed_size == 0


def calculate_stream_file_id(stream_hash: int, mip_count: int) -> int:
    """idTech7 stream FileID (SAMUEL CalculateStreamDBIndex); models use -6."""

    def swap(value: int) -> int:
        return int.from_bytes(value.to_bytes(8, "little"), "big")

    digits = list(f"{swap(stream_hash):016x}")
    for index in range(0, 16, 2):
        digits[index], digits[index + 1] = digits[index + 1], digits[index]
    digits = [digits[-1], *digits[:-1]]
    for index in range(0, 16, 2):
        digits[index], digits[index + 1] = digits[index + 1], digits[index]
    digits[1] = f"{(6 + mip_count) & 0xFF:02x}"[1]
    return swap(int("".join(digits), 16))


def _family_rank(archive: str) -> int:
    return 0 if archive.startswith("gameresources") else 1


class EternalInstall:
    """Every resource archive and stream database of one Eternal install."""

    def __init__(self, install: str | os.PathLike[str]) -> None:
        self.install = Path(install)
        self.base = self.install / "base"
        if not self.base.is_dir():
            raise FileNotFoundError(f"no base folder under {self.install}")
        self.indexes: dict[str, ResourceIndex] = {}
        self.copies: dict[tuple[str, str], list[ArchiveCopy]] = defaultdict(list)
        self.by_name: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for path in sorted(self.base.rglob("*.resources")):
            rel = path.relative_to(self.base).as_posix()
            index = ResourceIndex.from_file(path, tolerate_placeholders=True)
            self.indexes[rel] = index
            for entry in index.entries:
                key = (entry.asset_type, entry.name)
                if not self.copies[key]:
                    self.by_name[entry.name].append(key)
                self.copies[key].append(ArchiveCopy(rel, entry))
        self.by_name_folded: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for name, keys in self.by_name.items():
            self.by_name_folded[name.casefold()].extend(keys)
        # decl lookup: (decl_type_folded, decl_name_folded) -> key
        self.decls: dict[tuple[str, str], tuple[str, str]] = {}
        self.decls_by_name: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for key in self.copies:
            asset_type, name = key
            if (
                asset_type != "rs_streamfile"
                or not name.startswith("generated/decls/")
                or not name.endswith(".decl")
            ):
                continue
            rest = name[len("generated/decls/"):-len(".decl")]
            decl_type, _, decl_name = rest.partition("/")
            if not decl_name:
                continue
            ident = (decl_type.casefold(), decl_name.casefold())
            self.decls[ident] = key
            self.decls_by_name[decl_name.casefold()].append(key)
        self._stream_lookup: dict[int, list] | None = None
        self._decoder: OodleKrakenDecoder | None = None

    # -- selection -------------------------------------------------------
    def best(self, key: tuple[str, str]) -> ArchiveCopy | None:
        rows = [row for row in self.copies.get(key, ()) if not row.placeholder]
        if not rows:
            return None
        newest = max(rows, key=lambda row: row.entry.timestamp)
        # Every copy carrying the newest content is equivalent; attribute it to
        # the shared gameresources family when one holds it, else the lexically
        # first archive, so the choice does not depend on build order noise.
        same = [
            row for row in rows
            if row.entry.data_checksum == newest.entry.data_checksum
            and row.entry.uncompressed_size == newest.entry.uncompressed_size
        ]
        return min(same, key=lambda row: (_family_rank(row.archive), row.archive))

    def alternatives(self, key: tuple[str, str]) -> dict[str, object]:
        rows = [row for row in self.copies.get(key, ()) if not row.placeholder]
        chosen = self.best(key)
        return {
            "copies": len(rows),
            "copies_with_chosen_content": sum(
                1 for row in rows
                if chosen is not None
                and row.entry.data_checksum == chosen.entry.data_checksum
            ),
            "placeholders": len(self.copies.get(key, ())) - len(rows),
            "distinct_checksums": len({row.entry.data_checksum for row in rows}),
            "archives_differing_from_chosen": sorted(
                row.archive
                for row in rows
                if chosen is not None
                and row.entry.data_checksum != chosen.entry.data_checksum
            ),
        }

    def decl_key(self, decl_type: str, decl_name: str) -> tuple[str, str] | None:
        return self.decls.get((decl_type.casefold(), decl_name.casefold()))

    # -- bodies ------------------------------------------------------------
    @property
    def decoder(self) -> OodleKrakenDecoder:
        if self._decoder is None:
            self._decoder = OodleKrakenDecoder(
                os.fspath((self.install / "oo2core_8_win64.dll").resolve())
            )
        return self._decoder

    def read(self, copy: ArchiveCopy) -> bytes:
        entry = copy.entry
        with open(self.base / copy.archive, "rb") as handle:
            handle.seek(entry.data_offset)
            stored = handle.read(entry.data_size)
        if len(stored) != entry.data_size:
            raise OSError(f"short read {copy.archive}#{entry.index}")
        return _decode_resource_body(stored, entry, oodle_decoder=self.decoder)

    def dependencies(self, copy: ArchiveCopy) -> tuple[ResourceDependency, ...]:
        return self.indexes[copy.archive].dependencies_for(copy.entry)

    def resolve_dependency(
        self, dependency: ResourceDependency
    ) -> tuple[str, str] | None:
        """Typed dependency row -> resource key, searching every archive."""

        if dependency.key in self.copies:
            return dependency.key
        return self.decl_key(dependency.asset_type, dependency.name)

    # -- streams -------------------------------------------------------------
    def _load_streams(self) -> None:
        if self._stream_lookup is not None:
            return
        lookup: dict[int, list] = defaultdict(list)
        for path in sorted(self.base.rglob("*.streamdb")):
            index = StreamDbIndex.from_file(path)
            for entry in index.entries:
                lookup[entry.file_id].append((path, index, entry))
        self._stream_lookup = lookup

    def stream_candidates(self, file_id: int):
        self._load_streams()
        assert self._stream_lookup is not None
        return list(self._stream_lookup.get(file_id, ()))

    def locate_stream(self, file_id: int, compressed_size: int):
        """Exact (FileID, size) match: (relative path, entry) or None."""

        for path, _index, entry in self.stream_candidates(file_id):
            if entry.compressed_size == compressed_size:
                return path.relative_to(self.base).as_posix(), entry
        return None

    def locate_mips(self, stream_hash: int, mips: list[dict], streamed: int) -> tuple[list, int]:
        """Where each streamed mip of an image sits: ``([(relative path, entry) or None per streamed mip], file id of
        the first)``. The first streamed mip's FileID is the image's stream id at its streamed mip count, each next
        mip's one lower; an image whose size is no power of two keeps the same run one id lower (measured on the
        install: the six of six sampled non-power-of-two UI images at count - 1, 74 x 16 to 3264 x 1100, the
        power-of-two ones at count). A run is taken when every mip of it is found at its exact stored size; when
        neither is whole, the first run's finds stand, so a mip the install lacks reads as missing."""
        first: tuple[list, int] | None = None
        for count in (streamed, streamed - 1):
            base = calculate_stream_file_id(stream_hash, count)
            found = [self.locate_stream(base - ledger, mips[ledger]["compressedSize"]) for ledger in range(streamed)]
            if all(found):
                return found, base
            first = first or (found, base)
        assert first is not None
        return first

    def read_stream(self, relative: str, entry: StreamDbEntry) -> bytes:
        with open(self.base / relative, "rb") as handle:
            handle.seek(entry.offset)
            chunk = handle.read(entry.compressed_size)
        if len(chunk) != entry.compressed_size:
            raise OSError(f"short stream read {relative}#{entry.index}")
        return chunk

    def decode(self, stored: bytes, size: int) -> bytes:
        if len(stored) == size:
            return stored
        return self.decoder(stored, size, 2)


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


__all__ = [
    "ArchiveCopy",
    "EternalInstall",
    "calculate_stream_file_id",
    "sha256",
]
