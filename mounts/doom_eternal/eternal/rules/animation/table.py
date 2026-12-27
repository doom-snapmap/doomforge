"""The per-demon animation-layer table (``doomforge/demons/<demon>/animation.json``).

The layer is built from one demon's Eternal decls: the md6Defs it carries, the
animWeb, the pain graph, twitch pain and voice-over decls, the joint tags the
engine's targeting needs, the editor's pose clip.  Those names are data, not
code: a recipe names its table (``animlayer_table``) and the layer reads it.
A demon without a table, or a table without a key the layer needs, is one
clear error naming the demon and the key (never a KeyError or an empty layer).
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]

REQUIRED = ("md6def_sources", "primary_md6def", "animweb", "mesh", "decl_stem", "editor", "skeleton_filter",
            "engine_tags")
OPTIONAL = ("pain_graph", "twitch_pain", "voiceover")


class AnimlayerTableError(RuntimeError):
    pass


class Table(dict):
    """A loaded table; ``need(key)`` is the only way the layer reads a required key."""

    path: Path | None = None

    @property
    def demon(self) -> str:
        return self.get("demon", "?")

    def need(self, key: str):
        if key not in self:
            raise AnimlayerTableError(
                f"demon {self.demon!r}: the animlayer table {self.path} has no key {key!r}")
        return self[key]


def load_table(path, demon: str | None = None) -> Table:
    """Load ``path``; a missing file raises the same error as a missing key."""
    if not path:
        raise AnimlayerTableError(
            f"demon {demon!r}: the recipe names no animlayer table (key 'animlayer_table')")
    p = Path(path)
    if not p.is_absolute():
        p = REPO / p
    if not p.is_file():
        raise AnimlayerTableError(f"demon {demon!r}: animlayer table {p} does not exist")
    table = Table(json.loads(p.read_text(encoding="utf-8")))
    table.path = p
    if demon and table.get("demon") not in (None, demon):
        raise AnimlayerTableError(f"animlayer table {p} is for demon {table.get('demon')!r}, not {demon!r}")
    for key in REQUIRED:
        table.need(key)
    return table
