"""Eternal destructibles -> DOOM 2016 breakables (a demon's flying pieces).

2016 throws gore pieces as an ``idBreakable`` entity (entityDef class
``idBreakable``, ``renderModelInfo.model = "<breakable decl>.break"``) whose
``breakable`` decl names a discreteAnimation model cooked as
``generated/discreteanimation/<model>.dmodel`` (codec
:mod:`doomforge.doom2016.model.dmodel`).  A gore wound spawns it from
``spawning.spawnBreakables`` (``fxTagJoint``, ``entityDef``) and a full-body
gib from ``fullBodyGib.spawnBreakables``.  idGoreComponent::CreateBreakables
(VK 0x1408fa1b0) places the entity at the tag joint's current position with
the owner's axis (VK 0x1407a2000), so a piece's model is written in the
owner's model axes relative to the tag.

Per Eternal model this module writes one ``.dmodel``: each piece its own
joint (vertices carry the piece index), its render mesh rotated from the tag
frame into model axes (units), its collision hull computed from Eternal's
own collision mesh for the piece (the convex polytope within the engine's
32 vertices / 32 edges / 16 polygons / 16 edges a polygon), the hull's mass
centre as the piece transform, its material the demon's own lit material for
the same images.  Per Eternal destructible decl one ``breakable`` decl
(pieces, physics, the explosion that throws them, trails and decals for flesh)
and one ``entityDef``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

from mounts.sdk.doom2016.model import dmodel as D
from mounts.sdk.doom2016.model.fragments import build_dmodel as fragment_model
from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX, OutDecl, block, kv, q
from mounts.sdk.core.decl.decltext import Node, fmt, unquote

from mounts.doom_eternal.eternal.rules.gore.destructibles import ETERNAL_GRAVITY_MPS2, ETERNAL_MAX_ANGULAR, ETERNAL_MAX_LINEAR_MPS, decl_motion, destructible_spec, md6def_tags, parse_da2, skeleton_bind, tag_frame
from mounts.doom_eternal.eternal.read.gore import items
from mounts.sdk.doom2016.units import UNITS_PER_METRE

REPO = Path(__file__).resolve().parents[5]

# Eternal destructible material -> the demon's lit material with the same images: the recipe's
# ``gore.destructible_materials`` when it writes one (material2 decls: each *_destructable names the same four images as
# the body part; meat gibs may have their own images, ``gore.meat``: their material and the board material they draw
# with while the board carries no square for them), else read from the materials themselves (same_images).


def out_dir(demon: str) -> str:
    """The folder of the demon's breakable decls and entityDefs."""
    return f"breakable/{demon}/"
COLLISION = {"metal": "textures/common/collision/collision_metal",
             "flesh": "textures/common/collision/collision_flesh"}
# Trails, bounces and decals come from each piece's own Eternal impact table (impacteffect/breakables/
# gore_default, gore_metal, gore_metal_m: particleImpact -> the trail's particleBounce; decalMaterial and
# decalSize -> the decal block); Eternal destructibles name no trail particle, so no particleTrail. The
# explosion's fx is the destructible's own fxDecl (fxbuild.convert_fx, FX_DESTRUCT_START -> FX_NONE).
#
# How the pieces fly (G6). Eternal SETS each piece's velocity when the destructible is activated
# (idDestructibleMechanic_Generic::OnActivation 0x140AF8020): its preset (angel wings, spherical, ...) at a speed drawn
# from [minForce, maxForce] m/s plus the decl's force (linearDirection in the owner's axes at linearSpeed), capped at
# Destructible_MaxLinearVelocity 30 m/s; a decl flagged DESTRUCT_FLAG_IGNORE_EXTERNAL_FORCE takes nothing from the hit.
# 2016 throws a breakable's pieces by explosion records, impulse / ((d + 1) x falloff) radial from each record onto
# every piece's momentum: the decl's own and one the wound's CreateBreakables queues at the breakable's origin from the
# hit (rifle: impulse 500, falloff 0.003), and its break moves every piece up to 20 units an axis (VK 0x141758780).
# The records gave the first ported demon's chunks 1,600 to 4,900 units/s (R1) where Eternal's give 450 to 600. No decl value
# reaches the hit's record, so Eternal's law is the product's destructible() (the brain names each breakable with the
# spec destructible_spec writes): the decl's explosion keeps its fx and position and throws nothing (impulse 0,
# angular 0), and the pieces' caps and gravity are Eternal's.
IMPULSE_PER_FORCE = 0.0
ANGULAR_PER_SPEED = 0.0


