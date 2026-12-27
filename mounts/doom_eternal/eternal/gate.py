"""The first-port correctness gate: one command that proves a converted demon offline before the game runs it
(docs/PLATFORM.md, "Correct on the first port").

    python -m doomforge gate <demon> [--mod <emitted folder>] [--recording <inspector events.json> ...] [--no-replay]
                                     [--no-draws]

Eight parts, each a module of its own, run on the emitted mod (default ``.local/doomforge/mods/<demon>``):

1. **The coverage ledger** (``doomforge.eternal.ledger``): every item of the demon's Eternal closure and the rule that
   carried, transformed or dropped it. The emit writes it beside the folder (``<folder>.ledger.json``, with every
   tracked read); without that file the gate resolves it again from the folder (no tracked reads: rules that read a
   tree are then not credited, and the gate says so).
2. **The brain checker** (``doomforge.eternal.brain_check``): the brain against Eternal's own evaluator and classes,
   the demon's acceptance facts, a whole-machine replay, and every recording given.
3. **The stock checks** (``doomforge.doom2016.checks.stock_population``): every number of the mod's effects, lights,
   particles, figures and entities against the installed game's population of the same key; and the mod's weight on
   2016's world-wide list of 1,024 sorted particle stages (``doomforge.doom2016.checks.sorted_stages``): each effect
   against stock's effects of its kind and the whole mod against the heaviest stock demon's kit (R-PS1); and every decl
   a decl of the mod names is a decl of the type 2016's type info gives that field, in the mod or the game
   (``doomforge.doom2016.checks.decl_refs``, R-RF1); and every decl reads under 2016's own grammar, each md6Def and
   animWeb block's keys against the keys its parser reads on both renderers and each md6Def frame row's typed values
   (``doomforge.doom2016.checks.grammar``, R-RF1: a valueless ``vec3`` row and an Eternal-only node key each refused a
   whole decl at boot).
4. **The death path** (``doomforge.doom2016.checks.death``): every death kind against 2016's single sequence.
5. **The product's API** (``doomforge.doom2016.checks.product_api``): every Snapmap+ name the mod's scripts call against
   the product's own registration source (the checkout ``SNAPMAP_SDK_LUA`` names, its ``src/sdk/lua``); and every
   module the demon's entry scripts load under the product's ``require`` is served, and every table the emit generated
   for the demon is one they load (``doomforge.doom2016.checks.requires``, R-UC1: a ``pcall``'d require under another
   name was silent in every mode).
6. **Targets and damage** (``doomforge.doom2016.checks.targets``, R-TG1): no script of the mod or the product's SDK
   picks a target outside the engine's relations (a list of players, the closest player, a team field) or deals a hit
   that names no attacker. The emitted graph switches between two live enemies and its beam credits the shooter
   through the product adapter. Every aim and
   look tracker the mod writes has 2016's servo floor, and every focus effector a chain joint to turn
   (``doomforge.doom2016.checks.tracking``: a look tracker without minRateInDecel, and a look effector hung from its
   chain's only node, turned non-finite live and flooded "has an NaN focus point!").
7. **The full treatment** (``doomforge.eternal.treatment``): every item of the first port's checklist (SnapMap rows and
   no wave, co-op, teleport-in, wounds present and reachable, every sync kill and its sounds, attacks in the web, no
   row on a clip's last frame, no stretched constraint at a ragdoll start, every hinge along one of its child joint's
   bind-pose axes), each item a live run must confirm named
   with its live step.
8. **Every surface draws** (``doomforge.doom2016.checks.draws``, R-HD1): the product's own parity run of the folder,
   the demon placed, in each of its seven modes from a fresh process: every image a served material draws with is
   served there or is the game's own, and no mode serves the demon's files with other bytes (the product checkout of
   ``SNAPMAP_SDK_LUA`` with its tests built, and the installed game).

The stock section accepts nothing value by value: a far value is a conversion fault (its rule is fixed) or a check
fault (the population, or how the engine reads the key, is fixed in ``stock_population``), R-ST1.

``<folder>.gate.json`` holds every row; ``<folder>.gate.txt`` the summary. The verdict fails when the ledger has
unhandled items the package does not accept, a brain check diverges, a stock value lies far outside its population,
a decl names a decl of another type than 2016 reads there or one that exists nowhere, a decl line is one 2016's
parsers refuse,
a module the demon's scripts require is not served or a table generated for it is never loaded,
the mod or one of its effects is far heavier than stock on the sorted particle stages, the death path differs, a
script calls a name the product does not have, a script picks a target or deals a hit outside the engine's rule, a
tracker lacks 2016's servo floor or a focus effector hangs from its own chain's root, or a surface draws black or a
mode diverges; each failure is listed. Exit status 0 pass, 1 fail, 2 could not run.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mounts.sdk.core import paths as P

def _doom_root() -> Path:
    from mounts.doom_eternal.eternal.emit.base import _doom_root as root

    return root()


def run(demon: str, mod: Path, *, accept_open: str | None = None, **options) -> dict:
    from mounts.sdk.core.ledger import report as LR
    from mounts.sdk.core.cachefs import build_lock

    with build_lock(mod):
        if not mod.is_dir():
            raise FileNotFoundError(f"No emitted folder {mod} (python -m doomforge emit {demon} first)")
        result = _run(demon, mod, **options)
        if accept_open:
            ledger = LR.load(Path(result["ledger"]["files"][0]))
            rows = [row for row in ledger["rows"] if row["fate"] in ("unhandled", "accepted")]
            print(f"gate: wrote {write_acceptances(demon, rows, accept_open)} ({len(rows)} items)")
        return result


def _run(demon: str, mod: Path, *, recordings: list[Path] = (), replay: bool = True, log=print,
        consoles: tuple[Path, Path] | None = None, draws: bool = True) -> dict:
    from mounts.sdk.core.ledger import report as LR
    from mounts.sdk.doom2016.checks import death as D
    from mounts.sdk.doom2016.checks import product_api as PA
    from mounts.sdk.doom2016.checks import sorted_stages as SS
    from mounts.sdk.doom2016.checks import stock_population as SP
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.snapmap import stock as S
    from mounts.doom_eternal.eternal.brain_check import check as BC
    from mounts.doom_eternal.eternal.ledger.collect import EternalLedger, acceptances, emitted_from_mod

    mod = Path(mod)
    decls, scripts, salt = emitted_from_mod(mod)
    out: dict = {"demon": demon, "mod": str(mod), "salt": salt}
    failures: list[str] = []

    # 1. the ledger: resolved again from what the emit recorded (its tracked reads and the generator's table, saved
    # in the ledger file) and what the folder carries, so a change to a resolver needs no new conversion
    side = Path(str(side_stem(demon, mod)) + ".ledger.json")
    stem = report_stem(demon, mod)
    stem.parent.mkdir(parents=True, exist_ok=True)
    saved = LR.load(side).get("inputs") if side.is_file() else None
    e = EternalLedger(demon, P.inventory(demon), sdk_lua=_sdk_lua())
    e.enumerate()
    brain = json.loads((e.package_dir / "brain.json").read_text(encoding="utf-8"))
    e.resolve(decls, scripts, (saved or {}).get("generator", []), brain, acceptances(e.package_dir),
              graph_dir=mod / "scripts" / "lib", observed=(saved or {}).get("observed", []),
              joint_renames=(saved or {}).get("joint_renames"))
    summary = LR.write(e.ledger, Path(str(stem) + ".gate"), extra={"inputs": saved} if saved else None)
    out["ledger"] = {"source": str(side) if saved else "the folder alone (no ledger file from the emit: no tracked "
                     "reads, no generator table)", "tracked": bool(saved), **summary,
                     "files": [str(stem) + ".gate.ledger.json", str(stem) + ".gate.ledger.txt"]}
    unhandled = e.ledger.unhandled()
    if unhandled:
        failures.append(f"ledger: {len(unhandled)} unhandled source item(s)")
    log(f"gate: ledger {summary['items']} items, {len(unhandled)} unhandled")

    # 2. the brain
    lib = mod / "scripts" / "lib"
    try:
        br = BC.run(demon, lib, recordings=list(recordings), replay=replay)
        out["brain"] = br
        bad = sum(v for k, v in br["summary"].items() if "diverge" in k or k.startswith(("replay", "recording")))
        if bad:
            failures.append(f"brain: {bad} finding(s) against Eternal's evaluator")
        log("gate: brain " + ", ".join(f"{k} {v}" for k, v in br["summary"].items()))
    except BC.BrainCheckError as exc:
        out["brain"] = {"error": str(exc)}
        failures.append(f"brain: could not run ({exc})")

    # 3. the stock checks
    root = _doom_root()
    from mounts.sdk.doom2016.snapmap import traversal
    from mounts.doom_eternal.eternal.emit.base import load_recipe
    try:
        report = json.loads(mod.with_name(mod.name + ".emit.json").read_bytes())
        record = (report["members"][demon] if "members" in report else report).get("traversal")
        entity = load_recipe(demon)["entity"]
        out["traversal"] = traversal.verify(StockIndex(root), mod, f"entities/{entity['entitydef']}.decl",
                                           f"editor/templates/{entity['toybox']}.decl", record)
    except (KeyError, OSError, ValueError) as exc:
        failures.append(f"traversal: {exc}")
    pop = SP.Population.load_or_build(root, P.shared_cache() / SP.CACHE_NAME)

    def material(name: str):
        n = name
        for pre in (f"mods/{salt}/", "materials/"):
            if n.startswith(pre):
                n = n[len(pre):]
        return decls.get(("material", n))

    stock_rows = SP.check(decls, pop, material_of=material)
    out["stock"] = stock_rows
    far = [r for r in stock_rows if r["far"]]
    if far:
        failures.append(f"stock: {len(far)} value(s) far outside the installed game's population")
    log(SP.text(stock_rows, 12).splitlines()[0])
    # and every decl a decl names is one of the type 2016's type info gives the field, and exists (R-RF1)
    from mounts.sdk.doom2016.checks import decl_refs as DRF

    stock_types, stock_tree = DRF.stock_readers(root)
    refs = DRF.check(decls, salt, stock_types, stock_tree,
                     DRF.StockTypes.load_or_build(root, P.shared_cache() / DRF.CACHE_NAME))
    out["decl_refs"] = dict(refs, text=DRF.text(refs, 40))
    if refs["findings"]:
        failures.append(f"stock: {len(refs['findings'])} decl reference(s) naming no decl of the type 2016 reads there")
    log("gate: " + DRF.text(refs).splitlines()[0])
    parms = renderparm_check(demon, mod, decls, salt, stock_tree)
    out["fx_renderparms"] = parms
    if parms["findings"]:
        failures.append(f"FX render parameters: {len(parms['findings'])} finding(s): {parms['findings'][0]}")
    log(f"gate: FX render parameters: {parms['actions']} actions in {parms['decls']} declarations, "
        f"{len(parms['findings'])} findings")
    # and every decl reads under 2016's own grammar: each block's keys, each md6Def frame row's typed values (R-RF1)
    from mounts.sdk.doom2016.checks import grammar as GR

    gram = GR.check_folder(mod)
    out["grammar"] = dict(gram, text=GR.text(gram, 40))
    if gram["findings"]:
        failures.append(f"grammar: {len(gram['findings'])} decl line(s) 2016's parsers refuse")
    log("gate: " + GR.text(gram).splitlines()[0])
    sorted_row = SS.check(decls, SS.Baseline.load_or_build(root, P.shared_cache() / SS.CACHE_NAME))
    out["sorted_stages"] = sorted_row
    if not sorted_row["pass"]:
        failures.append(f"stock: {sorted_row['weight']} sorted particle stages against the heaviest stock demon's "
                        f"{sorted_row['stock_kit']['stages']}, or an effect far from stock's of its kind")
    log("gate: " + SS.text(sorted_row).splitlines()[0])

    # 4. the death path
    st = D.Stock.read(root)
    death_rows = D.check(decls, st, S.StockText(StockIndex(root)))
    out["death"] = death_rows
    if death_rows:
        failures.append(f"death path: {len(death_rows)} difference(s) from 2016's sequence")
    log(D.text(death_rows).splitlines()[0])

    # 5. the product's API: every name the scripts call is one the product registers
    out["api"] = api_check(scripts, _sdk_lua(), PA)
    if "error" in out["api"]:
        failures.append(f"api: could not run ({out['api']['error']})")
    elif out["api"]["unknown"]:
        failures.append(f"api: {len(out['api']['unknown'])} call(s) to a name the product does not have")
    log("gate: " + out["api"].get("summary", "api: " + out["api"].get("error", "")))
    # and every module the demon's entries load under the product's require is served, and every table generated for
    # it is one they load (doomforge.doom2016.checks.requires, R-UC1)
    out["requires"] = requires_check(demon, mod, _sdk_lua())
    if "error" in out["requires"]:
        failures.append(f"requires: could not run ({out['requires']['error']})")
    elif out["requires"]["findings"]:
        failures.append(f"requires: {len(out['requires']['findings'])} module(s) required and not served, or generated "
                        f"and not loaded")
    log("gate: " + out["requires"].get("text", "requires: " + out["requires"].get("error", "")).splitlines()[0])

    # 6. targets and damage: who the demon fights is the engine's choice and every hit names its attacker (R-TG1)
    from mounts.sdk.doom2016.checks import tracking as TR

    targets = out["targets"] = targets_check(scripts, mod, _sdk_lua(), brain)
    if targets["findings"] or not targets["behavior"]["ok"]:
        failures.append(targets["summary"])
    log("gate: " + targets["summary"])
    # and the focus it tracks them with: every aim and look tracker has 2016's servo floor (R-TG1)
    focus_rows = TR.check(decls)
    out["focus"] = {"findings": focus_rows, "text": TR.text(focus_rows)}
    if focus_rows:
        failures.append(f"focus: {len(focus_rows)} tracker or effector value(s) 2016's trackers cannot run")
    log("gate: " + TR.text(focus_rows).splitlines()[0])

    # 7. the full treatment: every item of the first port's checklist (doomforge.eternal.treatment)
    from mounts.doom_eternal.eternal import treatment as T

    earlier = {"brain": "error" not in out["brain"] and not any(f.startswith("brain") for f in failures),
               "stock": not far and not refs["findings"], "death": not death_rows,
               "api": "error" not in out["api"] and not out["api"].get("unknown"),
               "targets": not targets["findings"] and targets["behavior"]["ok"] and not focus_rows}
    product = _sdk_lua().parents[2] if _sdk_lua() else None
    out["treatment"] = T.run(demon, mod, decls, scripts, salt, root, product, earlier, consoles, stock_types=stock_types)
    if out["treatment"]["failed"]:
        failures.append(f"full treatment: {out['treatment']['failed']} check(s) failed")
    log(T.text(out["treatment"]).splitlines()[0])

    # 8. every surface draws, in every mode the product meets a map in (the product's own parity run, R-HD1)
    if draws:
        from mounts.sdk.doom2016.checks import draws as DR

        out["draws"] = DR.run(mod, demon, salt, product, root)
        if "error" in out["draws"]:
            failures.append(f"draws: could not run ({out['draws']['error']})")
        elif out["draws"]["black"] or out["draws"]["diverges"] or out["draws"]["exit"]:
            failures.append(f"draws: {len(out['draws']['black'])} surface image(s) drawn black, "
                            f"{len(out['draws']['diverges'])} divergence(s) across the product's modes")
        log(DR.text(out["draws"]).splitlines()[0])

    out["verdict"] = "fail" if failures else "pass"
    out["failures"] = failures
    Path(str(stem) + ".gate.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    Path(str(stem) + ".gate.txt").write_text(text(out, SP, D, BC), encoding="utf-8")
    return out


def targets_check(scripts: dict, mod: Path, sdk: Path | None, brain: dict) -> dict:
    """Check script calls and exercise this emitted member's target switches and credited hits."""
    import subprocess

    from mounts.sdk.doom2016.checks import targets as TG
    from mounts.doom_eternal.eternal.audit.brain import lua_exe

    rows = TG.check(scripts, sdk)
    module = next((Path(s["output"]).stem for s in brain["sources"] if s.get("mode") == "fsm"), None)
    exe = lua_exe()
    probe = Path(__file__).parent / "lua" / "tests" / "test_targets.lua"
    behavior = {"ok": False, "graph": module, "cases": 0}
    if not (exe and sdk and module):
        details = "requires Lua 5.4, the product SDK and the member's combat graph"
    else:
        try:
            run = subprocess.run([exe, str(probe), "--emitted", str(mod / "scripts" / "lib"), str(sdk), module],
                                 capture_output=True, text=True, errors="replace", timeout=30)
            lines = run.stdout.splitlines()
            passed = sum(line.startswith("PASS ") for line in lines)
            behavior["cases"] = passed
            behavior["ok"] = (run.returncode == 0 and passed > 0 and lines[-1] == f"{passed} cases, 0 failed")
            details = "\n".join(lines + ([run.stderr.rstrip()] if run.stderr else []))
        except (OSError, subprocess.TimeoutExpired) as error:
            details = str(error)
    behavior["text"] = details
    outcome = "passed" if behavior["ok"] else "failed"
    summary = f"targets: {len(rows)} script finding(s), emitted target switching and damage credit {outcome}"
    return {"findings": rows, "behavior": behavior, "summary": summary,
            "text": "\n".join((summary, TG.text(rows), details))}


