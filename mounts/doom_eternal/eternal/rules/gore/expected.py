"""The expected wound table of a ported demon, built from Eternal's own data by rule.

Every Eternal wound of the demon's gore container becomes one row: the gore wound hit group it is tested on (each
sphere's joint, Eternal offset and radius in metres, and the same sphere in the demon's bind pose model space in 2016
units, the space 2016's wound test takes a hit back to), the threshold (``damageRange.minRange``: cumulative damage
inside those spheres), the gore types that may open it, whether it opens on the living demon
(``WOUND_FLAGS_ALLOW_WHEN_ALIVE`` written; an Eternal wound that writes no flags has the class default, which does
not), the mesh kits it shows
(``meshKits``) and hides (``disableMeskKits``), the surfaces its baked skin cut removes (``woundMasks`` materials),
the destructibles it throws and from which tag, its sound, the pain request and AI context flags it raises and the
wounds it excludes.  The emitter adds the port's side (the 2016 gorewounds decl and the meshes the converted model
hides for it) and writes the table beside the mod folder as ``<folder>.gore-expected.json``; the entity inspector's gore section
reads it beside the live trace (``daemon.inspector.sections.gore.trace``).

Nothing here is specific to one demon: the container, the md6Def and the skeleton come from the caller.
"""

from __future__ import annotations

import re

import numpy as np

from mounts.sdk.doom2016.units import UNITS_PER_METRE

from mounts.doom_eternal.eternal.read.gore import items, strings
from mounts.doom_eternal.eternal.rules.gore.graph import wound_key
from mounts.sdk.core.decl.decltext import Node, unquote

SCHEMA = "doomforge.gore.expected.v1"
ALIVE = "WOUND_FLAGS_ALLOW_WHEN_ALIVE"
# The radius Eternal's sphere test uses is (radius + 0.05) x the caller's scale (Eternal FUN_140c52880); 2016 adds
# g_goreJointRadius (5 units by default) to a wound clipping sphere's radius (VK 0x1408FC8E0).
ETERNAL_RADIUS_PAD_M = 0.05
GORE_JOINT_RADIUS = 5.0


def hit_spheres(md6def_text: str) -> dict[str, list[dict]]:
    """goreWoundHitGroup -> [{joint, offset (m), radius (m)}] of an Eternal md6Def."""
    out: dict[str, list[dict]] = {}
    for m in re.finditer(r'goreWoundHitGroup\s+"([^"]+)"\s*\{(.*?)\n\t\t\}', md6def_text, re.S):
        rows = []
        for s in re.finditer(r'(\w+)\s*\{\s*offset\s*\(\s*([-\d.e]+)\s+([-\d.e]+)\s+([-\d.e]+)\s*\)\s*radius\s+([-\d.e]+)',
                             m.group(2)):
            rows.append({"joint": s.group(1), "offset_m": [float(s.group(i)) for i in (2, 3, 4)],
                         "radius_m": float(s.group(5))})
        out[m.group(1)] = rows
    return out


def hit_test_spheres(md6def_text: str) -> dict[str, list[dict]]:
    """hitTestGroup -> [{joint, offset (m), radius (m)}] of an Eternal md6Def: the shapes a shot meets."""
    out: dict[str, list[dict]] = {}
    for m in re.finditer(r'hitTestGroup\s+"([^"]+)"\s*\{(.*?)\n\t\t\}', md6def_text, re.S):
        out[m.group(1)] = [{"joint": s.group(1), "offset_m": [float(s.group(i)) for i in (2, 3, 4)],
                            "radius_m": float(s.group(5))}
                           for s in re.finditer(r'(\w+)\s*\{\s*offset\s*\(\s*([-\d.e]+)\s+([-\d.e]+)\s+([-\d.e]+)\s*\)'
                                                r'\s*radius\s+([-\d.e]+)', m.group(2))]
    return out


def struck_joints(wound_spheres: list[dict], shapes: list[dict]) -> list[str]:
    """The joints whose hit-test shapes overlap a wound's spheres (both in the bind pose, 2016 units: ``centre`` and
    ``radius``): a shot that lands inside the wound's spheres meets one of these shapes first, so 2016 resolves it to one
    of these joints."""
    out = []
    for sh in shapes:
        for w in wound_spheres:
            if np.linalg.norm(np.array(sh["centre"]) - np.array(w["centre"])) < sh["radius"] + w["radius"]:
                if sh["joint"] not in out:
                    out.append(sh["joint"])
                break
    return out


