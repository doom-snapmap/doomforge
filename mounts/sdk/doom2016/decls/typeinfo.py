"""DOOM 2016's own type info: what each decl field holds, read from the game's reflection.

Two tracked inputs, both build 13954591:

* ``reference/idlib_schema.json``: every reflected struct of the game with its fields' names and C++ types and the
  struct it derives from (``super``), and every enum with its members, read from the build's two executables by
  ``tools/re/reflection_static.py`` (its ``source`` names them). Struct keys are spelled as the community dump
  spelled them (``A::b_t`` is ``A_b_t``); enums keep their C++ names.
* ``doomforge/doom2016/decls/classes2016.json``: the class registry (each idClass and its superclass) and the decl type
  registry (each decl type folder and the decl class it makes), read from the static-initializer registrations of both
  renderers (identical; its ``source`` names the catalogue).

A field that names another decl is a pointer to a decl class (``idDeclEntityDef*``, ``idSoundShader*``,
``idMaterial*``) or a list of them (``idList < const idDeclParticle * , TAG_IDLIST , false >``). The engine resolves the
value through the manager of the pointee's decl type (promoted KB: the registered decl pointer reader selects the
manager by class name), so the value must name a decl of that type. :func:`lookup` answers, for a struct and a
decl's field, what the field holds; :func:`root_struct` gives the struct a decl's ``edit`` block is.

Bases: an idClass's chain is the class registry's; any other struct's is the schema's ``super``, the engine's own
record (``idDeclWeapon`` on ``idDeclInventory``, ``idDeclAIPainNode`` on ``idTypeInfoGraphNode``). A struct nested in
another (``idDeclAF::Body``, key ``idDeclAF_Body``) has no base and reads none of its enclosing struct's fields.
Grade: read. Over the installed game's 26,731 brace-grammar decls this leaves 735 field uses unresolved (69 keys),
where reading a base from the struct's name left 36,376.
"""

from __future__ import annotations

import dataclasses
import functools
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SCHEMA = REPO / "reference" / "idlib_schema.json"
CLASSES = Path(__file__).with_name("classes2016.json")


@dataclasses.dataclass(frozen=True)
class Kind:
    """What a field holds: ``ref`` (a decl of ``decl_class``), ``list`` or ``array`` (of ``element``), ``struct`` (the
    reflected ``struct``), or ``value`` (a number, a string, an enum, a vector: no decl; ``cpp`` its named type when
    it is one the game does not reflect as a struct, so an enum's name)."""
    kind: str
    decl_class: str | None = None
    struct: str | None = None
    element: "Kind | None" = None
    cpp: str | None = None


VALUE = Kind("value")


@functools.lru_cache(maxsize=1)
def _file() -> dict:
    return json.loads(SCHEMA.read_text(encoding="utf-8"))


def _schema() -> dict:
    return _file()["structs"]


@functools.lru_cache(maxsize=1)
def _classes() -> dict:
    return json.loads(CLASSES.read_text(encoding="utf-8"))


def decl_types() -> dict[str, str]:
    """{decl type folder (``entityDef``): its decl class (``idDeclEntityDef``)}, 351 in 13954591."""
    return dict(_classes()["decl_types"])


@functools.lru_cache(maxsize=1)
def _type_of_class() -> dict[str, str]:
    return {c: t for t, c in _classes()["decl_types"].items()}


def type_of_class(decl_class: str) -> str | None:
    """The decl type folder whose manager holds ``decl_class`` (``idSoundShader`` -> ``sound``), else None."""
    return _type_of_class().get(decl_class)


def types_for(decl_class: str) -> set[str] | None:
    """The decl types a field of ``decl_class`` resolves through: the class's own type and the types of the classes
    2016 names as its heirs (``idDeclAIComponent_WaveBlast`` of ``idDeclAIComponent``). None when the game registers no
    type for the class: the pointer reader then searches every type's list (promoted KB, the registered decl pointer
    reader), so any decl of the name is found. The types of heirs the naming does not show (``weapon`` in an
    ``idDeclInventory`` field) are added by the caller from what 2016's own decls write
    (doomforge.doom2016.checks.decl_refs.StockTypes)."""
    if decl_class not in _type_of_class():
        return None
    return {t for c, t in _type_of_class().items() if c == decl_class or c.startswith(decl_class + "_")}


def struct_name(cpp: str) -> str:
    """The schema's key of a nested C++ type name (``A::b_t`` -> ``A_b_t``)."""
    return cpp.replace("::", "_")


