"""Write a demon's script-brain data modules from Eternal decls (converter side of SC1 3.5).

Produces, in one output folder (carried as the demon's ``scripts/lib/``), one module per row of the demon's
brain description (``doomforge/demons/<demon>/brain.json`` ``sources``), each by its mode:

* ``fsm``    the converted FSM set, from the demon's ``aifsmmanager/states/aitypes/<x>combat``;
* ``raw``    a decl as plain data (the attack graph, positioning parms, damage-state graph, a weak-point
  wound, a weapon, the laser targeter and wave-blast components, the pain graph, the spline tables);
* ``tokens`` ``aiglobalsettings/default`` tokenData as the attack-token ladder the evaluator uses (per
  token: difficulty entries with maxSimultaneousUsers and secondsBetweenUses, Eternal's defaults 1 and 0
  filled in; FUN_140815870 / FUN_140811580 / FUN_140820e00 in DOOMEternalx64vk build 25216728);
* ``keys``   the listed keys of a large decl (the entityDef);

and the md6 tag table (``tags``), the fkGraph effector table (``fk``) and the animWeb node flags (``web``).

An omitted ``item[i]`` below a list's ``num`` is a default element and is emitted as ``{}`` at its
index (decl_lua), so the rain offsets keep their order (item[4] is the centre, 0,0).

Usage::

    python -m doomforge.eternal.rules.brain.pack --brain <brain.json> --decls <dir> [--decls <dir> ...] -o <outdir>

Each ``--decls`` folder is searched in order for each decl path (``<type>/<name>.decl``, the
layout ``work/TY4/etl.py extract`` and the SourceBundle reader write).
"""

from __future__ import annotations

import argparse
import json
import sys
import re
from pathlib import Path

from mounts.doom_eternal.eternal.rules.brain import decl_lua as dl
from mounts.doom_eternal.eternal.rules.brain import fsm_lua

REPO = Path(__file__).resolve().parents[5]
MODULE = "mounts.doom_eternal.eternal.rules.brain.pack"            # the generated modules' header names this module


class BrainError(RuntimeError):
    pass


def load_brain(path) -> dict:
    """A demon's brain description (``doomforge/demons/<demon>/brain.json``): ``sources`` (the
    Eternal decls its data modules are made from: output, decl path candidates, mode, rules),
    ``tags`` and ``fk`` (the md6Def and fkGraph the tag and effector tables come from), ``positionings`` (the demon's
    own module for the positioning decls its graph names), plus the entry, library and generated lists the assembler
    reads."""
    if not path:
        raise BrainError("no brain description given (doomforge/demons/<demon>/brain.json)")
    p = Path(path)
    if not p.is_absolute():
        p = REPO / p
    if not p.is_file():
        raise BrainError(f"the brain description {p} does not exist")
    brain = json.loads(p.read_text(encoding="utf-8"))
    for key in ("demon", "sources", "tags", "fk", "entry", "library", "generated", "decls_cache"):
        if key not in brain:
            raise BrainError(f"demon {brain.get('demon', '?')!r}: the brain description {p} has no key {key!r}")
    brain["_path"] = str(p)
    return brain


def sources_of(brain: dict) -> tuple:
    """``(output, decl path candidates, mode, rules)`` per source of ``brain``."""
    rows = []
    for row in brain["sources"]:
        rules = getattr(dl, row["rules"]) if row.get("rules") else ()
        rows.append((row["output"], tuple(row["candidates"]), row["mode"], rules))
    return tuple(rows)


# aiTokenType_t and gameDifficulty_t (enum tables in DOOMEternalx64vk build 25216728 typeinfo). The token enum
# is Eternal's data and names Eternal's demons, so it lives beside this module as data (ai_token_types.json).
TOKEN_TYPES = tuple(json.loads((Path(__file__).with_name("ai_token_types.json")).read_text(encoding="utf-8"))["values"])
DIFFICULTIES = {"DIFFICULTY_EASY": 0, "DIFFICULTY_MEDIUM": 1, "DIFFICULTY_HARD": 2,
                "DIFFICULTY_NIGHTMARE": 3, "DIFFICULTY_ULTRA_NIGHTMARE": 4}


