"""Every decl a mod's decl names is a decl of the type DOOM 2016's type info gives that field, and exists (R-RF1).

The engine resolves a decl field through the manager of the type the field's reflected class names (promoted KB: the
registered decl pointer reader selects the manager by class name): ``emitterSound`` in a wave blast's
``mainEmitterData`` is ``idDeclEntityDef*`` (VK 0x1431995F8, R-LB1 section 12), so a value there is looked up as an
entityDef. A value that names a decl of another type, or no decl at all, is not found; the reader's lookup then makes a
default decl of that name (FindByName with makeDefault 1, same KB fact) in its place (the first port's wave blast named
its sound decl there, and the downloader logged the entityDef it asked for as missing). This check walks every
brace-grammar decl of the mod through 2016's type info (doomforge.doom2016.decls.typeinfo) from the struct its ``edit``
block is (an entityDef's resolved entity class, else the decl type's class; a type info graph's ``object`` and each of
its items by its ``className``) and judges the decl's ``inherit`` (a decl of its own type) and every value of a field
that names a decl:

* **mismatch**: the value names no decl of the field's type, but a decl of another type (the mod's or the game's);
* **missing**: the value names no decl at all, in the mod or in the installed game (its ``.decl`` files: every
  reference of the game's own decls names one, sounds included).

A key the type info does not reflect is counted as unresolved (the key gate, doomforge.doom2016.decls.keys2016, judges
keys); decl types the brace grammar does not read (md6Def, animWeb, breakable, material, table, articulatedFigure) are
counted as not read; both are printed. Source-neutral: it names no source game and no demon.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Callable

from mounts.sdk.core.decl.decltext import DeclSyntaxError, Node, parse, unquote
from mounts.sdk.doom2016.decls import typeinfo as TI

#: values that name no decl
_NULL = {"", "NULL", "null", "none"}


class Names:
    """Which decls exist, by type: the mod's (``decls`` keys, named ``mods/<salt>/<name>`` by the engine) and the
    installed game's (``stock_types(name) -> {type}``, doomforge.doom2016.modfolder.stock2016.StockIndex.types_of)."""

    def __init__(self, decls: dict, salt: str, stock_types: Callable[[str], set[str]]):
        self.pre = f"mods/{salt}/"
        self.mod: dict[str, set[str]] = {}
        for (t, n) in decls:
            self.mod.setdefault((self.pre + n).lower(), set()).add(t.lower())
        self.stock_types = stock_types

    def types(self, name: str) -> set[str]:
        low = name.lower()
        out = set(self.mod.get(low, ()))
        if not low.startswith(self.pre):
            out |= {t.lower() for t in self.stock_types(name)}
        return out


def _entity_class(name: str, tree_of: Callable[[str], Node | None]) -> str | None:
    """An entityDef's ``class``, through its ``inherit`` chain (``tree_of(engine name)``)."""
    seen = set()
    while name and name.lower() not in seen:
        seen.add(name.lower())
        tree = tree_of(name)
        if tree is None:
            return None
        cls = unquote(tree.scalar("class") or "")
        if cls:
            return cls
        name = unquote(tree.scalar("inherit") or "")
    return None


def _walk(struct: str, node: Node, path: str, out: list, unresolved: Counter) -> None:
    for child in node.children or ():
        key = child.key
        if key == "num":
            continue
        base = key.split("[", 1)[0]
        kind = TI.lookup(struct, base)
        if kind is None:
            unresolved[f"{struct}.{base}"] += 1
            continue
        _value(kind, child, f"{path}.{key}" if path else key, out, unresolved)


class Found(list):
    """The decl-naming values a walk found ((path, decl class, value)), and in ``enums`` its enum-typed values
    ((path, the field's type name, value))."""

    def __init__(self):
        super().__init__()
        self.enums: list[tuple[str, str, str]] = []


_ENUM_VALUE = re.compile(r"^[A-Z][A-Z0-9_]*(?: [A-Z][A-Z0-9_]*)*$")