def api_check(scripts: dict, sdk_lua: Path | None, PA) -> dict:
    """Section 5: the scripts' calls against the catalogue of the product checkout whose ``src/sdk/lua`` is ``sdk_lua``."""
    product = sdk_lua.parents[2] if sdk_lua else None
    if product is None or not (product / "src" / "backend" / "script").is_dir():
        return {"error": "no product checkout: set SNAPMAP_SDK_LUA to a snapmap-plus checkout's src/sdk/lua"}
    cat = PA.catalogue(product)
    if not cat:
        return {"error": f"the product's script API could not be read from {product}"}
    rows = PA.check(scripts, cat, sdk_lua)
    return {"product": str(product), "globals": len(cat.globals), "methods": len(cat.methods), "sources": cat.sources,
            "unknown": rows, "summary": PA.text(rows, cat).splitlines()[0], "text": PA.text(rows, cat)}


def renderparm_check(demon, mod, decls, salt, stock_tree):
    from functools import cache
    from mounts.sdk.doom2016.checks.decl_refs import fx_renderparms
    from mounts.sdk.doom2016.modfolder.authoring import EngineView

    path = Path(f"{mod}.emit.json")
    report = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    member = report.get("members", {}).get(demon) if "members" in report else report
    if not member or member.get("demon") != demon or member.get("salt") != salt or "contributions" not in member:
        return {"decls": 0, "actions": 0, "findings": [f"no FX contribution inventory for {demon} in {path}"]}
    @cache
    def view():
        return EngineView(mod)

    return fx_renderparms(decls, salt, member["contributions"], stock_tree, lambda path: view().text(path))