def convert_tokens(text: str, *, decl_name: str = ""):
    """aiglobalsettings tokenData -> ``return { [token] = { {difficulty, max, cooldown}, ... } }``.

    Omitted fields take tokenDifficultyData_t's defaults: difficulty EASY (the first entry of every
    ladder omits it), maxSimultaneousUsers 1, secondsBetweenUses 0. A token with no entry is not in
    the table, which Eternal treats as always available.
    """
    import hashlib
    from mounts.doom_eternal.eternal.read import iddecl_text as t
    tree = t.parse(text.replace("\r", ""))
    edit = t.find_node(tree, "edit")
    td = t.find_node(edit.children, "tokenData") if edit is not None and edit.children else None
    ptr = t.find_node(td.children, "ptr") if td is not None and td.children else None
    if ptr is None or ptr.children is None:
        raise ValueError("aiglobalsettings: no tokenData.ptr")
    out = []
    for k in ptr.children:
        if not k.key.startswith("ptr[") or k.children is None:
            continue
        idx = int(k.key[4:-1])
        name = TOKEN_TYPES[idx] if idx < len(TOKEN_TYPES) else "AITOKEN_%d" % idx
        de = t.find_node(k.children, "difficulty_Entries")
        rows = []
        for it in (dl.array_items(de) if de is not None and de.children else []):
            f = {c.key: dl.scalar(c.value)[1] for c in it.children if c.children is None}
            rows.append("{ difficulty = %d, max = %s, cooldown = %s }" % (
                DIFFICULTIES.get(f.get("difficulty", "DIFFICULTY_EASY"), 0),
                f.get("maxSimultaneousUsers", "1"), f.get("secondsBetweenUses", "0")))
        out.append("  %s = { %s }, -- tokenData ptr[%d]" % (name, ", ".join(rows), idx))
    digest = hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()
    lua = ("-- Generated by " + MODULE + " (tokens). Source: %s sha256 %s\n"
           "-- Per token, difficulty ladder rows; the evaluator uses the last row whose difficulty <= the\n"
           "-- game's (0 easy .. 4 ultra nightmare). max = maxSimultaneousUsers, cooldown = secondsBetweenUses.\n"
           "return {\n%s\n}\n") % (decl_name, digest, "\n".join(out))
    return lua, {"tokens": len(out)}



def convert_keys(text: str, keys, *, decl_name: str = ""):
    """The listed keys of a decl (dotted paths from the decl's root) as a nested Lua table:
    ``edit.actorConstants.footstepEffectTable`` -> ``{ edit = { actorConstants = { footstepEffectTable =
    "..." } } }``.  A key that names a block is carried whole, as plain data (a list keeps its order and an
    index the decl leaves out is a default element, as in the raw mode).  A key the decl does not set is left
    out (the reader treats it as unset, as the engine does).  For a large decl of which the brain reads a few
    facts (the entityDef, the aiBehavior)."""
    import hashlib
    from mounts.doom_eternal.eternal.read import iddecl_text as t
    # an entityDef's editor block is written without "=" (editorVars { ... }); the reader wants one
    plain = re.sub(r"(?m)^(\s*)(\w+)\s*\{\s*$", r"\1\2 = {", text.replace("\r", ""))
    tree = t.parse(plain)
    root: dict = {}
    found = 0
    for dotted in keys:
        nodes, node = tree, None
        for part in dotted.split("."):
            node = t.find_node(nodes, part) if nodes else None
            if node is None:
                break
            nodes = node.children
        if node is None:
            continue
        if node.children is not None:
            kind, value = "block", dl.Emitter(()).value(node, "", dotted, len(dotted.split(".")))
        else:
            kind, value, _orig = dl.scalar(node.value)
            if kind == "str" and dotted == "edit.aiEditable.spawnSettings.entranceAnimPath":
                value = "/".join(value.rsplit("/", 2)[-2:])
        at = root
        parts = dotted.split(".")
        for part in parts[:-1]:
            at = at.setdefault(part, {})
        at[parts[-1]] = (kind, value)
        found += 1

    def emit(d: dict, depth: int) -> str:
        pad = "  " * depth
        rows = []
        for k, v in d.items():
            if isinstance(v, dict):
                rows.append("%s%s = {\n%s%s}," % (pad, k, emit(v, depth + 1), pad))
            else:
                kind, value = v
                lit = '"%s"' % value if kind == "str" else ("true" if value is True else "false" if value is False else value)
                rows.append("%s%s = %s," % (pad, k, lit))
        return "".join(r + "\n" for r in rows)

    digest = hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()
    lua = ("-- Generated by " + MODULE + " (keys). Source: %s sha256 %s\n"
           "-- The keys of the decl the brain reads; a key the decl does not set is absent.\n"
           "return {\n%s}\n") % (decl_name, digest, emit(root, 1))
    return lua, {"keys": found, "asked": len(list(keys))}


