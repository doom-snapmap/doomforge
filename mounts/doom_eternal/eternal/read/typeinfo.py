"""DOOM Eternal's reflected decl types: field types and the units their reflection comments declare.

Eternal's type reflection carries a comment per field, and a field that holds a physical quantity says its unit
there: ``{{ units = m }}``, ``{{ units = m / s }}``, ``{{ units = m / ( s * s ) }}``, ``{{ units = degrees }}``, or in
a few older types a trailing ``(m)`` / ``(s)``.  The dump of that reflection is the tracked
``reference/snaphak_info/SPOILER_eternal_idlib.h`` (one ``struct Name [: Base] {`` per type, a ``//comment`` line
before each field).  This module parses it once and answers, for a decl type and a dotted decl path, the unit of the
field the path names.  A converter rule keyed on these units carries every length Eternal authors in metres into
DOOM 2016 units, field by field, instead of keeping a hand list of the fields that happen to be lengths (the hand
list missed ``cameraOffset``, ``boundsExpansion``, a trail's ``segmentLength``, the distance scales and the LOD
radius, and converted ``pivotOffset``, which has no unit).

Decl paths are the decl text's: ``stages.item[3].systemProperties.cameraOffset`` under a particle's ``edit``; an
``idList`` member is ``item[i]`` (``num`` its count); an array field ``T[N] name`` is written ``name = { name[i] =
... }``; an ``idParticleParm``'s ``val0`` / ``val1`` carry the field's unit (its ``variance`` is a fraction).
"""

from __future__ import annotations

import functools
import re
from pathlib import Path

HEADER = Path(__file__).resolve().parents[4] / "reference" / "snaphak_info" / "SPOILER_eternal_idlib.h"

#: decl type folder -> the struct a decl's ``edit`` block is
DECL_ROOTS = {"particle": "idDeclParticle", "fx": "idDeclFX", "ribbon2": "idDeclRibbon2", "projectile": "idDeclProjectile",
              "damage": "idDeclDamage", "explosion": "idDeclExplosion"}

_STRUCT = re.compile(r"^struct\s+([\w:]+)\s*(?::\s*([\w:]+))?\s*\{\s*$")
_FIELD = re.compile(r"^\s*(.+?)\s+(\w+)\s*;\s*$")
_UNITS = re.compile(r"\{\{\s*units\s*=\s*([^}]*?)\s*\}\}")
_PAREN = re.compile(r"\((m|s|ms|m/s|degrees)(?:[,)])")

#: leaves of a value type that carry the field's unit (others, like idParticleParm.variance, are fractions)
VALUE_LEAVES = {"idParticleParm": ("val0", "val1"), "idParticleScalar": ("baseValue",),
                "idVec2": ("x", "y"), "idVec3": ("x", "y", "z"), "idVec4": ("x", "y", "z", "w"),
                "interval_t": ("min", "max")}


class Field:
    __slots__ = ("type", "name", "unit", "comment", "array")

    def __init__(self, type_: str, name: str, unit: str | None, comment: str, array: int | None):
        self.type, self.name, self.unit, self.comment, self.array = type_, name, unit, comment, array

    @property
    def base(self) -> str:
        """The value type without template arguments, pointers or the array suffix."""
        t = self.type.split("<", 1)[0].strip().rstrip("*").strip()
        return re.sub(r"\[\d+\]$", "", t)

    @property
    def element(self) -> str | None:
        """An idList's (or idStaticList's) element type."""
        m = re.match(r"id(?:Static)?List\s*<\s*(?:const\s+)?([\w:]+)", self.type)
        return m.group(1) if m else None


def _unit(comment: str) -> str | None:
    m = _UNITS.search(comment)
    if m:
        return re.sub(r"\s+", "", m.group(1))
    m = _PAREN.search(comment)
    return m.group(1) if m else None


