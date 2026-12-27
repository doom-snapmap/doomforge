"""Source games: the interface every adapter implements, and the registry that finds an adapter by its id.

A source game is one adapter (``doomforge/<adapter>/source.py``) with these calls. Everything downstream asks the
adapter and never opens an install itself, so a second game is one new adapter package (ARCHITECTURE.md, "Adding a
source game"); core knows each adapter only by the module path in :data:`ADAPTERS`.

    locate()                      the install folder, or a SourceError saying how to point at it
    decls(pattern)                the decl paths whose name contains ``pattern`` (lower case)
    read_decl(path)               one decl's text
    extract(pkg, args)            write the package's source inventory and any supported conversions
    brain_gap(text, decl_name)    the classes a brain graph names that the adapter's behaviour library lacks
"""

from __future__ import annotations

import importlib
from pathlib import Path


class SourceError(Exception):
    pass


class SourceGame:
    id = ""
    title = ""
    emit_full = None
    emit_pack = None
    verify_mod = None
    read_world = None

    def locate(self) -> Path:
        raise NotImplementedError

    def decls(self, pattern: str) -> list[str]:
        raise NotImplementedError

    def read_decl(self, path: str) -> str:
        raise NotImplementedError

    def extract(self, pkg, args) -> int:
        raise NotImplementedError

    def emit_editor_preview(self, pkg, destination) -> str:
        raise SourceError(f"Doomforge has no editor preview for {self.title}.")

    def emit_combat_exchange(self, pkg, destination) -> str:
        raise SourceError(f"Doomforge has no combat exchange for {self.title}.")

    def brain_gap(self, text: str, decl_name: str = "", *, spec=None) -> dict[str, list[str]] | None:
        return None


# source game id -> the module that defines SOURCE (the adapter's SourceGame instance)
ADAPTERS = {
    "doom2016-stock": "mounts.doom2016.stock2016.source",
    "codwaw": "mounts.cod_waw.codwaw.source",
    "doom3": "mounts.doom3.doom3.source",
    "doom-eternal": "mounts.doom_eternal.eternal.source",
    "doom-the-dark-ages": "mounts.doom_dark_ages.darkages.source",
}
TARGETS = ("doom-2016",)
_LOADED: dict[str, SourceGame] = {}


def known() -> list[str]:
    return sorted(ADAPTERS)


def source(game: str) -> SourceGame:
    if game in _LOADED:
        return _LOADED[game]
    if game in ADAPTERS:
        _LOADED[game] = importlib.import_module(ADAPTERS[game]).SOURCE
        return _LOADED[game]
    raise SourceError(f"No source game is named {game}; the workbench knows {', '.join(known())}.")