def _value(kind: TI.Kind, node: Node, path: str, out: list, unresolved: Counter) -> None:
    if kind.kind == "value" and kind.cpp and not node.is_block:
        v = (unquote(node.value or "") or "").strip()
        if v and _ENUM_VALUE.match(v) and isinstance(out, Found):
            out.enums.append((path, kind.cpp, v))
    elif kind.kind == "ref":
        if not node.is_block:
            out.append((path, kind.decl_class, unquote(node.value or "")))
    elif kind.kind in ("list", "array") and kind.element is not None:
        if node.is_block:
            for c in node.children or ():
                if c.key != "num":
                    _value(kind.element, c, f"{path}.{c.key}", out, unresolved)
        elif kind.kind == "array":
            _value(kind.element, node, path, out, unresolved)
    elif kind.kind == "struct" and node.is_block:
        _walk(kind.struct, node, path, out, unresolved)


def references(decl_type: str, tree: Node, entity_class: str | None = None) -> tuple[list, Counter] | None:
    """[(path below ``edit``, the field's decl class, the value)] of every decl-naming field the decl writes, and the
    unresolved keys; None when 2016 reflects no struct for the decl's ``edit``."""
    struct = TI.root_struct(decl_type, entity_class)
    edit = tree.get("edit")
    graph = edit is not None and edit.is_block and edit.get("subGraphs") is not None
    if struct is None and not graph:
        return None
    out = Found()
    unresolved: Counter = Counter()
    if graph:
        # a type info graph (idDeclTypeInfoGraph's text form: the decl's own fields under ``edit.object``, and every
        # subgraph, node and link an ``object = { className = "<class>"; object = { <its fields> } }``)
        own = edit.get("object")
        if struct is not None and own is not None and own.is_block:
            _walk(struct, own, "object", out, unresolved)
        _graph_objects(edit.get("subGraphs"), "subGraphs", out, unresolved)
    elif edit is not None and edit.is_block:
        _walk(struct, edit, "", out, unresolved)
    return out, unresolved


def _graph_objects(node: Node, path: str, out: list, unresolved: Counter) -> None:
    for child in node.children or ():
        if not child.is_block:
            continue
        here = f"{path}.{child.key}"
        cls = unquote(child.scalar("className") or "")
        obj = child.get("object")
        if cls and obj is not None and obj.is_block:
            if TI.lookup_struct(cls):
                _walk(cls, obj, here + ".object", out, unresolved)
            else:
                unresolved[f"{cls} (not reflected)"] += 1
            continue
        _graph_objects(child, here, out, unresolved)


_MD6_ANIM = re.compile(r'anim "([^"]+)" \{')
_MD6_EVENT = re.compile(r'event "(\w+)" \{(.*?)\}', re.S)
_MD6_META = ("frame", "row", "locked", "disabled")


def md6_enum_args(text: str) -> list[tuple[str, str, str]]:
    """[(``<clip>:<event>``, the argument's enum type, its value)] of every enum argument of an md6Def's frame rows:
    an argument line is ``<type token> <value>``; the row grammar's own tokens (``string``, ``int``, ``float``, a decl
    token) are not enums."""
    from mounts.sdk.doom2016.anim import vocab

    plain = set(_MD6_META)
    out = []
    anims = [(m.start(), m.group(1)) for m in _MD6_ANIM.finditer(text)]
    for ev in _MD6_EVENT.finditer(text):
        clip = next((c for s, c in reversed(anims) if s < ev.start()), "")
        for line in ev.group(2).splitlines():
            parts = line.strip().split()
            if len(parts) < 2 or parts[0] in plain or not vocab.is_enum_token(parts[0]):
                continue
            value = " ".join(parts[1:]).strip('"')
            if _ENUM_VALUE.match(value):
                out.append((f"{clip.rsplit('/', 1)[-1]}:{ev.group(1)}", parts[0], value))
    return out


CACHE_NAME = "decl-ref-types.v5.json"