def _split_args(inner: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in inner:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


@functools.lru_cache(maxsize=None)
def kind_of(cpp: str) -> Kind:
    """What a field of C++ type ``cpp`` holds."""
    t = cpp.strip()
    arr = re.search(r"\[(\d+)\]$", t)
    if arr:
        return Kind("array", element=kind_of(t[:arr.start()]))
    m = re.match(r"^id(?:Static)?List\s*<(.*)>$", t)
    if m:
        args = _split_args(m.group(1))
        return Kind("list", element=kind_of(args[0])) if args else VALUE
    ptr = t.endswith("*") and not t.endswith("**")
    base = re.sub(r"^const\s+", "", t.rstrip("*").strip()).strip()
    if ptr:
        if base in _type_of_class() or base.startswith("idDecl"):
            return Kind("ref", decl_class=base)
        return VALUE
    s = struct_name(base)
    if s in _schema():
        return Kind("struct", struct=s)
    if re.fullmatch(r"[A-Za-z_][\w:]*", base) and base not in PRIMITIVES:
        return Kind("value", cpp=base)         # a named value type: an enum when its values are enum words
    return VALUE


#: value types that are no enum
PRIMITIVES = frozenset({"bool", "char", "short", "int", "long", "float", "double", "unsigned", "signed", "size_t",
                        "idStr", "idAtomicString", "idStrId", "idVec2", "idVec3", "idVec4", "idColor", "idMat3",
                        "idAngles", "idBounds", "idRandom"})


@functools.lru_cache(maxsize=1)
def _enums() -> dict[str, frozenset[str]]:
    return {name: frozenset(word for word, _value in members) for name, members in _file()["enums"].items()}


def enum_members(cpp: str) -> frozenset[str] | None:
    """The member words of 2016's enum ``cpp`` (``painType_t``, ``idDamageParms::damageType_t``), as the game's own
    enum record lists them; None when the game reflects no enum of that name. Grade: read. Every enum-typed field and
    md6Def row argument of the installed game's decls names such an enum (344 types, 177,786 values), and all but 31
    of their 182,300 words are members: the game's own unknown values (``STAT_POWERUP_KILL``)."""
    return _enums().get(cpp)


@functools.lru_cache(maxsize=1)
def enum_words() -> dict[str, tuple[str, ...]]:
    """{enum word: the names of the enums that hold it} (148 of the 15,332 words sit in more than one)."""
    out: dict[str, list[str]] = {}
    for name, members in _enums().items():
        for w in members:
            out.setdefault(w, []).append(name)
    return {w: tuple(v) for w, v in out.items()}


def enum_with(word: str) -> frozenset[str]:
    """The members of the one enum that holds ``word`` (``PAIN_NONE``: 2016's painType_t, PAIN_NONE to PAIN_MAX);
    empty when no enum or several hold it."""
    names = enum_words().get(word, ())
    return _enums()[names[0]] if len(names) == 1 else frozenset()


def chain(struct: str) -> list[str]:
    """``struct`` and its bases, nearest first: the class registry's superclass for an idClass, the schema's ``super``
    for any other struct."""
    supers, schema = _classes()["classes"], _schema()
    out, seen = [], set()
    cur: str | None = struct
    while cur and cur not in seen:
        seen.add(cur)
        out.append(cur)
        cur = supers[cur] if cur in supers else (schema.get(cur) or {}).get("super")
    return out


@functools.lru_cache(maxsize=None)
def fields_of(struct: str) -> dict[str, str]:
    """{field name: C++ type} of a struct and its bases (the nearest's wins)."""
    out: dict[str, str] = {}
    for s in reversed(chain(struct)):
        for f in (_schema().get(s) or {}).get("fields", []):
            out[f["name"]] = f["type"]
    return out


def lookup_struct(name: str) -> bool:
    """Whether the game reflects a struct of this name."""
    return name in _schema()


def lookup(struct: str, field: str) -> Kind | None:
    """What ``field`` of ``struct`` holds; None when the struct (or a base) does not reflect it."""
    t = fields_of(struct).get(field)
    return None if t is None else kind_of(t)


def root_struct(decl_type: str, entity_class: str | None = None) -> str | None:
    """The reflected struct a decl's ``edit`` block is: an entityDef's entity class (``entity_class``, its resolved
    ``class`` key), else the decl type's class. None when the game reflects no such struct."""
    if decl_type.lower() == "entitydef":
        return entity_class if entity_class and entity_class in _schema() else None
    cls = next((c for t, c in _classes()["decl_types"].items() if t.lower() == decl_type.lower()), None)
    return cls if cls and cls in _schema() else None


__all__ = ["Kind", "VALUE", "decl_types", "type_of_class", "types_for", "kind_of", "chain", "fields_of", "lookup",
           "root_struct", "struct_name"]
