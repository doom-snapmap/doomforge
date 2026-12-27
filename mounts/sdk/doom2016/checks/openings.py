"""What DOOM 2016 draws of a wounded model: the surfaces drawn and hidden for a set of open wounds, read from an
emitted mod. Source-neutral; the openings gate compares it with the source game's drawing (doomforge.eternal.audit.
openings, R-GV1).

DOOM 2016 shows and hides whole surfaces: a wound hides the skin cells the mod's script table names (the product's
``wound_hides``) and shows its ``meshKits`` (VK 0x1408FD680 -> 0x1415F0A70: every surface the md6Def's Gore pair
names, the value split on spaces); every Gore kit is hidden at spawn (VK 0x1415EFD20); the body is drawn one-sided
(R-G7). Grade: read."""

from __future__ import annotations

import re

import numpy as np

from mounts.sdk.core import sightlines as SL

VERT = 0x30


def gore_pairs(md6def_text: str) -> dict[str, list[str]]:
    """Gore kit key -> the mesh names of its value (space-separated), first pair of a key."""
    m = re.search(r"\bGore \d+ \{(.*?)\}", md6def_text or "", re.S)
    out: dict[str, list[str]] = {}
    for key, value in re.findall(r'"([^"]+)" = "([^"]*)"', m.group(1) if m else ""):
        out.setdefault(key, value.split(" "))
    return out


def decl_kits(text: str) -> list[str]:
    """The ``visuals.meshKits`` of a gorewounds decl's text."""
    m = re.search(r"meshKits = \{(.*?)\}", text or "", re.S)
    return re.findall(r'item\[\d+\] = "([^"]+)"', m.group(1)) if m else []


def lua_hides(text: str) -> dict[str, list[str]]:
    """wound leaf -> meshes, from a generated ``["wounds/<dir>/<leaf>"] = { "mesh", ... }`` table."""
    return {m.group(1): re.findall(r'"([^"]+)"', m.group(2))
            for m in re.finditer(r'\["wounds/(?:[^"]*/)?([^"/]+)"\] = \{([^}]*)\}', text or "")}


def sync_hides(text: str) -> dict[str, dict[str, list[str]]]:
    """helper entity (relative to the mod) -> its wound table, from the generated sync table (one line a helper)."""
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r'\s*\["([^"]+)"\] = \{ graph = ', line)
        if m and "hides = {" in line:
            out[m.group(1)] = lua_hides(line[line.index("hides = {"):])
    return out


class Surfaces:
    """A model's surfaces (positions, normals, triangles) and a sight-line scene of all of them."""

    def __init__(self, surfaces: list[tuple[str, np.ndarray, np.ndarray, np.ndarray]]):
        """``surfaces``: (name, positions (v, 3), vertex normals (v, 3), triangles (t, 3)) per surface."""
        self.names, tris, normals, surf, self.corner, self.verts = [], [], [], [], [], []
        for si, (name, p, n, idx) in enumerate(surfaces):
            self.names.append(name)
            self.verts.append(p)
            tris.append(p[idx])
            normals.append(SL.oriented(p[idx], n[idx].sum(1)))
            surf.append(np.full(len(idx), si))
            self.corner.append(idx)
        self.surface = np.concatenate(surf)
        self.corner = np.concatenate(self.corner)
        self.scene = SL.Scene(np.concatenate(tris), np.concatenate(normals))

    @classmethod
    def read(cls, data: bytes) -> "Surfaces":
        """From an emitted .bmd6model (positions big-endian f32 at 0, normal bytes at 20, u16 indices)."""
        from mounts.sdk.doom2016.model import md6_codec as M

        out = []
        for m in M.parse_mesh(data).meshes:
            nv = len(m.verts) // VERT
            raw = np.frombuffer(m.verts, dtype=np.uint8).reshape(nv, VERT)
            p = np.frombuffer(raw[:, :12].tobytes(), dtype=">f4").reshape(nv, 3).astype(np.float64)
            n = raw[:, 20:23].astype(np.float64) / 127.5 - 1.0
            idx = np.frombuffer(m.indices, dtype=">u2").astype(np.int64).reshape(-1, 3)
            out.append((m.name.decode() if isinstance(m.name, bytes) else m.name, p, n, idx))
        return cls(out)

    def mask(self, names) -> np.ndarray:
        keep = np.array([n in names for n in self.names])
        return keep[self.surface]


def drawing(s: Surfaces, kits: dict[str, list[str]], wound_kits: dict[str, list[str]],
            hides: dict[str, list[str]], wounds: list[str]) -> tuple[set[str], set[str]]:
    """(the surfaces drawn, the surfaces hidden) with ``wounds`` open: every surface no Gore kit names, less the
    cells the wounds hide, and the kit surfaces the wounds show."""
    kit_of = {k: [n for n in s.names if n in v] for k, v in kits.items()}
    kit_surfaces = {n for v in kit_of.values() for n in v}
    hidden = {m for w in wounds for m in hides.get(w, [])}
    shown = {n for w in wounds for k in wound_kits.get(w, []) for n in kit_of.get(k, [])}
    return {n for n in s.names if n not in kit_surfaces and n not in hidden} | shown, hidden


def wound_sets(wound_leaves: list[str], kills: list[tuple[str, list[str]]]) -> list[tuple[str, list[str]]]:
    """Every wound alone, then every kill's wounds together (in its order), each set once."""
    sets = [(w, [w]) for w in wound_leaves]
    seen = {tuple(w) for _l, w in sets}
    for label, ws in kills:
        if ws and tuple(ws) not in seen:
            seen.add(tuple(ws))
            sets.append((label, list(ws)))
    return sets


__all__ = ["Surfaces", "drawing", "wound_sets", "lua_hides", "sync_hides", "gore_pairs", "decl_kits"]