class StockTypes:
    """The decl types 2016's own decls name in a field of each decl class, beyond the class's own type: its heirs the
    class names do not show (``weapon``, ``ammo``, ``throwable`` and six more in ``idDeclInventory`` fields; the
    prop component classes' own kinds, as ``propitem`` in ``idDeclProp_UseComponent``'s; thirteen weapon data types
    in ``idDeclWeapon_Data``'s: seven classes in all). Read from every brace-grammar decl of the installed game by the
    same walk as the check (13954591: 26,731 decls, 108,634 references; every value names a decl, and every one of
    another type than its field's is a type of the same family: no stock decl names a sound where an entity goes).
    Grade: read."""

    def __init__(self, data: dict):
        self.data = data
        self.extra: dict[str, set[str]] = {c: set(ts) for c, ts in data["extra"].items()}

    def accepted(self, decl_class: str) -> set[str] | None:
        own = TI.types_for(decl_class)
        if own is None:
            return None
        return {t.lower() for t in own} | self.extra.get(decl_class, set())

    @classmethod
    def build(cls, root: Path) -> "StockTypes":
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
        from mounts.sdk.doom2016.snapmap.stock import StockText

        index = StockIndex(Path(root))
        texts = StockText(index)
        stock_types, _tree = stock_readers(root)
        trees: dict[str, Node | None] = {}

        def entity_tree(name: str) -> Node | None:
            d = f"entitydef/{name}"
            if d not in trees:
                try:
                    trees[d] = texts.tree(d) if texts.has(d) else None
                except DeclSyntaxError:
                    trees[d] = None
            return trees[d]

        extra: dict[str, Counter] = {}
        seen, n_decls, n_refs, n_missing = set(), 0, 0, 0
        for r in index.rows:
            low = r.path.lower()
            if not (low.startswith("generated/decls/") and low.endswith(".decl")) or (r.type.lower(), r.name.lower()) in seen:
                continue
            seen.add((r.type.lower(), r.name.lower()))
            if r.type.lower() == "md6def":
                continue
            try:
                raw = index.read(r.path).decode("utf-8", "replace")
            except (ValueError, KeyError):
                continue
            try:
                tree = parse(raw)
            except DeclSyntaxError:
                continue
            ecls = _entity_class(r.name, entity_tree) if r.type.lower() == "entitydef" else None
            got = references(r.type, tree, ecls)
            if got is None:
                continue
            n_decls += 1
            for _path, dc, value in got[0]:
                if value in _NULL:
                    continue
                n_refs += 1
                own = TI.types_for(dc)
                have = {t.lower() for t in stock_types(value)}
                if not have:
                    n_missing += 1
                if own is None or have & {t.lower() for t in own}:
                    continue
                # only a name of one type says which heir the field took: a name several types hold (``quad_damage/
                # base`` is a propStatusEffect and a statusEffect) would let the other type in by coincidence
                if len(have) == 1:
                    extra.setdefault(dc, Counter())[next(iter(have))] += 1
        return cls({"schema": CACHE_NAME, "doom_root": str(root), "decls": n_decls, "references": n_refs,
                    "missing": n_missing,
                    "extra": {c: sorted(ts) for c, ts in sorted(extra.items())},
                    "counts": {c: dict(ts) for c, ts in sorted(extra.items())}})

    @classmethod
    def load_or_build(cls, root: Path, cache: Path | None) -> "StockTypes":
        from mounts.sdk.core import cachefs

        data = cachefs.read_json(cache) if cache else None
        if data and data.get("schema") == CACHE_NAME:
            return cls(data)
        out = cls.build(root)
        if cache:
            cachefs.atomic_write_text(cache, json.dumps(out.data, indent=0))
        return out


