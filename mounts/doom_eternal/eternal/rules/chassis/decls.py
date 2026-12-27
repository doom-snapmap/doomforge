"""``python -m doomforge.eternal.rules.chassis.decls --recipe <emit.json>``: write a demon's decl contribution.

Reads the Eternal decls of the demon's closure (its inventory), converts
them to DOOM 2016 decls and writes, under ``--out`` (default
``.local/doomforge/cache/<demon>/<demon>_decls/``):

* ``contrib/`` -- the tree the emitter reads with ``--contrib``:
  ``decls/<2016 type folder>/<name>.decl`` and ``strings.json``; every name
  the text references is ``mods/{{salt}}/<name>`` (or a 2016 engine-generic
  name listed in the report);
* ``conversion-table.tsv`` / ``.json`` -- every value written, with its
  Eternal decl, key and value and the rule applied;
* ``decls-report.json`` -- counts, the keys and events 2016 cannot express,
  the closest constructions, the stock names used, the names the brain uses.

Every key path and enum word of every decl written is checked against the
installed game's own decls of the same type (``keys2016``); a decl with a key
2016 does not ship fails the run.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import shutil
import sys
from pathlib import Path

from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

from mounts.doom_eternal.eternal.rules.gore import build as gore_build

from mounts.doom_eternal.eternal.rules.chassis import aibuild, build
from mounts.doom_eternal.eternal.rules.sync import build as sync_build
from mounts.doom_eternal.eternal.rules import aim as aimgraph
from mounts.doom_eternal.eternal.rules.effects import burnaway as fx_burnaway
from mounts.doom_eternal.eternal.rules.effects import fxbuild
from mounts.doom_eternal.eternal.rules.model import rocket
from mounts.doom_eternal.eternal.rules.effects.effects import Effects, StockMaterials
from mounts.doom_eternal.eternal.read.assets import EternalAssets
from mounts.doom_eternal.eternal.rules.chassis.core import REPO, TOKEN, TYPE_FOLDER, Ctx, check_keys, check_text, write
from mounts.sdk.doom2016.decls.keys2016 import Corpus
from mounts.doom_eternal.eternal.read.decls import EternalDecls
from mounts.doom_eternal.eternal.rules.chassis import names as chassis_names
from mounts.sdk.core import paths as P

REPORT_SCHEMA = "doomforge.decls-report.v1"


def default_out(demon: str) -> Path:
    """Where a demon's contribution is written unless ``--out`` says: ``.local/doomforge/cache/<demon>/<demon>_decls``."""
    return P.cache(demon) / f"{demon}_decls"


def default_sounds(demon: str) -> Path:
    """The demon's sound event table (TY7's template), beside its inventory."""
    return P.sources(demon) / "sound_events.template.json"


SOUND_REQUESTS = "sound_requests.json"


class DeclsError(RuntimeError):
    pass


def eternal_sound_events(inventory: Path) -> set[str]:
    """Every event name (casefolded) in Eternal's soundmetadata.bin, read from the inventory's stored copy;
    empty when the inventory carries no audio section (the template table alone then decides)."""

    from mounts.doom_eternal.eternal.read.audio import graph as G

    inv = json.loads(Path(inventory).read_text(encoding="utf-8"))
    meta = (inv.get("audio") or {}).get("soundmetadata")
    if not meta:
        return set()
    body = P.object_file(meta["object"]).read_bytes()
    return {name.casefold() for name in G.parse_soundmetadata_v23(body).by_name()}


def eternal_loop_events(inventory: Path) -> set[str]:
    """The events (casefolded) of the demon's Eternal bank that reach an endless loop they do not stop themselves
    (``doomforge.eternal.rules.sound_loops``); empty when the inventory carries no audio section."""

    from mounts.doom_eternal.eternal.rules import sound_loops

    inv = json.loads(Path(inventory).read_text(encoding="utf-8"))
    return {name for name, loops in sound_loops.scan_inventory(inv).items() if not sound_loops.self_stopping(loops)}