def vt_has(material: str, board: dict | None) -> bool:
    """Whether the demon's board layout (doomforge/demons/<demon>/board.json) carries ``material``."""
    return any(m.get("material", "").lower() == material.lower() for m in (board or {}).get("materials", []))


def same_images(eternal: str, board: dict | None) -> str | None:
    """The board material whose Eternal material gives the same base colour image as ``eternal`` (both resolved
    through their inherit chains: doomforge.eternal.rules.board.slots), None when none does or a decl does not read.
    Keyed on the materials' own images: a piece drawn with a body part's images is that part on the board. Checked
    on 2 demons (the first's recipe map gives the same answer for its five *_destructable materials). Grade: read."""
    from mounts.doom_eternal.eternal.rules.board import multilayer as ML, slots as BS
    from mounts.doom_eternal.eternal.source import source

    decls = _SAME.get("decls")
    if decls is None:
        decls = _SAME["decls"] = ML.Decls(source("doom-eternal").read_decl)

    def albedo(name: str) -> str | None:
        try:
            path = BS.slot_image(ML.Material(decls, name), "albedo")
        except Exception:        # noqa: BLE001 - a material the install does not hold has no image to compare
            return None
        return path.lower().replace("\\", "/") if path else None

    want = albedo(eternal)
    if want is None:
        return None
    return next((m["material"] for m in (board or {}).get("materials", []) if albedo(m["material"]) == want), None)


_SAME: dict = {}


def lit_material(eternal: str, board: dict | None, gore: dict) -> tuple[str, str | None]:
    """(the demon's material, note) for an Eternal destructible material: the
    material itself when the demon's board carries it (the gib pieces'
    wound-program copies, the meat chunks), else the body part with the same
    images (``gore``: the recipe's gore section; else same_images). A piece whose images no board material carries
    draws with the demon's first wound material (its own flesh images), with the note saying so (a degrade)."""
    if vt_has(eternal, board):
        return eternal, None
    m = gore.get("destructible_materials", {}).get(eternal) or same_images(eternal, board)
    if m is None:
        wound = next((r["material"] for r in (board or {}).get("materials", []) if r.get("kind") == "wound"), None)
        if wound is None:
            raise ValueError(f"no board material for destructible material {eternal} and no wound material to draw "
                             "it with (the recipe's gore.destructible_materials)")
        return wound, (f"the destructible material {eternal} has images no board material carries: its pieces draw "
                       f"with {wound.rsplit('/', 1)[-1]} (the demon's flesh)")
    meat = gore.get("meat") or {}
    if m == meat.get("material") and not vt_has(m, board):
        return meat["fallback"], (f"the meat gib images ({m.rsplit('/', 1)[-1]}) have no square on the demon's lit "
                                  "page layout (its board.json): meat pieces draw with its wound material "
                                  "(skinvmtrwounds, its own flesh images) until the layout carries them")
    return m, None


