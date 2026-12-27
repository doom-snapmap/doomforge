"""The DOOM 2016 key vocabulary, read from the installed game's own decls.

Every key path the generator writes must occur in at least one decl of the
same type that build 13954591 ships (the SnapMap containers the product
indexes: ``snap_gameresources`` and ``gameresources``).  The corpus records,
per decl type, each normalised key path (``item[3]`` -> ``item[]``), whether it
is a block or a scalar, and a few numeric samples (so a converted value's
scale can be compared with what 2016 writes for the same key).
"""

from __future__ import annotations

import json
import re
import statistics
import zlib
from pathlib import Path
from typing import Iterable

from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

from mounts.sdk.core.decl.decltext import DeclSyntaxError, num, parse, walk

CORPUS_SCHEMA = "doomforge.keys2016.v7"
_ENUM = re.compile(r'^"?[A-Z][A-Z0-9_]*(?: [A-Z][A-Z0-9_]*)*"?$')

TYPES = (
    "entityDef", "damage", "projectile", "weapon", "ammo", "aiEvent", "fx", "particle", "ribbon",
    "aiBehavior", "aiThreatManagement", "entityDamage", "snapEditorEntityDef", "snapAIEncounter",
    "snapAIScore", "explosion", "projectileImpactEffect", "aiComponent_WaveBlast", "actorModifier",
    "aiComponent_LaserTargeter", "aiMovementGraph", "targeting", "aiPositioningParms",
    "aiComponent_PathManager", "aiComponent_PositionAwareness", "table",
    "goreGraph", "gorewounds", "advancedScreenViewShake", "rumble", "syncInteractions",
    # the aim graph's decls (doomforge.eternal.rules.aim) and the impact sounds: written as whole texts, gated since
    # R-PK1 (F10). breakable is not here: its decl is not in the brace grammar this corpus parses (bare quoted
    # geometry names). checks.breakables reads its native text, typed references and discrete model.
    "fkGraph", "trackingParms", "aiTurnParms", "impactSounds",
    # a ported demon's codex entry (the SnapMap contract, doomforge.doom2016.snapmap.contract.codex)
    "codex",
)

# A block whose children are keyed by a name the author chose, not by a field: the gate compares what is under the
# name. An fkGraph's ``links`` holds one block per node, keyed by the node's name (stock fkgraph/hellknight:
# ``links = { spine = { link = { ... } } spine1 = { ... } }``; all 4 installed fkGraphs).
NAMED_LEVELS = {"fkgraph": ("links",)}
NAME = "<name>"


def canon(decl_type: str, path: str) -> str:
    """A key path with the name-keyed levels of its decl type (NAMED_LEVELS) as ``<name>``."""
    levels = NAMED_LEVELS.get(decl_type.lower())
    if not levels:
        return path
    parts = path.split(".")
    for i in range(1, len(parts)):
        if parts[i - 1] in levels:
            parts[i] = NAME
    return ".".join(parts)


def _read(index: StockIndex, row) -> bytes:
    data_file = index.base / f"{row.container}.{'patch' if row.selector else 'resources'}"
    with open(data_file, "rb") as handle:
        handle.seek(row.offset)
        raw = handle.read(row.zsize)
    return raw if row.zsize == row.size else zlib.decompressobj(-15).decompress(raw, row.size)


