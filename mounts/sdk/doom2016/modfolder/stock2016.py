"""Read-only access to the installed DOOM 2016 resource indexes.

The emitter needs three things from the installed game: the pristine text of
the decls a mod edits as copies (the coop conductor and the single-encounter
whitelists), the set of names the game already holds (to report which Eternal
names would collide with stock names and to check the few engine-generic names
a mod must use), and nothing else.  Nothing here writes a file.

Index layout (13954591, as the product's ``modstock.c`` reads it): ``05 'SER'``,
a big-endian row count at 0x20, then per row 4 bytes, three length-prefixed
(little-endian u32) strings (type, name, path) and 21 fixed bytes: offset
(be64), decoded size (be32), stored size (be32), four flag bytes and the
selector (0 ``.resources``, 1 ``.patch``).  A row stored smaller than its
decoded size is raw DEFLATE.
"""

from __future__ import annotations

import dataclasses
import struct
import zlib
from pathlib import Path

CONTAINERS = ("snap_gameresources", "gameresources")


@dataclasses.dataclass(frozen=True)
class StockRow:
    container: str
    type: str
    name: str
    path: str
    offset: int
    size: int
    zsize: int
    selector: int


def parse_index(path: Path, container: str) -> list[StockRow]:
    data = Path(path).read_bytes()
    if data[:4] != b"\x05SER":
        raise ValueError(f"{path} is not a DOOM resource index")
    count = struct.unpack_from(">I", data, 0x20)[0]
    pos = 0x24
    rows: list[StockRow] = []
    for _ in range(count):
        pos += 4
        fields = []
        for _field in range(3):
            length = struct.unpack_from("<I", data, pos)[0]
            pos += 4
            fields.append(data[pos:pos + length].rstrip(b"\0").decode("latin-1"))
            pos += length
        offset = struct.unpack_from(">Q", data, pos)[0]
        size, zsize = struct.unpack_from(">II", data, pos + 8)
        selector = data[pos + 20]
        pos += 21
        rows.append(StockRow(container, fields[0], fields[1], fields[2], offset, size, zsize, selector))
    return rows


class StockIndex:
    """Both installed indexes; SnapMap's own container first."""

    def __init__(self, doom_root: Path):
        self.base = Path(doom_root) / "base"
        self.rows: list[StockRow] = []
        for container in CONTAINERS:
            index = self.base / f"{container}.pindex"
            if index.is_file():
                self.rows.extend(parse_index(index, container))
        if not self.rows:
            raise FileNotFoundError(f"no DOOM 2016 resource index under {self.base}")
        self._by_name: dict[str, list[StockRow]] = {}
        self._by_path: dict[str, list[StockRow]] = {}
        for row in self.rows:
            self._by_name.setdefault(row.name.lower(), []).append(row)
            if row.path:
                self._by_path.setdefault(row.path.lower(), []).append(row)

    def has_name(self, name: str, type_: str | None = None) -> bool:
        rows = self._by_name.get(name.lower(), ())
        return any(type_ is None or r.type.lower() == type_.lower() for r in rows)

    def types_of(self, name: str) -> set[str]:
        return {r.type for r in self._by_name.get(name.lower(), ())}

    def has_path(self, path: str) -> bool:
        return path.lower() in self._by_path or path.lower() in self._by_name

    def row_for(self, path_or_name: str) -> StockRow | None:
        key = path_or_name.lower()
        rows = self._by_path.get(key) or self._by_name.get(key)
        return rows[0] if rows else None

    def read(self, path_or_name: str) -> bytes:
        row = self.row_for(path_or_name)
        if row is None:
            raise KeyError(path_or_name)
        data_file = self.base / f"{row.container}.{'patch' if row.selector else 'resources'}"
        with open(data_file, "rb") as handle:
            handle.seek(row.offset)
            raw = handle.read(row.zsize)
        if row.zsize == row.size:
            return raw
        return zlib.decompressobj(-15).decompress(raw, row.size)


__all__ = ["CONTAINERS", "StockIndex", "StockRow", "parse_index"]