def _piece_motions(names, motions, source, model, notes, exported=None, *, aliases=None):
    """Resolve numbered fragments, including a recipe-bound whole to split export."""
    if aliases:
        # A mixed export can retain old numbered overrides alongside the
        # real piece names, even with different FX for the same fragment.
        # Require exact recipe bindings for the entire stale prefix. An
        # actual named piece always wins over its old alias.
        if exported or set(aliases) != set(motions) - names or len(set(aliases.values())) != len(aliases):
            raise ValueError(f"{source}: incomplete piece aliases for {model}")
        out = {name: value for name, value in motions.items() if name in names}
        for name, target in aliases.items():
            prefix, _, n = name.rpartition("_")
            alternate = {"mesh": "geo", "geo": "mesh"}.get(prefix)
            if target not in names or not alternate or not n.isdigit() or target != f"{alternate}_{n}":
                raise ValueError(f"{source}: piece {name} cannot bind {target} on {model}")
            if target in motions:
                notes.append(f"{source}: explicit piece {target} supersedes {name} on {model}")
            else:
                notes.append(f"{source}: piece {name} exported as {target} on {model}")
                out[target] = motions[name]
        return out
    if exported:
        # Some split meshes retain their original whole-body indices, where
        # their impulse declarations use the sibling's local indices. Only
        # accept a complete one-to-one piece map from this exact model.
        if (set(exported.values()) != names or len(exported) != len(names)
                or set(motions) - exported.keys()
                or any(k in names and k != v for k, v in exported.items())):
            raise ValueError(f"{source}: invalid discrete piece map for {model}")
        for key in sorted(motions):
            notes.append(f"{source}: piece {key} exported as {exported[key]} on {model}")
        return {exported[k]: v for k, v in motions.items()}
    unknown = set(motions) - names
    if not unknown:
        return motions
    out = dict(motions)
    for name in sorted(unknown):
        # A split model can retain an unsuffixed impulse beside an override
        # for one real fragment. Unlisted fragments keep the global motion.
        fragments = {n for n in names if n.startswith(name + "_") and n[len(name) + 1:].isdigit()}
        if len(fragments) > 1 and fragments.intersection(motions):
            notes.append(f"{source}: {name} absent from {model}, only numbered pieces exist: {sorted(fragments)}")
            del out[name]
            continue
        # Some models export every mesh_N as geo_N. Preserve the authored
        # index only for an unambiguous whole-set prefix change.
        prefix, _, number = name.rpartition("_")
        target = {"mesh": "geo", "geo": "mesh"}.get(prefix)
        alias = f"{target}_{number}"
        if (target and number.isdigit() and alias in names and alias not in motions
                and all(n.startswith(target + "_") and n[len(target)+1:].isdigit() for n in names)
                and all(n.startswith(prefix + "_") and n[len(prefix)+1:].isdigit() for n in motions)):
            notes.append(f"{source}: piece {name} exported as {alias} on {model}")
            out[alias] = out.pop(name)
            continue
        raise ValueError(f"{source}: pieces {sorted(unknown)} not in {model}")
    return out


def build_dmodel(pieces, A: np.ndarray, *, salt: str, metal: set[str], board: dict | None = None,
                 gore: dict | None = None) -> tuple[D.DModel, dict]:
    materials = {p.material: f"mods/{salt}/{lit_material(p.material, board, gore or {})[0]}" for p in pieces}
    collision = {p.name: COLLISION["metal" if p.name in metal else "flesh"] for p in pieces}
    return fragment_model(pieces, A, materials, collision, collision_source="eternal collision mesh")


def simulation_s(removal_ms: float) -> float:
    """The breakable's ``maxSimulationTime``: its pieces move this long after the break, then stop (2016's breakable
    think, VK 13954591 FUN_14079efa0: broken + decl +0x94 x 1000 ms, idBreakableSettings.maxSimulationTime), at least
    3 s and past Eternal's removal."""
    return max(3.0, removal_ms / 1000.0 + 1.0)


def fade_delay_s(removal_ms: float) -> float:
    """The breakable's ``fadeDelay``: 2016 starts the fade fadeDelay after the break (VK FUN_14079e840: broken +
    fadeDelay x 1000 ms); Eternal removes the pieces ``removalTime`` after they go inactive ("How long after being
    inactive, do we remove", idDestructible's reflection), so the fade starts that long after 2016's pieces stop
    (:func:`simulation_s`). Grade: read in both; that 2016's stop is where Eternal's pieces go inactive, inferred (R-ST1:
    Eternal's 500 ms gun had faded 0.5 s after the break, mid-flight)."""
    return simulation_s(removal_ms) + removal_ms / 1000.0