# The keys of a decl type the behaviour library itself reads, carried for every demon whatever its brain description
# lists (R-AR6): the aiBehavior's minThrowDot (idDeclAIBehavior +0x21c, CanThrowProjectile's facing gate and ShouldTurn's
# threshold) and movement.approximateNavSpeed (m/s, the travel-time limits); the entityDef's aiEditable behaviour keys
# (behaviorKeys_allowed / _disabled: what fills the AI's behaviour-key list, FUN_140762a20). Keyed on the decl path's type
# folder, they go into the demon's own keys module of that decl (its <demon>_behavior / <demon>_entity source row), which
# the brain names in its spec. One Lua state serves every demon of a pack, so a module of one demon's data under a name
# every demon writes is one demon's for all (R-SK1: in the first two-demon pack the second demon ran on the first's
# minThrowDot, approximateNavSpeed, behaviour keys and positioning decls).
LIBRARY_KEYS = {
    "aibehavior/": ("edit.minThrowDot", "edit.movement.approximateNavSpeed"),
    "entitydef/": ("edit.aiEditable.behaviorKeys_allowed", "edit.aiEditable.behaviorKeys_disabled"),
}
# Every aipositioningparms decl a converted graph names, by name, beside the AI's own, goes into the module the brain
# description names under `positionings` (a demon's own name, for the reason above).
_POS_NAME = re.compile(r'\b(positioningParmsDecl|positioningParms)\s*=\s*"([^"]+)"')
_POS_DATA = re.compile(r'\bdataName\s*=\s*"([^"]+)"')


def library_keys(candidate: str) -> tuple:
    """The keys the library reads from a decl of this path's type (LIBRARY_KEYS), or ()."""
    for prefix, keys in LIBRARY_KEYS.items():
        if candidate.lower().startswith(prefix):
            return keys
    return ()


def positioning_names(fsm_text: str, own: str) -> list[str]:
    """The aipositioningparms decls (``<folder>/<name>``) a graph's decl text names: positioningParmsDecl and a
    reposition's commonParms.positioningParms by path, a dataName as the decl of that name beside the AI's own (``own``,
    e.g. ``<demon>/default``). Inferred: every dataName Eternal's graphs write is a decl in that folder."""
    names = {own}
    for _key, name in _POS_NAME.findall(fsm_text):
        names.add(name)
    folder = own.rsplit("/", 1)[0]
    for name in _POS_DATA.findall(fsm_text):
        names.add(f"{folder}/{name}")
    return sorted(names)


def positioning_sources(brain: dict, decl_dirs) -> tuple[str, list[str]] | None:
    """(the AI's own positioning decl name, every name its positionings module carries) for a brain whose sources have an fsm and
    a raw aipositioningparms row, else None."""
    own = fsm = None
    for _name, cands, mode, _rules in sources_of(brain):
        if mode == "fsm":
            fsm = find(decl_dirs, cands)
        elif cands[0].lower().startswith("aipositioningparms/") and own is None:
            own = cands[0][len("aipositioningparms/"):-len(".decl")]
    if own is None or fsm is None:
        return None
    text = fsm.read_bytes().decode("utf-8", errors="surrogateescape")
    return own, positioning_names(text, own)