def check(decls: dict, salt: str, stock_types: Callable[[str], set[str]],
          stock_tree: Callable[[str, str], Node | None], families: StockTypes | None = None) -> dict:
    """The mod's decl references against 2016's type info. ``decls``: {(type, name): engine text} (the gate's
    ``emitted_from_mod``); ``stock_tree(type, name)``: an installed decl's tree or None; ``families``: the heir types
    2016's own decls name per class (:class:`StockTypes`). Returns {"findings": [...], "references", "decls",
    "unresolved", "not_read"}; a finding is {"decl", "field", "expects", "expects_types", "value", "fault", "found"}."""
    families = families or StockTypes({"extra": {}})
    names = Names(decls, salt, stock_types)
    pre = f"mods/{salt}/"
    trees: dict[tuple[str, str], Node | None] = {}

    def tree(t: str, n: str) -> Node | None:
        key = (t.lower(), n)
        if key not in trees:
            text = decls.get(key)
            try:
                trees[key] = parse(text) if text is not None else None
            except DeclSyntaxError:
                trees[key] = None
        return trees[key]

    def entity_tree(name: str) -> Node | None:
        if name.lower().startswith(pre):
            return tree("entitydef", name[len(pre):])
        own = tree("entitydef", name)
        return own if own is not None else stock_tree("entityDef", name)

    findings, not_read = [], Counter()
    unresolved: Counter = Counter()
    n_refs = n_decls = n_enums = 0
    for (t, n) in sorted(decls):
        if t == "md6def":
            # an md6Def is no brace-grammar decl, but its frame rows name each argument's type: every enum argument
            # is a member of 2016's enum of that type (doomforge.doom2016.anim.vocab: the row grammar's own tokens)
            for path, cpp, value in md6_enum_args(decls[(t, n)]):
                n_enums += 1
                members = TI.enum_members(cpp)
                known = TI.enum_words()
                bad = [w for w in value.split() if (w not in members if members is not None else w not in known)]
                if bad:
                    findings.append({"decl": f"{t}/{n}", "field": path, "expects": cpp, "expects_types": ["enum"],
                                     "value": value, "fault": "enum", "found": bad})
        root = tree(t, n)
        if root is None:
            not_read[f"{t} (not the brace grammar)"] += 1
            continue
        # the parent: 2016 looks an inherit up among the decl's own type (an unknown one only warns, promoted KB)
        parent = unquote(root.scalar("inherit") or "")
        if parent:
            n_refs += 1
            have = names.types(parent)
            if t.lower() not in have:
                findings.append({"decl": f"{t}/{n}", "field": "inherit", "expects": f"a {t} (its own type)",
                                 "expects_types": [t.lower()], "value": parent,
                                 "fault": "mismatch" if have else "missing", "found": sorted(have)})
        cls = _entity_class(pre + n, entity_tree) if t == "entitydef" else None
        got = references(t, root, cls)
        if got is None:
            not_read[f"{t} (no reflected struct{': class ' + cls if cls else ''})"] += 1
            continue
        refs, unres = got
        n_decls += 1
        unresolved.update(unres)
        for path, decl_class, value in refs:
            if value in _NULL:
                continue
            n_refs += 1
            want = families.accepted(decl_class)
            have = names.types(value)
            if have and (want is None or have & want):
                continue
            findings.append({"decl": f"{t}/{n}", "field": path, "expects": decl_class,
                             "expects_types": sorted(want) if want is not None else ["any"], "value": value,
                             "fault": "mismatch" if have else "missing", "found": sorted(have)})
        for path, cpp, value in refs.enums:
            n_enums += 1
            members = TI.enum_members(cpp)
            known = TI.enum_words()
            bad = [w for w in value.split() if (w not in members if members is not None else w not in known)]
            if bad:
                findings.append({"decl": f"{t}/{n}", "field": path, "expects": cpp,
                                 "expects_types": ["enum"], "value": value, "fault": "enum", "found": bad})
    return {"findings": findings, "references": n_refs, "enum_values": n_enums, "decls": n_decls,
            "unresolved": dict(unresolved), "not_read": dict(not_read)}


