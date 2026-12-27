"""Translate the Slayer's equipped-weapon mesh switches onto matching cast helpers."""

from collections import defaultdict
from functools import lru_cache
import math

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.sdk.doom2016.anim.decltree import block, leaf, q


def cast_switches(catalog, executions, by_clip, rate):
    @lru_cache(maxsize=None)
    def weapon(equipment):
        data = unquote(edit(catalog, "weapon", equipment).scalar("weaponData"))
        rules = edit(catalog, "weapondatachainspear", data).get("spearAdditiveActions")
        models = {unquote(n.value) for n in items(rules.get("validSpearModels"))}
        meshes = {}
        for row in items(rules.get("bladeMeshKitNames")):
            # The mounted weapon-data constructor supplies the omitted zero-valued row.
            kind, mesh = "BLADE_STAB_BASE", "blade_base_stab"
            if row:
                kind = unquote(row.scalar("bladeType", default=q(kind)))
                mesh = unquote(row.scalar("bladeMeshKitName", default=q(mesh)))
            meshes[kind] = mesh
        return models, meshes

    selections = defaultdict(dict)
    for ex in executions:
        for cast in ex["casts"]:
            for t in cast["tracks"]:
                if t["role"] != "INSTIGATOR":
                    continue
                rows = [r for r in by_clip[t["model"], t["clip"]]
                        if r["enabled"] and r["event"] == "ae_spear3pToggleBladeType"]
                if not rows:
                    continue
                valid, meshes = weapon(ex["equipment"])
                for r in rows:
                    r["mesh_targets"] = []
                for helper in cast["tracks"]:
                    if helper["role"] != "HELPER" or helper["model"] not in valid:
                        continue
                    model, clip = helper["model"], helper["clip"]
                    values = []
                    for r in rows:
                        requested = unquote(r["args"][0][1])
                        mesh = meshes[requested]
                        frame = r["frame"] * rate(clip) / rate(t["clip"])
                        values.append({"frame": frame, "mesh": mesh, "row": r["row"], "source_event": r["event_id"]})
                        r["mesh_targets"].append({"model": model, "clip": clip, "mesh": mesh, "frame": frame})
                    selection = {"family": sorted(set(meshes.values())), "events": values}
                    if selections[model].setdefault(clip, selection) != selection:
                        raise ValueError(f"Conflicting weapon mesh selections for shared sync clip {clip}")
    return selections


def surfaces(draws, visible, switches):
    family = {n for s in switches.values() for n in s["family"]}
    needed = {e["mesh"] for s in switches.values() for e in s["events"]}
    names = {d.name.split("$", 1)[0] for d in draws}
    if needed - names:
        raise ValueError(f"Execution selects missing draw(s): {sorted(needed - names)}")
    defaults = {d.name.split("$", 1)[0] for d in visible} & family
    variants = {n: [d.name for d in draws if d.name.split("$", 1)[0] == n] for n in sorted(needed | defaults)}
    present = {d.name for d in visible}
    extra = [d for d in draws if d.name not in present and d.name.split("$", 1)[0] in variants]
    return extra, {"draws": variants, "initially_hidden": [d.name for d in extra], "clips": switches}


def add_events(table, clip, frames, selection):
    if not selection:
        return
    draws = selection["draws"]
    row = 1 + max((int(e.value("row")) for e in table.all("event")), default=-1)
    for source in sorted(selection["clips"].get(clip, {}).get("events", ()), key=lambda r: (r["frame"], r["row"])):
        frame = min(frames-2, max(0, math.floor(source["frame"] + .5)))
        for mesh, names in draws.items():
            op = "ae_showMesh" if mesh == source["mesh"] else "ae_hideMesh"
            for name in names:
                table.children.append(block("event", q(op), children=[
                    leaf("frame", frame), leaf("row", row), leaf("locked", 0), leaf("string", q(name))]))
                row += 1