def positioning_lua(decl_dirs, own: str, names: list[str]) -> tuple[str, dict]:
    """``return { default = own, decls = { [name] = <the decl's edit.data, converted by POSITIONING_UNIT_RULES> } }``;
    a name no folder holds is left out (the library then reads the AI's own parms) and listed in the report."""
    rows, missing = [], []
    for name in names:
        src = find(decl_dirs, (f"aipositioningparms/{name}.decl",))
        if src is None:
            missing.append(name)
            continue
        lua, _rep = fsm_lua.convert_raw(resolved_text(decl_dirs, src, f"aipositioningparms/{name}.decl"),
                                        decl_name=f"aipositioningparms/{name}", rules=dl.POSITIONING_UNIT_RULES)
        body = lua[lua.index("\nreturn ") + len("\nreturn "):].rstrip()
        rows.append('  [%s] = (function() local d = %s; return (d.edit or {}).data or {} end)(),' % (q_lua(name), body))
    text = ("-- Generated by " + MODULE + " (positioning): every aipositioningparms decl the converted graph names, by\n"
            "-- name, beside the AI's own (" + own + "); each the decl's edit.data as its inherit chain resolves it, in\n"
            "-- 2016 units.\n"
            "return {\n  default = %s,\n  decls = {\n%s\n  },\n}\n") % (q_lua(own), "\n".join("  " + r for r in rows))
    return text, {"decls": len(rows), "missing": missing}


_POS_ROW = re.compile(r'^    \["((?:[^"\\]|\\.)*)"\] = \(function\(\) local d = ', re.M)


def positioning_module_decls(text: str) -> list[str]:
    """The aipositioningparms decl names a positionings module carries (``<folder>/<name>``), read from the text
    ``positioning_lua`` writes: the ledger credits what the module carries by it (R-UC1)."""
    return [m.group(1).replace('\\"', '"').replace("\\\\", "\\") for m in _POS_ROW.finditer(text)]


def q_lua(s: str) -> str:
    return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')


def find(decl_dirs, candidates):
    for d in decl_dirs:
        for c in candidates:
            p = Path(d) / c
            if p.is_file():
                return p
    return None


class InheritError(FileNotFoundError):
    pass


def resolved_text(decl_dirs, src: Path, decl_path: str) -> str:
    """A decl's text as Eternal's parser resolves its ``inherit`` chain: the parent's whole object first, then the
    child's own members over it, a block member by member and a value replacing (doomforge.core.decl.inherit; DOOM
    2016's generic typeinfo Parse, read in Ghidra on both renderers: docs/engine/iddecllootdrop-parses-through-the-
    generic-typeinfo-parse-on-both-renderers.md; Eternal's 67 aipositioningparms decls write their edit and edit.data
    blocks as deltas of their parents', R-UC1). ``decl_path`` is the decl's path under the decl folders
    (``aipositioningparms/x/plasma.decl``); its parents are decls of the same type folder. A decl with no inherit is
    returned as it is; a parent no folder holds is an error, never a decl read short."""
    from mounts.sdk.core.decl import decltext as D
    from mounts.sdk.core.decl.inherit import chain, overlay

    text = src.read_bytes().decode("utf-8", errors="surrogateescape")
    own = D.parse(text.replace("\r", ""))
    if not D.unquote(own.scalar("inherit") or ""):
        return text
    folder = decl_path.split("/", 1)[0]
    trees = {}

    def tree_of(_t, name):
        if name not in trees:
            f = find(decl_dirs, (f"{folder}/{name}.decl",))
            trees[name] = None if f is None else D.parse(f.read_bytes().decode("utf-8", errors="surrogateescape")
                                                         .replace("\r", ""))
        return trees[name]

    name = decl_path[len(folder) + 1:-len(".decl")]
    ch = chain(tree_of, folder, name)
    last = D.unquote(ch[-1].scalar("inherit") or "")
    if last:
        raise InheritError(f"{decl_path} inherits {folder}/{last}, which no decl folder holds "
                           f"({', '.join(map(str, decl_dirs))})")
    return D.write(overlay(ch))


def tag_sources(decl_dirs, source: Path, fetch=None) -> list[str]:
    """Overlay inherited MD6 tags parent first. The closest tag wins."""
    from mounts.doom_eternal.eternal.read.md6def import md6_inherit

    models, seen = [], set()
    while source is not None:
        if source in seen:
            raise ValueError(f"cyclic tag model inheritance at {source.name}")
        seen.add(source)
        text = source.read_text(encoding="utf-8", errors="replace")
        models.append(text)
        parent = md6_inherit(text)
        if not parent:
            break
        key = (f"md6def/{parent}.decl",)
        source = find(decl_dirs, key)
        if source is None and fetch:
            fetch(key)
            source = find(decl_dirs, key)
        if source is None:
            raise FileNotFoundError(f"missing parent tag model {parent}")
    return models[::-1]