def text(out: dict, limit: int = 12) -> str:
    f = out["findings"]
    lines = [f"decl references: {out['references']} references in {out['decls']} decls against 2016's type info, "
             f"{len(f)} finding(s) ({sum(1 for x in f if x['fault'] == 'mismatch')} of another type, "
             f"{sum(1 for x in f if x['fault'] == 'missing')} missing, "
             f"{sum(1 for x in f if x['fault'] == 'enum')} enum value(s) of {out.get('enum_values', 0)} not in "
             f"2016's enum); {sum(out['unresolved'].values())} keys the type info does not reflect"]
    for x in f[:limit]:
        if x["fault"] == "enum":
            lines.append(f"  enum: {x['decl']} {x['field']} = \"{x['value']}\": {', '.join(x['found'])} not in "
                         f"2016's {x['expects']}")
            continue
        lines.append(f"  {x['fault']}: {x['decl']} {x['field']} = \"{x['value']}\": 2016 reads a {x['expects']} "
                     f"({'/'.join(x['expects_types'])})" + (f", the name is a {'/'.join(x['found'])}" if x["found"] else ""))
    if len(f) > limit:
        lines.append(f"  ... {len(f) - limit} more")
    if out.get("not_read"):
        lines.append("  not read: " + ", ".join(f"{n} {k}" for k, n in sorted(out["not_read"].items())))
    if out.get("unresolved"):
        lines.append("  keys the type info does not reflect: " + ", ".join(
            f"{k} ({n})" for k, n in sorted(out["unresolved"].items(), key=lambda kv: -kv[1])[:12]))
    return "\n".join(lines) + "\n"


def fx_renderparms(decls, salt, contributions, stock_tree, native_text=None):
    """Every runnable native render-parameter action needs the reference the typed-field check validates."""
    from mounts.sdk.core.decl.inherit import effective_items, resolved

    prefix = f"mods/{salt}/"
    folder = "generated/decls/fx/"
    paths = {r["path"].lower() for r in contributions}
    names = {p[len(folder):-5] for p in paths if p.startswith(folder) and p.endswith(".decl")}
    findings = []
    count = 0

    def tree_of(kind, name):
        name = name.lower()
        if name.startswith(prefix):
            text = decls.get(("fx", name[len(prefix):]))
        elif name in names:
            text = native_text(folder + name + ".decl") if native_text else None
        else:
            return stock_tree(kind, name)
        if not text:
            return None
        # An SDK glow is compiled with a named target (bloomcolor by default).
        header = re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)
        if re.match(r"\s*\{\s*type[ \t]+effect\b", header, re.I):
            return Node("", children=[])
        return parse(text)

    for name in sorted(names):
        label = "fx/" + name.removeprefix(prefix)
        try:
            tree = resolved(tree_of, "fx", name)
            if tree is None:
                findings.append(f"{label}: missing contributed declaration")
                continue
            for item in effective_items(tree.find("edit", "editEvents")):
                if unquote(item.scalar("type") or "").upper() != "FX_RENDERPARM" or (
                        unquote(item.scalar("enabled") or "true").lower() in ("0", "false")):
                    continue
                count += 1
                target = unquote(item.scalar("renderParmParms", "declRenderParm") or "").strip()
                if target.lower() in ("", "null", "none"):
                    action = unquote(item.scalar("name") or "")
                    findings.append(f"{label} {item.key} {action}: missing renderParmParms.declRenderParm")
        except ValueError as exc:
            findings.append(f"{label}: {exc}")
    return {"decls": len(names), "actions": count, "findings": findings}


def stock_readers(root: Path):
    """(``stock_types``, ``stock_tree``) for the installed game at ``root``: the decl types of a name among the game's
    files (both SnapMap containers), and an installed decl's tree."""
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.snapmap.stock import StockText

    index = StockIndex(Path(root))
    texts = StockText(index)

    def stock_types(name: str) -> set[str]:
        return set(index.types_of(name))

    def stock_tree(t: str, n: str) -> Node | None:
        decl = f"{t.lower()}/{n}"
        if not texts.has(decl):
            return None
        try:
            return texts.tree(decl)
        except DeclSyntaxError:
            return None

    return stock_types, stock_tree


__all__ = ["Names", "references", "check", "text", "stock_readers"]