def requires_check(demon: str, mod: Path, sdk_lua: Path | None) -> dict:
    """Section 5's requires row: the demon's entry scripts traced on the folder under the product's require
    (doomforge.doom2016.checks.requires), against the tables the emit generated for it. Its entries and tables are the
    emit report's (``<folder>.emit.json``, a pack's under ``members``); a report from before R-UC1 names no
    ``generated``, and its tables are then the demon's own files of a generated kind outside the shared library."""
    from mounts.sdk.doom2016.checks import requires as RQ
    from mounts.doom_eternal.eternal.audit.brain import lua_exe
    from mounts.doom_eternal.eternal.rules.brain import scripts as BS
    from mounts.sdk.local_paths import lua_env

    exe = lua_exe()
    if not exe:
        return {"error": "no Lua 5.4 interpreter (DOOMFORGE_LUA, or .local/doomforge/tools/lua/lua54.exe)"}
    if sdk_lua is None:
        return {"error": "no product checkout: set SNAPMAP_SDK_LUA to a snapmap-plus checkout's src/sdk/lua"}
    report_file = Path(f"{mod}.emit.json")
    if not report_file.is_file():
        return {"error": f"no emit report {report_file}"}
    report = json.loads(report_file.read_text(encoding="utf-8"))
    scripts = ((report.get("members") or {}).get(demon) or report).get("scripts") or {}
    files = scripts.get("files") or []
    entries = [f[: -len(".lua")] for f in files if "/" not in f and f.endswith(".lua")]
    generated = scripts.get("generated")
    if generated is None:
        shared = {f"lib/{n}" for n in BS.ETERNAL}
        generated = {k: f.rsplit("/", 1)[-1][: -len(".lua")] for f in files if f.startswith("lib/") and f not in shared
                     for k in BS.GENERATED_KINDS if f.endswith(f"_{k}.lua")}
    carried = [f[len("lib/"): -len(".lua")] for f in files if f.startswith("lib/") and f.endswith(".lua")] or None
    row = RQ.check(exe, mod / "scripts", sdk_lua, entries, generated, env=lua_env(), carried=carried)
    row["text"] = RQ.text(row)
    return row