def _explosion(m: D.DModel, motions, glob: dict, fx: str | None) -> Node:
    coms = np.array([[x[3], x[7], x[11]] for x in m.transforms])
    c = coms.mean(axis=0)
    spread = float(max(np.max(np.linalg.norm(coms - c, axis=1)), 8.0))
    up = np.array([0.0, 0.0, 1.0])
    pos = c - up * max(spread, 8.0)
    radius = float(np.max(np.linalg.norm(coms - pos, axis=1))) * 2.0
    maxf = max([mo.max_force for mo in motions.values()] + [glob["max"]])
    ang = max([mo.angular_speed for mo in motions.values()] + [glob["aspeed"]])
    rows = [kv("position", " ".join(fmt(round(float(x), 3)) for x in pos)), kv("radius", fmt(round(radius, 3))),
            kv("impulse", fmt(round(maxf * IMPULSE_PER_FORCE, 3))), kv("falloff", "0.0001"),
            kv("angular", fmt(round(ang * ANGULAR_PER_SPEED, 3))), kv("duration", "10")]
    if fx:
        rows.insert(0, kv("fx", fx))
    return block("explosion", *rows, eq=False)


def breakable_text(model_name: str, pieces, m: D.DModel, motions, glob, *, fx: str | None,
                   trails: list, decals: list, metal_only: bool) -> str:
    """The 2016 breakable decl (the shipped text grammar, as idDeclBreakable parses it: VK 0x1419a35a0).
    ``trails``: [(particleBounce reference, piece indexes)]; ``decals``: [(decal references, size in
    units, piece indexes)] -- one entry per Eternal impact table the pieces name."""
    n = len(pieces)
    L = ["{", f"\tmodel\t\t\t\t\t\t{model_name}", "\tpieceNames {"]
    L += [f'\t\t{i + 1} "{p.name}"' for i, p in enumerate(pieces)]
    L += ["\t}", "\tuseablePieces {\t" + "\t".join("1 " for _ in range(n)) + "}"]
    L += ["\tlinearFriction\t\t\t0.600000", "\tangularFriction\t\t\t0.600000", "\tcontactFriction\t\t\t0.500000",
          "\tlinearFrictionWater\t\t1.000000", "\tangularFrictionWater\t\t1.000000",
          f"\tbouncyness\t\t\t\t{'0.300000' if metal_only else '0.100000'}",
          # Eternal's physics gravity (g_gravity 20.3073 m/s/s; 2016's stock breakables write 750 units/s/s)
          f"\tgravity\t\t\t\t\t0.000000 0.000000 {-ETERNAL_GRAVITY_MPS2 * UNITS_PER_METRE:.6f}",
          "\tworldCollisionOnly\t\ttrue",
          f"\tmaxSimulationTime\t\t\t{fmt(simulation_s(glob['removal_ms']))}",
          # Eternal's Destructible_MaxLinearVelocity (30 m/s) and Destructible_MaxAngularVelocity (31.42 rad/s); 2016's
          # breakable defaults are 5,000 units/s and 4 pi
          f"\tmaxLinearVelocity\t\t{ETERNAL_MAX_LINEAR_MPS * UNITS_PER_METRE:.6f}",
          f"\tmaxAngularVelocity\t\t{ETERNAL_MAX_ANGULAR:.6f}"]
    ex = _explosion(m, motions, glob, fx)
    L.append("\texplosion {")
    L += [f"\t\t{c.key}\t\t\t\t\t\t{c.value}" for c in ex.children]
    L.append("\t}")
    for bounce, group in trails:
        if not group or not bounce:
            continue
        L.append("\ttrail {")
        L.append(f"\t\tparticleBounce\t\t\t\t{bounce}")
        L += ["\t\tminTrailVelocity\t\t\t\t15.000000", "\t\tminBounceVelocity\t\t\t\t30.000000",
              "\t\ttrailSpacing\t\t\t\t\t35.000000", "\t\tduration\t\t\t\t\t\t5.000000",
              "\t\tpieces\t\t\t\t\t\t{ " + " ".join(str(i + 1) for i in group) + " }", "\t}"]
    for mats, size, group in decals:
        if not group or not mats:
            continue
        L += ["\tdecal {", f"\t\tmaxSizeX\t\t\t\t\t\t{size:.6f}", f"\t\tmaxSizeY\t\t\t\t\t\t{size:.6f}",
              "\t\tfadetime\t\t\t\t\t\t10.000000", "\t\tfadeInEndTime\t\t\t\t\t0.500000",
              "\t\tsplatterOnBounce\t\t\t\ttrue", "\t\tmaterials {"]
        L += [f"\t\t\t{d}" for d in mats]
        L += ["\t\t}", "\t\tpieces\t\t\t\t\t\t{ " + " ".join(str(i + 1) for i in group) + " }", "\t}"]
    L.append("}")
    return "\n".join(L) + "\n"