def inherit_parents(decl_dirs, decl_path: str) -> list[str]:
    """The decl paths of a decl's inherit chain above it that the decl folders hold, and the first they lack, nearest
    first (what ensure_decls fetches)."""
    from mounts.sdk.core.decl import decltext as D

    folder, out, seen = decl_path.split("/", 1)[0], [], set()
    cur = find(decl_dirs, (decl_path,))
    while cur is not None:
        parent = D.unquote(D.parse(cur.read_bytes().decode("utf-8", errors="surrogateescape").replace("\r", ""))
                           .scalar("inherit") or "")
        if not parent or parent in seen:
            break
        seen.add(parent)
        out.append(f"{folder}/{parent}.decl")
        cur = find(decl_dirs, (out[-1],))
    return out


def _layer_config(decl_dirs, brain, name):
    """Resolve an FSM source's optional behavior module to its actor's named layer preset."""
    from mounts.sdk.core.decl import decltext as D

    output = next(row.get("behavior") for row in brain["sources"] if row["output"] == name)
    if not output:
        return None
    behavior = next((row for row in brain["sources"] if row["output"] == output), None)
    if behavior is None:
        raise BrainError(f"{name} references unknown behavior module {output}")
    for candidate in behavior["candidates"]:
        src = find(decl_dirs, (candidate,))
        if src is not None:
            text = resolved_text(decl_dirs, src, candidate)
            edit = D.parse(text.replace("\r", "")).get("edit")
            preset = edit and D.unquote(edit.scalar("aiFSMManagerDeclLayersConfig") or "")
            if not preset:
                raise BrainError(f"{name} references {candidate} with no FSM layer preset")
            return preset
    raise FileNotFoundError(f"No behavior decl for {output} under {decl_dirs}")


def link_subgraphs(text, imports, decl_dirs):
    """Bring referenced child FSMs and only their outgoing links into a combat graph before indexing."""
    from mounts.sdk.core.decl import decltext as D

    if not imports:
        return text
    tree = D.parse(text.replace("\r", ""))
    edit = tree.get("edit")

    def rows(node):
        return [item for item in node.children if item.key.startswith("item[")]

    def append(block, item):
        count = block.get("num")
        item.key = f"item[{count.value}]"
        block.children.append(item)
        count.value = str(int(count.value) + 1)

    def field(item, key):
        return D.unquote(item.scalar("object", key) or "")

    graphs = edit.get("subGraphs")
    links = edit.get("links")
    for dep in imports:
        path, name = dep["source"], dep["name"]
        if any(field(item, "name") == name for item in rows(graphs)):
            raise BrainError(f"duplicate child FSM {name}")
        src = find(decl_dirs, (path,))
        if not src:
            raise BrainError(f"no {path} for child FSM {name}")
        source = D.parse(resolved_text(decl_dirs, src, path).replace("\r", "")).get("edit")
        matches = [item for item in rows(source.get("subGraphs")) if field(item, "name") == name]
        if len(matches) != 1:
            raise BrainError(f"{path}: expected one child FSM {name}, found {len(matches)}")
        graph = matches[0]
        states = {field(item, "name") for item in rows(graph.find("object", "nodes"))}
        append(graphs, graph)
        for link in rows(source.get("links")):
            if field(link, "startNode") in states:
                if field(link, "endNode") not in states:
                    raise BrainError(f"{path}: child FSM {name} links outside its state set")
                append(links, link)
    return D.write(tree)


