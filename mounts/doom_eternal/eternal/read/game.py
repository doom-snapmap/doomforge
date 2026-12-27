"""What a rule reads from DOOM Eternal beyond one demon's closure: the game's own tables (its encounter populations,
the behaviour decls their demons name) and its string tables, every language it ships.

A demon's closure (``sources/<demon>/``) holds what the demon references; these are tables the whole game shares, so
they are read from the install once and kept under ``.local/doomforge/cache/_shared/eternal/`` (disposable: delete it
after a game update). An emit that finds them there never opens the archives.

String tables are ``strings/<language>.blang`` ``binaryFile`` resources, encrypted (``doomforge.core.idcrypt``). Plain,
a table is a 12-byte header (the entry count big-endian at byte 8), then per entry: a 32-bit hash, a 32-bit
little-endian length and the key (``#str_...``), the same for the UTF-8 text, the same for an extra field this reader
does not use. Read on the data: every language's table parses to its last byte (english: 13,782 entries).
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

from mounts.sdk.core import cachefs, idcrypt
from mounts.sdk.core import paths as P

STRINGS = "strings/"
BLANG = ".blang"


def parse_table(plain: bytes) -> dict[str, str]:
    """A decrypted string table: key (as Eternal writes it) -> text. Raises ValueError when it does not read to its
    end."""
    if len(plain) < 12:
        raise ValueError("a string table is at least 12 bytes")
    count = struct.unpack_from(">I", plain, 8)[0]
    pos, out = 12, {}

    def field() -> bytes:
        nonlocal pos
        if pos + 4 > len(plain):
            raise ValueError("a string table entry runs past the end")
        (n,) = struct.unpack_from("<I", plain, pos)
        pos += 4
        if pos + n > len(plain):
            raise ValueError("a string table entry runs past the end")
        b = plain[pos:pos + n]
        pos += n
        return b

    for _ in range(count):
        pos += 4                                    # the key's hash
        if pos > len(plain):
            raise ValueError("a string table entry runs past the end")
        key = field().decode("utf-8")
        out[key] = field().decode("utf-8")
        field()                                     # the extra field
    if pos != len(plain):
        raise ValueError(f"a string table of {count} entries ends at {pos} of {len(plain)} bytes")
    return out


class EternalGame:
    """The installed DOOM Eternal's shared tables, through the cache. `install` overrides ``$ETERNAL_INSTALL``;
    `cache` the cache folder."""

    def __init__(self, install: str | None = None, cache: Path | None = None):
        self._install_path = install
        self._inst = None
        self._cache = Path(cache) if cache is not None else None

    @property
    def cache(self) -> Path:
        return self._cache if self._cache is not None else P.shared_cache() / "eternal"

    def _install(self):
        if self._inst is None:
            from mounts.doom_eternal.eternal.read.archives import EternalInstall

            path = self._install_path
            if path is None:
                from mounts.sdk.local_paths import resolve_local_path
                path = resolve_local_path("ETERNAL_INSTALL")
            self._inst = EternalInstall(str(path))
        return self._inst

    # -- decls -----------------------------------------------------------------------------------------------------
    def names(self, decl_type: str) -> list[str]:
        """Every decl of a type the game ships (``actorpopulation``)."""
        index = self.cache / "decls" / f"{decl_type.lower()}.names.json"
        kept = cachefs.read_json(index) if index.is_file() else None
        if kept is not None:
            return kept
        inst = self._install()
        names = sorted(n for (t, n) in inst.decls if t == decl_type.lower())
        cachefs.atomic_write_text(index, json.dumps(names))
        return names

    def decl(self, decl_type: str, name: str, keep: bool = True) -> str | None:
        """A decl's text, or None when the game has none of that name. ``keep`` False reads it without keeping a
        copy in the cache (a walk over a whole decl type keeps only what it derives: :meth:`table`)."""
        path = self.cache / "decls" / decl_type.lower() / (name.lower() + ".decl")
        if path.is_file():
            return path.read_text(encoding="utf-8")
        inst = self._install()
        key = inst.decls.get((decl_type.lower(), name.lower()))
        copy = inst.best(key) if key is not None else None
        if copy is None:
            return None
        text = inst.read(copy).decode("utf-8", "replace")
        if keep:
            cachefs.atomic_write_text(path, text)
        return text

    def table(self, name: str, build):
        """A table a rule derives from the whole game (JSON), built once by ``build(self)`` and kept as
        ``tables/<name>.json``."""
        path = self.cache / "tables" / f"{name}.json"
        kept = cachefs.read_json(path) if path.is_file() else None
        if kept is not None:
            return kept
        with cachefs.entry_lock(path):          # one run builds a game-wide table; another waits, then reads it
            kept = cachefs.read_json(path) if path.is_file() else None
            if kept is not None:
                return kept
            doc = build(self)
            cachefs.atomic_write_text(path, json.dumps(doc))
        return doc

    def tree(self, decl_type: str, name: str):
        from mounts.sdk.core.decl.decltext import parse

        text = self.decl(decl_type, name)
        return parse(text) if text is not None else None

    # -- string tables ---------------------------------------------------------------------------------------------
    def languages(self) -> list[str]:
        """The languages the game ships a string table for, by the table's file stem (``english``)."""
        index = self.cache / "strings" / "languages.json"
        kept = cachefs.read_json(index) if index.is_file() else None
        if kept is not None:
            return kept
        inst = self._install()
        out = sorted(n[len(STRINGS):-len(BLANG)] for (t, n) in inst.copies
                     if t == "binaryFile" and n.startswith(STRINGS) and n.endswith(BLANG))
        cachefs.atomic_write_text(index, json.dumps(out))
        return out

    def strings(self, language: str) -> dict[str, str]:
        """One language's table, keys folded to lower case (Eternal's lookup ignores case)."""
        path = self.cache / "strings" / f"{language}.json"
        kept = cachefs.read_json(path) if path.is_file() else None
        if kept is not None:
            return kept
        inst = self._install()
        name = STRINGS + language + BLANG
        copy = inst.best(("binaryFile", name))
        if copy is None:
            raise KeyError(f"DOOM Eternal ships no string table {name}")
        table = {k.lower(): v for k, v in parse_table(idcrypt.decrypt(inst.read(copy), name)).items()}
        cachefs.atomic_write_text(path, json.dumps(table, ensure_ascii=False))
        return table

    def text(self, key: str, language: str) -> str | None:
        """A ``#str_`` key's text in a language, or None."""
        return self.strings(language).get(key.lower())


GAME = EternalGame()

__all__ = ["EternalGame", "GAME", "parse_table"]