def size_wound_pools(out: dict) -> None:
    """One hit can open several wounds that share the same breakable entity."""
    demand = Counter()
    for (kind, _), decl in out.items():
        if kind != "gorewounds":
            continue
        rows = decl.root.find("edit", "spawning", "spawnBreakables")
        if rows:
            for row in items(rows):
                ref = unquote(row.scalar("entityDef") or "")
                if ref.startswith(PREFIX):
                    demand[ref[len(PREFIX):]] += 1
    for name, count in demand.items():
        decl = out.get(("entityDef", name))
        if decl and unquote(decl.root.scalar("class") or "") == "idBreakable":
            if count > int(decl.root.scalar("poolCount") or 0):
                decl.root.set("poolCount", str(count))


def entity_def(break_name: str, removal_ms: float, impact_sounds: str | None = None) -> Node:
    """``impact_sounds``: an impactSounds decl the pieces play when they bounce (idBreakable.impactSoundTable)."""
    ev = block("editorVars", kv("placeable", "false"), eq=False)
    edit = block("edit", block("renderModelInfo", kv("model", q(PREFIX + break_name + ".break")), kv("noShadows", "true")),
                 block("clipModelInfo", kv("type", q("CLIPMODEL_BOX"))),
                 kv("fadeTime", 1), kv("fadeDelay", fmt(fade_delay_s(removal_ms))))
    if impact_sounds:
        edit.children.append(kv("impactSoundTable", q(PREFIX + impact_sounds)))
    return Node("", children=[kv("class", q("idBreakable")), kv("poolCount", 3), ev, edit])


IMPACT_SOUNDS_DIR = "breakable/"      # impactSounds decls of the pieces' bounce sounds


def impact_sounds_text(ref: str, keys: list[str]) -> str:
    """A 2016 impactSounds decl that plays ``ref`` on every surface (the shipped decl's text form)."""
    body = "".join(f'\t\t{k} = "{ref}";\n' for k in keys)
    return "{\n\tedit = {\n" + body + "\t}\n}\n"


def model_path(eternal_model: str) -> str:
    return eternal_model + ".lwo"


def cooked_model_name(source: str, body: bytes) -> str:
    """One source can yield different materials and socket-local vertices per actor."""
    return f"{source}_{hashlib.sha256(body).hexdigest()[:12]}"


def dmodel_binary_path(eternal_model: str, salt: str) -> str:
    from mounts.sdk.doom2016.modfolder.names import cooked

    return cooked(f"generated/discreteanimation/mods/{salt}/{eternal_model}.dmodel")