def _doom_root() -> Path:
    from mounts.sdk.local_paths import resolve_local_path

    return Path(resolve_local_path("DOOM_INSTALL"))


def generate(out: Path | None = None, *, recipe: Path, inventory: Path | None = None, doom_root: Path | None = None,
             sounds: Path | None = None, salt: str | None = None,
             native_seeker: bool = False, native_helix: bool = False, corpus_cache: Path | None = None,
             snapmap_number: int | None = None, board_layout: dict | None = None, log=print) -> dict:
    rec = json.loads(Path(recipe).read_text(encoding="utf-8"))
    demon = rec["demon"]
    out = P.io_path(Path(out) if out else default_out(demon))
    inventory = Path(inventory) if inventory else P.resolve(rec.get("inventory", "sources:inventory.json"), demon)
    sounds = Path(sounds) if sounds else default_sounds(demon)
    doom_root = Path(doom_root) if doom_root else _doom_root()
    cache_dir = (corpus_cache.parent if corpus_cache else out.parent / f"{out.name}_cache")
    corpus = Corpus.load_or_build(doom_root, corpus_cache or cache_dir / "keys2016.json")
    # the demon's sound event table (TY7's template) where its extraction wrote one; without it every sound value
    # Eternal's soundmetadata knows is carried (ctx.eternal_events), which is the rule the table only seeds
    table = json.loads(Path(sounds).read_text(encoding="utf-8")) if Path(sounds).is_file() else {"events": []}
    events = {e["eternal"] for e in table["events"]}
    # Keep the spelling of events already present in the bank even when
    # extraction produced an inventory without a standalone sound template.
    audio = json.loads(inventory.read_text(encoding="utf-8")).get("audio") or {}
    events.update(audio.get("events_recovered", ()))
    src = EternalDecls(inventory)
    from mounts.doom_eternal.eternal.rules.model.inputs import model_inputs

    rec = model_inputs(rec, inventory, src)
    stock = StockIndex(doom_root)
    ctx = Ctx(src, corpus, stock, events)
    ctx.eternal_events = eternal_sound_events(inventory)
    ctx.loop_events = eternal_loop_events(inventory)
    assets = EternalAssets(src, log=log)
    ctx.effects = Effects(ctx, assets, StockMaterials(stock, cache_dir / "stock-effect-materials.json"))
    ctx.demon = demon
    ctx.recipe = rec
    ctx.names = chassis_names.read(demon, rec, lambda t, n: src.tree(t, n) if n and src.has(t, n) else None)
    ctx.plan, ctx.plan_why = build.load_plan(rec, src, ctx.names)
    # the damage decls the demon's kills name, where the closure holds them (doomforge.eternal.rules.sync.plan)
    from mounts.doom_eternal.eternal.rules.sync import plan as sync_plan
    _text_of = lambda t, n: src.text(t, n) if src.has(t, n) else None
    _sp = sync_plan.read(_text_of, ctx.names.eternal_entity)
    for _d in (sync_plan.kill_damage_decls(_sp, _text_of) if _sp is not None else []):
        if _d not in ctx.plan["damage"] and src.has("damage", _d):
            ctx.plan["damage"].append(_d)
    if rec.get("vt") is not None:
        from mounts.doom_eternal.eternal.rules.board import layout as BL, multilayer as ML

        ctx.vt_layout = board_layout if board_layout is not None else BL.read(
            rec, REPO, BL.mesh_materials(rec, src.assets), ML.Decls.from_inventory(src))
        ctx.effects.board_layout = {m["material"] for m in ctx.vt_layout["materials"]}
        # the board's decoded Eternal images, where the emitter's virtual-texture stage keeps them (it runs before
        # the generators): a destructible fx's instance emissive tint is that board's bloom colour times Eternal's
        ctx.vt_images = P.cache(demon) / "vt-images"
        if not all((ctx.vt_images / f).is_file() for m in ctx.vt_layout["materials"]
                   for f in [e if isinstance(e, str) else e[0] for e in (m.get("emissive") or [])]):
            from mounts.doom_eternal.eternal.read import images as VI
            VI.decode_sources(ctx.vt_layout["sources"], str(ctx.vt_images), log=lambda *a: None)

    build.plan(ctx)
    build.build_damage(ctx)
    build.build_projectiles(ctx)
    build.build_projectile_ents(ctx)
    build.build_ammo(ctx)
    build.build_weapons(ctx)
    build.build_explosion(ctx)
    from . import shield, summon, summon_fx
    shield.build(ctx)
    summon.build(ctx)
    summon_fx.build_contacts(ctx, rec.get("contact_impacts", ()))
    build.build_targeting_extra(ctx)
    build.build_fx_entities(ctx)
    fxbuild.build_fx(ctx)
    ctx.salt = salt
    gore_report = gore_build.build(ctx, inventory, log=log)
    gore_binaries, gore_pending = gore_report.pop("_binaries"), gore_report.pop("_pending")
    fxbuild.build_impacts(ctx)
    fxbuild.build_particles(ctx)
    fxbuild.build_ribbons(ctx)
    aimgraph.build(ctx)
    sync_build.build(ctx)           # before the entity and the threat table: they name its decls and its stagger row
    aibuild.build_behavior(ctx)
    aibuild.build_entity(ctx)
    aibuild.build_spawn_fx(ctx)
    aibuild.build_threat(ctx)
    aibuild.build_entity_damage(ctx)
    aibuild.build_movement(ctx)
    aibuild.build_waveblast(ctx, native_seeker)
    aibuild.build_lasers(ctx, native_helix)
    aibuild.build_positioning(ctx)
    aibuild.build_targeting(ctx)
    build.overridden_parent_references(ctx)
    from mounts.sdk.doom2016.snapmap.contract import number_for
    strings = aibuild.build_toybox(ctx, rec, snapmap_number if snapmap_number is not None else number_for(0))
    rocket_result = rocket.build(ctx, assets, salt)

    # the death burn-away is DOOM 2016's (borrowed): the fx stage left Eternal's out; 2016's goes into every body's fx
    # decl now that the owners are known (doomforge.eternal.rules.effects.burnaway)
    ctx.burn_away = fx_burnaway.borrow(ctx)
    ctx.fx_tags_stripped = fxbuild.strip_ownerless_tags(ctx)
    # the gate: every key and enum word of every decl, again
    bad = []
    for (t16, name), decl in ctx.out.items():
        check = gore_build.check_gore_keys if t16 in ("goreGraph", "gorewounds") else check_keys
        bad += [f"{name}: {b}" for b in check(ctx, decl.root, t16)]
    if bad:
        raise DeclsError("keys build 13954591 does not write:\n  " + "\n  ".join(bad[:40]))
    # the decls written as whole texts, through the same gate (F10). Their stock corpus is thin (4 fkGraphs, 6
    # aiTurnParms, 34 trackingParms, 9 impactSounds), so a key it does not hold is a finding in the report, not a
    # refusal: the engine may read a field no installed decl writes
    ctx.raw_key_findings = sorted(f"{name}: {b}" for (t16, name), text in getattr(ctx, "raw_decls", {}).items()
                                  for b in check_text(ctx, text, t16))
    unresolved = _unresolved(ctx, rocket_result is not None)
    if unresolved:
        raise DeclsError("references to nothing this contribution or the game carries:\n  " +
                         "\n  ".join(unresolved[:40]))

    contrib = out / "contrib"
    if contrib.exists():
        shutil.rmtree(contrib)
    files = 0
    for (t16, name), decl in sorted(ctx.out.items()):
        text = write(decl.root)
        if salt:
            text = text.replace(f"mods/{TOKEN}/", f"mods/{salt}/").replace(TOKEN, salt)
        path = contrib / "decls" / TYPE_FOLDER[t16] / (name + ".decl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        files += 1
    for (t16, name), text in sorted(getattr(ctx, "raw_decls", {}).items()):
        if salt:
            text = text.replace(f"mods/{TOKEN}/", f"mods/{salt}/").replace(TOKEN, salt)
        path = contrib / "decls" / TYPE_FOLDER[t16] / (name + ".decl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        files += 1
    (contrib / "strings.json").write_text(json.dumps(strings, indent=1) + "\n", encoding="utf-8")
    pending = out / "rocket-binaries-pending"
    if pending.exists():
        shutil.rmtree(pending)
    if rocket_result is not None:
        rocket.write(rocket_result, contrib, out, salt)
        files += len(rocket_result["decls"])
    for rel, body in gore_binaries.items():      # the breakables' discreteAnimation models (salted)
        path = contrib / "binaries" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    for rel, body in gore_pending.items():       # without --salt: kept for the record only
        path = out / "breakable-binaries-pending" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    effects_report = ctx.effects.write(contrib, salt)
    files += effects_report["materials"]
    assets.save()

    if getattr(ctx, "summon_effects", None):
        (out / "summon-effects.json").write_text(json.dumps(ctx.summon_effects), encoding="utf-8")
    _write_table(out, ctx)
    report = _report(ctx, out, files, native_seeker, native_helix, inventory, src, rec)
    report["effects"] = effects_report
    report["rocket"] = rocket_result["report"] if rocket_result is not None else None
    report["eternal_assets_fetched"] = assets.fetched
    report["monster_type"] = dict(MONSTER_TYPE_DECISION,
                                  monsterType=getattr(ctx, "monster_type", aibuild.MONSTER_TYPE),
                                  traversalMonsterType=ctx.traversal.monster,
                                  aas=ctx.traversal.aas, routing_actor=ctx.traversal.entity)
    report["snapmap"] = getattr(ctx, "snapmap", None)
    report["burn_away"] = getattr(ctx, "burn_away", None)
    report["remaining_game_references"] = remaining_references(ctx)
    report["salt"] = salt
    # the decl plan: the recipe's list, or read from the closure with what named each decl (chassis.plan)
    report["decl_plan"] = {"source": "recipe" if ctx.plan_why is None else "closure", "plan": ctx.plan,
                           **({"named_by": ctx.plan_why} if ctx.plan_why is not None else {})}
    report["raw_decl_key_gate"] = {
        "checked": sorted({t16 for (t16, _n) in getattr(ctx, "raw_decls", {}) if t16.lower() in ctx.corpus.types}),
        "findings": getattr(ctx, "raw_key_findings", []),
    }
    report["gore"] = gore_report
    # Eternal's expected wound table (doomforge.eternal.rules.gore.expected); the emitter adds the port's side to it
    (out / "gore-expected.json").write_text(json.dumps(gore_report.get("expected") or {}, indent=1) + "\n",
                                            encoding="utf-8")
    # the glory kills' and the stagger's interaction side (doomforge.eternal.rules.sync.build); the emitter adds the
    # animation side and writes <demon>.sync-expected.json beside the mod
    (out / "sync-expected.json").write_text(json.dumps(getattr(ctx, "sync", None) or {}, indent=1) + "\n",
                                            encoding="utf-8")
    # each breakable's Eternal destructible activation (doomforge.eternal.rules.gore.destructibles.destructible_spec): the emitter
    # writes it as the brain's <brain>_destructibles table
    (out / "destructibles.json").write_text(
        json.dumps((gore_report.get("breakables") or {}).get("destructibles") or {}, indent=1, sort_keys=True) + "\n",
        encoding="utf-8")
    (out / "decls-report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    # The sound events the converted decls name: the emitter builds the bank with these besides the inventory's,
    # so a sound an inherited shared decl names (a base projectile's flySound, a base damage decl's player-hit
    # sound) is carried with the decl that names it.
    (out / SOUND_REQUESTS).write_text(json.dumps({"schema": "doomforge.sound-requests.v1",
                                                  "events": sorted(ctx.sound_requests)}, indent=1) + "\n",
                                      encoding="utf-8")
    log(f"{demon} decls: {files} decls ({', '.join(f'{k} {v}' for k, v in report['counts'].items())}); "
        f"{len(ctx.table)} table rows; {len(ctx.dropped)} Eternal values 2016 cannot hold; out {out}")
    return report


def _unresolved(ctx: Ctx, carries_rocket: bool) -> list[str]:
    """Every ``mods/{{salt}}/x`` in the decls names a decl of this
    contribution, of the animation layer (TY5) or a sound decl (TY7)."""

    import re

    own = {name.lower() for (_t, name) in ctx.out}
    own |= {name.lower() for (_t, name) in getattr(ctx, "raw_decls", {})}
    own |= {r["name"].lower() + ".tga" for r in ctx.effects.images.values()}
    own |= {r["out"].lower() for r in ctx.effects.materials.values()}
    own |= {r["name"].lower() + ".tga" for r in ctx.effects.decal_images.values()}
    own |= {name.lower() for name in ctx.effects.board}            # the emitter writes the board materials
    if carries_rocket:
        own.add(rocket.MD6DEF.lower())
    own |= {r["out"].lower() for r in ctx.effects.fx_models.values() if "out" in r}   # carried fx models (.lwo names)
    own |= {r["out"].lower() for r in ctx.effects.particle_models.values() if "skip" not in r}   # particle meshes
    own |= {r["model"].lower() + ".lwo" for r in getattr(ctx, "breakable_models", [])}
    own |= {name.lower() + ".break" for (t16, name) in getattr(ctx, "raw_decls", {}) if t16 == "breakable"}
    N = ctx.names
    animlayer = {N.animweb.lower(), N.md6.lower(), N.paingraph.lower(), N.twitch.lower(),
                 N.weapon_md6.lower(), N.editor_md6.lower(), N.editor_web.lower()} - {""}
    animlayer |= {md6.lower() for (_rd, _sk, md6, _settings) in getattr(ctx, "gore_figures", {}).values()}
    sync_names = _sync_animlayer_names(ctx)
    animlayer |= sync_names
    animlayer.update(n.lower() for n in getattr(ctx, "companion_animation", ()))
    animlayer.update(n.lower() for n in getattr(ctx, "projectile_models", ()))
    bad = []
    texts = [(t16, name, write(decl.root)) for (t16, name), decl in ctx.out.items()]
    texts += [(t16, name, text) for (t16, name), text in getattr(ctx, "raw_decls", {}).items()]
    for t16, name, text in texts:
        for ref in re.findall(r"mods/\{\{salt\}\}/([A-Za-z0-9_./\-{}]+)", text):
            low = ref.lower()
            if low in own or low in animlayer or low.startswith(N.animweb.lower() + "/") or any(
                    low.startswith(w + "/") for w in sync_names):
                continue
            if low.endswith("_" + TOKEN):
                if ref[:-(len(TOKEN) + 1)] in ctx.sounds or ref[:-(len(TOKEN) + 1)] in ctx.sound_requests:
                    continue
            bad.append(f"{t16} {name}: {ref}")
    return bad


def _sync_animlayer_names(ctx: Ctx) -> set[str]:
    """The animation layer's sync decls the generator's decls name (the sync model and the sync web,
    doomforge.eternal.rules.sync.web): their Eternal names under the mod's prefix, without the type folder."""
    from mounts.doom_eternal.eternal.rules.sync.entity import bare
    from mounts.sdk.core.decl.decltext import unquote

    sync = getattr(ctx, "sync", None) or {}
    out = set()
    for (t16, name), decl in ctx.out.items():
        if t16 == "entityDef" and sync.get("entity") == f"mods/{TOKEN}/" + name:
            for key in ("renderModelInfo", "animWeb"):
                node = decl.root.find("edit", key, "model") if key == "renderModelInfo" else decl.root.find("edit", key)
                if node is not None and node.value:
                    out.add(unquote(node.value)[len(f"mods/{TOKEN}/"):].lower())
    return out


def _write_table(out: Path, ctx: Ctx) -> None:
    cols = ["decl", "type", "key", "value", "eternal_decl", "eternal_key", "eternal_value", "rule"]
    with open(out / "conversion-table.tsv", "w", encoding="utf-8", newline="") as handle:
        w = csv.writer(handle, delimiter="\t", lineterminator="\n")
        w.writerow(cols)
        for row in ctx.table:
            w.writerow(["" if row[c] is None else row[c] for c in cols])
    (out / "conversion-table.json").write_text(json.dumps(ctx.table, indent=1), encoding="utf-8")


def _report(ctx: Ctx, out: Path, files: int, native_seeker: bool, native_helix: bool, inventory: Path,
            src: EternalDecls, recipe: dict) -> dict:
    counts = collections.Counter(t for (t, _n) in ctx.out)
    reasons = collections.Counter(d["reason"] for d in ctx.dropped)
    return {
        "schema": REPORT_SCHEMA,
        "inventory": str(inventory),
        "eternal_install": src.install.get("executable_sha256"),
        "out": str(out),
        "contrib": str(out / "contrib"),
        "files": files,
        "counts": dict(sorted(counts.items())),
        "decls": [{"type": t, "name": f"mods/{TOKEN}/{n}", "eternal": d.eternal, "purpose": d.purpose}
                  for (t, n), d in sorted(ctx.out.items())],
        "table_rows": len(ctx.table),
        "not_expressible": {"by_reason": dict(reasons.most_common()), "rows": ctx.dropped},
        "closest_constructions": ctx.notes,
        "stock_names": sorted(f"{t} {n}" for t, n in ctx.stock_refs),
        "options": {"native_seeker": native_seeker, "native_helix": native_helix},
        "brain_names": brain_names(ctx, recipe),
    }


MONSTER_TYPE_DECISION = {
    "monsterType": "AI_MONSTER_GENERIC (value 1)",
    "summary": ("2016's aiMonsterType_t is a bit mask (GENERIC 1, BARON 0x10000, ...). idAI2 reads it from its "
                "behaviour decl (+0xC120 -> +0x120; 1 when it has none) at 144 code sites in 116 functions on each "
                "renderer. No hard-coded test matches bit 0; four functions test the Baron bit (projectile loops "
                "and a think/damage step for 0x250004, an early-out for 0x1A338, the 'nearest heavy ally' search "
                "for 0x400|0x800|0x10000|0x40000). Under GENERIC none of them, and no decl row naming a specific "
                "demon (FSM transitions, damage mitigation, bullet penetration, stun, chainsaw cost, arcade "
                "score, threat mappings, firing-solution filters), reaches the demon; rows naming GENERIC "
                "(default chainsaw cost, catch-all FSM lists) apply as to any unlisted demon."),
    "evidence": ".local/shared-ghidra/ty10-*.json; work/TY10/out/monstertype-sites-{vk,gl}.json, monster-type-decls.json",
}


def remaining_references(ctx: Ctx) -> list[dict]:
    """Every installed-game name the demon's decls still use, with its reason."""

    reasons = dict(build.STOCK)
    reasons.update({("material", m): "engine light falloff projection; 2016 lights sample only the light atlas "
                                     "(lightatlas typed resources), which a mod folder cannot extend without the "
                                     "salt in the path" for m in fxbuild.LIGHTS.values()})
    from mounts.doom_eternal.eternal.rules.chassis import threat

    for n in threat.counterpart_decls():
        reasons[("damage", n)] = "the player's weapon damage decl, named as the key of the demon's own "                                      "per-weapon damage scale (identifies the attacker, draws nothing)"
    reasons[("snapEditorEntityDef", "demons/demon_base")] = "generic Toybox demon row base"
    reasons[("entityDamage", "zion/ai/default")] = "generic AI damage groups and headshot scalars"
    reasons[("aiThreatManagement", "threat/default")] = "generic pain-threshold defaults"
    for key in getattr(ctx, "burn_away_refs", ()):
        reasons.setdefault(key, fx_burnaway.STOCK_REASON)
    return [{"type": t, "name": n, "reason": reasons.get((t, n), "")} for t, n in sorted(ctx.stock_refs)]


def brain_names(ctx: Ctx, recipe: dict) -> dict:
    """The names the brain uses, for the report: the chassis names, then the recipe's ``brain_names`` (the demon's
    own attack map: which decl each attack fires, its tags and clip nodes; every name written with the salt token)."""
    from mounts.sdk.core.decl.decltext import unquote

    p = f"mods/{TOKEN}/"
    N = ctx.names
    salted = {k: _salted(v, p) for k, v in recipe.get("brain_names", {}).items()}
    return {
        "entity": p + N.entity,
        "inventory_index": {str(i): p + n for i, n in enumerate(N.inventory)},
        **{k: v for k, v in salted.items() if k not in ("anim_nodes",)},
        "explosion": p + N.explosion if N.explosion else None,
        "anim_nodes": {**salted.get("anim_nodes", {}), "web": p + N.animweb},
        "layer_config": unquote(ctx.out[("aiBehavior", N.host_behavior)].root.scalar("edit", "aiFSMManagerDeclLayersConfig")),
        "pain_reaction_exclusion": ("Eternal's damage-state graph gates entering a pain node on the time since "
                                    "another pain (TimeSincePain); the 2016 threat table re-arms each reaction on "
                                    "its own timer only, so the brain reads the gates from the graph and blocks "
                                    "each gated reaction after the pain it names (enemy_brain B.pain_gates; "
                                    "thresholds: aiThreatManagement " + p + N.threat + ")"),
        "seeker_and_helix": "script by default (--seeker script, --helix script): the brain runs the seeker wave "
                            "and steers every rocket (TY4b sections 2 to 4)",
    }


def _salted(value, p: str):
    """A recipe's brain_names value with ``mods/{{salt}}/`` before every decl name it holds (``decl:`` rows)."""
    if isinstance(value, dict):
        return {k: _salted(v, p) for k, v in value.items()}
    if isinstance(value, str) and value.startswith("decl:"):
        return p + value[len("decl:"):]
    return value


def main(argv: list[str] | None = None, *, board_layout: dict | None = None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.rules.chassis.decls", description=__doc__.split("\n\n")[0])
    ap.add_argument("--recipe", type=Path, required=True, help="the demon's emit recipe (doomforge/demons/<demon>/emit.json)")
    ap.add_argument("--out", type=output_arg, help="default .local/doomforge/cache/<demon>/<demon>_decls")
    ap.add_argument("--inventory", type=Path, help="default the recipe's inventory")
    ap.add_argument("--doom", type=Path, help="the DOOM 2016 install (default: $DOOM_INSTALL)")
    ap.add_argument("--sounds", type=Path, help="TY7's sound event table (default: the demon's template)")
    ap.add_argument("--salt", help="write this salt instead of the {{salt}} token (for an emitter without detoken)")
    ap.add_argument("--snapmap-number", type=int, help="the number the demon's SnapMap rows name it by in its mod "
                    "(the emitter gives a pack's members their own; default the first)")
    ap.add_argument("--seeker", choices=("script", "native"), default="script",
                    help="script: the brain runs the seeker wave (default); native: the clips' telegraph launches "
                         "2016's wave 'seeker', which cannot steer")
    ap.add_argument("--helix", choices=("script", "native"), default="script",
                    help="script: the brain steers rockets (TY4b); native: 2016's rocketHelixes")
    args = ap.parse_args(argv)
    try:
        generate(args.out, inventory=args.inventory, doom_root=args.doom, sounds=args.sounds, recipe=args.recipe,
                 salt=args.salt, native_seeker=args.seeker == "native", native_helix=args.helix == "native",
                 snapmap_number=args.snapmap_number, board_layout=board_layout)
    except (DeclsError, FileNotFoundError, KeyError, ValueError) as exc:
        print(f"decls failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
