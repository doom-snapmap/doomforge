"""Assemble a demon mod's ``scripts`` folder (the brain) for the emitter's scripts slot.

Layout (the product builder's rule: ``scripts/<name>.lua`` entry files, ``scripts/lib/<name>.lua``
library files, ``api = 1`` first in every entry file, ``require`` of the mod's own lib files only; a mod's
scripts have no count or size limit, product b88b9337 and its docs/architecture.md, "Loading")::

    <out>/<entry>.lua                    entry: binds the demon's entityDef (the brain description's "entry")
    <out>/lib/fsm.lua                    the evaluator
    <out>/lib/eternal_classes.lua        the Eternal FSM classes
    <out>/lib/adapter_product.lua        the adapter on the product API
    <out>/lib/enemy_brain.lua            machines per demon, event routing (on Snapmap+'s script SDK:
                                         enemy, enemy_snapmap, enemy_locomotion, required by name)
    <out>/lib/<library>.lua              the demon's own library files (the brain description's "library":
                                         its spec for the SDK, its attack mechanics)
    <out>/lib/<generated>.lua            the converted Eternal decls (doomforge.eternal.rules.brain.pack)

The generated modules are converted game data, so the default output is under
``.local/doomforge/cache/<demon>/``.

Usage::

    python -m doomforge.eternal.rules.brain.scripts --brain <brain.json> [--out DIR] [--decls DIR ...]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from mounts.sdk.core import paths as P
from mounts.doom_eternal.eternal.rules.brain import pack as brain_pack

REPO = Path(__file__).resolve().parents[5]
LUA = Path(__file__).resolve().parents[2] / "lua"      # doomforge/eternal/lua: the Eternal behaviour library
# The Eternal decls the brain's data is made from, read once from the Eternal install into the
# emitter's own cache (untracked): no campaign scratch folder is needed to build the mod.

# The Eternal behaviour layer (any Eternal demon): shared by every demon's brain. The script SDK
# itself (enemy, enemy_snapmap, enemy_locomotion) ships with Snapmap+ and is required by name.
ETERNAL = ("units.lua", "fsm.lua", "eternal_classes.lua", "eternal_predict.lua", "eternal_attacks.lua",
           "adapter_product.lua", "enemy_brain.lua", "eternal_sync.lua", "sync_wounds.lua")
DEMONS = Path(__file__).resolve().parents[3] / "packages" / "demons"


def lua_source(brain: dict, name: str) -> Path:
    """A Lua file of a brain: the demon's own (``doomforge/demons/<demon>/lua/<name>``), else the shared library's."""
    own = DEMONS / brain["demon"] / "lua" / name
    if name == "sync_wounds.lua":
        return DEMONS.parent / "doom2016/lua" / name
    return own if own.is_file() else LUA / name


def brain_entry(brain: dict) -> dict:
    """The entry files of a brain description: published name -> source (the demon's own lua/ folder first)."""
    return {name: lua_source(brain, src) for name, src in brain["entry"].items()}


def brain_library(brain: dict) -> tuple:
    """The library files: the shared Eternal layer, then the demon's own."""
    return ETERNAL + tuple(brain["library"])


# The tables the emitter generates for a demon beside its brain (doomforge.eternal.emit.stages.brain): the wound ->
# hidden meshes table, the glory-kill bodies, the breakables and the wounds' requested pains (rules.gore.pains). The
# demon's own Lua asks for them by name.
GENERATED_KINDS = ("gore", "sync", "destructibles", "wound_pains")


def brain_name(brain: dict) -> str:
    """The one name every module of a demon's brain carries: the stem of its spec module, the library file
    ``<name>_brain.lua`` its entry requires (``require("<name>_brain")``). It is the demon's own Lua's name, never the
    package id, which can differ from it (R-UC1: a package ``<demon>_<variant>`` whose brain is ``<demon>``). Read on 4
    packages."""
    names = [n[: -len("_brain.lua")] for n in brain.get("library", []) if n.endswith("_brain.lua")]
    if len(names) != 1:
        raise ScriptsError(f"the brain description of {brain.get('demon')} names {len(names)} spec modules "
                           f"(<name>_brain.lua in its library); a brain has exactly one")
    return names[0]


def generated_module(brain: dict, kind: str) -> str:
    """The module name of the table of ``kind`` (GENERATED_KINDS) the emitter writes for the demon:
    ``<brain name>_<kind>``, the name its spec and entry ask for (``gore = "<name>_gore"``, ``pcall(require,
    "<name>_sync")``). The gate's requires row fails when they differ (doomforge.doom2016.checks.requires)."""
    if kind not in GENERATED_KINDS:
        raise ScriptsError(f"no generated table of kind {kind!r}")
    return f"{brain_name(brain)}_{kind}"


def brain_decls(brain: dict) -> tuple:
    """The default Eternal decl folder: the demon's cache, filled from the Eternal install."""
    return (P.resolve(brain["decls_cache"], brain.get("demon")),)


# The generated modules a folder carries are the brain description's "generated" list: the ones the brain
# requires (the pain graph and weapon modules are the offline harness's: in the game the engine owns pain and
# the weapon; the damage states are carried for their TimeSincePain gates, which the engine's threat table lacks).


def default_out(brain: dict) -> Path:
    """``.local/doomforge/cache/<demon>/<demon>_scripts``."""
    return P.cache(brain["demon"]) / f"{brain['demon']}_scripts"

class ScriptsError(Exception):
    pass


def check_entry_files(rows: list[dict]) -> None:
    """The one rule of the product's builder a brain folder can break: every entry file starts with ``api = 1``
    (product modbundle.c). The builder sets no count or size limit on a mod's scripts (product b88b9337), so this
    one sets none: two brains in one pack (R-AR1 G9: 932 KB in 47 files) build as one brain does."""
    for r in rows:
        if "/" not in r["path"] and not r["first_line"].startswith("api = 1"):
            raise ScriptsError(f"scripts/{r['path']} does not start with api = 1")


def ensure_decls(folder: Path, brain: dict, install: Path | None = None) -> int:
    """Fetch into ``folder`` every decl the brain's data needs that is not there yet, from the
    Eternal install (the newest copy across its archives). Returns how many were fetched."""
    folder = Path(folder)
    wanted = [cands for _name, cands, _mode, _rules in brain_pack.sources_of(brain)]
    wanted += [(dep["source"],) for row in brain["sources"] for dep in row.get("imports", ())]
    wanted += [tuple(brain["tags"]["candidates"]), tuple(brain["fk"]["candidates"])]
    if brain.get("web"):
        wanted.append(tuple(brain["web"]["candidates"]))
    inst = None
    by_path = {}

    def fetch(cands, required=True):
        nonlocal inst
        if inst is None:
            nonlocal install
            if install is None:
                from mounts.sdk.local_paths import resolve_local_path
                install = Path(resolve_local_path("ETERNAL_INSTALL"))
            from mounts.doom_eternal.eternal.read.archives import EternalInstall
            inst = EternalInstall(str(install))
            for (_decl_type, _decl_name), key in inst.decls.items():
                path = key[1]
                if path.startswith("generated/decls/"):
                    by_path[path[len("generated/decls/"):].lower()] = key
        for cand in cands:
            key = by_path.get(cand.lower())
            copy = inst.best(key) if key is not None else None
            if copy is None:
                continue
            from mounts.sdk.core.cachefs import atomic_write_bytes

            # the demon's decl folder (cache/<demon>/eternal_decls) other runs read at once: written whole (R-RF1)
            atomic_write_bytes(folder / cand, inst.read(copy))
            return 1
        if required:
            raise ScriptsError(f"the Eternal install at {install} has none of {', '.join(cands)}")
        return 0

    fetched = 0
    for cands in wanted:
        if brain_pack.find([folder], cands) is None:
            fetched += fetch(cands)
    # A variant can override one muzzle tag while inheriting every body tag.
    def fetch_parent(candidates):
        nonlocal fetched
        fetched += fetch(candidates)

    tags = brain_pack.find([folder], brain["tags"]["candidates"])
    if tags is not None:
        brain_pack.tag_sources([folder], tags, fetch_parent)
    # the positioning decls the graph names (pack.positioning_lua; a name the install lacks is reported there)
    pos = brain_pack.positioning_sources(brain, [folder])
    carried = [f"aipositioningparms/{name}.decl" for name in (pos[1] if pos else ())]
    for path in carried:
        if brain_pack.find([folder], (path,)) is None:
            fetched += fetch((path,), required=False)
    # every carried decl is read as its inherit chain resolves it (pack.resolved_text): its parents too, up the chain
    for _name, cands, _mode, _rules in brain_pack.sources_of(brain):
        found = next((c for c in cands if brain_pack.find([folder], (c,)) is not None), None)
        if found:
            carried.append(found)
    for path in carried:
        while True:
            missing = [p for p in brain_pack.inherit_parents([folder], path) if brain_pack.find([folder], (p,)) is None]
            if not missing or not fetch((missing[0],), required=False):
                break
            fetched += 1
    return fetched


def assemble(out: Path | None, decls=None, pack: Path | None = None, brain: dict | None = None) -> dict:
    """Assemble one demon's scripts folder from its brain description."""
    if brain is None:
        raise ScriptsError("no brain description given (doomforge/demons/<demon>/brain.json)")
    out = out or default_out(brain)
    default_decls = brain_decls(brain)
    decls = default_decls if decls is None else decls
    out = Path(out)
    if pack is None and tuple(Path(d) for d in decls) == tuple(default_decls):
        ensure_decls(default_decls[0], brain)
    if out.exists():
        shutil.rmtree(out)
    (out / "lib").mkdir(parents=True)
    for name, src in brain_entry(brain).items():
        shutil.copyfile(src, out / name)
    for name in brain_library(brain):
        shutil.copyfile(lua_source(brain, name), out / "lib" / name)
    with tempfile.TemporaryDirectory(prefix="brain_pack_", dir=P.scratch()) as tmp:
        if pack is None:
            brain_pack.generate([Path(d) for d in decls], tmp, brain)
            pack = Path(tmp)
        for name in brain["generated"]:
            src = Path(pack) / name
            if not src.is_file():
                raise ScriptsError(f"the generated module {name} is missing from {pack}")
            shutil.copyfile(src, out / "lib" / name)
    rows = []
    for p in sorted(out.rglob("*.lua")):
        body = p.read_bytes()
        rows.append({"path": p.relative_to(out).as_posix(), "bytes": len(body),
                     "first_line": body.split(b"\n", 1)[0].decode("utf-8", "replace")})
    check_entry_files(rows)
    report = {"files": len(rows), "bytes": sum(r["bytes"] for r in rows),
              "largest": max(rows, key=lambda r: r["bytes"])["path"],
              "rows": [{"path": r["path"], "bytes": r["bytes"]} for r in rows]}
    return report


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.rules.brain.scripts", description=__doc__.split("\n\n")[0])
    ap.add_argument("--brain", type=Path, required=True, help="the demon's brain description (doomforge/demons/<demon>/brain.json)")
    ap.add_argument("--out", type=output_arg, help="default .local/doomforge/cache/<demon>/<demon>_scripts")
    ap.add_argument("--decls", type=Path, action="append", help="Eternal decl folders (default: the emitter cache, filled from the Eternal install)")
    ap.add_argument("--pack", type=Path, help="an already generated brain pack folder instead of --decls")
    a = ap.parse_args(argv)
    try:
        report = assemble(a.out, a.decls, a.pack, brain_pack.load_brain(a.brain))
    except (ScriptsError, FileNotFoundError, brain_pack.BrainError) as exc:
        print(f"brain scripts failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