class Breakables:
    """Every destructible of the demon: decls into ``ctx``, dmodels into ``binaries``. ``sig_md6def``: the
    signature death model's md6Def (rig ``gore``); the main rig is the demon's own md6Def."""

    def __init__(self, ctx, g, assets, salt: str | None, log=print, sig_md6def: str = ""):
        self.ctx, self.g, self.assets, self.salt, self.log = ctx, g, assets, salt, log
        self.binaries: dict[str, bytes] = {}
        self.pending: dict[str, bytes] = {}
        self.report: dict = {"models": {}, "decls": {}, "notes": []}
        self.board = getattr(ctx, "vt_layout", None)
        self.gore = (getattr(ctx, "recipe", None) or {}).get("gore", {})
        self.out_dir = out_dir(ctx.demon)
        # the gore rig only when the demon's full-body gib spawns a signature death model (graph.Reach.entity)
        rigs = {"main": "md6def/" + ctx.names.md6, **({"gore": sig_md6def} if sig_md6def else {})}
        self.tags = {k: md6def_tags(g.model_text(v)) for k, v in rigs.items()}
        self.bind = {k: skeleton_bind(g.body(g.skeleton_paths[g.md6def_skeleton(v)])) for k, v in rigs.items()}
        self._models: dict[tuple, tuple] = {}

    def _impact(self, table: str) -> dict:
        """An Eternal impact table's default effect as a 2016 breakable takes it:
        the bounce particle (this mod's own conversion of particleImpact), the
        decals (this mod's own, from decalMaterial) and their size (decalSize,
        metres -> units)."""
        cache = self.__dict__.setdefault("_impacts", {})
        if table in cache:
            return cache[table]
        out = {"bounce": None, "decals": [], "decal_size": 48.0, "sound": None}
        tree = None
        if table and self.ctx.src.has("impacteffect", table):
            tree = self.ctx.src.tree("impacteffect", table)
        elif table:
            text = self.ctx.effects.assets.decl_text("impacteffect", table)
            if text is not None:
                from mounts.sdk.core.decl.decltext import parse

                tree = parse(text)
        eff = tree.find("edit", "defaultEffect") if tree is not None else None
        if eff is not None:
            pi = eff.get("particleImpact")
            parts = [unquote(c.value) for c in (pi.children if pi is not None else []) if c.key.startswith("item[")]
            if parts:
                self.ctx.carry("particle", parts[0])
                out["bounce"] = PREFIX + parts[0]
            dm = eff.get("decalMaterial")
            names = [unquote(c.value) for c in (dm.children if dm is not None else []) if c.key.startswith("item[")]
            out["decals"] = [d for d in (self.ctx.effects.decal(n) for n in names) if d]
            snd = unquote(eff.scalar("sndImpact") or "")
            if snd:
                out["sound"] = snd
            size = eff.scalar("decalSize")
            if size is not None:
                out["decal_size"] = float(size) * UNITS_PER_METRE
        elif table:
            self.report["notes"].append(f"impact table {table} is in no Eternal archive: no trail or decal")
        cache[table] = out
        self.report.setdefault("impact_tables", {})[table] = dict(out)
        return out

    def _bounce_sounds(self, out_name: str, per_piece: list) -> str | None:
        """The impactSounds decl of a breakable's bounce: Eternal names a bounce sound per piece (its impact
        table's sndImpact: ``play_metal_gore_chunk_bounce`` for gore_metal); a 2016 breakable has one table for
        all its pieces (idBreakable.impactSoundTable).  The sound most of the pieces name is used; pieces whose
        table names none (gore_default) are then heard too, which the report notes."""
        named = [x for x in per_piece if x]
        if not named:
            return None
        snd = max(set(named), key=named.count).lower()
        ref = self.ctx.sound(snd)
        if ref is None:
            self.report["notes"].append(f"{out_name}: bounce sound {snd} is not carried")
            return None
        if len(named) != len(per_piece) or len(set(named)) > 1:
            self.report["notes"].append(f"{out_name}: {len(named)} of {len(per_piece)} pieces name a bounce sound; "
                                        f"2016 gives every piece {snd}")
        name = IMPACT_SOUNDS_DIR + snd
        raw = getattr(self.ctx, "raw_decls", None)
        if raw is None:
            raw = self.ctx.raw_decls = {}
        if ("impactSounds", name) not in raw:
            stock = self.ctx.stock.read(self.ctx.stock_ref("impactSounds", "ragdoll/gore_chunk")).decode("utf-8", "replace")
            import re

            raw[("impactSounds", name)] = impact_sounds_text(ref, re.findall(r"^\s*(\w+Sound)\s*=", stock, re.M))
        return name

    def _pieces(self, model: str):
        row = self.assets.discrete_model(model)
        if row is None:
            raise ValueError(f"the Eternal destructible model {model} is not in the archives")
        return parse_da2(self.assets.read(row["body"]), self.assets.read(row["streams"][0]["decoded"]))

    def convert(self, eternal_decl: str, tag: str, rig: str) -> list[dict]:
        """Convert ``destructible/<x>`` for a spawn at md6Def tag ``tag`` of ``rig``
        (``main``: the demon; ``gore``: the signature death model).  Returns the
        spawn rows: [{fxTagJoint, entityDef}], one per material of the model.

        A 2016 ``.dmodel`` draws ONE surface: all 111 installed ones have one, and a
        second surface binds the joint buffer at ``firstPiece`` x 48 bytes, which the
        Vulkan backend refuses unless it is a multiple of 256 (FatalError "UBO offset
        needs to be 256 byte aligned", VK 0x14189956d): the renderer stops.  A model
        whose pieces have several materials is therefore split into one breakable per
        material, all spawned from the same tag."""
        if not eternal_decl:
            # a wound's destructible row that names no decl (an empty row Eternal's data keeps): nothing to spawn
            self.report["notes"].append(f"a destructible row at tag {tag} names no decl: nothing spawned")
            return []
        leaf = eternal_decl.split("/", 1)[1]                 # <demon folder>/<x>
        out_name = self.out_dir + leaf.split("/", 1)[1]
        if ("entityDef", out_name) in self.ctx.out:
            return self.report["decls"][out_name]["spawns"]
        tree = self.g.decl("destructible", eternal_decl)
        chain = []
        cur = tree
        while cur is not None and unquote(cur.scalar("inherit")):
            parent = unquote(cur.scalar("inherit"))
            cur = self.g.decl("destructible", parent) if self.g.has_decl("destructible", parent) else None
            if cur is not None:
                chain.append(cur)
        model, motions, glob = decl_motion(tree, chain)
        t = self.tags[rig].get(tag.lower())
        if t is None:
            raise ValueError(f"{eternal_decl}: tag {tag} is not on the {rig} model")
        A, _o = tag_frame(t, self.bind[rig])
        # 2016 looks fxTagJoint up as a TAG of the owner's md6Def (`_info`), never a joint
        # (idGoreComponent::CreateBreakables VK 0x1408fa1b0: "Invalid Tag Joint"); the owner is the
        # entity whose wound spawns the pieces (rig "gore": the signature death model)
        spawn_tag = t["name"]
        all_pieces = self._pieces(model)
        names = {p.name for p in all_pieces}
        exported = self.gore.get("piece_exports", {}).get(model)
        aliases = self.gore.get("piece_aliases", {}).get(eternal_decl)
        motions = _piece_motions(names, motions, eternal_decl, model, self.report["notes"], exported,
                                 aliases=aliases)
        metal = {n for n in names if "metal" in (motions[n].impact_table if n in motions else glob["impact"] or "")}
        groups: dict[str, list] = {}
        for p in all_pieces:
            groups.setdefault(lit_material(p.material, self.board, self.gore)[0], []).append(p)
        # the material with the most pieces keeps the model's own name; the others are suffixed by their material
        ordered = sorted(groups.items(), key=lambda kv: -len(kv[1]))
        spawns = []
        for gi, (mat, gp) in enumerate(ordered):
            suffix = "" if gi == 0 else "_" + mat.rsplit("/", 1)[-1]
            spawns.append(self._one(eternal_decl, out_name + suffix, model + suffix, gp, A, rig, tag, spawn_tag,
                                    motions, glob, metal))
        self.report["decls"][out_name]["spawns"] = spawns
        return spawns

    def _one(self, eternal_decl, out_name, model, pieces, A, rig, tag, spawn_tag, motions, glob, metal) -> dict:
        """One single-surface breakable (a material's pieces of an Eternal destructible model)."""
        leaf = eternal_decl.split("/", 1)[1]
        pieces = [dataclasses.replace(p, index=i) for i, p in enumerate(pieces)]
        key = (model, rig, tag.lower())
        if key not in self._models:
            m, rep = build_dmodel(pieces, A, salt=self.salt or "tokensal", metal=metal, board=self.board, gore=self.gore)
            if len(m.surfaces) != 1:
                raise ValueError(f"{model}: a 2016 dmodel draws one surface, this one has {len(m.surfaces)}")
            body = D.emit(m)
            if D.emit(D.parse(body)) != body:
                raise ValueError(f"{model}: the dmodel does not round-trip")
            model = cooked_model_name(model, body)
            path = dmodel_binary_path(model, self.salt or "tokensal")
            (self.binaries if self.salt else self.pending)[path] = body
            self._models[key] = (m, model)
            if not hasattr(self.ctx, "breakable_models"):
                self.ctx.breakable_models = []
            self.ctx.breakable_models.append({"model": model, "binary": path})
            notes = sorted({n for p in pieces for n in [lit_material(p.material, self.board, self.gore)[1]] if n})
            self.report["models"][model] = {"binary": path, "bytes": len(body), "tag": tag, "rig": rig,
                                            "pieces": len(pieces), "vertices": sum(len(s.verts) for s in m.surfaces),
                                            "triangles": sum(len(s.indices) for s in m.surfaces) // 3,
                                            "materials": sorted({lit_material(p.material, self.board, self.gore)[0] for p in pieces}),
                                            "notes": notes, **rep}
        m, model = self._models[key]
        fx = glob["fx"]
        fx_ref = None
        if fx:
            from mounts.doom_eternal.eternal.rules.effects.fxbuild import DESTRUCT_CONDITIONS, convert_fx

            # Eternal plays a destructible's fx on its render entity: its render parm items reach these pieces, so they
            # are converted for this material (fxbuild.adapt_renderparms; another material gets its own variant)
            fx_ref = convert_fx(self.ctx, fx, DESTRUCT_CONDITIONS, "breakable explosion (Eternal destructible fxDecl)",
                                receiver=pieces[0].material)
            if fx_ref is None:
                self.report["notes"].append(f"{out_name}: Eternal fx {fx} keeps no 2016 event; the explosion names no fx")
        order = [p.name for p in pieces]
        tables: dict[str, list[int]] = {}
        for i, n in enumerate(order):
            t = (motions[n].impact_table if n in motions else None) or glob["impact"] or ""
            tables.setdefault(t, []).append(i)
        trails, decals = [], []
        for t, group in sorted(tables.items()):
            imp = self._impact(t)
            trails.append((imp["bounce"], group))
            decals.append((imp["decals"], imp["decal_size"], group))
        text = breakable_text(PREFIX + model_path(model), pieces, m, motions, glob, fx=fx_ref, trails=trails,
                              decals=decals, metal_only=not any(d for d, _s, _g in decals))
        raw = getattr(self.ctx, "raw_decls", None)
        if raw is None:
            raw = self.ctx.raw_decls = {}
        raw[("breakable", out_name)] = text
        sounds = self._bounce_sounds(out_name, [self._impact(t)["sound"] for t, group in tables.items() for _ in group])
        self.ctx.add(OutDecl("entityDef", out_name, entity_def(out_name, glob["removal_ms"], sounds),
                             ["destructible/" + leaf], "breakable gore pieces"))
        spawn = {"fxTagJoint": spawn_tag, "entityDef": PREFIX + out_name}
        # what the product's destructible(def, spec) is told: Eternal's activation of these pieces, in this
        # breakable's piece order (the brain names it at bind, doomforge.scripting enemy_brain)
        self.report.setdefault("destructibles", {})[out_name] = destructible_spec([p.name for p in pieces], motions,
                                                                                  glob)
        self.report["decls"][out_name] = {"eternal": eternal_decl, "model": model, "tag": tag, "rig": rig,
                                          "spawn": spawn, "pieces": len(pieces),
                                          "eternal_forces": {"max_force": max([mo.max_force for mo in motions.values()]
                                                                              + [glob["max"]]),
                                                             "presets": sorted({mo.preset for mo in motions.values()}
                                                                               or {glob["preset"]})}}
        return spawn


__all__ = ["Breakables", "build_dmodel", "breakable_text", "entity_def", "lit_material", "dmodel_binary_path",
           "model_path", "out_dir"]