def generate(decl_dirs, outdir, brain):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    reports = {}
    for name, cands, mode, rules in sources_of(brain):
        src = find(decl_dirs, cands)
        if src is None:
            raise FileNotFoundError("no %s under %s" % (cands[0], ", ".join(map(str, decl_dirs))))
        text = resolved_text(decl_dirs, src, next(c for c in cands if find(decl_dirs, (c,)) == src))
        decl_name = cands[0][:-5]
        if mode == "fsm":
            spec = next(row for row in brain["sources"] if row["output"] == name)
            text = link_subgraphs(text, spec.get("imports"), decl_dirs)
            lua, rep = fsm_lua.convert(text, decl_name=decl_name, rules=rules, runtime=True,
                                       layer_config=_layer_config(decl_dirs, brain, name))
        elif mode == "damage_collection":
            from mounts.sdk.core.decl import decltext as D
            from mounts.sdk.core.decl.inherit import effective_items

            recipe = json.loads(Path(brain["_path"]).with_name("emit.json").read_text(encoding="utf8"))
            aliases = recipe["weapon_damage_aliases"]
            sources = [D.unquote(row.value) for row in effective_items(D.parse(text).find("edit", "damageDecls"))]
            refs = sorted({target for ref in sources for target in aliases[ref]})
            if not refs or any(not aliases[ref] for ref in sources):
                raise BrainError(f"{decl_name}: damage collection lacks a mapped weapon")
            lua = "return {\n" + "".join(f"  [{json.dumps(ref)}] = true,\n" for ref in refs) + "}\n"
            rep = {"damage_count": len(refs)}
        elif mode == "tokens":
            lua, rep = convert_tokens(text, decl_name=decl_name)
        elif mode == "keys":
            row = next(r for r in brain["sources"] if r["output"] == name)
            keys = list(row.get("keys", ()))
            keys += [k for k in library_keys(cands[0]) if k not in keys]        # the library's, in the demon's module
            lua, rep = convert_keys(text, keys, decl_name=decl_name)
        else:
            lua, rep = fsm_lua.convert_raw(text, decl_name=decl_name, rules=rules)
        (out / name).write_text(lua, encoding="utf-8", newline="\n")
        rep = {k: v for k, v in rep.items() if k != "vocabulary"} | {"source": str(src)}
        reports[name] = rep
    for key, convert, label in (("tags", tag_parents_lua, "tags"), ("fk", fk_effectors_lua, "effectors")):
        cands = tuple(brain[key]["candidates"])
        src = find(decl_dirs, cands)
        if src is None:
            raise FileNotFoundError("no %s under %s" % (cands[0], ", ".join(map(str, decl_dirs))))
        text = ("\n".join(tag_sources(decl_dirs, src)) if key == "tags"
                else src.read_text(encoding="utf-8", errors="replace"))
        lua, n = convert(text)
        name = brain[key]["output"]
        (out / name).write_text(lua, encoding="utf-8", newline="\n")
        reports[name] = {label: n, "source": str(src)}
    if brain.get("web"):
        # the animWeb's node custom flags (AW_CF_ATTACK, AW_CF_UNINTERRUPTIBLE, ...): Shared_ShouldAttack and
        # Shared_WebNodeHasCustomFlags read the flags of the node now playing
        cands = tuple(brain["web"]["candidates"])
        src = find(decl_dirs, cands)
        if src is None:
            raise FileNotFoundError("no %s under %s" % (cands[0], ", ".join(map(str, decl_dirs))))
        lua, n = web_flags_lua(src.read_text(encoding="utf-8", errors="replace"), brain["web"]["root"])
        (out / brain["web"]["output"]).write_text(lua, encoding="utf-8", newline="\n")
        reports[brain["web"]["output"]] = {"flagged_nodes": n, "source": str(src)}
    pos = positioning_sources(brain, decl_dirs)
    if pos is not None:
        name = brain.get("positionings")
        if not name:
            raise ValueError("the brain description names no `positionings` module for the positioning decls its graph "
                             "names (\"<demon>_positionings.lua\")")
        lua, rep = positioning_lua(decl_dirs, *pos)
        (out / name).write_text(lua, encoding="utf-8", newline="\n")
        reports[name] = rep
    if MONSTER_TYPES in brain.get("generated", ()):
        lua, n = monster_types_lua()
        (out / MONSTER_TYPES).write_text(lua, encoding="utf-8", newline="\n")
        reports[MONSTER_TYPES] = {"types": n, "source": MODULE}
    return reports


# aiMonsterType_t (DOOMEternalx64vk build 25216728 typeinfo): Eternal's monster type flags, which its transition
# and positioning fields list by name (a FiringIntentCollisions link's monsterTypes). The enum names Eternal's
# demons, so it is data beside this module (ai_monster_types.json); the brain library reads the bit of each name.
MONSTER_TYPES = "ai_monster_types.lua"