class Corpus:
    def __init__(self, data: dict):
        self.data = data
        self.types = {t.lower(): t for t in data["types"]}

    # ------------------------------------------------------------ build
    @classmethod
    def build(cls, doom_root: Path, types: Iterable[str] = TYPES) -> "Corpus":
        index = StockIndex(Path(doom_root))
        wanted = {t.lower(): t for t in types}
        out: dict[str, dict] = {}
        names: dict[str, list[str]] = {}
        seen: set[tuple[str, str]] = set()
        for row in index.rows:
            t = wanted.get(row.type.lower())
            if not t or not row.path.endswith(".decl"):
                continue
            key = (t, row.name.lower())
            if key in seen:
                continue
            seen.add(key)
            names.setdefault(t, []).append(row.name)
            try:
                root = parse(_read(index, row).decode("utf-8", "replace"))
            except (DeclSyntaxError, zlib.error):
                continue
            paths = out.setdefault(t, {})
            for path, node in walk(root):
                p = canon(t, ".".join(path))
                rec = paths.get(p)
                if rec is None:
                    rec = paths[p] = {"block": 0, "scalar": 0, "decls": 0, "samples": [], "enum": set()}
                rec["block" if node.is_block else "scalar"] += 1
                rec["decls"] += 1
                if not node.is_block:
                    v = num(node.value)
                    if v is not None:
                        if len(rec["samples"]) < 400:
                            rec["samples"].append(v)
                    elif _ENUM.match(node.value or "") and len(rec["enum"]) < 400:
                        rec["enum"].update(node.value.strip('"').split())
        for paths in out.values():
            for rec in paths.values():
                s = rec.pop("samples")
                rec["median"] = statistics.median(s) if s else None
                rec["n_numeric"] = len(s)
                rec["enum"] = sorted(rec["enum"])
        return cls({"schema": CORPUS_SCHEMA, "doom_root": str(doom_root), "requested_types": sorted(wanted), "types": out,
                    "names": {t: sorted(v) for t, v in names.items()}})

    @classmethod
    def load_or_build(cls, doom_root: Path, cache: Path | None) -> "Corpus":
        from mounts.sdk.core import cachefs

        data = cachefs.read_json(cache) if cache and cache.is_file() else None
        if (data and data.get("schema") == CORPUS_SCHEMA
                and set(data.get("requested_types", ())) == {t.lower() for t in TYPES}):
            return cls(data)
        corpus = cls.build(doom_root)
        if cache:
            cachefs.atomic_write_text(cache, json.dumps(corpus.data))     # shared by every emit at once (R-RF1)
        return corpus

    # ------------------------------------------------------------ queries
    def _paths(self, decl_type: str) -> dict:
        return self.data["types"].get(self.types.get(decl_type.lower(), decl_type), {})

    def has(self, decl_type: str, path: str, block: bool | None = None) -> bool:
        rec = self._paths(decl_type).get(canon(decl_type, path))
        if rec is None:
            return False
        if block is None:
            return True
        return rec["block" if block else "scalar"] > 0

    def record(self, decl_type: str, path: str) -> dict | None:
        return self._paths(decl_type).get(canon(decl_type, path))

    def has_name(self, decl_type: str, name: str) -> bool:
        names = self.data["names"].get(self.types.get(decl_type.lower(), decl_type), [])
        low = name.lower()
        return any(n.lower() == low for n in names)

    def enum_ok(self, decl_type: str, path: str, value: str) -> bool:
        """True when every word of an enum/flag value occurs in 2016 decls of
        this type at a key of the same name (one enum per field name: every
        ``calcType`` is particleCalcType_t, every ``item[]`` of a condition list
        is fxCondition_t)."""
        if self.record(decl_type, path) is None:
            return False
        words = value.strip('"').split()
        allowed = self._leaf_enum(decl_type, path)
        return all(w in allowed for w in words)

    def _leaf_enum(self, decl_type: str, path: str) -> set[str]:
        cache = self.__dict__.setdefault("_leaf_cache", {})
        path = canon(decl_type, path)
        leaf = path.rsplit(".", 1)[-1]
        parent = path.rsplit(".", 2)[-2] if path.count(".") >= 1 else ""
        key = (decl_type.lower(), leaf, parent if leaf == "item[]" else "")
        if key not in cache:
            vals: set[str] = set()
            for p, rec in self._paths(decl_type).items():
                if p.rsplit(".", 1)[-1] != leaf:
                    continue
                if leaf == "item[]" and (p.rsplit(".", 2)[-2] if p.count(".") >= 1 else "") != key[2]:
                    continue
                vals.update(rec.get("enum", []))
            cache[key] = vals
        return cache[key]

    def is_enum_value(self, value: str | None) -> bool:
        return bool(value) and bool(_ENUM.match(value)) and value.strip('"') not in ("", "NULL")


__all__ = ["Corpus", "NAMED_LEVELS", "TYPES", "canon"]
