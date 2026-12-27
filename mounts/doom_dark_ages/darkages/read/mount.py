"""Read the installed game's resource groups and per-archive enable masks."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from .resources import BodyDecoder, ResourceArchive, ResourceArchiveError


@dataclass(frozen=True, slots=True)
class EntryMask:
    bits: bytes
    count: int

    def enabled(self, index: int) -> bool:
        if not 0 <= index < self.count:
            raise ResourceArchiveError(f"row {index} is outside the container mask")
        return bool(self.bits[index // 8] & (1 << (index % 8)))


def _parse_masks(data: bytes) -> dict[int, bytes]:
    if len(data) < 4:
        raise ResourceArchiveError("truncated container mask header")
    count = struct.unpack_from("<I", data)[0]
    masks: dict[int, bytes] = {}
    offset = 4
    for _ in range(count):
        if offset + 12 > len(data):
            raise ResourceArchiveError("truncated container mask record")
        fingerprint, words = struct.unpack_from("<QI", data, offset)
        offset += 12
        end = offset + words * 8
        if end > len(data) or fingerprint in masks:
            raise ResourceArchiveError("invalid or repeated container mask record")
        masks[fingerprint] = data[offset:end]
        offset = end
    if offset != len(data):
        raise ResourceArchiveError("trailing bytes in container mask")
    return masks


@dataclass(slots=True)
class ResourceMount:
    _groups: dict[str, tuple[Path, ...]]
    _masks: dict[int, bytes]
    _priority: dict[Path, int]

    @classmethod
    def from_base(cls, base: Path, decoder: BodyDecoder | None) -> ResourceMount:
        base = Path(base).resolve()
        try:
            spec = json.loads((base / "packagemapspec.json").read_bytes())
            files = [row["name"] for row in spec["files"]]
            names = [row["name"] for row in spec["maps"]]
            if not all(isinstance(name, str) and name for name in files + names):
                raise ValueError("expected file and map names")
            if len(set(names)) != len(names):
                raise ValueError("repeated map name")
            groups: dict[str, set[int]] = {name: set() for name in names}
            for row in spec["mapFileRefs"]:
                file, group = row["file"], row["map"]
                if type(file) is not int or not 0 <= file < len(files):
                    raise ValueError("invalid file reference")
                if type(group) is not int or not 0 <= group < len(names):
                    raise ValueError("invalid map reference")
                name = files[file]
                if name.endswith(".resources"):
                    groups[names[group]].add(file)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ResourceArchiveError(f"cannot read packagemapspec.json: {exc}") from exc

        paths: dict[int, Path] = {}
        for index in set().union(*groups.values()):
            name = PureWindowsPath(files[index])
            if name.anchor or ".." in name.parts:
                raise ResourceArchiveError(f"invalid archive path in manifest: {name}")
            path = base.joinpath(*name.parts).resolve()
            if not path.is_relative_to(base):
                raise ResourceArchiveError(f"archive outside the game base: {name}")
            if path.is_file():
                paths[index] = path
        # The files array supplies priority; the map references only establish membership.
        ordered = {
            name: tuple(paths[i] for i in sorted(indices) if i in paths)
            for name, indices in groups.items()
        }
        meta = ResourceArchive.from_file(base / "meta.resources")
        entries = [e for e in meta.entries if (e.asset_type, e.name) == (
            "file", "generated/buildgame/container.mask"
        )]
        if len(entries) != 1:
            raise ResourceArchiveError("meta.resources must contain one resource container mask")
        return cls(ordered, _parse_masks(meta.read(entries[0], decoder)), {p: i for i, p in paths.items()})

    def family(self, name: str) -> tuple[Path, ...]:
        if name not in self._groups:
            raise ResourceArchiveError(f"unknown archive group {name!r}")
        return self._groups[name]

    def for_level(self, name: str) -> list[Path]:
        """Mount common and the level together in manifest priority order."""
        return sorted(set(self.family("common")).union(self.family(name)), key=self._priority.__getitem__)

    def supplemental_archives(self) -> list[Path]:
        """Installed map archives beyond the always-mounted common group."""
        return sorted(set().union(*self._groups.values()).difference(self.family("common")))

    def mask_for(self, archive: ResourceArchive) -> EntryMask:
        bits = self._masks.get(archive.mask_hash)
        if bits is None:
            raise ResourceArchiveError(f"no container mask for {archive.path.name}")
        count = len(archive.entries)
        if len(bits) != (count + 63) // 64 * 8:
            raise ResourceArchiveError(f"container mask size does not match {archive.path.name}")
        return EntryMask(bits, count)