def write_acceptances(demon: str, rows: list[dict], reason: str) -> Path:
    """The package's ``ledger.json``: one acceptance per (kind, decl type, key with list positions as ``*``) of the
    given unhandled rows, each with what the ledger said of it, under one ``reason`` for the file. An owner's explicit
    decision (the gate's ``--accept-open``), never run by a stage: an item of a key pattern not listed (a new field, a
    new decl type, a new kind) is not covered, so the gate fails on it."""
    import re


    groups: dict[tuple, dict] = {}
    for r in rows:
        key = re.sub(r"\[\d+\]", "[*]", r["key"])
        key = re.sub(r"^(link|state) [^:]* :: ", lambda m: m.group(1) + " * :: ", key)          # a graph item: its class and parameter
        src = r["source"].split("/", 1)[0] + "/*"
        g = groups.setdefault((r["kind"], src, key), {"n": 0, "why": r["why"]})
        g["n"] += 1
    accept = [{"kind": k, "source": s, "key": key, "items": g["n"], "why": g["why"][:160]}
              for (k, s, key), g in sorted(groups.items())]
    f = P.cache(demon) / "review" / "ledger.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"schema": "doomforge.ledger-acceptances.v1", "demon": demon, "reason": reason,
                             "note": "the package's acceptances of source items no rule handles yet (doomforge.core.ledger): "
                                     "one decision for the file (reason), one row per kind, decl type and key; the gate "
                                     "fails on any unhandled item no row covers",
                             "accept": accept}, indent=0) + "\n", encoding="utf-8")
    return f


