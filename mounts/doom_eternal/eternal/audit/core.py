"""Readers shared by the audit sections: the Eternal source, the emitted mod, stock DOOM 2016.

Every reader answers the same few questions (what decls exist, what does decl X say, does name Y exist)
so a section can be tested on synthetic text with the ``Dict*`` doubles at the bottom.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from mounts.sdk.core.decl.tree import DeclNode, parse_decl, unquote

REPO = Path(__file__).resolve().parents[4]
from mounts.sdk.core import paths as P  # noqa: E402
from mounts.sdk.doom2016.units import UNITS_PER_METRE
# source decl type -> the directory name the emitter writes it under
TYPE_MAP = {"material2": "material", "ribbon2": "ribbon", "impacteffect": "projectileimpacteffect",
            "destructible": "breakable", "gorecontainer": "goregraph"}


# ------------------------------------------------------------------ trees
def tree(text: str) -> DeclNode:
    return parse_decl(text or "", strict=False)


def unq(v: str | None) -> str:
    if v is None:
        return ""
    u = unquote(v)
    return u if u is not None else v


def flat(node: DeclNode, prefix: str = "") -> dict[str, str]:
    """``{dotted path: unquoted scalar}`` for every scalar under ``node``."""
    out: dict[str, str] = {}
    for c in node.children:
        p = f"{prefix}.{c.key}" if prefix else c.key
        if c.is_block:
            out.update(flat(c, p))
        else:
            out[p] = unq(c.value)
    return out


def child(node: DeclNode | None, *keys: str) -> DeclNode | None:
    for k in keys:
        if node is None:
            return None
        node = node.child(k)
    return node


def items(node: DeclNode | None) -> list[DeclNode]:
    """The ``item[N]`` children of a list block, in order."""
    return [c for c in (node.children if node else []) if re.match(r"item\[\d+\]$", c.key)]


def list_values(node: DeclNode | None) -> list[str]:
    return [unq(c.value) for c in items(node) if not c.is_block]


def cmp_value(src: str, emit: str) -> str:
    """``same`` | ``converted`` (metres to units, ms to s) | ``changed``."""
    if src == emit:
        return "same"
    try:
        s, e = float(src), float(emit)
    except ValueError:
        return "changed"
    tol = 1e-3 * max(1.0, abs(s), abs(e))
    if abs(s - e) <= 1e-6 * max(1.0, abs(s)):
        return "same"
    if abs(s * UNITS_PER_METRE - e) <= tol or abs(s / 1000.0 - e) <= tol:
        return "converted"
    return "changed"


def diff_flat(src: dict[str, str], emit: dict[str, str], norm, renames: dict[str, str] | None = None) -> dict:
    """Field-level diff of two flat dicts.  ``norm`` maps a value to its comparison form."""
    renames = renames or {}
    same, conv, changed, dropped = [], [], [], []
    used = set()
    for k, v in src.items():
        ek = renames.get(k, k)
        if ek in emit:
            used.add(ek)
            r = cmp_value(norm(v), norm(emit[ek]))
            if r == "same":
                same.append(k)
            elif r == "converted":
                conv.append(k)
            else:
                changed.append((k, v, emit[ek]))
        else:
            dropped.append((k, v))
    added = [(k, v) for k, v in emit.items() if k not in used]
    return {"same": same, "converted": conv, "changed": changed, "dropped": dropped, "added": added}


# ------------------------------------------------------------------ source
class Source:
    """The Eternal demon: the inventory rows of its closure and the extracted decl bodies."""

    def __init__(self, demon: str, repo: Path = REPO, inventory: Path | None = None):
        self.repo = Path(repo)
        self.demon = demon
        recipe_path = self.repo / "doomforge" / "demons" / demon / "emit.json"
        self.recipe = json.loads(recipe_path.read_text(encoding="utf8")) if recipe_path.is_file() else {}
        inv = inventory or (P.resolve(self.recipe["inventory"], demon) if self.repo == REPO
                            else self.repo / self.recipe["inventory"])
        data = json.loads(Path(inv).read_text(encoding="utf8"))
        self.rows = data["assets"]
        self.by_name = {r["name"]: r for r in self.rows}
        self._text: dict[str, str | None] = {}

    @staticmethod
    def split(name: str) -> tuple[str, str] | None:
        if not name.startswith("generated/decls/") or not name.endswith(".decl"):
            return None
        t, _, rel = name[len("generated/decls/"):-len(".decl")].partition("/")
        return t, rel

    def decls(self, type_: str) -> list[str]:
        out = []
        for r in self.rows:
            sp = self.split(r["name"])
            if sp and sp[0] == type_ and r.get("body"):
                out.append(sp[1])
        return sorted(out)

    def scope(self, type_: str, rel: str) -> str:
        return (self.by_name.get(f"generated/decls/{type_}/{rel}.decl") or {}).get("scope", "")

    def text(self, type_: str, rel: str) -> str | None:
        name = f"generated/decls/{type_}/{rel}.decl"
        if name in self._text:
            return self._text[name]
        row = self.by_name.get(name)
        t = None
        if row and row.get("body"):
            p = P.object_file(row["body"]["object"]) if self.repo == REPO else self.repo / row["body"]["object"]
            if p.is_file():
                t = p.read_bytes().decode("utf-8", errors="replace")
        self._text[name] = t
        return t

    def binary(self, name: str) -> bytes | None:
        row = self.by_name.get(name)
        if row and row.get("body"):
            p = P.object_file(row["body"]["object"]) if self.repo == REPO else self.repo / row["body"]["object"]
            if p.is_file():
                return p.read_bytes()
        return None

    def all_decl_texts(self):
        for r in self.rows:
            sp = self.split(r["name"])
            if sp and r.get("body"):
                yield sp[0], sp[1], self.text(sp[0], sp[1]) or ""

    def main_md6def(self) -> tuple[str, str]:
        model = self.recipe["entity"]["model"]
        return "md6def", "md6def/" + model


# ------------------------------------------------------------------ emitted mod
class Mod:
    def __init__(self, folder: Path, *, member: str = ""):
        from mounts.sdk.doom2016.modfolder.authoring import EngineView
        from mounts.doom_eternal.eternal.rules.model.kits import skin_prefix

        self.root = Path(folder)
        self.skin = skin_prefix(member) if member else ""
        # the engine's view of the folder in either layout (the author's layout since R-NM1)
        self.view = EngineView(self.root)
        self.salt = self.view.salt
        self._decls: dict[str, list[str]] | None = None
        self._files: set[str] | None = None

    # names: strip the mod's namespace so an emitted name compares with the Eternal one
    def norm(self, s: str) -> str:
        if self.skin:
            s = s.replace(self.ref(self.skin), self.ref(""))
        s = re.sub(rf"((?<=\W)|^)(md6/)?mods/{self.salt}/", lambda m: m.group(2) or "", s)
        s = re.sub(rf"((?<=[/\"])|^){self.salt}_", "", s)
        return re.sub(rf"_{self.salt}(?=([\"./\s]|$))", "", s)

    def ref(self, rel: str) -> str:
        return f"mods/{self.salt}/{rel}"

    def decl_dirs(self) -> dict[str, list[str]]:
        if self._decls is None:
            found: dict[str, list[str]] = {}
            for req in self.view.requests():
                if req.startswith("generated/decls/") and req.endswith(".decl"):
                    t, _, rest = req[16:].partition("/")
                    if rest:
                        found.setdefault(t, []).append(rest[:-5])
            self._decls = {t: sorted(v) for t, v in found.items()}
        return self._decls

    def types(self) -> list[str]:
        return sorted(self.decl_dirs())

    def refs(self, type_: str) -> list[str]:
        return self.decl_dirs().get(type_, [])

    def emitted_rel(self, type_: str, rel: str) -> list[str]:
        """The emitted refs a source decl ``type_/rel`` may have been written as."""
        out = [f"mods/{self.salt}/{rel}"]
        if type_ == "md6def" and rel.startswith("md6def/"):
            out.insert(0, f"mods/{self.salt}/{rel[len('md6def/'):]}")
        if type_ == "gorewounds":
            out.append(f"mods/{self.salt}/wounds/{rel}")
        if type_ == "destructible" and rel.startswith("destructible/"):
            out.append(f"mods/{self.salt}/breakable/{rel[len('destructible/'):]}")
        if type_ == "gorecontainer":
            out.append(f"mods/{self.salt}/{rel.replace('superheavy/', '')}")
        if self.skin:
            out = [self.ref(self.skin) + r.removeprefix(self.ref("")) for r in out] + out
        return out

    def find(self, type_: str, rel: str) -> tuple[str, str] | None:
        """(emitted type dir, ref) for a source decl, or None."""
        for t in dict.fromkeys([type_, TYPE_MAP.get(type_, type_)]):
            have = set(self.refs(t))
            for r in self.emitted_rel(type_, rel):
                if r in have:
                    return t, r
        base = rel.rsplit("/", 1)[-1]
        for t in dict.fromkeys([type_, TYPE_MAP.get(type_, type_)]):
            same = [r for r in self.refs(t) if r.rsplit("/", 1)[-1] == base]
            if len(same) == 1 and type_ in ("impacteffect", "gorecontainer", "gorewounds", "destructible", "explosion"):
                return t, same[0]
        return None

    def text_of(self, type_: str, ref: str) -> str | None:
        return self.view.text(f"generated/decls/{type_}/{ref}.decl")

    def has(self, type_: str, ref: str) -> bool:
        return ref in set(self.refs(type_)) or ref in set(self.refs(TYPE_MAP.get(type_, type_)))

    def files(self) -> set[str]:
        if self._files is None:
            self._files = self.view.requests()
        return self._files

    def has_image(self, name: str) -> bool:
        stem = re.sub(r"\.tga$", "", name)
        return any(f"generated/{sub}/{stem}.bimage" in self.files() for sub in ("image", "decalatlas"))

    def has_model(self, name: str) -> bool:
        stem = re.sub(r"\.(lwo|ase|bmodel)$", "", name)
        return any(re.search(rf"/{re.escape(stem)}\.[a-z0-9]*model$", f) for f in self.files())

    def all_decl_texts(self):
        for t, refs in self.decl_dirs().items():
            for r in refs:
                yield t, r, self.text_of(t, r) or ""


# ------------------------------------------------------------------ stock 2016
class Stock:
    """Stock DOOM 2016: names it holds and the vocabularies its own decls use."""

    def __init__(self, doom_root: str, cache_dir: Path | None = None):
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
        self.index = StockIndex(Path(doom_root))
        self.cache = Path(cache_dir) / "stock-vocab.json" if cache_dir else None
        self._vocab = None

    def has(self, name: str, type_: str | None = None) -> bool:
        return self.index.has_name(name, type_) or (type_ is None and self.index.has_path(name))

    def has_image(self, name: str) -> bool:
        stem = re.sub(r"\.tga$", "", name)
        return self.index.has_name(stem, "image") or self.index.has_name(stem)

    def read_text(self, name: str, type_: str | None = None) -> str | None:
        row = self.index.row_for(name)
        if row is None or (type_ and row.type.lower() != type_.lower()):
            return None
        return self.index.read(name).decode("latin-1")

    def vocab(self) -> dict:
        if self._vocab is not None:
            return self._vocab
        from mounts.sdk.core import cachefs

        kept = cachefs.read_json(self.cache) if self.cache and self.cache.is_file() else None
        if kept is not None:
            self._vocab = kept
            return self._vocab
        from collections import Counter
        ev, types, starts, stops, rparms = Counter(), Counter(), Counter(), Counter(), Counter()
        fxtags, mdtags = Counter(), Counter()
        n_md6 = n_fx = 0
        for row in self.index.rows:
            if row.type == "md6Def":
                n_md6 += 1
                t = self.index.read(row.path or row.name).decode("latin-1")
                for m in re.finditer(r'^\s*event\s+"(ae_\w+)"', t, re.M):
                    ev[m.group(1)] += 1
                for m in re.finditer(r'^\s*tag\s+"([^"]+)"', t, re.M):
                    mdtags[m.group(1)] += 1
            elif row.type == "fx":
                n_fx += 1
                t = self.index.read(row.path or row.name).decode("latin-1")
                for m in re.finditer(r'\btype = "(FX_\w+)"', t):
                    types[m.group(1)] += 1
                fx_conditions(t, starts, stops)
                for m in re.finditer(r'declRenderParm = "([^"]+)"', t):
                    rparms[m.group(1)] += 1
                for blk in re.findall(r"tagNames = \{(.*?)\}", t, re.S):
                    for tg in re.findall(r'"([^"]+)"', blk):
                        fxtags[tg] += 1
        self._vocab = {"md6def_decls": n_md6, "fx_decls": n_fx, "events": dict(ev), "fx_types": dict(types),
                       "start_conditions": dict(starts), "stop_conditions": dict(stops),
                       "renderparms": dict(rparms), "fx_tags": dict(fxtags), "md6_tags": dict(mdtags)}
        if self.cache:
            cachefs.atomic_write_text(self.cache, json.dumps(self._vocab, indent=1))
        return self._vocab


def fx_conditions(text: str, starts, stops) -> None:
    """Count the start and stop conditions named inside ``startCondition``/``stopCondition`` blocks."""
    for key, bag in (("startCondition", starts), ("stopCondition", stops)):
        for m in re.finditer(rf"{key} = \{{(.*?)\}}", text, re.S):
            for c in re.findall(r'"(FX_\w+)"', m.group(1)):
                bag[c] += 1


# ------------------------------------------------------------------ doubles for tests
class DictSource:
    def __init__(self, decls: dict[tuple[str, str], str], scope: dict | None = None):
        self._d = decls
        self._scope = scope or {}

    def decls(self, type_: str) -> list[str]:
        return sorted(r for (t, r) in self._d if t == type_)

    def text(self, type_: str, rel: str) -> str | None:
        return self._d.get((type_, rel))

    def scope(self, type_: str, rel: str) -> str:
        return self._scope.get((type_, rel), "owner")

    def binary(self, name: str):
        return None

    def all_decl_texts(self):
        for (t, r), x in self._d.items():
            yield t, r, x


class DictMod:
    """A Mod over in-memory ``{(type, ref): text}`` decls."""

    def __init__(self, decls: dict[tuple[str, str], str], salt: str = "abcd", images=(), models=()):
        self.salt = salt
        self.skin = ""
        self._d = decls
        self._images = set(images)
        self._models = set(models)

    norm = Mod.norm
    ref = Mod.ref
    emitted_rel = Mod.emitted_rel
    find = Mod.find
    has = Mod.has

    def decl_dirs(self):
        out: dict[str, list[str]] = {}
        for (t, r) in self._d:
            out.setdefault(t, []).append(r)
        return out

    def refs(self, type_):
        return sorted(self.decl_dirs().get(type_, []))

    def types(self):
        return sorted(self.decl_dirs())

    def text_of(self, type_, ref):
        return self._d.get((type_, ref))

    def has_image(self, name):
        return re.sub(r"\.tga$", "", name) in self._images

    def has_model(self, name):
        return re.sub(r"\.(lwo|bmodel)$", "", name) in self._models

    def files(self):
        return set()

    def all_decl_texts(self):
        for (t, r), x in self._d.items():
            yield t, r, x


class DictStock:
    def __init__(self, names=(), events=(), fx_types=(), starts=(), stops=()):
        self.names = {n.lower() for n in names}
        self._v = {"events": {e: 1 for e in events}, "fx_types": {e: 1 for e in fx_types},
                   "start_conditions": {e: 1 for e in starts}, "stop_conditions": {e: 1 for e in stops},
                   "renderparms": {}}

    def has(self, name, type_=None):
        return name.lower() in self.names

    def has_image(self, name):
        return re.sub(r"\.tga$", "", name).lower() in self.names

    def read_text(self, name, type_=None):
        return None

    def vocab(self):
        return self._v