def monster_types_lua() -> tuple[str, int]:
    rows = json.loads((Path(__file__).with_name("ai_monster_types.json")).read_text(encoding="utf-8"))["values"]
    lines = ["  %s = %d," % (name, value) for name, value in rows]
    return ("-- Generated by " + MODULE + " (monster types): DOOM Eternal's aiMonsterType_t, name -> flag value\n"
            "-- (build 25216728 typeinfo; the single types are one bit each).\n"
            "return {\n%s\n}\n") % "\n".join(lines), len(rows)


# md6 tags -> their parent joint and offset.  The product's e:tag / can_see_from resolve joints
# only (getJointHandle; TL3 live: e:tag("seeker_source") found no joint) and return a joint's
# position and its forward axis, so the brain asks e:tag for the tag itself first and, when the
# product does not know it, uses the parent joint and adds the tag's offset when the product also
# returns the joint's left and up axes (seeker_source sits 2.0864 m [109.52 units] down arm_lower_rt in
# Eternal; with only the forward axis the offset cannot be placed and the parent joint is used).
# Offsets are Eternal metres x UNITS_PER_METRE (doomforge.doom2016.units; units, the parent joint's frame); joint names are the
# demon's own (the brain description's ``tags`` and ``fk`` name the md6Def and the fkGraph).
_FK_RE = re.compile(r'name\s*=\s*"([^"]+)";\s*tagName\s*=\s*"([^"]+)";')
_TAG_RE = re.compile(r'tag\s+"([^"]+)"\s*\{([^{}]*)\}', re.S)
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _vec(body: str, key: str) -> list[float] | None:
    m = re.search(key + r"\s*\(([^)]*)\)", body)
    return [float(v) for v in m.group(1).split()] if m else None


def tag_parents_lua(md6_text: str) -> tuple[str, int]:
    rows = {}
    for tag, body in _TAG_RE.findall(md6_text):
        parent = re.search(r'parent\s+"([^"]+)"', body)
        if not parent:
            continue
        trans = [round(v * UNITS_PER_METRE, 4) + 0.0 for v in (_vec(body, "trans") or [0, 0, 0])]
        rot = _vec(body, "rot") or [0, 0, 0, 1]
        rows[tag] = (parent.group(1), trans, rot)
    fmt = lambda v: ", ".join(f"{x:g}" for x in v)
    lines = "".join(f'  ["{t}"] = {{ parent = "{p}", trans = {{ {fmt(tr)} }}, rot = {{ {fmt(r)} }} }},\n'
                    for t, (p, tr, r) in sorted(rows.items()))
    return ("-- md6 tag -> { parent joint, offset in the joint's frame (units), rotation } (generated by\n"
            "-- " + MODULE + " from the demon's Eternal md6Def)\nreturn {\n" + lines + "}\n"), len(rows)


_WEB_SUB = re.compile(r'^\s*subWeb\s+"([^"]+)"')
_WEB_NODE = re.compile(r'^\s*node\s+"([^"]+)"')
_WEB_FLAGS = re.compile(r'^\s*customFlags\s+(.+?)\s*$')
_WEB_EDGE = re.compile(r'^\s*edge\s*\{')
_WEB_TO_STATE = re.compile(r'^\s*toState\s+"([^"]+)"')
_WEB_TO_SUB = re.compile(r'^\s*toSubWeb\s+"([^"]+)"')
_WEB_INDEX = re.compile(r'^\s*blendEq\s+"anim\[([A-Za-z_][A-Za-z0-9_]*)\]"')