def bind_sphere(sphere: dict, bind: dict) -> dict:
    """One Eternal hit sphere in the bind pose model space (2016 units): the joint's inverse bind (x_joint = R x_model
    + t, metres) taken back to the model, the offset in the joint's frame; the radius as 2016's test applies it
    (the wound sphere's ``w`` + g_goreJointRadius = Eternal's radius + 0.05 m)."""
    R, t = bind[sphere["joint"].lower()]
    centre = R.T @ (np.array(sphere["offset_m"]) - t)
    r = (sphere["radius_m"] + ETERNAL_RADIUS_PAD_M) * UNITS_PER_METRE
    return {"centre": [round(float(x) * UNITS_PER_METRE, 4) for x in centre], "radius": round(r, 4),
            "w": round(max(r - GORE_JOINT_RADIUS, 0.0), 4)}


def _scalar(e: Node, *path) -> str:
    return unquote(e.scalar(*path) or "") if e is not None else ""


def row(leaf: str, index: int, tree: Node, spheres: dict, bind: dict | None) -> dict:
    e = tree.find("edit")
    dr = e.find("damageRequirements") if e is not None else None
    hit = _scalar(dr, "woundHitGroup") if dr is not None else ""
    need = None
    if dr is not None and dr.find("damageRange") is not None and dr.scalar("damageRange", "minRange") is not None:
        need = float(dr.scalar("damageRange", "minRange"))
    flags = _scalar(e, "woundFlags").split()
    out = {
        "wound": leaf, "index": index, "hit_group": hit or None,
        "spheres": [dict(s, **(bind_sphere(s, bind) if bind else {})) for s in spheres.get(hit, [])],
        "threshold": need, "types": _scalar(e, "woundType").split(), "flags": flags,
        "alive": ALIVE in flags,
        "shows": strings(e.find("visuals", "meshKits")) if e is not None else [],
        "hides": strings(e.find("visuals", "disableMeskKits")) if e is not None else [],
        "skin_cut": sorted({unquote(m.scalar("baseMaterial") or "").rsplit("/", 1)[-1]
                            for m in items(e.find("woundMasks"))} - {""}) if e is not None else [],
        "pieces": [{"decl": _scalar(d, "decl"), "tag": _scalar(d, "fxTagName")} for d in items(e.find("destructibles"))]
        if e is not None else [],
        "sound": _scalar(e, "effects", "soundEvent") or None,
        "pain": _scalar(e, "requestedPainType") or None,
        "context": _scalar(e, "contextFlagsToSet").split(),
        "excludes": [wound_key(x) for x in strings(e.find("excludeWounds"))] if e is not None else [],
        "weapon": _scalar(dr, "requiredWeaponType") or None if dr is not None else None,
    }
    return out


def table(demon: str, container_name: str, container: Node, wound_trees: dict[str, Node], md6def_text: str,
          bind: dict | None, joints: list[str] | None = None) -> dict:
    """The expected table of one gore container (``wound_trees``: leaf -> Eternal gorewounds decl tree)."""
    spheres = hit_spheres(md6def_text)
    rows = []
    for i, name in enumerate(strings(container.find("edit", "wounds"))):
        leaf = wound_key(name)
        if leaf not in wound_trees:
            continue
        r = row(leaf, i, wound_trees[leaf], spheres, bind)
        rows.append(r)
    return {"schema": SCHEMA, "demon": demon, "container": container_name, "joints": list(joints or []),
            "living": [r["wound"] for r in rows if r["alive"]], "wounds": rows}


def event_rows(graph: str, events, named: dict, wound_dir: str) -> list[dict]:
    """The table's ``event_wounds`` rows (a key beside ``wounds``; the rows of ``wounds`` keep their form): each wound
    a clip opens by name (doomforge.eternal.rules.gore.graph.event_wounds), on which graph (the 2016 goreGraph,
    relative to the mod: the demon's own, or the graph of a body a kill plays in its place), its 2016 decl, and the
    Eternal clips and frames whose ``ae_goreEnableByName`` opens it. ``opened_by`` is ``event``: a hit never opens it
    (the decl writes WOUND_FLAGS_NON_DAMAGE_TRIGGERED), so the gore trace reads a hit test of it as wrong."""
    return [{"wound": leaf, "graph": graph, "decl": wound_dir + leaf, "opened_by": "event",
             "events": list(named.get(leaf, []))} for leaf in events]


__all__ = ["SCHEMA", "hit_spheres", "hit_test_spheres", "struck_joints", "bind_sphere", "event_rows", "row", "table"]