@functools.lru_cache(maxsize=1)
def structs(path: str = str(HEADER)) -> dict[str, tuple[str | None, list[Field]]]:
    """name -> (base, fields) for every struct of the reflection dump."""
    out: dict[str, tuple[str | None, list[Field]]] = {}
    cur, base, fields, comment = None, None, [], ""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.rstrip("\n")
            if cur is None:
                m = _STRUCT.match(s)
                if m:
                    cur, base, fields, comment = m.group(1), m.group(2), [], ""
                continue
            t = s.strip()
            if t.startswith("};"):
                out[cur] = (base, fields)
                cur = None
                continue
            if t.startswith("//"):
                comment = t[2:].strip()
                continue
            m = _FIELD.match(s)
            if m:
                type_, name = m.group(1).strip(), m.group(2)
                arr = re.search(r"\[(\d+)\]\s*$", type_)
                fields.append(Field(type_, name, _unit(comment), comment, int(arr.group(1)) if arr else None))
            comment = ""
    return out


def fields_of(name: str) -> dict[str, Field]:
    """Every field of a struct, its bases' first."""
    table = structs()
    out: dict[str, Field] = {}
    chain = []
    while name in table:
        chain.append(name)
        name = table[name][0]
    for n in reversed(chain):
        for f in table[n][1]:
            out[f.name] = f
    return out


def _resolve_type(owner: str, type_name: str) -> str:
    """A nested type named in ``owner`` (``idParticleStage::prtSize_t`` written as such, or a sibling)."""
    table = structs()
    if type_name in table:
        return type_name
    scope = owner
    while "::" in scope:
        scope = scope.rsplit("::", 1)[0]
        if f"{scope}::{type_name}" in table:
            return f"{scope}::{type_name}"
    return type_name


def lookup(root: str, path: str) -> tuple[Field | None, str | None]:
    """(the deepest reflected field a decl path names, the leaf key under it) for a path below a struct.

    ``lookup("idParticleStage", "size.size.size[0].val0")`` -> (Field size of prtSize_t, "val0").  The leaf is the
    part of the path inside the field's value type (a vector component, an idParticleParm member), None when the
    path ends on the field itself.  (None, None) when the path leaves the reflection."""
    parts = [p for p in path.split(".") if p]
    cur_type, field, i = root, None, 0
    while i < len(parts):
        part = parts[i]
        key = re.sub(r"\[\d*\]$", "", part)
        fields = fields_of(cur_type)
        if field is not None and field.element and (part.startswith("item[") or part == "num"):
            if part == "num":
                return None, None
            cur_type = _resolve_type(cur_type, field.element)
            field = None
            i += 1
            continue
        if field is not None and field.array and key == field.name:
            i += 1                                       # name[i] inside an array field's block
            continue
        f = fields.get(key)
        if f is None:
            if field is not None:
                return field, ".".join(parts[i:])
            return None, None
        field = f
        nxt = _resolve_type(cur_type, f.base)
        if f.element is None and nxt in structs() and f.base not in VALUE_LEAVES:
            cur_type = nxt
        elif f.element is None:
            # a value type: the rest of the path is a leaf inside it
            rest = parts[i + 1:]
            if rest and f.array and re.sub(r"\[\d*\]$", "", rest[0]) == f.name:
                rest = rest[1:]
            return f, ".".join(rest) or None
        i += 1
    return field, None


def unit(decl_type: str, path: str) -> str | None:
    """The unit of the field a path under a decl's ``edit`` names, if its value leaf carries it; else None.

    A path that ends inside a value type is a unit-carrying leaf only for that type's value members
    (``VALUE_LEAVES``)."""
    root = DECL_ROOTS.get(decl_type)
    if root is None:
        return None
    if path.startswith("edit."):
        path = path[len("edit."):]
    return unit_of(root, path)


def unit_of(root: str, path: str) -> str | None:
    """``unit`` for a path below a struct named directly (``idParticleStage``, ``idFXSingleAction``)."""
    f, leaf = lookup(root, path)
    if f is None or f.unit is None:
        return None
    if leaf is None:
        return f.unit
    leaves = VALUE_LEAVES.get(f.base)
    last = leaf.split(".")[-1]
    return f.unit if leaves and last in leaves else None


#: units a length conversion applies to (metres in the numerator; Eternal writes "m", "m/s", "m/(s*s)")
LENGTH_UNITS = ("m", "m/s", "m/(s*s)", "m/s/s", "m/s^2")


def is_length(decl_type: str, path: str) -> bool:
    u = unit(decl_type, path)
    return u is not None and u.replace(" ", "") in LENGTH_UNITS


__all__ = ["HEADER", "DECL_ROOTS", "structs", "fields_of", "lookup", "unit", "unit_of", "is_length", "LENGTH_UNITS"]