def side_stem(demon: str, mod: Path) -> Path:
    """Where a demon's side files sit beside an emitted folder: ``<folder>`` for its own emit, ``<folder>.<demon>`` for a
    member of a pack (the pack writes each member's ledger and tables there), so ``gate <demon> --mod <pack folder>``
    gates that member."""
    member = Path(f"{mod}.{demon}")
    return member if Path(str(member) + ".ledger.json").is_file() and not Path(f"{mod}.ledger.json").is_file() else Path(mod)


def report_stem(demon: str, mod: Path) -> Path:
    from mounts.sdk.core.cachefs import path_key

    source = P.resolved_path(side_stem(demon, mod))
    if source.is_relative_to(P.resolved_path(P.home())):
        return P.output_path(source)
    return P.output_path(P.cache(demon) / "gate" / path_key(source) / source.name)


def _sdk_lua():
    """The product's script SDK, by the one resolver every reader uses (doomforge.local_paths.sdk_lua)."""
    from mounts.sdk.local_paths import sdk_lua

    return sdk_lua()


def text(out: dict, SP, D, BC) -> str:
    lines = [f"gate: {out['demon']} ({out['mod']}): {out['verdict'].upper()}"]
    lines += [f"  - {f}" for f in out["failures"]]
    lines.append("")
    lines.append(f"1. ledger ({out['ledger'].get('source')}): {out['ledger'].get('items')} items, "
                 + ", ".join(f"{n} {f}" for f, n in sorted((out['ledger'].get('fates') or {}).items())))
    if "error" in out.get("brain", {}):
        lines.append(f"2. brain: {out['brain']['error']}")
    else:
        lines.append("2. " + BC.text(out["brain"]))
    lines.append("3. " + SP.text(out["stock"], 40))
    if out.get("sorted_stages"):
        from mounts.sdk.doom2016.checks import sorted_stages as SS

        lines.append("   " + SS.text(out["sorted_stages"]).rstrip("\n"))
    if out.get("decl_refs"):
        lines.append("   " + out["decl_refs"]["text"].rstrip("\n"))
    if "fx_renderparms" in out:
        row = out["fx_renderparms"]
        lines.append(f"   FX render parameters: {row['actions']} actions in {row['decls']} declarations, "
                     f"{len(row['findings'])} findings")
    if out.get("grammar"):
        lines.append("   " + out["grammar"]["text"].rstrip("\n"))
    lines.append("4. " + D.text(out["death"]))
    api = out.get("api") or {}
    lines.append("5. " + (api.get("text") or "product API: " + str(api.get("error"))).rstrip("\n"))
    req = out.get("requires") or {}
    lines.append("   " + (req.get("text") or "requires: " + str(req.get("error", "not run"))).rstrip("\n"))
    lines.append("6. " + (out.get("targets") or {}).get("text", "targets: not run"))
    lines.append("   " + (out.get("focus") or {}).get("text", "focus: not run"))
    if out.get("treatment"):
        from mounts.doom_eternal.eternal import treatment as T

        lines.append("7. " + T.text(out["treatment"]).rstrip("\n"))
    if out.get("draws"):
        from mounts.sdk.doom2016.checks import draws as DR

        lines.append("8. " + DR.text(out["draws"]).rstrip("\n"))
    else:
        lines.append("8. draws: not run (--no-draws)")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m doomforge gate", description=__doc__.split("\n\n")[0])
    ap.add_argument("demon")
    ap.add_argument("--mod", type=Path, help="the emitted folder (default .local/doomforge/mods/<demon>)")
    ap.add_argument("--recording", type=Path, action="append", default=[],
                    help="an inspector recording (events JSON) to replay against the graph (repeatable)")
    ap.add_argument("--no-replay", action="store_true", help="skip the whole-machine replay")
    ap.add_argument("--no-draws", action="store_true",
                    help="skip section 8 (the product's parity run of the folder in every mode); the verdict then says so")
    ap.add_argument("--console", nargs=2, type=Path, metavar=("PORT", "STOCK"),
                    help="the live bench's console summaries of the port and of a stock demon on the same run: the "
                         "full treatment fails on a warning class of the port's own files the stock demon lacks")
    ap.add_argument("--accept-open", metavar="REASON",
                    help="generate a ledger.json for review accepting every item the ledger leaves unhandled now, with "
                         "REASON (an owner's decision; later new items are not covered)")
    a = ap.parse_args(argv)
    mod = a.mod or P.mods(a.demon)
    from mounts.sdk.core.package import PackageError
    from mounts.doom_eternal.eternal.source import require_supported_package

    try:
        from mounts.sdk.core import package, sources
        target = package.build_target(a.demon)
        pack = isinstance(target, package.ModSpec)
        adapter = sources.source(target.source_game if pack else target.source["game"]) if target else None
        if adapter and adapter.verify_mod:
            if a.recording or a.console or a.accept_open:
                raise ValueError(f"{adapter.title} frame verification uses the mounted source model and the emitted mod.")
            if pack:
                return adapter.verify_pack(target, mod)
            return adapter.verify_mod(target, mod)
        require_supported_package(a.demon, "gate")
        if pack:
            worst = 0
            for pkg in target.packages:
                out = run(pkg.id, mod, recordings=a.recording, replay=not a.no_replay, consoles=a.console,
                          draws=not a.no_draws, accept_open=a.accept_open)
                print(f"gate: {pkg.id}: {out['verdict']}; {report_stem(pkg.id, mod)}.gate.txt")
                for f in out["failures"]:
                    print("  - " + f)
                if out["verdict"] != "pass":
                    worst = 1
            return worst
        out = run(a.demon, mod, recordings=a.recording, replay=not a.no_replay, consoles=a.console,
                  draws=not a.no_draws, accept_open=a.accept_open)
    except (FileNotFoundError, ValueError, RuntimeError, PackageError) as exc:
        print(f"gate: {exc}", file=sys.stderr)
        return 2
    print(f"gate: {out['verdict']}; {report_stem(a.demon, mod)}.gate.txt")
    for f in out["failures"]:
        print("  - " + f)
    return 0 if out["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