def web_flags_lua(web_text: str, root: str) -> tuple[str, int]:
    """Eternal animWeb decl text -> ``{ flags = { [node path] = "AW_CF_A AW_CF_B" }, exits = { [node path] = node
    path }, index_scalar = { [node path] = variable } }``: every node that has custom flags, the destination of every
    node's FIRST edge (the edge Eternal's web lists first out of the node: the entrance node's first edge goes to the
    combat idle, its second to the relaxed one), and the variable a node's blend tree picks its clip by when its
    ``blendEq`` is ``anim[<variable>]`` (the evade nodes: ``anim[hangoutIndex]``; the brain sets it to the clip it
    chose, Snapmap+'s ai:anim_variable). A node path is ``<root>/<sub web>/<node>``, the name the script layer has for
    the node playing."""
    sub = node = None
    rows, exits, index = {}, {}, {}
    incoming = set()
    edge = None            # [toSubWeb, toState], in either order
    edge_depth = 0         # braces open inside an edge of the node (its blendEq lines are the edge's, not the node's)
    for line in web_text.splitlines():
        m = _WEB_SUB.match(line)
        if m:
            sub, node, edge, edge_depth = m.group(1), None, None, 0
            continue
        m = _WEB_NODE.match(line)
        if m:
            node, edge, edge_depth = m.group(1), None, 0
            continue
        m = _WEB_FLAGS.match(line)
        if m and sub and node:
            rows["%s/%s/%s" % (root, sub, node)] = " ".join(m.group(1).split())
            continue
        if sub and node and _WEB_EDGE.match(line):
            key = "%s/%s/%s" % (root, sub, node)
            edge = [None, None]
            edge_depth = 1
            continue
        if edge_depth:
            edge_depth += line.count("{") - line.count("}")
        else:
            m = _WEB_INDEX.match(line)
            if m and sub and node:
                index.setdefault("%s/%s/%s" % (root, sub, node), m.group(1))
        if edge is not None:
            m = _WEB_TO_STATE.match(line) or _WEB_TO_SUB.match(line)
            if m:
                edge[1 if line.strip().startswith("toState") else 0] = m.group(1)
            if edge_depth == 0:
                if edge[1] is not None:
                    target = "%s/%s/%s" % (root, edge[0] or sub, edge[1])
                    exits.setdefault(key, target)
                    if target != key:
                        incoming.add(target)
                edge = None
    # entrance_exit directly requests this state. A passthrough is valid
    # inside a path, but has no model tree the host can play as a goal.
    # Keep incoming based on the original graph so routing nodes do not
    # become forced entries when we skip them.
    for start, target in exits.items():
        if not start.startswith(root + "/spawn/"):
            continue
        seen = set()
        while "AW_CF_PASSTHROUGH" in rows.get(target, "").split():
            if target in seen or target not in exits:
                raise ValueError(f"Spawn path from {start} has no playable exit at {target}")
            seen.add(target)
            target = exits[target]
        exits[start] = target
    # A via with exits but no incoming edge from another node must start directly.
    forced = "".join(f'    ["{k}"] = true,\n' for k in sorted(exits.keys() - incoming))
    lines = "".join(f'    ["{k}"] = "{v}",\n' for k, v in sorted(rows.items()))
    xlines = "".join(f'    ["{k}"] = "{v}",\n' for k, v in sorted(exits.items()))
    ilines = "".join(f'    ["{k}"] = "{v}",\n' for k, v in sorted(index.items()))
    return ("-- animWeb node -> its custom flags, node -> the destination of its first edge, and node -> the variable its\n"
            "-- blend picks its clip by (generated by " + MODULE + " from the demon's Eternal animWeb decl;\n"
            "-- nodes without them are left out)\nreturn {\n  flags = {\n" + lines + "  },\n  exits = {\n" + xlines +
            "  },\n  index_scalar = {\n" + ilines + "  },\n  force_entry = {\n" + forced + "  },\n}\n"), len(rows)

def main(argv=None):
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m " + MODULE)
    ap.add_argument("--decls", action="append", required=True)
    ap.add_argument("-o", "--out", type=output_arg, required=True)
    ap.add_argument("--brain", type=Path, required=True, help="the demon's brain description (doomforge/demons/<demon>/brain.json)")
    a = ap.parse_args(argv)
    print(json.dumps(generate(a.decls, a.out, load_brain(a.brain)), indent=1))
    return 0


def fk_effectors_lua(fk_text: str) -> tuple[str, int]:
    """The Eternal fkGraph's effectors -> the md6 tag each one tracks. Eternal's
    ``overrideFocusTag`` names an effector (``focus_aim_idle``); 2016 aims only at md6
    tags, so the brain aims at the effector's tag."""
    rows = dict(_FK_RE.findall(fk_text))
    lines = "".join(f'  ["{e}"] = "{t}",\n' for e, t in sorted(rows.items()))
    return ("-- Eternal fkGraph effector -> the md6 tag it tracks (generated by " + MODULE + "\n"
            "-- from the demon's Eternal fkGraph; an overrideFocusTag names an effector)\nreturn {\n" + lines + "}\n"), len(rows)


if __name__ == "__main__":
    sys.exit(main())

