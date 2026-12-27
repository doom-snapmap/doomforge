"""Effects: fx decls, particles, ribbons and impact tables, Eternal -> 2016.

fx.  The two games share the fx decl grammar (``editEvents`` with typed
events, conditions, tags and per-type parms); converted: times Eternal writes
in milliseconds (``duration``, ``fadeInTime``, ``fadeOutTime``,
``delayMin``/``delayMax`` -> 2016 ``delay {x y}``) to 2016's seconds, lengths
to units, ``FX_RIBBON_2`` + ``ribbon2Parms`` -> ``FX_RIBBON`` + ``ribbonParms``,
``soundParms.startSoundEvent``/``stopSoundEvent`` -> ``sound``/``stopSound``.
An event is kept when at least one of its start conditions is a condition
2016's own fx decls use (the rest can never fire in 2016: buffs, ice bomb,
flame belch, horde timers); its condition lists keep only 2016 conditions.

particles.  Eternal ships two stage systems.  Legacy stages share 2016's
grammar (bounds, systemProperties, distribution, direction, speed, gravity,
offset, colorAttributes, size, ...): Eternal's editor fields (instances,
rendering, editCalcType, staticData) go, ``editCalcType`` becomes
2016's ``calcType`` where it names a parametric curve.  Curve tables: a parm
of calcType PARTICLE_CALC_CURVE_GENERIC is ``val0 x table(t) + val1`` in both
games, and with no table at its ``tableIdx`` both give ``val1`` alone.  Eternal
lists a stage's tables in the stage (``tableDecls``, ``tableIdx`` local to the
stage), 2016 once in the decl (``edit.tableDecls``): each table is written as
this mod's own 2016 table decl (``table_text``), the stage lists are gathered
into the decl's list and every ``tableIdx`` is renumbered.  Spatial values are
metres -> units, colours ``color.initialColor`` -> ``baseColor[0..3]`` and
``fadeColor r g b a`` -> ``x y z w``.  "NEW" stages (Eternal's later particle
system, no 2016 form) are rebuilt as a legacy stage, block by block
(``_rebuild_new``).  Carried exactly: material, life, count, cycles, the
flipbook (``texAnimationNEW`` has the legacy block's own fields; without it a
sprite draws its whole sheet), the texture flips, the soft particle scale, a
fade in/out modifier's fractions, and a ramp or a curve over the particle's
life on size, opacity or overbright: Eternal's modifiers are factors on the
base value (ramp = initial .. final, curve = table(t) + offset; 0x141961ae0,
0x141961980), which 2016's parm computes as PARTICLE_CALC_PARAMETRIC_EVAL
(val0 .. val1) and PARTICLE_CALC_CURVE_GENERIC (val0 x table(t) + val1) with
the curve's own table.  Carried by a stated approximation: a curve whose
table is not in the source or that runs on the cycle's age (as fade
fractions or end values), the colour
gradient as its first and last colour, a variance as the range
base x (1 - variance) .. base x (1 + variance) per particle, an initial
rotation range, a GPU spawn distribution as the CPU shape of the same name, a
velocity cone as 2016's cone with the same mean polar angle and the speed's
mean size on 2016's three speed axes (2016 multiplies the direction per axis),
with Snapmap+'s launch speed factor drawing each particle's speed.  A stage
2016's keys cannot describe is written with Snapmap+'s simulated motion: the
forces (vortex, vortex grid, velocity field drag, brownian motion, attractors,
emitter drag, acceleration, and gravity with them; ``motion``), a speed per
particle, the launch ball, and a velocity-stretched particle's length by its
own speed; a straight launch and gravity alone, and a mesh per particle, keep
2016's keys (gravity at half Eternal's value: 2016 adds gravity x age^2).  Not carried, listed per
stage: spawn children, collision with the scene, the plane constraint,
rotation speed, texture rotation, screen size limits.  Materials: Eternal's effect textures are packed for Eternal's
particle shader (two-channel BC5: red luminance, green opacity), which is how
2016's own particle programs read their images too; each Eternal effect
material becomes this mod's own 2016 material on its own converted image
(``effects``, ``fximages``).
"""

from __future__ import annotations

import math
import re

from mounts.sdk.doom2016.decls.tables import _g, table_text
from mounts.doom_eternal.eternal.rules.chassis.build import resolver
from mounts.doom_eternal.eternal.rules.chassis.core import KEEP, LEN, LENGTH_RULE, MS2S, PREFIX, Ctx, OutDecl, block, drop_rule, fix_lists, kv, length, ms_to_s, q, source_fields, transform
from mounts.sdk.core.decl.decltext import Node, fmt, norm, num, parse, unquote
from mounts.sdk.core.ledger import untracked
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.effects.particle_budget import split_over_budget
from mounts.sdk.doom2016.effects.particle_motion import write as write_motion
from mounts.sdk.doom2016.effects.ribbons import REDRAWN_RIBBON_DURATION_MS, node_turbulence, trail_sampling
from mounts.doom_eternal.eternal.rules.effects import children as children_rule
from mounts.doom_eternal.eternal.rules.effects import burnaway, status
from mounts.doom_eternal.eternal.rules.effects import brightness
from mounts.doom_eternal.eternal.rules.effects.motion import cone_angle, forces, launch_speed, modifiers, new_motion, variance_range
from mounts.doom_eternal.eternal.read import typeinfo

# Light materials stay the engine's own (effects.LIGHT_MATERIALS; reason in the report).
LIGHTS = {
    "lights/analytical/point/point_p50": "lights/gaus",
    "lights/defaultpointlight": "lights/defaultpointlight",
    "lights/gaus": "lights/gaus",
    "lights/gaus_flicker_01": "lights/gaus_flicker_01",
}

# Decals: every Eternal decal material the demon names (fx decalParms, impact tables, gore
# graph, breakables) becomes this mod's own decal (effects.Effects.decal): Eternal's images are
# carried as decal-atlas images, which the engine packs into its decal atlas at material load.


def material(ctx: Ctx, name: str, decl: str) -> str | None:
    """The demon's own 2016 effect material for an Eternal particle material
    (``effects.Effects``); a light stage's falloff stays the engine's light
    material of that kind. A reference already made (a stage on Snapmap+'s
    particle program, ``_use_particle_program``) is kept."""

    if name.startswith(PREFIX):
        return name
    if name in LIGHTS:
        target = LIGHTS[name]
        ctx.note("light material", name, f"the engine's light falloff {target} (2016 lights sample only its light atlas)")
        return ctx.stock_ref("material", target)
    ref = ctx.effects.particle(name)
    if ref is None:
        ctx.note("particle material", f"{name} in {decl}", "no 2016 form (see effects failures); stage dropped")
    return ref


# ------------------------------------------------------------------ fx
FX_RULES = [
    ("edit.editEvents.item[].duration", MS2S), ("edit.editEvents.item[].fadeInTime", MS2S),
    ("edit.editEvents.item[].fadeOutTime", MS2S),
    ("edit.editEvents.item[].offset.*", LEN), ("edit.editEvents.item[].distance", LEN),
    ("edit.editEvents.item[].fadeStartDistance", LEN),
    ("edit.editEvents.item[].decalParms.depth", LEN),
    ("edit.editEvents.item[].particleParms.trailSpacing", LEN),
    # Hurt-trigger launch speed is in world units per second. The interval
    # remains milliseconds in both games. The trigger's own volume is an entity.
    ("edit.editEvents.item[].hurtTriggerParms.velocity.*", LEN),
    ("edit.editEvents.item[].hurtTriggerParms.periodMS", KEEP),
    ("edit.editEvents.item[].name", KEEP), ("edit.editEvents.item[].group", KEEP),
    ("edit.editEvents.item[].tagNames.*", KEEP),
]


def _fx_conditions(ctx: Ctx) -> set[str]:
    rec = ctx.corpus.record("fx", "edit.editEvents.item[].startCondition.item[]") or {}
    rec2 = ctx.corpus.record("fx", "edit.editEvents.item[].stopCondition.item[]") or {}
    return set(rec.get("enum", [])) | set(rec2.get("enum", []))


def _model_motion_tables(ctx: Ctx, ev: Node) -> None:
    """Carry a static FX model's lifetime scale and local-space motion into native action tables."""
    for key in ("sizeTable", "offsetTableX", "offsetTableY", "offsetTableZ"):
        field = ev.get(key)
        if field is None:
            continue
        table = unquote(field.value)
        if not table or table == "NULL" or not ctx.src.has("table", table):
            continue  # The normal reference pass handles stock or missing content.
        is_distance = key != "sizeTable"
        target = "fx_offset_units/" + table if is_distance else table
        if is_distance and ctx.src.has("table", target):
            raise ValueError(f"FX offset curve {table} collides with source table {target}")
        if not hasattr(ctx, "raw_decls"):
            ctx.raw_decls = {}
        identity = ("table", target)
        if identity not in ctx.raw_decls:
            ctx.raw_decls[identity] = table_text(ctx.src.text("table", table),
                                                 output_scale=UNITS_PER_METRE if is_distance else 1.0)
            ctx.row(target, "table", "", None, f"table/{table}", "", None,
                    "model action offset in metres converted to engine units" if is_distance else
                    "dimensionless model action size over its normalized lifetime")
        field.value = q(PREFIX + target)


def _light_radius(ctx: Ctx, ev: Node, decl: str, src: str) -> None:
    lp = ev.get("lightParms")
    if lp is None:
        return
    r = lp.get("radius")
    if r is not None and r.is_block:
        for c in r.children:
            v = num(c.value)
            if v is not None:
                # Eternal light radii are metres (2..9); one legacy light writes 150 (already units)
                c.value = fmt(v * UNITS_PER_METRE) if v < 40 else c.value


def _item_extents(ctx: Ctx, ev: Node, decl: str, src: str) -> None:
    """An item's ``extents`` (reflected ``units = m``) metres -> units, here rather than in the transform."""
    ext = ev.get("extents")
    if ext is None or not ext.is_block:
        return
    for c in ext.children:
        v = num(c.value) if not c.is_block else None
        if v is not None:
            c.value = length(c.value)
            ctx.row(decl, "fx", f"edit.editEvents.{ev.key}.extents.{c.key}", c.value, src,
                    f"edit.editEvents.{ev.key}.extents.{c.key}", fmt(v), LENGTH_RULE)


def particle_stage_sounds(ctx: Ctx, prt: str) -> list[str]:
    """Read each stage's sound from its active particle system."""

    try:
        tree = ctx.src.tree("particle", prt)
    except Exception:  # noqa: BLE001 -- a particle this lane cannot read carries no sound either
        return []
    out = []
    stages = tree.find("edit", "stages")
    for st in (stages.children if stages is not None else []):
        if not st.key.startswith("item["):
            continue
        block_name = "soundNEW" if st.scalar("newSystem") == "true" else "sound"
        ev = unquote(st.scalar(block_name, "event") or "")
        if ev and ev not in out:
            out.append(ev)
    return out


def particle_sound_item(ev: Node, event: str) -> Node:
    """An FX_SOUND item beside the FX_PARTICLE item ``ev`` that plays the particle's stage sound: the same start
    and stop conditions, delay, origin and tags (the keys are the Eternal shape; the fx transform renames)."""

    import copy

    keep = ("startCondition", "stopCondition", "delay", "originType", "rotationType", "tagNames", "multiTagUseType", "group")
    item = Node(ev.key, children=[kv("name", q((unquote(ev.scalar("name") or "particle")) + "_sound")),
                                  kv("type", q("FX_SOUND"))])
    item.children += [copy.deepcopy(c) for c in ev.children if c.key in keep]
    item.children.append(block("soundParms", kv("sound", q(event))))
    return item


def sound_item_stop(ctx: Ctx, ev: Node, sp: Node, name: str, src: str) -> None:
    """An fx sound item's keys in 2016's form: ``startSoundEvent`` is 2016's ``sound``; 2016's ``stopSound`` is a
    bool (reflected ``fxSoundParms_t``: ``sound``, ``stopSound``), not a stop event, so Eternal's ``stopSoundEvent``
    has no key.  The item is written ``stopSound true`` when its start event holds an endless loop or it names a stop
    event (``doomforge.eternal.rules.sound_loops.item_stops``: evidence and grade there)."""

    from mounts.doom_eternal.eternal.rules import sound_loops

    start, stop = sp.get("startSoundEvent"), sp.get("stopSoundEvent")
    start_event = unquote(start.value) if start is not None and not start.is_block else None
    stop_event = unquote(stop.value) if stop is not None and not stop.is_block else None
    where = f"edit.editEvents.{ev.key}.soundParms"
    if start is not None:
        start.key = "sound"
    if stop is not None:
        sp.children.remove(stop)
        ctx.drop(name, "fx", f"{where}.stopSoundEvent", stop.value, src,
                 "2016's fx sound item has no stop event (its stopSound is a bool): the item's end stops its sound")
    must, why = sound_loops.item_stops(getattr(ctx, "loop_events", ()), start_event, stop_event)
    if must and sp.get("stopSound") is None:
        sp.children.append(kv("stopSound", "true"))
        ctx.row(name, "fx", f"{where}.stopSound", "true", src, f"{where}.startSoundEvent", q(start_event or ""), why)


def eternal_parm_value(rp: Node | None, text: bool = False) -> list | None:
    """The value an Eternal FX_RENDERPARM action writes: ``renderParmParms.color`` (an idColor, r g b a) for
    ``parmType`` FX_PARM_COLOR, the type's default (enum 0; Eternal FUN_1404cd660: type 0 takes the colour, 1 the
    vec4), or ``renderParmParms.vec4`` (x y z w) for FX_PARM_VEC4; None when the action names no value block.  A
    component the decl leaves out is 1: Eternal's decls write every zero component (the gun pieces' glow_fade writes
    x 0 y 0 z 0 w 0) and leave out ones (hottest_color's red, of an orange). ``text`` returns target decl values."""
    if rp is None:
        return None
    ptype = unquote(rp.scalar("parmType") or "FX_PARM_COLOR")
    key, comps = ("vec4", "xyzw") if ptype == "FX_PARM_VEC4" else ("color", "rgba")
    val = rp.get(key)
    if val is None and rp.get("parmType") is None:
        return None
    out = []
    for c in comps:
        raw = val.scalar(c) if val is not None else None
        v = num(raw) if raw is not None else None
        if v is None:
            raw, v = "1", 1.0
        elif key == "color" and c != "a":
            v = idcolor_linear(v)
            raw = fmt(v)
        out.append(raw if text else v)
    return out


def renderparm_value(ctx: Ctx, ev: Node, name: str, src: str) -> None:
    """2016's FX_RENDERPARM action writes its item ``color`` into the parm (fxRenderParmParms_t is declRenderParm and
    forceValueWhenStopped alone; VK 0x1416EA1D0 lerps the model's value to the item colour by the fade).  Eternal
    writes the value of its renderParmParms (``eternal_parm_value``), not the item colour, which is the action's
    modulation colour: so the parm's value becomes the 2016 item colour (R-DFA F4: the ice weight's off, the ice
    bomb glow).  Keyed on the action type; grade read (both structs, Eternal's writer)."""
    rp = ev.get("renderParmParms")
    value = eternal_parm_value(rp, text=True)
    if value is None:
        return
    old = ev.get("color")
    before = None if old is None else " ".join(f"{c.key} {c.value}" for c in old.children)
    if old is not None:
        ev.children.remove(old)
    ev.children.append(block("color", *[kv(c, v) for c, v in zip("xyzw", value)]))
    for k in ("parmType", "color", "vec4"):
        n = rp.get(k)
        if n is not None:
            rp.children.remove(n)
    ctx.row(name, "fx", f"edit.editEvents.{ev.key}.color", " ".join(value), src,
            f"edit.editEvents.{ev.key}.renderParmParms", before,
            "Eternal's render parm value (renderParmParms colour or vec4 by parmType) -> 2016's item colour")


RADIAL_BLUR_NOT_CARRIED = "not carried: borrowed from DOOM 2016, which has no radial blur"

CODE_ROTATION = "FX_ROT_EXPLICIT_CODE"
CODE_ROTATION_2016 = "FX_ROT_START_AXIS"


def code_rotation(ctx: Ctx, ev: Node, name: str, src: str) -> None:
    """An item whose rotation the code playing it supplies (``FX_ROT_EXPLICIT_CODE``) is written with the rotation
    2016 gives it without that code: its start axis (``FX_ROT_START_AXIS``).

    Both games read the type the same way: the item takes its rotation from a code object the player of the fx
    passes, and warns "FX_ROT_EXPLICIT_CODE being used without any code to update rotation." when none was passed
    (2016 VK 0x1416ECC80 at the item's start and VK 0x1416F0240 at every update; the same text twice in Eternal
    25216728). In 2016 no AI or projectile code passes one: its only stock items of the type are multiplayer demon
    players' (9 of 7,252 fx items), so a ported demon's item warned on every update (R-LV6: about 500 a second,
    the second demon's two projectile explode decals). Without the code 2016's start takes the item's start axis
    (type 7 shares the start-axis branch, rotation enum FX_ROT_START_AXIS = 0 .. FX_ROT_EXPLICIT_CODE = 7), so the
    type that draws what 2016 drew, without the warning, is FX_ROT_START_AXIS. Keyed on the item's rotation type;
    checked on two demons (two items on the second, none on the first). Grade: read (both functions, the enum, the
    census); what rotation Eternal's projectile code passes (the impact's, probably) is not read."""
    rot = ev.get("rotationType")
    if rot is None or unquote(rot.value) != CODE_ROTATION:
        return
    rot.value = q(CODE_ROTATION_2016)
    ctx.row(name, "fx", f"edit.editEvents.{ev.key}.rotationType", rot.value, src, f"edit.editEvents.{ev.key}.rotationType",
            q(CODE_ROTATION), "no 2016 code supplies an AI item's rotation: the start axis 2016 takes without it, no "
            "warning on every update")


def _unsupported_renderparm(ctx, item):
    with untracked():
        if unquote(item.scalar("type") or "") != "FX_RENDERPARM" or unquote(item.scalar("enabled") or "") == "false":
            return None
        target = unquote(item.scalar("renderParmParms", "declRenderParm") or "")
        return None if target and ctx.stock.has_name(target, "renderParm") else target


def prepare_fx(ctx: Ctx, tree: Node, name: str, src: str, conds: set[str]) -> None:
    events = tree.find("edit", "editEvents")
    if events is None:
        return
    for ev in list(events.children):
        if ev.key.startswith("item[") and (target := _unsupported_renderparm(ctx, ev)) is not None:
            with untracked():
                label = ev.scalar("name") or ev.key
            ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({label})", q(target), src,
                     f"the entire render parm action is omitted because its target {target or '(unnamed)'} "
                     "has no supported 2016 equivalent")
            events.children.remove(ev)
    resolve = resolver(ctx)
    kept: list[Node] = []
    stage_sounds: list[tuple[Node, str]] = []
    # the death burn-away is DOOM 2016's (borrowed): Eternal's is not carried, nor what only it names (its particles);
    # doomforge.eternal.rules.effects.burnaway puts 2016's in once the decl's owners are known
    burn = burnaway.not_carried(ctx, name, src, events)
    for ev in [c for c in events.children if c.key.startswith("item[") and all(c is not b for b in burn)]:
        evname = ev.scalar("name") or ev.key
        # DOOM 2016's shipped renderer draws no radial blur (owner, 2026-11-17: not worth having): the item is not
        # written to the 2016 decl, for every demon, and is named in the report.
        bt = ev.get("type")
        if bt is not None and unquote(bt.value) == "FX_BLUR_RADIAL":
            ctx.note("radial blur", f"{name} ({evname})", RADIAL_BLUR_NOT_CARRIED)
            ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", bt.value, src, RADIAL_BLUR_NOT_CARRIED)
            continue
        # idFXSingleAction.enabled: "if false, don't use this action" (Eternal reflection). 2016's action has no such
        # key, so the gate stripped it and the action became live (R-DFA F3: test_stupid_parm, flash,
        # flash_off, initial_burst). The action is not carried.
        if unquote(ev.scalar("enabled") or "") == "false":
            ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", "enabled = false", src,
                     "Eternal does not use a disabled action")
            continue
        start = ev.get("startCondition")
        starts = [unquote(c.value) for c in (start.children if start else []) if c.key.startswith("item[")]
        if particle := status.daze_particle(ev, starts):
            ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", particle, src, status.DAZE_REASON)
            continue
        good = [s for s in starts if s in conds]
        if starts and not good:
            ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", ", ".join(starts), src,
                     "every start condition is one 2016 never raises")
            continue
        for key in ("startCondition", "stopCondition"):
            lst = ev.get(key)
            if lst is None:
                continue
            keep = []
            for child in lst.children:
                if not child.key.startswith("item["):
                    continue
                condition = unquote(child.value)
                if condition not in conds:
                    ctx.drop(name, "fx", f"edit.editEvents.{ev.key}.{key}.{child.key}", q(condition), src,
                             "condition 2016 never raises")
                    continue
                child.key, child.value = f"item[{len(keep)}]", q(condition)
                keep.append(child)
            if keep:
                lst.children = [lst.set("num", str(len(keep))), *keep]
            else:
                ev.children.remove(lst)
        t = ev.get("type")
        types = set(ctx.corpus._leaf_enum("fx", "edit.editEvents.item[].type"))
        if t is not None and unquote(t.value) not in types and unquote(t.value) != "FX_RIBBON_2":
            ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", t.value, src, "event type 2016 does not have")
            continue
        if t is not None and unquote(t.value) == "FX_RIBBON_2":
            t.value = q("FX_RIBBON")
            rp = ev.get("ribbon2Parms")
            if rp is not None:
                ribbon = unquote(rp.scalar("declRibbon") or "")
                if ribbon and (why := _absent_distortion(ctx, ribbon)):
                    ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", ribbon, src, why)
                    continue
                rp.key = "ribbonParms"
        if t is not None and unquote(t.value) == "FX_RENDERPARM":
            renderparm_value(ctx, ev, name, src)
        dmin, dmax = ev.get("delayMin"), ev.get("delayMax")
        if dmin is not None or dmax is not None:
            lo = ms_to_s(dmin.value if dmin is not None else "0")
            hi = ms_to_s(dmax.value if dmax is not None else (dmin.value if dmin is not None else "0"))
            for d in (dmin, dmax):
                if d is not None:
                    ev.children.remove(d)
            ev.children.append(block("delay", kv("x", lo), kv("y", hi)))
            ctx.row(name, "fx", f"edit.editEvents.{ev.key}.delay", f"{lo} {hi}", src,
                    f"edit.editEvents.{ev.key}.delayMin/delayMax",
                    f"{dmin.value if dmin else ''} {dmax.value if dmax else ''}", "milliseconds -> seconds, delay {x y}")
        sp = ev.get("soundParms")
        # The summoned actor can name the event on its behavior and leave
        # the detonation's sound action empty. Preserve any authored sound.
        hook = getattr(ctx, "detonation_hooks", {}).get(name)
        if (hook and sp is None and t is not None and unquote(t.value) == "FX_SOUND"
                and "FX_DETONATE_START" in good):
            owner, key, event = hook
            sp = block("soundParms", kv("startSoundEvent", event))
            ev.children.append(sp)
            ctx.row(name, "fx", f"edit.editEvents.{ev.key}.soundParms.sound", event, owner,
                    key, event, "explode hook on the summoned actor's detonation action")
        if sp is not None:
            sound_item_stop(ctx, ev, sp, name, src)
        pp = ev.get("particleParms")
        if pp is not None:
            surface = pp.remove("surfaceSpawning")
            if surface is not None:
                # This source flag has no recipient field. Reading it for the report does not implement it.
                with untracked():
                    value = surface.value
                enabled = unquote(value) not in ("false", "0", None)
                why = ("the 2016 action emits at its origin without sampling the owner's rendered surface" if enabled else
                       "the source disables spawning on the owner's surface")
                ctx.drop(name, "fx", f"edit.editEvents.{ev.key}.particleParms.surfaceSpawning", value, src, why)
            prt = pp.get("declPrt")
            if prt is not None:
                ctx.carry("particle", unquote(prt.value))
                stage_sounds.extend((ev, s) for s in particle_stage_sounds(ctx, unquote(prt.value)))
        mp = ev.get("modelParms")
        if mp is not None and mp.get("staticModel") is not None:
            # stock FX_MODEL items name the model with modelParms.modelName (+ optional customMaterial)
            lwo = unquote(mp.scalar("staticModel"))
            rec = ctx.effects.fx_model(lwo)
            if "skip" in rec:
                ctx.note("fx model", f"{lwo} in {name} ({evname})", f"not carried: {rec['skip']}")
                ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", mp.scalar("staticModel"), src,
                         f"static model not carried: {rec['skip']}")
                continue
            mp.get("staticModel").key = "modelName"
            mp.get("modelName").value = q(PREFIX + rec["out"])
            if isinstance(rec["material"], str):
                mp.children.append(kv("customMaterial", q(rec["material"])))
            ctx.row(name, "fx", f"edit.editEvents.{ev.key}.modelParms.modelName", PREFIX + rec["out"], src,
                    f"edit.editEvents.{ev.key}.modelParms.staticModel", q(lwo),
                    "stock FX_MODEL form: modelName names this mod's cooked .bmodel (cooked/model/..), customMaterial its material")
            ctx.note("fx model", f"{lwo} in {name} ({evname})",
                     f"carried as {PREFIX}{rec['out']}: the Eternal LOD0 cooked with codecs.bmodel, material "
                     f"{rec['material']} (an effect surface, see effects.fx_model_material)")
        if (t is not None and unquote(t.value) == "FX_MODEL") or (t is None and mp is not None):
            _model_motion_tables(ctx, ev)
        if t is not None and unquote(t.value) == "FX_DECAL":
            # An fx item's `size` scales a particle, a model, a light or a flare in both games, but on a decal item it
            # is the decal's edge: 2016's 60 stock FX_DECAL items carry 8 to 900 (units, median 250), Eternal's carry
            # 1.5 to 5.72 (metres; 5.715 = 300 units). Unconverted, a 2 m ground mark is drawn 2 units wide: not seen.
            sz = ev.get("size")
            v = num(sz.value) if sz is not None and not sz.is_block else None
            if v is not None:
                sz.value = fmt(round(v * UNITS_PER_METRE, 6))
                ctx.row(name, "fx", f"edit.editEvents.{ev.key}.size", sz.value, src, f"edit.editEvents.{ev.key}.size",
                        fmt(v), "a decal item's size is its edge length: metres -> units")
        code_rotation(ctx, ev, name, src)
        dp = ev.get("decalParms")
        if dp is not None and dp.get("decalMtr") is not None:
            old = unquote(dp.scalar("decalMtr"))
            new = ctx.effects.decal(old)
            if new:
                dp.get("decalMtr").value = q(new)
                ctx.note("decal material", old, "the mod's own decal (Eternal's images in the engine decal atlas)")
            else:
                dp.remove("decalMtr")
                ctx.drop(name, "fx", f"edit.editEvents.{ev.key}.decalParms.decalMtr", q(old), src,
                         "Eternal decal material with no convertible images")
        lp = ev.get("lightParms")
        if lp is not None and lp.get("lightMtr") is not None:
            mtr = unquote(lp.scalar("lightMtr"))
            if ctx.stock.has_name(mtr, "material"):
                ctx.stock_ref("material", mtr)
        _light_radius(ctx, ev, name, src)
        _item_extents(ctx, ev, name, src)
        kept.append(ev)
    for ev, event in stage_sounds:
        if ev not in kept:
            continue
        snd = particle_sound_item(ev, event)
        kept.append(snd)
        ctx.row(name, "fx", f"edit.editEvents ({snd.scalar('name')})", q(event), src,
                f"particle {unquote(ev.get('particleParms').scalar('declPrt'))} stage sound event", q(event),
                "a particle stage's sound: 2016 particles carry none, so the fx item that starts the particle gets "
                "an FX_SOUND item with its conditions, origin and delay")
    others = [c for c in events.children if not c.key.startswith("item[") and c.key != "num"]
    events.children = [events.set("num", str(len(kept)))] + others
    for i, ev in enumerate(kept):
        ev.key = f"item[{i}]"
        events.children.append(ev)


def _fx_resolver(ctx: Ctx):
    resolve0 = resolver(ctx)

    def resolve(text: str, path: str):
        if path.endswith("lightMtr") and ctx.stock.has_name(text, "material"):
            return text
        if path.endswith("declRenderParm") and ctx.stock.has_name(text, "renderParm"):
            return text
        return resolve0(text, path)

    return resolve


def _fx_rules(ctx: Ctx) -> list:
    return list(FX_RULES) + [
        ("edit.editEvents.item[].lightParms.radius.*", KEEP),
        ("edit.editEvents.item[].extents.*", KEEP),            # converted per item (_item_extents)
        ("edit.editEvents.item[].renderParmParms.declRenderParm",
         ("ref", lambda t, p: t if ctx.stock.has_name(t, "renderParm") else None)),
    ]


def _prepare_fx_rows(ctx, tree, name, src, conds, origins, first_row):
    prepare_fx(ctx, tree, name, src, conds)
    events = tree.find("edit", "editEvents")
    if events is None:
        return
    slots = {}
    for event in events.children:
        if event not in origins or not event.key.startswith("item["):
            continue
        original = origins[event][1]
        current = "edit.editEvents." + event.key
        slots[original] = current
        for key in ("startCondition", "stopCondition"):
            conditions = event.get(key)
            for item in conditions.children if conditions else ():
                if item in origins:
                    slots[origins[item][1]] = f"{current}.{key}.{item.key}"
    for row in ctx.table[first_row:]:
        key = row["key"]
        if key in slots:
            row["key"] = slots[key]
        else:
            parts = key.split(".", 3)
            if len(parts) == 4 and (event_key := ".".join(parts[:3])) in slots:
                row["key"] = slots[event_key] + "." + parts[3]


def _script_starts(ctx, tree, name, conds):
    """Bind unsupported actor starts to unused host conditions raised by the actor's script."""
    rec = getattr(ctx, "recipe", {})
    aliases = rec.get("fx_script_starts")
    if not aliases or name != ctx.names.fx:
        return
    events = tree.find("edit", "editEvents")
    slots = [(ev, key, node) for ev in events.children if ev.key.startswith("item[")
             for key in ("startCondition", "stopCondition") if (lst := ev.get(key)) is not None
             for node in lst.children if node.key.startswith("item[")]
    for source, target in aliases.items():
        if source in conds or target not in conds or target not in rec.get("fx_script_raised", ()):
            raise ValueError(f"{name}: invalid script FX binding {source} -> {target}")
        if any(unquote(node.value) == target for _, _, node in slots):
            raise ValueError(f"{name}: script FX condition {target} is already used")
        matched = [(ev, key, node) for ev, key, node in slots if unquote(node.value) == source]
        if not any(key == "startCondition" for _, key, _ in matched):
            raise ValueError(f"{name}: no {source} start")
        for ev, key, node in matched:
            path = f"edit.editEvents.{ev.key}.{key}.{node.key}"
            node.value = q(target)
            ctx.row(name, "fx", path, target, "fx/" + name, path, source, "script raises the actor FX condition")


def build_fx(ctx: Ctx) -> None:
    conds = _fx_conditions(ctx)
    resolve = _fx_resolver(ctx)
    trees = {}
    for name in ctx.plan["fx"]:
        src = f"fx/{name}"
        tree = ctx.src.tree("fx", name)
        origins = source_fields(tree, src)
        first_row = len(ctx.table)
        _script_starts(ctx, tree, name, conds)
        _prepare_fx_rows(ctx, tree, name, src, conds, origins, first_row)
        trees[name] = tree, origins, src
    for name, (src, tree) in getattr(ctx, "summon_bursts", {}).items():
        origins = source_fields(tree, src)
        _prepare_fx_rows(ctx, tree, name, src, conds, origins, len(ctx.table))
        trees[name] = tree, origins, src
    # particles named by the kept events must be carried before references resolve
    for name, (tree, origins, src) in trees.items():
        root = transform(ctx, tree, "fx", name, src, _fx_rules(ctx), resolve, units="fx", origins=origins)
        ctx.add(OutDecl("fx", name, root, [src]))


# Eternal destructible fx start on FX_DESTRUCT_START, a condition 2016 does not have; a 2016
# breakable's explosion fx plays when the pieces spawn on FX_NONE (fx/gore/flesh_full_body_gib_large
# and the other stock gib explosions start their events on FX_NONE).
DESTRUCT_CONDITIONS = {"FX_DESTRUCT_START": "FX_NONE"}


# A destructible's fx writes its FX_RENDERPARM items on the destructible's own render entity (Eternal FUN_1404cd660:
# the action's render entity handle, the one its tags resolve on; parmType 0 takes renderParmParms.color, 1 its vec4;
# a fade lerps from the value the entity held at the item's start, FUN_1404cff80). What such an item shows depends on
# the material of the pieces it reaches (characteropaque):
#  * instanceemissivecolor multiplies ONLY the layer emissive (bloommask x surfaceemissivecolor x scale) of a material
#    with enableinstanceemissivecolor (%1473, fragment line 1795..1816 and 2822): the ember of an isember material is
#    added after it and is not tinted;
#  * gunglow, color2, color3 light only a material with a heatmask (lines 9008-9046).
# 2016's lit page programs (skinvmtrwounds) read none of those parms; their emissive is bloommaskscale * mask^2 *
# bloomcolor, so an instance emissive tint is the material's bloomcolor times Eternal's colour, written raw: a
# runtime parm write is not linearised in either game (2016 idParmBlock::SetVector VK 0x1415B9560, Eternal
# FUN_141C52180 store the 16 bytes), only a material decl's value is. 2016 lerps an FX_RENDERPARM item from the
# value the model held at the item's start to the item's colour by its fade (VK 0x1416EA1D0), as Eternal does.
RECEIVER_TINT = "instanceemissivecolor"
HEAT_PARMS = ("gunglow", "color2", "color3")


def _receiver_material(ctx: Ctx, receiver: str):
    from mounts.doom_eternal.eternal.rules.board import multilayer as ML

    decls = ctx.__dict__.get("eternal_material_decls")
    if decls is None:
        decls = ctx.__dict__["eternal_material_decls"] = ML.Decls.eternal()
    return ML.Material(decls, receiver)


def _heat_omission(ctx: Ctx, receiver: str, parm: str) -> str:
    try:
        heat = _receiver_material(ctx, receiver).parms.get("heatmask", {})
        image = heat.get("filePath", "") if isinstance(heat, dict) else str(heat or "")
    except (KeyError, OSError, ValueError):
        return f"2016's page program for {receiver} does not read {parm}; its Eternal heatmask could not be resolved"
    if image and image.lower().removesuffix(".tga") not in (
            "_black", "textures/system/constant_color/black", "textures/system/constant_color/black_noalpha"):
        return f"{receiver} uses Eternal heatmask {image}, but the converted 2016 page program does not read {parm}"
    return (f"Eternal lights {parm} only through a heatmask; {receiver} has none, and 2016's page programs "
            "read no gunglow, color2, color3")


def _receiver_emissive(ctx: Ctx, receiver: str):
    """Return the linear bloomcolor on a receiver that supports a tint, or a reason for its omission."""
    from mounts.doom_eternal.eternal.rules.board import bake as VB

    try:
        mat = _receiver_material(ctx, receiver)
    except Exception as exc:  # noqa: BLE001
        return None, f"its Eternal material {receiver} does not resolve ({exc})"
    bloom = mat.images().get("bloommaskmap", "")
    if not bloom or bloom.startswith("textures/system/constant_color/"):
        return None, f"{receiver} has no bloommask emissive (Eternal tints nothing on it)"
    if str(mat.parms.get("enableinstanceemissivecolor", "1")).lower() in ("0", "false"):
        return None, f"{receiver} sets enableinstanceemissivecolor 0"
    if mat.isember:
        return None, (f"{receiver} is isember: 2016's one bloom term holds its ember too, which Eternal does not tint "
                      "(not carried)")
    lay, images = getattr(ctx, "vt_layout", None), getattr(ctx, "vt_images", None)
    colour = VB.bloom_colour_of(lay, receiver, str(images)) if lay and images else None
    if colour is None:
        return None, f"{receiver} has no emissive on the board's pages"
    return colour, None


def adapt_renderparms(ctx: Ctx, tree: Node, name: str, src: str, receiver: str) -> tuple:
    """Rewrite the FX_RENDERPARM items of a destructible fx for the material its pieces draw (``receiver``, Eternal
    name) as above; -> a signature of the items as adapted (receivers with one signature share one 2016 decl)."""
    events = tree.find("edit", "editEvents")
    sig = []
    for ev in [c for c in (events.children if events is not None else []) if c.key.startswith("item[")]:
        with untracked():
            if unquote(ev.scalar("type") or "") != "FX_RENDERPARM":
                continue
            rp = ev.get("renderParmParms")
            parm = unquote(rp.scalar("declRenderParm") or "") if rp is not None else ""
            evname = unquote(ev.scalar("name") or ev.key)
        if parm in HEAT_PARMS:
            ev.children.remove(ev.get("type"))          # dropped below (an item without a type is not kept)
            ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", q(parm), src,
                     _heat_omission(ctx, receiver, parm))
            sig.append((evname, "dropped"))
            continue
        if parm != RECEIVER_TINT:
            continue
        colour, why = _receiver_emissive(ctx, receiver)
        if colour is None:
            ev.children.remove(ev.get("type"))
            ctx.drop(name, "fx", f"edit.editEvents.{ev.key} ({evname})", q(parm), src, why)
            sig.append((evname, "dropped"))
            continue
        e = eternal_parm_value(rp) or [1.0, 1.0, 1.0, 1.0]
        out = [round(e[i] * colour[i], 6) for i in range(3)] + [round(e[3], 6)]
        rp.children = [kv("declRenderParm", q("bloomcolor"))]
        # Eternal applies an item once more when an update finds it past its end; 2016 stops such an item without
        # applying it (VK 0x1416F0240 case 9), so an item shorter than a frame (reset_glow_because_instance_forgets,
        # 10 ms) may never be written. forceValueWhenStopped makes 2016's stop (VK 0x1416EEEF0) write the item's
        # colour, which is Eternal's last value when the item ends by its own duration at its colour (no fade out, a
        # fade in no longer than the item). An item without a duration ends only when the fx stops, where Eternal
        # writes nothing more: left as it is
        dur = num(ev.scalar("duration") or 0)
        if dur > 0 and not num(ev.scalar("fadeOutTime") or 0) and num(ev.scalar("fadeInTime") or 0) <= dur:
            rp.children.append(kv("forceValueWhenStopped", "true"))
        col = ev.get("color")
        if col is not None:
            ev.children.remove(col)
        ev.children.append(block("color", *[kv(c, fmt(v)) for c, v in zip("xyzw", out)]))
        ctx.row(name, "fx", f"edit.editEvents.{ev.key}.renderParmParms.declRenderParm", '"bloomcolor"', src,
                f"edit.editEvents.{ev.key}.renderParmParms.declRenderParm", q(parm),
                f"Eternal's instance emissive tint of {receiver}: 2016's bloomcolor = Eternal's colour x the pages' "
                f"bloom colour {colour} (linear, written raw)")
        sig.append((evname, tuple(out)))
    # an item whose type was removed above is dropped by prepare_fx's type check
    for ev in [c for c in (events.children if events is not None else []) if c.key.startswith("item[")]:
        if ev.get("type") is None:
            events.children.remove(ev)
    return tuple(sig)


def convert_fx(ctx: Ctx, name: str, conditions: dict | None = None, purpose: str = "",
               receiver: str | None = None) -> str | None:
    """Convert one more Eternal fx decl (one the demon's own decls name outside
    the plan's fx list: a destructible's fxDecl) with the rules build_fx uses; ``conditions``
    renames Eternal conditions first.  ``receiver`` (an Eternal material): the fx
    is a destructible's and its render parm items reach that material's pieces
    (adapt_renderparms); receivers whose adapted items differ get their own decl,
    ``<name>_<material leaf>``. Returns the reference, or None when the
    archives hold no such fx or 2016 keeps none of its events."""

    out_name = name
    if receiver is None and ("fx", name) in ctx.out:
        return PREFIX + name
    if not ctx.src.has("fx", name):
        text = ctx.effects.assets.decl_text("fx", name)
        if text is None:
            return None
        from mounts.sdk.core.decl.decltext import parse

        tree = parse(text)
    else:
        tree = ctx.src.tree("fx", name)
    src = f"fx/{name}"
    origins = source_fields(tree, src)
    first_row = len(ctx.table)
    seen = None
    sig = None
    if receiver is not None:
        sig = adapt_renderparms(ctx, tree, name, src, receiver)
        seen = ctx.__dict__.setdefault("fx_receiver_variants", {}).setdefault(name, {})
        if sig in seen:
            return seen[sig]
        if seen:
            out_name = name + "_" + receiver.rsplit("/", 1)[-1]
    for ev in [c for c in (tree.find("edit", "editEvents").children if tree.find("edit", "editEvents") else [])
               if c.key.startswith("item[")]:
        if _unsupported_renderparm(ctx, ev) is not None:
            continue
        for key in ("startCondition", "stopCondition"):
            lst = ev.get(key)
            for c in (lst.children if lst is not None else []):
                if c.key.startswith("item[") and unquote(c.value) in (conditions or {}):
                    old = unquote(c.value)
                    c.value = q(conditions[old])
                    ctx.row(out_name, "fx", f"edit.editEvents.{ev.key}.{key}.{c.key}", conditions[old], src,
                            f"edit.editEvents.{ev.key}.{key}.{c.key}", old,
                            "Eternal destructible start -> 2016's breakable explosion start (FX_NONE)")
    _prepare_fx_rows(ctx, tree, out_name, src, _fx_conditions(ctx), origins, first_row)
    events = tree.find("edit", "editEvents")
    if events is None or not int(events.scalar("num") or 0):
        ctx.note("fx", out_name, "2016 keeps none of its events; not carried")
        if seen is not None:
            seen[sig] = None
        return None
    root = transform(ctx, tree, "fx", out_name, src, _fx_rules(ctx), _fx_resolver(ctx), units="fx", origins=origins)
    ctx.add(OutDecl("fx", out_name, root, [src], purpose))
    if seen is not None:
        seen[sig] = PREFIX + out_name
    return PREFIX + out_name


# ------------------------------------------------------------------ particles
_CALC = {"PARTICLE_EDIT_CALC_PARAMETRIC_EVAL": "PARTICLE_CALC_PARAMETRIC_EVAL",
         "PARTICLE_EDIT_CALC_PARAMETRIC_INTEGRATE": "PARTICLE_CALC_PARAMETRIC_INTEGRATE"}
_SPATIAL = {"size", "speed", "offset", "gravity", "acceleration", "distribution", "pivot", "bounds"}


def stage_length(path: str) -> bool:
    """Whether a numeric leaf of a legacy particle stage (path below the stage, decl spelling) is a length, by the
    unit Eternal's reflection gives its field (``eternal.read.typeinfo``; ``{{ units = m }}``, ``m / s``,
    ``m / ( s * s )``).  Keyed on Eternal's type data for every field of idParticleStage: size, speed, offset,
    spawn location, distribution, gravity, acceleration, bounds, boundsExpansion, cameraOffset, a trail's
    segmentLength, the distance and emission-rate scales, the LOD radius; not pivotOffset (a fraction of the
    sprite, no unit; 2016's own decls write -0.6 to 0.8), aspectRatio, rotation or variance.  Checked on every
    stage of the first ported demon's 84 particles and against 2016's stock medians (cameraOffset -25 units, segmentLength 8,
    boundsExpansion 600); grade read."""
    from mounts.doom_eternal.eternal.read import typeinfo

    return typeinfo.unit_of("idParticleStage", path) in typeinfo.LENGTH_UNITS


# A custom path's parms that are lengths, by path type: both games add the path to the particle's position with the
# same formulas (2016 0x1419B8080, Eternal FUN_14195E3F0; read): HELIX x += cos(2 pi U + p3 a) p0, y += sin(..) p1,
# z += U' p2 + p4 a (p3 radians a second); FLIES on a sphere of radius p2 (p0, p1 angular rates); ORBIT radius p0
# (p1 a rate); DRIP z -= p0 a. Eternal's reflection gives these parms no unit; they add into the position beside
# `offset` (metres), and a helix stage's recorded bounds reach offset + p2 exactly (inferred from that).
_PATH_LENGTHS = {"PPATH_HELIX": {0, 1, 2, 4}, "PPATH_FLIES": {2}, "PPATH_ORBIT": {0}, "PPATH_DRIP": {0}}


def _stage_is_length(stage: Node, path: tuple[str, ...]) -> bool:
    """stage_length with the two fields whose unit depends on the stage: a trail's segmentLength is the time between
    its segments in seconds (2016 0x1419B65F0, Eternal FUN_14195D130: step = segmentLength x aspectRatio /
    (numTrails + 1) seconds; read), a length only for POR_AIMED (2016 0x1419B33C0, Eternal FUN_141959D40), whatever
    Eternal's reflection says ("length of segment {{ units = m }}"); a custom path's parms by its type
    (_PATH_LENGTHS)."""
    if path[:2] == ("orientation", "segmentLength"):
        return unquote(stage.scalar("orientation", "type") or "") != "POR_TRAIL"
    if path[:2] == ("customPath", "parms") and len(path) >= 4 and path[2].startswith("parms["):
        kind = unquote(stage.scalar("customPath", "type") or "")
        return path[3] in ("val0", "val1") and int(path[2][6:-1]) in _PATH_LENGTHS.get(kind, ())
    return stage_length(".".join(path))


def idcolor_linear(x: float) -> float:
    """One channel of a DOOM Eternal ``idColor`` as the game holds it after reading its decl text.

    Eternal's reflected-type serializer has a handler of its own for the type ``idColor`` (registered beside
    ``idVec4``'s plain one in FUN_141dc6280: FUN_141dcbdd0): reading, it passes r, g and b through FUN_140356240, the
    exact sRGB decode clamped to 0..1 (x / 12.92 up to 0.04045, else ((x + 0.055) / 1.055) ^ 2.4); writing, through
    its inverse (FUN_140356080). Only ``com_production`` (default 0; the data build's mode, which stops the process on
    a fatal error) turns it off, so the data build passes the authored text through and the game decodes it: every
    ``idColor`` of a decl is sRGB in its text and linear in the game. Alpha is not converted. Read in DOOM Eternal
    25216728; checked on data: the one stage both games ship under one name with a constant colour
    (gore/flesh_blood_drip_med) holds DOOM 2016's sRGB baseColor numbers unchanged in Eternal's initialColor, which
    Eternal's old-format fix-up (FUN_141967560) had decoded in memory. Grade: read (the direction of the two modes
    inferred from that stage)."""
    if not x > 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


def idcolor_srgb(x: float) -> float:
    """The inverse of ``idcolor_linear``: the sRGB number whose decode is ``x`` (clamped to 0..1). For a value DOOM
    2016 decodes on its own and Eternal does not."""
    if not x > 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    return x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1.0 / 2.4) - 0.055


def linear_idcolors(stage: Node) -> int:
    """Rewrite, in place, every ``idColor`` of an Eternal particle stage as the linear colour the game holds
    (``idcolor_linear``); returns how many blocks changed. Which blocks are ``idColor`` comes from Eternal's reflection
    (``typeinfo.lookup`` on idParticleStage: ten of them, the colour gradient's initial colour and stops, fadeColor,
    the emissive mask colours and the explosion gradients, in the legacy and the NEW blocks alike), not from a list.

    For a stage Snapmap+'s particle program draws: that program takes the vertex colour and its material colours
    linear, as Eternal's does. A stage DOOM 2016's own program draws keeps the text: 2016 decodes its vertex colour
    itself (uberParticles: DeGamma(vertex.color)), so its decl holds sRGB as Eternal's text does."""
    done = 0

    def walk(node: Node, path: str) -> None:
        nonlocal done
        for c in node.children:
            if not c.is_block:
                continue
            sub = f"{path}.{c.key}" if path else c.key
            field, leaf = typeinfo.lookup("idParticleStage", sub)
            if field is not None and leaf is None and field.base == "idColor":
                hit = False
                for ch in c.children:
                    if not ch.is_block and ch.key in ("r", "g", "b"):
                        v = num(ch.value)
                        if v is not None:
                            ch.value = fmt(idcolor_linear(v))
                            hit = True
                done += hit
            else:
                walk(c, sub)

    walk(stage, "")
    return done


def _prep_legacy(stage: Node) -> None:
    # a stage that draws a mesh per particle (staticData): its size multiplies the mesh's vertices per axis in both
    # games (Eternal's wave front: 1, 1..3, 0.2..1.35 on a mesh of half a metre; 2016's water wake: 0.4..1 on a
    # mesh of 186 units), so it is no length; the mesh itself is carried in units
    props = stage.get("systemProperties")
    mesh = props is not None and bool(unquote(props.scalar("staticData") or ""))
    # The source initializer sets both endpoints to 0.1 on all three axes
    # (25216728 14196480F). Both 2016 initializers set them to 4 instead
    # (13954591 VK 1418EE25F, GL 1418E434F). For a mesh this is a 40x
    # error on every omitted component. Materialize before converting units.
    sizes = stage.ensure("size").ensure("size")
    for i in range(3 if mesh else 1):
        axis = sizes.ensure(f"size[{i}]")
        for endpoint in ("val0", "val1"):
            if axis.get(endpoint) is None:
                axis.children.append(kv(endpoint, "0.1"))

    def walk(node: Node, anc: tuple[str, ...]) -> None:
        has_calc = any(c.key == "calcType" for c in node.children)
        for c in list(node.children):
            if c.is_block:
                walk(c, anc + (c.key,))
                continue
            if c.key == "editCalcType":
                node.children.remove(c)
                mapped = _CALC.get(unquote(c.value))
                if mapped and not has_calc:
                    node.children.append(kv("calcType", q(mapped)))
            elif num(c.value) is not None and _stage_is_length(stage, anc + (c.key,)):
                if not (mesh and anc[:1] == ("size",)):
                    c.value = length(c.value)
    walk(stage, ())
    light = stage.get("light")
    if light is not None and light.scalar("isLight") == "true":
        props = stage.ensure("systemProperties")
        props.children.append(kv("isLight", "true"))
        # A light stage with no material is drawn by Eternal with the default point light (a light's NULL material:
        # "either lights/defaultPointLight or lights/defaultProjectedLight", the reflected doc of Eternal's light
        # material); 2016 gives a stage without one its default PARTICLE material, which is no light material (all
        # 474 light stages the game ships name one). The demon's muzzle flash and rocket impact flash lights.
        if props.get("material") is None:
            props.children.append(kv("material", q("lights/defaultpointlight")))
        # Eternal's light stages carry their strength in light.intensity (none of them has a brightness); 2016's
        # light stages have only colorAttributes.brightness (2 to 15 on the game's own): the same parm, carried
        # field for field under 2016's key.
        inten = light.get("intensity")
        ca = stage.ensure("colorAttributes")
        if inten is not None and ca.get("brightness") is None and any(c.key == "val0" for c in inten.children):
            ca.children.append(block("brightness", *[kv(c.key, c.value) for c in inten.children if not c.is_block]))
    ca = stage.get("colorAttributes")
    if ca is not None:
        color = ca.get("color")
        if color is not None:
            ca.children.remove(color)
            init = color.get("initialColor")
            if init is not None:
                base = ca.ensure("baseColor")
                for i, ch in enumerate("rgba"):
                    v = init.scalar(ch, default="1")
                    slot = base.ensure(f"baseColor[{i}]")
                    slot.children = [c for c in slot.children if c.key not in ("val0", "val1")]
                    slot.children[:0] = [kv("val0", v), kv("val1", v)]
        fade = ca.get("fadeColor")
        if fade is not None:
            for c in fade.children:
                c.key = {"r": "x", "g": "y", "b": "z", "a": "w"}.get(c.key, c.key)


def _val(node: Node | None, default: str | None = None) -> str | None:
    if node is None:
        return default
    return node.scalar("baseValue", default=default)


def _modifiers(node: Node | None) -> list[tuple[str, Node]]:
    """(class name, object block) of a NEW scalar's modifiers."""
    out = []
    mods = node.find("modifiers") if node is not None else None
    for m in (mods.children if mods else []):
        if m.is_block:
            out.append((unquote(m.scalar("className")) or "", m.get("object") or Node("object", children=[])))
    return out


def _range(node: Node | None, base: float) -> tuple[float, float]:
    """The value range of a NEW scalar per particle: a random modifier's min and max, a variance's
    base x (1 - variance) .. base x (1 + variance) (``motion.variance_range``: Eternal's modifier is
    1 + variance x (2u - 1), read)."""
    return variance_range(node, base)


# ------------------------------------------------------------------ curve tables
def hoist_tables(ctx: Ctx, edit: Node, name: str, src: str) -> list[str]:
    """Gather the stages' ``tableDecls`` into the decl's own list and renumber every ``tableIdx`` of each stage.

    Returns the Eternal names of the tables the decl now lists, in order.  A table this mod cannot write (not in
    the Eternal source) is left out: its parms lose their ``tableIdx`` and that is recorded (2016 then gives such
    a curve parm its ``val1``, as Eternal does for a table that is not there)."""
    stages = edit.get("stages")
    order: list[str] = []
    raw = getattr(ctx, "raw_decls", None)
    if raw is None:
        raw = ctx.raw_decls = {}
    for st in (stages.children if stages is not None else []):
        if not st.is_block or not st.key.startswith("item["):
            continue
        td = st.get("tableDecls")
        local: dict[int, str] = {}
        for c in (td.children if td is not None else []):
            m = re.match(r"^item\[(\d+)\]$", c.key)
            if m and not c.is_block:
                local[int(m.group(1))] = unquote(c.value) or ""
        usable: dict[int, int] = {}
        for i, table in sorted(local.items()):
            if ("table", table) not in raw:
                # Two actors can use the same effect with different closure
                # depths. Consult the same archive reader as the particle.
                text = ctx.src.text("table", table) if table and ctx.src.has("table", table) else None
                assets = getattr(getattr(ctx, "effects", None), "assets", None)
                if table and not text and assets is not None:
                    text = assets.decl_text("table", table)
                if not text:
                    ctx.drop(name, "particle", f"edit.stages.{st.key}.tableDecls.item[{i}]", q(table), src,
                             "the curve table is not in the Eternal source")
                    continue
                raw[("table", table)] = table_text(text)
                ctx.row(table, "table", "", None, f"table/{table}", "", None,
                        "Eternal table (times, values, _min, _max) -> 2016 table text; points are the looked-up values")
            if table not in order:
                order.append(table)
            usable[i] = order.index(table)

        def renumber(node: Node, path: str) -> None:
            for c in list(node.children):
                if c.is_block:
                    if c.key != "tableDecls":
                        renumber(c, f"{path}.{c.key}")
                elif c.key in ("tableIdx", "table2Idx"):
                    old = int(num(c.value) or 0)
                    if old in usable:
                        c.value = str(usable[old])
                    else:
                        node.children.remove(c)
                        ctx.drop(name, "particle", f"{path}.{c.key}", str(old), src,
                                 "names no table of its stage" if old not in local else "its table is not carried")
        renumber(st, f"edit.stages.{st.key}")
    if order:
        old = edit.get("tableDecls")
        if old is not None:
            edit.children.remove(old)
        edit.children.insert(0, block("tableDecls", kv("num", len(order)),
                                      *[kv(f"item[{i}]", q(PREFIX + t)) for i, t in enumerate(order)]))
        ctx.note("particle curve tables", f"{name}: {len(order)} table(s) listed per stage",
                 "listed once in the decl (edit.tableDecls), each stage's tableIdx renumbered; the tables are this "
                 "mod's own table decls")
    return order


def curve_knots(text: str) -> list[tuple[float, float]]:
    """(time, value) knots of an Eternal table decl (``times[i]`` and ``values[i]``; an index left out is 0)."""
    times, values = {}, {}
    for m in re.finditer(r"\b(times|values)\[(\d+)\]\s*=\s*([-0-9.eE]+)", text):
        (times if m.group(1) == "times" else values)[int(m.group(2))] = float(m.group(3))
    n = max(list(times) + list(values) + [0]) + 1
    return [(times.get(i, 0.0), values.get(i, 0.0)) for i in range(n)]


def fade_fractions(knots: list[tuple[float, float]]) -> tuple[float, float]:
    """2016 fades by two fractions of the particle's life. An opacity shape is carried as a linear rise to its
    peak and a linear fall from it: (fadeInFraction, fadeOutFraction); a side that starts or ends above half
    the peak does not fade."""
    if not knots:
        return 0.0, 0.0
    peak_t, peak = max(knots, key=lambda k: k[1])
    if peak <= 0:
        return 0.0, 0.0
    first, last = knots[0][1], knots[-1][1]
    fade_in = peak_t if first < 0.5 * peak else 0.0
    fade_out = (1.0 - peak_t) if last < 0.5 * peak else 0.0
    return max(0.0, min(1.0, fade_in)), max(0.0, min(1.0, fade_out))


def _shape(ctx: Ctx, node: Node | None) -> tuple[list[tuple[float, float]] | None, tuple[float, float] | None, str]:
    """The over-life shape a NEW scalar's modifiers give: (knots, (fadeIn, fadeOut) given outright, how)."""
    for cls, obj in _modifiers(node):
        if cls == "idParticleScalarModifierLinearRamp":
            a, b = num(obj.scalar("initialValue", default="0")) or 0.0, num(obj.scalar("finalValue", default="0")) or 0.0
            return [(0.0, a), (1.0, b)], None, f"ramp {fmt(a)} to {fmt(b)}"
        if cls == "idParticleScalarModifierFadeInOut":
            return None, (num(obj.scalar("fadeIn", default="0")) or 0.0, num(obj.scalar("fadeOut", default="0")) or 0.0), "fade in/out"
        if cls == "idParticleScalarModifierCurve":
            table = unquote(obj.scalar("curve")) or ""
            if table and ctx.src.has("table", table):
                off = num(obj.scalar("offset", default="0")) or 0.0
                return [(t, v + off) for t, v in curve_knots(ctx.src.text("table", table))], None, f"curve {table}"
            return None, None, f"curve {table} (table not in the inventory)"
    return None, None, ""


def _life_shape(ctx: Ctx, node: Node | None):
    """The modifier of a NEW scalar that 2016's parm computes exactly: ("curve", table, offset) for a curve over the
    particle's life whose table is in the source, ("ramp", initial, final) for a linear ramp over it; else None."""
    for cls, obj in _modifiers(node):
        if obj.scalar("functionOf") is not None:
            continue                                    # a shape over the cycle's age: 2016's parm runs on the particle's
        if cls == "idParticleScalarModifierLinearRamp":
            return ("ramp", num(obj.scalar("initialValue", default="0")) or 0.0, num(obj.scalar("finalValue", default="0")) or 0.0)
        if cls == "idParticleScalarModifierCurve":
            table = unquote(obj.scalar("curve")) or ""
            if table and ctx.src.has("table", table):
                return ("curve", table, num(obj.scalar("offset", default="0")) or 0.0)
    return None


def _shape_peak(ctx: Ctx, shape) -> float:
    """The largest factor an exact life shape (``_life_shape``) reaches, at least 1: a ramp's larger end, a curve's
    highest knot plus its offset."""
    if shape is None:
        return 1.0
    if shape[0] == "ramp":
        return max(1.0, abs(shape[1]), abs(shape[2]))
    knots = curve_knots(ctx.src.text("table", shape[1]))
    return max([1.0] + [abs(v + shape[2]) for _, v in knots])


def _shape_end(ctx: Ctx, shape) -> float:
    """The factor an exact life shape (``_life_shape``) has at the particle's death (1 without one): a ramp's final
    value, a curve's last knot plus its offset."""
    if shape is None:
        return 1.0
    if shape[0] == "ramp":
        return shape[2]
    knots = curve_knots(ctx.src.text("table", shape[1]))
    return (knots[-1][1] if knots else 1.0) + shape[2]


def _shaped(parm: Node, shape, base: float, tables: list[str]) -> None:
    """Write base x shape into a parm block: val0, val1, the table index of its stage and the calc type."""
    if shape[0] == "ramp":
        parm.children += [kv("val0", fmt(base * shape[1])), kv("val1", fmt(base * shape[2])),
                          kv("calcType", q("PARTICLE_CALC_PARAMETRIC_EVAL"))]
    else:
        if shape[1] not in tables:
            tables.append(shape[1])
        parm.children += [kv("val0", fmt(base)), kv("val1", fmt(base * shape[2])),
                          kv("tableIdx", tables.index(shape[1])), kv("calcType", q("PARTICLE_CALC_CURVE_GENERIC"))]


_DIST = {"PDIST_GPU_SPHERE": "PDIST_SPHERE", "PDIST_GPU_SPHERE_SURFACE": "PDIST_SPHERE_SURFACE",
         "PDIST_GPU_CYLINDER": "PDIST_CYLINDER", "PDIST_GPU_CYLINDER_SURFACE": "PDIST_CYLINDER_SURFACE",
         "PDIST_GPU_BOX": "PDIST_RECT", "PDIST_GPU_BOX_SURFACE": "PDIST_RECT_SURFACE",
         "PDIST_GPU_RECT_SURFACE": "PDIST_RECT_SURFACE"}
# NEW blocks the rebuild reads; any other NEW block of a stage is listed as not carried
_NEW_READ = ("systemPropertiesNEW", "sizeNEW", "colorNEW", "velocityConeNEW", "velocitySphereNEW", "velocityOffsetNEW", "offsetNEW",
             "texAnimationNEW", "textureTransformNEW", "rotationNEW", "gravityNEW", "accelerationNEW",
             "spawnDistributionNEW", "renderingNEW", "screenSizeNEW", "soundNEW",
             # the forces (motion.new_motion): carried as Snapmap+'s simulated motion, or named as not carried
             "vortexNEW", "brownianMotionNEW", "vortexGridNEW", "velocityFieldNEW", "attractorNEW", "emitterDragNEW",
             "collisionNEW", "planeConstraintNEW", "velocityInheritNEW",
             # a parent's children (rules/effects/children.py)
             "spawnChildren1NEW", "spawnChildren2NEW", "spawnChildren3NEW", "spawnChildren4NEW")


# A NEW stage's size on screen, clamped by ``screenSizeNEW`` {minPixels, maxPixels} (stage+0xe30, +0xe34; the reset
# leaves both 0, no clamp). The compile pushes culling command 3 {3, min, max} after the size and alignment commands
# (FUN_14192c2a0 -> FUN_14196a880); ``gpuparticleculling`` (case 3) measures the particle in pixels as
# |p4| / (distance x 0.7854 / H), H the render height (``renderviewsize.y``, inferred), clamps that to [min, max],
# scales p4 by the ratio, and fades alpha by sat(pixels^2 / min^2) (read). |p4| is the size's vector (size, size,
# size) with x times the stretch: size x sqrt(2 + stretch^2). A stage whose size is past maxPixels at every distance
# it is seen from is drawn at maxPixels: its world size grows with its distance. DOOM 2016's ``distanceScale`` scales
# a quad's size by lerp(nearScale, farScale, t), t = (distance from the view - nearDist) / (farDist - nearDist) clamped
# to 0 .. 1 (the view-facing and aimed quad builders, VK 0x1419B3D90 and 0x1419B33C0: stage+0x1B8 .. 0x1C4; read):
# nearDist 0 at scale 0 and farDist at scale 1, farDist the distance where the stage leaves the clamp, draws the
# clamp's size up to it and the stage's own beyond. Taken at a 1080-line picture (Eternal's clamp is in pixels, so
# its world size follows the resolution). minPixels (an enlargement of far, small particles, and their fade) is not
# carried.
SCREEN_LINES = 1080
SCREEN_ANGLE = 0.7854                    # the culling program's constant: the picture's height in radians


def _screen_size(stage: Node, size_m: float) -> tuple[Node | None, list[str]]:
    """2016's ``distanceScale`` for a NEW stage's ``screenSizeNEW`` maxPixels (see above; None without one), and what
    of the clamp is not carried."""
    ss = stage.get("screenSizeNEW")
    if ss is None:
        return None, []
    lo = num(ss.scalar("minPixels") or "0") or 0.0
    hi = num(ss.scalar("maxPixels") or "0") or 0.0
    lost = [f"the screen size's minimum of {fmt(lo)} pixels (far particles enlarged and faded) not carried"] if lo else []
    if hi <= 0 or size_m <= 0:
        return None, lost
    st_node = stage.find("sizeNEW", "stretch")
    stretch = num(_val(st_node, "1")) if st_node is not None else 1.0
    stretch = 1.0 if stretch is None else stretch
    extent = size_m * math.sqrt(2.0 + stretch * stretch)
    far_m = extent * SCREEN_LINES / (hi * SCREEN_ANGLE)       # beyond it the stage is under maxPixels
    node = block("distanceScale", kv("nearDist", "0"), kv("farDist", fmt(far_m * UNITS_PER_METRE)),
                 kv("nearScale", "0"), kv("farScale", "1"))
    return node, lost + [f"the screen size's maximum of {fmt(hi)} pixels drawn as a size growing with the distance "
                         f"up to {fmt(far_m)} m (a 1080-line picture)"]


def _rebuild_new(ctx: Ctx, stage: Node, name: str, src: str, carry: dict | None = None) -> Node:
    """Eternal NEW-system stage -> a legacy 2016 stage, block by block (see the module text).

    ``carry`` is given for a stage Snapmap+'s particle program draws: its ``overbright`` comes back there as a number
    for the program's own multiplier instead of going into 2016's colorAttributes.brightness (see the colour block)."""

    sp = stage.get("systemPropertiesNEW")
    out = Node(stage.key, children=[])
    for keep in ("bounds", "stageName"):
        n = stage.get(keep)
        if n is not None:
            n = n.copy()
            if keep == "bounds":
                _prep_bounds(n)                      # idBounds: metres (the legacy stage's bounds are converted alike)
            out.children.append(n)
    life = num(_val(sp.get("lifeTime") if sp else None, "1")) or 1.0
    # How many particles a cycle spawns (Eternal: prtSpawnMode_t RATE 0, the reset default, AMOUNT 1, INSTANT 2,
    # SURFACE 3; FUN_141c2a0e0 and FUN_141c29f90 spawn them; the stage reset FUN_141964320 gives emissionTime 1.0 and
    # cycles 0, unlimited): INSTANT spawns cpuSpawnRate at once; AMOUNT spawns cpuSpawnRate in all, spread over
    # emissionTime; RATE spawns cpuSpawnRate a second during emissionTime. A legacy stage spawns totalParticles a
    # cycle spread over spawnBunching of its particles' life (Eternal converts legacy stages to NEW the same way:
    # FUN_141966a40). Read.
    rate = num(_val(sp.get("cpuSpawnRate") if sp else None, "0")) or 0.0
    mode = unquote(sp.scalar("spawnMode") if sp else None) or "PSPAWN_MODE_RATE"
    emission = num(sp.scalar("emissionTime") if sp else None)
    emission = 1.0 if emission is None else emission
    # DOOM 2016's legacy cycle is the longest life plus deadTime, its spawn window spawnBunching of the longest life
    # (stage finalize 0x1417CCE30, per-particle loop 0x1419B1400; read): a RATE stage whose Eternal cycle
    # (emissionTime + deadTime) is shorter than that life runs several Eternal cycles in one 2016 cycle, so it spawns
    # their particles spread over the whole cycle (the average rate kept; a dead time inside it is not); a longer one
    # gets the rest of its cycle as 2016's deadTime.
    # A variance runs both ways (base x (1 +- variance), motion.variance_range). A particle whose life comes out at
    # or under zero lives one frame in Eternal (ADVANCE_TIME: age += dt / max(dt, life); read) and is not spawned
    # here: the count is scaled by the share of particles that live, and the life runs from 0.
    min_life, max_life = _range(sp.get("lifeTime") if sp else None, life)
    min_life, max_life = min(min_life, max_life), max(min_life, max_life)
    alive = 1.0 if min_life >= 0 or max_life <= min_life else max_life / (max_life - min_life)
    min_life = max(min_life, 0.0)
    dt = sp.get("deadTime") if sp else None                # a float in prtStagePropertiesNEW_t (a scalar block read too)
    dead = (num(_val(dt, "0") if dt is not None and dt.is_block else (dt.value if dt is not None else "0")) or 0.0)
    cycles = num(sp.scalar("cycles", default="0") if sp else "0") or 0.0
    dead16 = 0.0
    if mode == "PSPAWN_MODE_INSTANT":
        total, bunching = rate, 0.0
    elif mode == "PSPAWN_MODE_AMOUNT":
        total, bunching = rate, emission / max_life if max_life else 0.0
    else:
        cycle = emission + dead
        if cycle > 0 and cycle < max_life:
            per = max_life / cycle                      # Eternal cycles in one 2016 cycle
            total, bunching = rate * emission * per, 1.0
            if cycles:
                cycles = max(1.0, float(int(-(-cycles // per))))
        elif max_life and emission > max_life:
            # An emission window longer than the particles' life (a steady stream: the travel trail's 500 a second
            # over Eternal's default 1 s window, 0.1 s each): a 2016 cycle spreads its particles over at most one life,
            # so the window is written as emission / life 2016 cycles of rate x life particles each, Eternal's rate
            # and count kept (before: all 500 in the first 0.1 s of each second, ten times Eternal's at once). A dead
            # time between windows is spread over those cycles (its average kept; 2016's dead time is per cycle).
            per = emission / max_life
            total, bunching = rate * max_life, 1.0
            dead16 = dead / per
            if cycles:
                cycles = max(1.0, float(int(-(-(cycles * per) // 1))))
            if dead:
                ctx.note("particle stage approximations", f"{name} {stage.key}: dead time {fmt(dead)} s",
                         "spread over the emission window's 2016 cycles (2016's dead time is per cycle)")
        else:
            total, bunching = rate * emission, emission / max_life if max_life else 0.0
            dead16 = max(0.0, cycle - max_life)
    total = max(1, int(round(total * alive)))
    if mode == "PSPAWN_MODE_SURFACE":
        ctx.row(name, "particle", f"edit.stages.{stage.key}.systemProperties.totalParticles", str(total), src,
                f"edit.stages.{stage.key}.systemPropertiesNEW.spawnMode", q(mode),
                "legacy emitter count only; the source schedules births on the owner's rendered surface")
    props = block("systemProperties",
                  kv("material", q(sp.scalar("material").strip('"')) if sp and sp.scalar("material") else '""'),
                  kv("totalParticles", total), kv("cycles", fmt(cycles)),
                  block("particleLife", kv("val0", fmt(min_life)), kv("val1", fmt(max_life))),
                  kv("spawnBunching", fmt(min(1.0, bunching))))
    if dead16 > 0:
        props.children.append(block("deadTime", kv("val0", fmt(dead16)), kv("val1", fmt(dead16))))
    out.children.append(props)
    if bunching > 1.0:
        ctx.note("particle stage approximations", f"{name} {stage.key}: emission window {fmt(emission)} s",
                 f"longer than the particles' life {fmt(life)} s: a legacy stage spreads a cycle over one life")
    # the NEW system's camera offset (renderingNEW.cameraOffset: "camera offset", no unit in its reflection) is the
    # legacy stage's systemProperties.cameraOffset ("move the particles towards or away from the camera", units m):
    # carried as that length (inferred: same name and use, the NEW field's comment states no unit)
    cam = stage.find("renderingNEW", "cameraOffset")
    if cam is not None and not cam.is_block and num(cam.value):
        props.children.append(kv("cameraOffset", length(cam.value)))
    approx: list[str] = []
    tables: list[str] = []                               # the curve tables this stage's parms index (its tableDecls)
    size_m, size_shape, speed_m = 0.0, None, 0.0         # for the velocity stretch (the orientation block below)
    # texture flips: the same words in both systems
    tt = stage.get("textureTransformNEW")
    for key in ("textureFlipS", "textureFlipT"):
        if tt is not None and tt.scalar(key) is not None:
            props.children.append(kv(key, tt.scalar(key)))
    # size: the base value, its random range, and a ramp or curve over the particle's life
    # A scalar the text leaves without a baseValue holds the stage reset's (FUN_141964320, read): size 0.02 m,
    # stretch 1, overbright 1, opacity 1. A stage with no size at all is 0.02 m too (2016's own default is 4 units).
    size = stage.find("sizeNEW", "size")
    if size is None:
        size_m = 0.02
        out.children.append(block("size", block("size", block("size[0]", kv("val0", fmt(0.02 * UNITS_PER_METRE)),
                                                              kv("val1", fmt(0.02 * UNITS_PER_METRE))))))
    if size is not None:
        s = num(_val(size, "0.02")) or 0.0
        knots, _, how = _shape(ctx, size)
        lo, hi = _range(size, s)
        slot = block("size[0]")
        exact = _life_shape(ctx, size)
        size_m, size_shape = s, exact
        if exact is not None:
            _shaped(slot, exact, s * UNITS_PER_METRE, tables)
            if hi != lo and s:
                slot.children.insert(2, kv("variance", fmt(hi / s - 1)))
        elif knots:
            slot.children += [kv("val0", fmt(s * knots[0][1] * UNITS_PER_METRE)), kv("val1", fmt(s * knots[-1][1] * UNITS_PER_METRE))]
            if hi != lo and s:
                slot.children.append(kv("variance", fmt(hi / s - 1)))
            slot.children.append(kv("calcType", q("PARTICLE_CALC_PARAMETRIC_EVAL")))
            approx.append(f"size {how} as its end values")
        else:
            slot.children += [kv("val0", fmt(lo * UNITS_PER_METRE)), kv("val1", fmt(hi * UNITS_PER_METRE))]
            if hi != lo:
                # 2016's size parm is PARTICLE_CALC_PARAMETRIC_EVAL unless the decl says otherwise (the stage reset
                # FUN_1418EDD30): val0 -> val1 over the particle's life. A range per particle is GENERIC (the parm
                # evaluator 0x1415E6280: val0 + (val1 - val0) x u; read).
                slot.children.append(kv("calcType", q("PARTICLE_CALC_GENERIC")))
        out.children.append(block("size", block("size", slot)))
    screen, lost_screen = _screen_size(stage, size_m)
    if screen is not None:
        out.children.append(screen)
    approx.extend(lost_screen)
    # colour: the first colour, the gradient's last colour as the fade colour, opacity and its shape as fades
    color = stage.find("colorNEW", "color", "initialColor")
    gradient = stage.find("colorNEW", "color", "gradient")
    opacity = stage.find("colorNEW", "opacity")
    over = _val(stage.find("colorNEW", "overbright"), "1") if stage.find("colorNEW", "overbright") is not None else None
    soft = stage.find("renderingNEW").scalar("softParticleAlphaScale") if stage.find("renderingNEW") is not None else None
    if any(v is not None for v in (color, gradient, opacity, over, soft)):
        ca = block("colorAttributes")
        first = color
        stops = [g for g in (gradient.children if gradient is not None else []) if g.is_block and g.get("color") is not None]
        if first is None and stops:
            first = stops[0].get("color")
        alpha = _val(opacity, "1") if opacity is not None else None
        alpha_shape = _life_shape(ctx, opacity) if opacity is not None else None
        # Eternal's opacity darkens the colour as well as fading it: the culling program's opacity command multiplies
        # all four channels (gpuparticleculling command 5, `p5 *= opacity`; the colour command 1 multiplies alpha by
        # the gradient's alpha only; read, R-FX9 section 2). On Snapmap+'s particle program, which takes the vertex
        # colour linear as Eternal's, r g b carry the opacity and its shape over life too; a stage 2016's own program
        # draws keeps its text colour (2016 decodes it: a factor there would not be Eternal's).
        fold = carry is not None and alpha is not None
        if first is not None or alpha is not None:
            base = block("baseColor")
            for i, ch in enumerate("rgba"):
                v = first.scalar(ch, default="1") if first is not None else "1"
                if ch == "a" and alpha is not None:
                    v = alpha
                if alpha_shape is not None and (ch == "a" or fold):
                    # opacity over life: the parm itself computes it (alpha; r g b on the program)
                    slot = block(f"baseColor[{i}]")
                    _shaped(slot, alpha_shape, (num(v) or 0.0) * ((num(alpha) or 0.0) if ch != "a" else 1.0), tables)
                    base.children.append(slot)
                    continue
                if fold and ch != "a":
                    v = fmt((num(v) or 0.0) * (num(alpha) or 0.0))
                base.children.append(block(f"baseColor[{i}]", kv("val0", v), kv("val1", v)))
            ca.children.append(base)
        if stops:
            # the last stop is the colour the particle ends on: 2016's fadeColor, r g b and its alpha. A component the
            # text leaves out is idColor's default 1 (the text omits defaults: a stop written { g; b; a = 0 } is red 1).
            # Its alpha times the opacity is fadeColor's w, unless 2016's alpha parm already computes the opacity
            # over life (then w stays 2016's 0: exact for a gradient that ends at alpha 0, the opacity's curve times
            # the fade otherwise).
            last = stops[-1].get("color")
            dim = (num(alpha) or 0.0) * _shape_end(ctx, alpha_shape) if fold else 1.0
            fade = block("fadeColor", *[kv(k, fmt((num(last.scalar(ch, default="1")) or 0.0) * dim) if fold
                                           else last.scalar(ch, default="1")) for k, ch in zip("xyz", "rgb")])
            if alpha_shape is None:
                fade.children.append(kv("w", fmt((num(last.scalar("a", default="1")) or 0.0) * (num(alpha) if alpha is not None else 1.0))))
            elif (num(last.scalar("a", default="1")) or 0.0) != 0.0:
                approx.append("opacity over life drawn times the colour gradient's fade (the gradient keeps its alpha)")
            ca.children.append(fade)
            if len(stops) > 2:
                approx.append(f"colour gradient of {len(stops)} stops as its first and last colour")
        if opacity is not None and alpha_shape is None:
            knots, given, how = _shape(ctx, opacity)
            fin, fout = given if given is not None else (fade_fractions(knots) if knots else (0.0, 0.0))
            if fin:
                ca.children.append(kv("fadeInFraction", fmt(fin)))
            if fout:
                ca.children.append(kv("fadeOutFraction", fmt(fout)))
            if knots and how.startswith("curve"):
                approx.append(f"opacity {how} as fade in {fmt(fin)} and fade out {fmt(fout)}")
            elif how and not knots and given is None:
                approx.append(f"opacity {how}: no fade written")
        if stops and ca.get("fadeInFraction") is None and ca.get("fadeOutFraction") is None:
            # Eternal runs the gradient over the particle's life from its first stop's time to its last's (the first
            # colour before, the last after; FUN_141961da0). 2016 blends fadeColor -> baseColor over fadeInFraction
            # and back over fadeOutFraction of the life, 0.1 and 0.25 when the decl is silent: the gradient's span is
            # written as the fade out, with no fade in.
            t0 = (num(stops[0].scalar("time", default="0")) or 0.0) if first is stops[0].get("color") else 0.0
            t1 = num(stops[-1].scalar("time", default="0")) or 0.0
            ca.children.append(kv("fadeInFraction", "0"))
            ca.children.append(kv("fadeOutFraction", fmt(min(1.0, max(0.0, t1 - t0)))))
            if t1 < 1.0:
                approx.append(f"colour gradient ending at {fmt(t1)} of the life: drawn ending at the life's end")
        if soft is not None:
            ca.children.append(kv("softParticleAlphaScale", soft))
        if over is not None:
            # Eternal multiplies the colour's r g b by overbright x its modifiers in float, alpha untouched, and keeps
            # the result past 1 (the culling program's colour command: p5 *= colour x vec4(o, o, o, 1); the vertex
            # colour is an 8-bit colour over its largest channel times that channel; read). 2016's
            # colorAttributes.brightness multiplies before the colour is clamped into the vertex's bytes, so a factor
            # over 1 is lost and the hue with it (overbright 5 on orange drew pale yellow). On Snapmap+'s program
            # the number goes to the program's own multiplier (carry) and 2016's parm keeps only the shape over life.
            over_shape = _life_shape(ctx, stage.find("colorNEW", "overbright"))
            base = num(over) or 0.0
            if carry is not None:
                # a shape over life that rises past 1 (a ramp from 2) would clip in the byte the same way: its peak
                # goes to the program's multiplier too and 2016's parm keeps the shape over its peak
                peak = _shape_peak(ctx, over_shape)
                carry["overbright"] = base * peak
                base = 1.0 / peak
            if over_shape is not None or carry is None:
                bright = block("brightness")
                if over_shape is not None:
                    _shaped(bright, over_shape, base, tables)
                else:
                    bright.children += [kv("val0", fmt(base)), kv("val1", fmt(base))]
                ca.children.append(bright)
        out.children.append(ca)
    # the flipbook: the legacy block's own fields
    ta = stage.get("texAnimationNEW")
    if ta is not None:
        t = block("texAnimation")
        for key in ("type", "numColumns", "numRows"):
            if ta.scalar(key) is not None:
                t.children.append(kv(key, ta.scalar(key)))
        rate = ta.get("rate")
        if rate is not None:
            r0 = num(_val(rate, "0")) or 0.0
            lo, hi = _range(rate, r0)
            t.children.append(block("rate", kv("val0", fmt(lo)), kv("val1", fmt(hi))))
        if ta.scalar("startFrame") is not None:
            t.children.append(kv("startFrame", ta.scalar("startFrame")))
        out.children.append(t)
    # the sprite's starting angle (the spin speed's unit is not known and is not carried)
    rot = stage.get("rotationNEW")
    ang = rot.get("angle") if rot is not None else None
    if ang is not None:
        a0 = num(_val(ang, "0")) or 0.0
        lo, hi = _range(ang, a0)
        if hi - lo >= 360.0:
            # an angle drawn over a whole turn or more (a random modifier on 360, up to 180 turns in the data): every
            # direction alike, which 2016's degrees write as one turn (exact for a whole number of turns)
            lo, hi = 0.0, 360.0
        out.children.append(block("initialRotation", block("initialAngle", block("initialAngle[0]", kv("val0", fmt(lo)),
                                                                                 kv("val1", fmt(hi))))))
        if rot.scalar("rotationSpeed") is not None:
            approx.append("rotation speed not carried")
    # Eternal's simulation commands (motion.new_motion, read). 2016's own keys say a straight launch and gravity
    # (the origin function adds -gravity x age^2, 0x1419B8080: age x (... + age x -gravity), no half; read: half
    # Eternal's gravity), and a stage they describe is written with them alone. Snapmap+'s simulated motion is
    # written, at the end of this function, for a stage they cannot describe: a force other than gravity, a speed
    # that differs per particle, a launch ball, or a length that follows the particle's speed. `simulate` here is
    # whether the product can move the stage at all: it moves quads, not a mesh per particle.
    # The emitter's scale (an fx item's size) needs no rule: 2016 scales the particle's whole place by it (the fx
    # item update, 0x1416F0240, writes the size to the particle model's scale; the origin function's axes carry it
    # for a transparency-sorted stage, the model's transform otherwise), as Eternal scales the birth place and each
    # step of the flight.
    motion, lost = new_motion(stage, UNITS_PER_METRE)
    simulate = not (sp is not None and bool(unquote(sp.scalar("staticData") or "")))
    grav = stage.get("gravityNEW")
    if not simulate:
        gone_forces = [f for f in forces(motion) if f != "acceleration" or stage.get("accelerationNEW") is not None]
        if gone_forces:
            lost.append("on a mesh particle: " + ", ".join(gone_forces))
    # where particles are born: the CPU shape of the same name
    dist = stage.get("spawnDistributionNEW")
    if dist is not None and unquote(dist.scalar("type")) not in _DIST:
        dist = None
    if dist is not None:
        d = block("distribution", kv("type", q(_DIST[unquote(dist.scalar("type"))])))
        sizes = dist.get("size")
        if sizes is not None:
            sl = block("size")
            for c in sizes.children:
                if c.is_block:
                    v = num(_val(c, "0")) or 0.0
                    lo, hi = _range(c, v)
                    sl.children.append(block(c.key, kv("val0", fmt(lo * UNITS_PER_METRE)), kv("val1", fmt(hi * UNITS_PER_METRE))))
            d.children.append(sl)
        out.children.append(d)
    # The launch velocity. Eternal's initialise program adds every velocity block a stage has (read): the cone
    # (VEL_CONE), a velocity inside a sphere (VEL_SPHERE: a random direction, radius x sqrt(u)), the sphere surface's
    # own velocityScale (the particle's offset from the sphere's centre x the scale) and velocityOffsetNEW (a
    # constant, in the emitter's axes).
    #
    # 2016 has one direction per stage and a speed parm per axis: its origin function multiplies the direction's
    # x, y and z by speed[0], speed[1] and speed[2] (0x1419B8080: dir.x x speed0, dir.y x speed1, dir.z x speed2; an
    # axis the decl leaves out is 0; read). A launch written on speed[0] alone moves along the emitter's x axis
    # only: the teleport's embers neither rose nor spread (R-FXC, the live frames). Each parm draws its own random
    # number, so a speed per particle cannot be three parms with a range: the three carry the range's mean size and
    # Snapmap+'s launch speed factor multiplies the launched velocity by a number drawn once per particle.
    #   - a cone is 2016's cone with the same mean polar angle (motion.cone_angle);
    #   - a sphere surface's velocityScale is PDIR_OUTWARD (away from the emitter's origin through the birth place:
    #     the sphere's centre when the stage has no offset) at the sphere's size x the scale;
    #   - a velocity sphere is Snapmap+'s launch ball (the same rule as Eternal's); on a mesh particle, which the
    #     product does not move, a cone of 180 degrees at two thirds of the radius (Eternal's mean);
    #   - velocityOffsetNEW is 2016's `acceleration` key in the emitter's axes: with its GENERIC calc type the origin
    #     function adds acceleration x age, a constant velocity (read).
    cone, sphere = stage.get("velocityConeNEW"), stage.get("velocitySphereNEW")
    has_cone = cone is not None and cone.get("speed") is not None
    has_sphere = sphere is not None and sphere.get("radius") is not None
    vscale = num(dist.scalar("velocityScale") or "0") if dist is not None and unquote(dist.scalar("type")) == "PDIST_GPU_SPHERE_SURFACE" else 0.0
    slot = None
    if has_cone:
        s0 = num(_val(cone.get("speed"), "0")) or 0.0
        slot = _range(cone.get("speed"), s0)
        pitch, jaw = (num(_val(cone.get(k), "0")) or 0.0 for k in ("pitchAngle", "jawAngle"))
        angle = cone_angle(_range(cone.get("pitchAngle"), pitch), _range(cone.get("jawAngle"), jaw))
        out.children.append(block("direction", block("parms", kv("parms[0]", fmt(angle)))))
    elif vscale:
        r0 = num(_val(dist.find("size", "size[0]"), "0.02")) or 0.0
        slot = tuple(v * vscale for v in _range(dist.find("size", "size[0]"), r0))
        out.children.append(block("direction", kv("type", q("PDIR_OUTWARD"))))
    if has_sphere:
        r0 = num(_val(sphere.get("radius"), "0")) or 0.0
        if simulate:
            motion.launch = abs(r0) * UNITS_PER_METRE
            if modifiers(sphere.get("radius")):
                approx.append("velocity sphere radius modifier (its base value is used)")
        elif slot is None and r0:
            out.children.append(block("direction", block("parms", kv("parms[0]", "180"))))
            slot = (2.0 * abs(r0) / 3.0, 2.0 * abs(r0) / 3.0)
    if slot is not None:
        lo, hi = min(slot), max(slot)
        ref = (lo + hi) / 2.0 if lo >= 0 or hi <= 0 or hi == lo else (lo * lo + hi * hi) / (2.0 * (hi - lo))
        if ref:
            v = fmt(ref * UNITS_PER_METRE)
            out.children.append(block("speed", block("speed", *[block(f"speed[{i}]", kv("val0", v), kv("val1", v)) for i in range(3)])))
            if hi != lo:
                if simulate:
                    motion.launch_lo, motion.launch_hi = lo / ref, hi / ref
                else:
                    approx.append(f"speed {fmt(lo)} .. {fmt(hi)} m/s per particle drawn at its mean size {fmt(ref)} m/s")
    voff = stage.get("velocityOffsetNEW")
    if voff is not None:
        slots, size2 = [], 0.0
        for i, key in enumerate(("offsetX", "offsetY", "offsetZ")):
            v0 = num(_val(voff.get(key), "0")) or 0.0
            lo, hi = _range(voff.get(key), v0)
            size2 += v0 * v0
            slots.append(block(f"acceleration[{i}]", *([kv("val0", fmt(lo * UNITS_PER_METRE)), kv("val1", fmt(hi * UNITS_PER_METRE))]
                                                       if lo or hi else [])))
        if size2:
            out.children.append(block("acceleration", block("acceleration", *slots)))
    speed_m = launch_speed(stage)                        # the mean size of the whole launch velocity, m/s
    off = stage.get("offsetNEW")                         # a place, in the emitter's axes (metres)
    slots = []
    for i, key in enumerate(("offsetX", "offsetY", "offsetZ")):
        node = off.get(key) if off is not None else None
        o0 = (num(_val(node, "0")) or 0.0) if node is not None else 0.0
        lo, hi = _range(node, o0) if o0 else (0.0, 0.0)
        slots.append(block(f"offset[{i}]", kv("val0", fmt(lo * UNITS_PER_METRE)), kv("val1", fmt(hi * UNITS_PER_METRE))) if lo or hi else None)
    if any(sl is not None for sl in slots):
        out.children.append(block("offset", block("offset", *[sl for sl in slots if sl is not None])))
    # A particle aligned to its velocity is 2016's POR_AIMED quad: as wide as its size and as long as aspectRatio x
    # orientation.segmentLength along its direction (0x1419B33C0). 2016's stage reset leaves segmentLength 0
    # (FUN_1418EDD30; all 647 aimed stages the game ships write one), so an aimed stage without it has no area and
    # draws nothing. Eternal's length (the culling program's commands, read): the size command gives x = size x
    # stretch x its modifiers, and for PALIGN_TYPE_VELOCITY_STRETCH the velocity command multiplies x by speed x 50
    # (speed in m/s: inferred from the simulation's units). 2016 cannot follow each particle's speed: the length is
    # written at the stage's mean spawn speed, and aspectRatio carries the size's own shape over life. A stage aligned
    # without stretch is as long as it is wide.
    align = unquote(sp.scalar("alignment") if sp else None)
    if align and "VELOCITY" in align:
        length_m = size_m
        if align == "PALIGN_TYPE_VELOCITY_STRETCH":
            st_node = stage.find("sizeNEW", "stretch")
            stretch = num(_val(st_node, "1")) if st_node is not None else 1.0
            length_m = size_m * (1.0 if stretch is None else stretch) * speed_m * 50.0
            if speed_m > 0 and simulate:
                # the length at the mean spawn speed is 2016's own; Snapmap+'s simulated motion draws each particle
                # that length x its own speed / the mean speed, as Eternal's velocity command does
                motion.stretch = 1.0 / (speed_m * UNITS_PER_METRE)
            approx.append(f"velocity stretch at the mean spawn speed {fmt(speed_m)} m/s: {fmt(length_m)} m long")
        out.children.append(block("orientation", kv("type", q("POR_AIMED")),
                                  kv("segmentLength", fmt(max(length_m, 0.0) * UNITS_PER_METRE))))
        if size_shape is not None:
            holder = out.find("size")
            if holder is not None:
                aspect = block("aspectRatio")
                _shaped(aspect, size_shape, 1.0, tables)
                holder.children.append(aspect)
    if tables:
        out.children.append(block("tableDecls", kv("num", len(tables)),
                                  *[kv(f"item[{i}]", q(t)) for i, t in enumerate(tables)]))
    named = forces(motion)
    needed = bool(motion.stretch or motion.launch or motion.launch_lo or motion.launch_hi or
                  [f for f in named if f != "acceleration"] or stage.get("accelerationNEW") is not None)
    if simulate and needed:
        write_motion(out, motion)
        ctx.note("particle simulated motion", f"{name} {stage.key}: " + (", ".join(named) or "no force") +
                 (", a speed per particle" if motion.launch_lo or motion.launch_hi else "") +
                 (", a launch ball" if motion.launch else "") +
                 (", stretched by its own speed" if motion.stretch else ""),
                 "Eternal's simulation commands written as Snapmap+'s simulated motion (vectorFieldGPU.repeat on the "
                 "CPU stage); a product without it draws the straight flight at the mean speed")
    elif grav is not None and grav.scalar("gravity") is not None:
        g = fmt((num(grav.scalar("gravity")) or 0.0) * UNITS_PER_METRE / 2.0)
        out.children.append(block("gravity", block("gravity", kv("val0", g), kv("val1", g)), kv("world", "true")))
    if lost:
        ctx.note("particle stage approximations", f"{name} {stage.key}: not carried", "; ".join(lost))
    sound = stage.get("soundNEW")
    if sound is not None:
        for field in sound.children or ():
            if field.key != "event":
                ctx.drop(name, "particle", f"edit.stages.{stage.key}.soundNEW.{field.key}", field.value, src,
                         "2016 plays the stage event on its FX item without per-particle sound parameters")
    gone = [c.key for c in stage.children if c.key.endswith("NEW") and c.key not in _NEW_READ]
    if gone:
        ctx.drop(name, "particle", f"edit.stages.{stage.key}", ", ".join(gone), src,
                 "Eternal NEW-system blocks with no 2016 form (spawn children, fields, collision, limits)")
    if approx:
        ctx.note("particle stage approximations", f"{name} {stage.key}: Eternal's NEW-system values",
                 "; ".join(approx))
    return out


# ------------------------------------------------------------------ the stage's shading
# DOOM Eternal shades a CPU particle stage by the stage's own render mode (the material's particleuberparms1.x only
# when the stage names none: OLD_MATERIAL, the default) and per-stage constants (read: FUN_1419539f0 writes them into
# per-surface overrides; uberparticles frag 9917-9931, 10293-10314, 10517; work/TFX/h2). 2016 shades by the material,
# so a stage is drawn with Snapmap+'s particle shading (doom2016.effects.materials.particle_look, a look particle) on a material
# variant holding its constants; a liquid or lava stage keeps 2016's own blood program, a distortion or a light stage
# its own.
_OLD_MODES = {"PRENDER_MODE_OLD_UNLIT": 0, "PRENDER_MODE_OLD_LIT": 1, "PRENDER_MODE_OLD_LIQUID": 2,
              "PRENDER_MODE_OLD_LAVA": 3, "PRENDER_MODE_OLD_EXPLOSION": 4, "PRENDER_MODE_OLD_MATERIAL": 5}
# prtRenderMode_t (the NEW system; the reflection enum table at 0x143ae9750) -> the shader's OLD mode
_NEW_MODES = {"PRENDER_MODE_LIT": 1, "PRENDER_MODE_UNLIT": 0, "PRENDER_MODE_LIQUID": 2, "PRENDER_MODE_UNLIT_LIQUID": 2,
              "PRENDER_MODE_EXPLOSION": 4}


def _colour(node: Node | None, default: tuple) -> tuple:
    out = list(default)
    for i, ch in enumerate("rgb"):
        v = num(node.scalar(ch)) if node is not None and node.scalar(ch) is not None else None
        if v is not None:
            out[i] = v
    return tuple(out)


def _f(node: Node | None, key: str, default: float) -> float:
    v = num(node.scalar(key)) if node is not None and node.scalar(key) is not None else None
    return default if v is None else v


def stage_shading(ctx: Ctx, stage: Node) -> dict | None:
    """The Eternal shading of one particle stage, for Snapmap+'s particle program, or None when 2016's own program
    draws it (a light stage, a liquid or lava stage, a material outside Eternal's uber particle templates).

    Legacy (CPU) stage, rendering.*: renderMode (default OLD_MATERIAL: the material's particleuberparms1.x),
    emissiveMultiplier (default 0), emissiveMaskMultiplier (0), emissiveMaskColor (1 1 1), explosionGradient2 and 3
    (0 0 0), nearFadeBegin / EndDistance (1.0 / 0.5 m), depthOffsetScale (0); colorAttributes.softParticleAlphaScale
    (1; a fade distance in metres, clamped to 0.01..100). The stage reset FUN_141964320 gives every default; read.
    An explosion takes gradient2 and gradient3 as its two tint colours and its emissive scale as 1.

    NEW-system stage (rebuilt here as a legacy stage), renderingNEW.*: mode (default LIT), emissiveMultiplier (1),
    emissiveMaskMultiplier (0), emissiveMaskColor and Color2 (1 1 1), nearFade (1.0 / 0.1 m), softParticleAlphaScale
    (1, metres, unclamped), depthOffsetScale (0), alphaFade (1: linear opacity), useLightAtlas (false); and
    systemPropertiesNEW.emissive (0), the brightness term k the legacy stage takes from 200 genericParm[0]. Without
    the light atlas Eternal lights such a stage per vertex: LIT is c (Lv + k)(1 + k), UNLIT c (1 + k)^2; the program
    draws Lv from 2016's particle light atlas (inferred: both the light at the particle), the (1 + k) as the lit
    scale or folded into genericParm[0]. Grades: read (both paths, the defaults, the enum), inferred (the atlas for
    the vertex light)."""
    new = stage.scalar("newSystem") == "true"
    if not new and stage.scalar("light", "isLight") == "true":
        return None
    sp = stage.get("systemPropertiesNEW" if new else "systemProperties")
    mat = unquote(sp.scalar("material") or "") if sp is not None else ""
    if not mat or mat in LIGHTS:
        return None
    try:
        template, parms, passes = ctx.effects._merged(mat)
    except KeyError:
        return None
    prog = passes.find("MATERIALPASS_BLEND", "prog") if passes is not None else None
    prog = unquote(prog.value) if prog is not None and not prog.is_block else None
    if template not in ctx.effects.PROGRAM_TEMPLATES and prog != "uberparticles":
        return None
    m = UNITS_PER_METRE
    notes: list[str] = []
    if not new:
        r = stage.get("rendering")
        mode = _OLD_MODES.get(unquote(r.scalar("renderMode")) if r is not None and r.scalar("renderMode") else "", 5)
        why = unquote(r.scalar("renderMode")) if r is not None and r.scalar("renderMode") else "the material's mode"
        if mode == 5:
            uber = parms.get("particleuberparms1")
            mode = int(num(uber.scalar("x")) or 0) if uber is not None and uber.is_block else 0
        if mode not in (0, 1, 4):
            return None
        soft = min(max(_f(stage.get("colorAttributes"), "softParticleAlphaScale", 1.0), 0.01), 100.0)
        mask = _colour(r.get("emissiveMaskColor") if r is not None else None, (1.0, 1.0, 1.0))
        g2 = _colour(r.get("explosionGradient2") if r is not None else None, (0.0, 0.0, 0.0))
        g3 = _colour(r.get("explosionGradient3") if r is not None else None, (0.0, 0.0, 0.0))
        out = dict(mode=mode, emissive_mult=_f(r, "emissiveMultiplier", 0.0), mask_mult=_f(r, "emissiveMaskMultiplier", 0.0),
                   depth_offset=_f(r, "depthOffsetScale", 0.0) * m, near_begin=_f(r, "nearFadeBeginDistance", 1.0) * m,
                   near_end=_f(r, "nearFadeEndDistance", 0.5) * m, soft=soft * m, lit_scale=1.0,
                   colour=g2 if mode == 4 else mask, colour2=g3, why=why)
        if mode == 4:
            out["mask_mult"] = 1.0
    else:
        r = stage.get("renderingNEW")
        word = unquote(r.scalar("mode")) if r is not None and r.scalar("mode") else "PRENDER_MODE_LIT"
        mode = _NEW_MODES.get(word, 1)
        if mode not in (0, 1, 4):
            return None
        k = _f(sp, "emissive", 0.0)
        atlas = (r.scalar("useLightAtlas") if r is not None else None) == "true"
        gp0 = k / 200.0
        lit_scale = 1.0
        if not atlas and mode == 1:
            lit_scale = 1.0 + k
            notes.append("NEW stage lit per vertex in Eternal: 2016's light atlas stands in for the vertex light")
        elif not atlas and mode == 0:
            gp0 = ((1.0 + k) ** 2 - 1.0) / 200.0
        elif not atlas and mode == 4 and k:
            notes.append(f"NEW explosion lit per vertex with emissive {k:g}: the vertex term (Lv + k) is drawn as the "
                         "atlas light alone")
        if gp0 > 1.0:
            notes.append(f"brightness term {gp0 * 200:g} past genericParm's byte (200): clamped")
            gp0 = 1.0
        out = dict(mode=mode, emissive_mult=_f(r, "emissiveMultiplier", 1.0), mask_mult=_f(r, "emissiveMaskMultiplier", 0.0),
                   depth_offset=_f(r, "depthOffsetScale", 0.0) * m, near_begin=_f(r, "nearFadeBeginDistance", 1.0) * m,
                   near_end=_f(r, "nearFadeEndDistance", 0.1) * m,
                   soft=max(_f(r, "softParticleAlphaScale", 1.0), 0.01) * m, lit_scale=lit_scale,
                   colour=_colour(r.get("emissiveMaskColor") if r is not None else None, (1.0, 1.0, 1.0)),
                   colour2=_colour(r.get("emissiveMaskColor2") if r is not None else None, (1.0, 1.0, 1.0)),
                   gp0=gp0, gp3=_f(r, "alphaFade", 1.0), why=word)
        begin, end = _f(r, "farFadeBeginDistance", 0.0), _f(r, "farFadeEndDistance", 0.0)
        if end > 0 and end > begin:
            out["farfade"] = (begin * m, end * m)
        if mode == 1 and out["mask_mult"]:
            out["glowmaskcolour2"] = out["colour2"]
    out["notes"] = notes
    out["material"] = mat
    return out


# A legacy stage's material when its decl names none: the stage reset (FUN_141964320) sets it to the material a static
# handle resolves at startup, effect/misc/dot (0x14397e1c0, filled by FUN_141d63320); nothing replaces or skips it at
# load or draw (FUN_141967560, FUN_1419682e0, FUN_141955670). Read. 2016 gives such a stage its own default particle
# material instead (textures/effects/particles/default).
DEFAULT_STAGE_MATERIAL = "effect/misc/dot"


def _default_material(ctx: Ctx, stage: Node, name: str) -> None:
    # FUN_141964320 initializes both material fields to effect/misc/dot. The NEW
    # spawn parameters read the one at +0x690 (FUN_141966a40). Resolve it before
    # stage_shading runs so the material's texture and mode survive the rebuild.
    new = stage.scalar("newSystem") == "true"
    if not new and stage.scalar("light", "isLight") == "true":
        return
    sp = stage.ensure("systemPropertiesNEW" if new else "systemProperties")
    material = sp.get("material")
    if material is None:
        sp.children.insert(0, kv("material", q(DEFAULT_STAGE_MATERIAL)))
        ctx.note("particle stage material", f"{name} {stage.key}",
                 f"no material: Eternal's stage default {DEFAULT_STAGE_MATERIAL}")
    elif not new and material.value == "NULL":
        # A null declaration reference cannot be resolved as a material name.
        # Use the legacy reset material for this explicit null as well.
        material.value = q(DEFAULT_STAGE_MATERIAL)
        ctx.note("particle stage material", f"{name} {stage.key}",
                 f"explicit NULL material uses the stage default {DEFAULT_STAGE_MATERIAL} (inferred)")


def _overbright(shading: dict, over: float | None) -> None:
    """A NEW stage's overbright (a float factor on the colour's r g b, kept past 1 by Eternal: ``_rebuild_new``) in
    the constants of Snapmap+'s program: the unlit colour's multiplier (emissiveMultiplier), the lit colour's scale.
    An explosion's lit term has no multiplier in the program: noted."""
    if over is None or over == 1.0:
        return
    if shading["mode"] == 0:
        shading["emissive_mult"] *= over
    elif shading["mode"] == 1:
        shading["lit_scale"] *= over
    else:
        shading["notes"].append(f"overbright {over:g} on an explosion stage's lit colour not carried")


def _new_generic_parms(stage: Node, shading: dict) -> None:
    """A NEW stage's brightness term and opacity curve in the legacy stage's genericParm (the bytes 2016 packs into
    the particle vertex): [0] the brightness k / 200, [1] 0 (the NEW path has no alpha scale), [3] alphaFade."""
    old = stage.get("genericParm")
    if old is not None:
        stage.children.remove(old)
    vals = (shading["gp0"], 0.0, 0.0, shading["gp3"])
    stage.children.append(block("genericParm", block("genericParm", *[
        block(f"genericParm[{i}]", kv("val0", fmt(v)), kv("val1", fmt(v))) for i, v in enumerate(vals)])))


def _brightness_calibration(ctx: Ctx) -> brightness.Calibration | None:
    """Both games' particle brightness by kind (rules/effects/brightness.py), read once per conversion; None, with
    one note, when either installed game's particles cannot be read (each stage then keeps Eternal's number)."""
    if "brightness_calibration" not in ctx.__dict__:
        try:
            ctx.brightness_calibration = brightness.calibration(ctx.stock)
        except (OSError, KeyError, ValueError) as e:
            ctx.brightness_calibration = None
            ctx.note("particle brightness", "every stage", f"Eternal's brightness kept: the calibration was not read ({e})")
    return ctx.brightness_calibration


def _calibrate_brightness(ctx: Ctx, eternal_stage: Node, stage: Node, shading: dict) -> None:
    """A stage Snapmap+'s particle program draws, brought into 2016's brightness range of its kind
    (brightness.apply)."""
    cal = _brightness_calibration(ctx)
    if cal is None:
        return
    said = brightness.apply(cal, eternal_stage, stage, shading)
    if said:
        shading["notes"].append(said)


def _use_particle_program(ctx: Ctx, stage: Node, shading: dict, name: str, src: str) -> None:
    """Point the stage at its material variant on Snapmap+'s particle program and give 2016's vertex stage a soft
    scale of 1 (the program fades softly by the stage's distance itself; 2016's own near-clip fade, which divides by
    1 minus this scale, is then off)."""
    animation = stage.get("texAnimation")
    strip = None
    if animation and unquote(stage.scalar("systemProperties", "staticData") or ""):
        cols, rows = (int(animation.scalar(key) or "1") for key in ("numColumns", "numRows"))
        if rows > 1:
            strip = (cols, rows)
            shading["mesh_sheet"] = strip
    ref = ctx.effects.particle_stage(shading["material"], shading)
    if ref is None:
        return
    sp = stage.get("systemProperties")
    if sp is None or sp.get("material") is None:
        return
    sp.get("material").value = q(ref)
    if strip:
        animation.children = [c for c in animation.children if c.key not in ("numColumns", "numRows")]
        animation.children.extend([kv("numColumns", cols * rows), kv("numRows", 1)])
    ca = stage.ensure("colorAttributes")
    s = ca.get("softParticleAlphaScale")
    if s is None:
        ca.children.append(kv("softParticleAlphaScale", "1"))
    else:
        s.value = "1"
    ctx.note("particle stage shading", f"{name} {stage.key}: {shading['material']}",
             f"Snapmap+'s particle program, Eternal mode {shading['mode']} ({shading['why']}); "
             + "; ".join(shading["notes"]) if shading["notes"] else
             f"Snapmap+'s particle program, Eternal mode {shading['mode']} ({shading['why']})")


def build_particles(ctx: Ctx) -> None:
    names = sorted(n for (t, n) in ctx.carried if t == "particle")
    for name in names:
        if ctx.src.has("particle", name):
            tree = ctx.src.tree("particle", name)
        else:
            # a particle the gore pieces name (a destructible's fx, an impact table's bounce) that
            # the TY1 inventory never followed: read from the Eternal archives
            text = ctx.effects.assets.decl_text("particle", name)
            if text is None:
                ctx.drop(name, "particle", "", None, f"particle/{name}", "not in the extraction or the archives")
                continue
            from mounts.sdk.core.decl.decltext import parse

            tree = parse(text)
        src = f"particle/{name}"
        edit = tree.get("edit")
        rebuilt_new = 0
        stages = edit.get("stages") if edit is not None else None
        family, family_lost = children_rule.links(stages, edit.get("instances")) if stages is not None else ([], [])
        if stages is not None:
            for i, st in enumerate(list(stages.children)):
                if not st.key.startswith("item["):
                    continue
                _default_material(ctx, st, name)
                shading = stage_shading(ctx, st)
                if shading is not None and linear_idcolors(st):
                    shading = stage_shading(ctx, st)      # the mask and gradient colours, linear as the program takes them
                eternal_stage = st
                if st.scalar("newSystem") == "true":
                    carry = {} if shading is not None else None
                    out = _rebuild_new(ctx, st, name, src, carry)
                    stages.children[stages.children.index(st)] = out
                    rebuilt_new += 1
                    if shading is not None:
                        _overbright(shading, carry.get("overbright"))
                        _new_generic_parms(out, shading)
                    st = out
                else:
                    _prep_legacy(st)
                if shading is not None:
                    _calibrate_brightness(ctx, eternal_stage, st, shading)
                    _use_particle_program(ctx, st, shading, name, src)
            # child stages born at their parent's place (rules/effects/children.py), before the budget's split
            for said in children_rule.apply(stages, family):
                ctx.note("particle children", f"{name} {said.split(':')[0]}",
                         "Eternal's spawnChildrenNEW: the child stage timed to its parents' window, each child drawn "
                         "where its parent was at its birth (Snapmap+'s simulated motion);" + said.split(":", 1)[1])
            for what in family_lost:
                ctx.note("particle stage approximations", f"{name} children: not carried", what)
            # Eternal's count, kept whole: a stage over 2016's per-stage vertex budget would be cut at load
            for idx, total, copies in split_over_budget(stages):
                ctx.note("particle stage budget", f"{name} item[{idx}]",
                         f"{total} particles over DOOM 2016's 682 vertices a stage: written as {copies + 1} stages "
                         "sharing the count, each with its own diversity (doom2016/effects/particle_budget.py)")
            children_rule.relink(stages)
        if edit is not None:
            b = edit.get("bounds")
            if b is not None:
                _prep_bounds(b)
            hoist_tables(ctx, edit, name, src)
        if rebuilt_new:
            ctx.note("particle stages", f"{name}: {rebuilt_new} stage(s) in Eternal's NEW particle system",
                     "rebuilt as legacy 2016 stages block by block: life, count, flipbook, flips, size over life, "
                     "colour and fades, rotation, gravity, distribution, velocity, offset")

        def resolve(text: str, path: str):
            if path.endswith("systemProperties.material"):
                return material(ctx, text, name)
            return None

        rules = [("edit.instances*", drop_rule("Eternal stage-instance table; 2016 lists stages directly")),
                 ("edit.stages.item[].rendering*", drop_rule("Eternal render hints")),
                 ("edit.stages.item[].tableDecls*", drop_rule("the stage's table list: gathered into edit.tableDecls")),
                 ("edit.tableDecls.item[]", KEEP),
                 ("edit.stages.item[].systemProperties.staticData",
                  ("ref", lambda t, p: ctx.effects.particle_model(t))),
                 ("edit.stages.item[].stageName", KEEP),
                 ("edit.stages.item[].systemProperties.material",
                  ("ref", lambda t, p: material(ctx, t, name)))]
        root = transform(ctx, tree, "particle", name, src, rules, resolve)
        for row in ctx.table:
            if row["decl"] == name and row["rule"] == "copied" and row["value"] != row["eternal_value"]:
                row["rule"] = LENGTH_RULE
        ctx.add(OutDecl("particle", name, root, [src]))


def _prep_bounds(b: Node) -> None:
    for c in b.children:
        if c.is_block:
            _prep_bounds(c)
        elif c.key in ("x", "y", "z"):
            c.value = length(c.value)


# ------------------------------------------------------------------ ribbons
def laser_ribbons(targeter: Node | None) -> set[str]:
    """The ribbon2 names an aiComponent_LaserTargeter decl's ``edit`` draws its lasers with: ``laserPinpoint_ribbonDecl``
    (the ribbon of every laser that names none, VK FUN_1409671c0) and each laser's own ``ribbonDecl``.

    Both games draw such a ribbon as a straight line from the laser's tag to its trace hit, rebuilt every think.
    Eternal clears its one instance in place and adds the two points (FUN_1409707a0, R-M7 read; the clear FUN_1404e7690
    frees the node buffer, read), so its ``lifespan`` only ages the fresh nodes. DOOM 2016 releases the instance and
    draws a new one (``doomforge.doom2016.effects.ribbons``), so its ``duration`` is how long each think's line stays.
    Keyed on the targeter decl; checked on the one Eternal demon of the two packages that has one (read)."""
    if targeter is None:
        return set()

    def items(node: Node | None) -> list[Node]:
        return [c for c in (node.children if node is not None else None) or () if c.key.startswith("item[")]

    names = {unquote(targeter.scalar("laserPinpoint_ribbonDecl") or '""')}
    for coll in items(targeter.find("laserCollections")):
        names.update(unquote(laser.scalar("ribbonDecl") or '""') for laser in items(coll.find("lasers")))
    return names - {""}


def _ribbon_age(edit: Node):
    death = edit.find("ribbonSegment", "colorOnDeath")
    if death is None:
        return None
    colours = []
    for node in (edit.find("ribbonSegment", "colorOnSpawn"), death):
        rgba = tuple(_f(node, channel, 1.0) for channel in "rgba")
        colours.append(tuple(idcolor_linear(c) for c in rgba[:3]) + (rgba[3],))
    life = tuple(_f(edit, key, 0) for key in ("fadeInFraction", "fadeOutFraction"))
    return (colours[0], colours[1], life) if colours[0] != colours[1] else None


def _ribbon_turbulence(edit: Node) -> Node | None:
    magnitude = tuple(_f(edit.get("turbulenceMagnitude"), channel, 0) * UNITS_PER_METRE for channel in "xyz")
    if not any(magnitude):
        return None
    scale = max(.01, _f(edit, "turbulenceScale", 1))
    return node_turbulence(magnitude, 1 / (scale * UNITS_PER_METRE), _f(edit, "turbulenceSpeedScale", 1),
                           1 / scale, edit.scalar("turbulenceOnSpawnPos", default="false").lower() in ("true", "1"))


def _absent_distortion(ctx, ribbon):
    """Do not light a distortion-only pass as a second opaque colour trail.

    Only omit the pass if even the source installation lacks its distortion map.
    A missing image for a regular colour ribbon still stops the build.
    """
    if not ctx.src.has("ribbon2", ribbon):
        return None
    material = unquote(ctx.src.tree("ribbon2", ribbon).scalar("edit", "material") or "")
    if not material or not ctx.src.has("material2", material):
        return None
    edit = ctx.src.tree("material2", material).find("edit")
    if edit is None or edit.scalar("Passes", "MATERIALPASS_BLEND") != "NULL":
        return None
    if unquote(edit.scalar("Passes", "MATERIALPASS_DISTORTION", "prog") or "") != "ribbondistort":
        return None
    path = unquote(edit.scalar("Parms", "particletexturemap", "filePath") or "")
    if path and ctx.effects.assets.image(path) is None:
        return f"distortion-only pass {material} names {path}, absent from all source archives"
    return None


def build_ribbons(ctx: Ctx) -> None:
    """ribbon2 -> 2016 ribbon (the schemas diverged): lifespan -> duration,
    widthOnSpawn/OnDeath (metres) -> startWidth/endWidth (units), spawn colour
    -> color, fade fractions, material -> the 2016 ribbon material of the kind."""

    targeter = (ctx.src.tree("aicomponent_lasertargeter", ctx.names.lasers).get("edit")
                if ctx.names.lasers else None)
    redrawn = laser_ribbons(targeter)
    with untracked():
        excluded = set()
        for fx in ctx.plan["fx"]:
            tree = ctx.src.tree("fx", fx).find("edit", "editEvents")
            for event in tree.children if tree is not None else ():
                group = unquote(event.scalar("group") or "") if event.is_block else ""
                if group and group not in excluded and group not in ctx.plan["ribbons"] and ctx.src.has("ribbon2", group):
                    excluded.add(group)
                    ctx.drop("", "ribbon", "", None, "ribbon2/" + group,
                             f"'{group}' is the group label of FX {fx}; no effect or targeting ribbon field selects this decl")
                    _unused_ribbon_materials(ctx, group)
    for name in ctx.plan["ribbons"]:
        src = f"ribbon2/{name}"
        if name not in redrawn and (why := _absent_distortion(ctx, name)):
            ctx.drop("", "ribbon", "", None, src, why)
            continue
        e = ctx.src.tree("ribbon2", name).get("edit")
        rows = []
        life = e.scalar("lifespan", default="0.15")
        w_base = e.scalar("width", "baseValue")
        w0 = e.scalar("ribbonSegment", "widthOnSpawn", "max") or e.scalar("ribbonSegment", "widthOnSpawn", "min") or w_base or "0.1"
        w1 = e.scalar("ribbonSegment", "widthOnDeath", "max") or e.scalar("ribbonSegment", "widthOnDeath", "min") or w0
        mat_old = unquote(e.scalar("material", default='""'))
        # The texture along the ribbon (ribbon2 reflection: textureMode "how to generate uv coords", textureTileLength
        # "size of texture along ribbon (m)", texturePanSpeed "texture units/s along the ribbon"; read). 2016's
        # builder (VK 0x141815930, read): with textureRepeat and textureRepeatDistance u is the length over that
        # distance, else u runs 0 .. 1 over the ribbon (a stretch); ribbonblend scrolls by time x tiling.zw (the
        # material's). Tiling is Eternal's default mode (inferred from the data: the two decls that write
        # TEXTURE_MODE_STRETCH write no tile length, the two that write a tile length write no mode).
        pan = num(e.scalar("texturePanSpeed") or "0") or 0.0
        lengthfade = tuple(float(num(e.scalar(k + "Length") or "0") or 0.0) for k in ("fadeInFraction", "fadeOutFraction"))
        age = _ribbon_age(e)
        target = ctx.effects.ribbon(mat_old, pan, lengthfade, age)
        if target is None:
            raise ValueError(f"ribbon {name}: material {mat_old} has no 2016 form")
        tile = e.scalar("textureTileLength")
        tiling_mode = unquote(e.scalar("textureMode") or "") != "TEXTURE_MODE_STRETCH"
        ctx.note("ribbon material", f"{mat_old} ({name})", f"this mod's own ribbonblend material {target}")
        # colorOnSpawn is an idColor: Eternal holds r, g, b decoded and its ribbon program draws the vertex colour as
        # it is (read: the vertex program passes vertex colour x instance colour on). 2016's ribbonblend decodes the
        # vertex colour itself, all four of it (`DeGamma( vertex.color )`, a float4: SRGBlinear; read): the text's
        # r, g, b are 2016's own, and the alpha, which Eternal never decodes, is written encoded so the decode
        # gives it back (0.5843 written as it was drew 0.30).
        col = e.find("ribbonSegment", "colorOnSpawn")
        color = None
        if age:
            color = block("color", *(kv(k, "1") for k in "xyzw"))
        elif col is not None:
            alpha = num(col.scalar("a", default="1"))
            color = block("color", *[kv(k, col.scalar(c, default="1")) for k, c in (("x", "r"), ("y", "g"), ("z", "b"))],
                          kv("w", fmt(idcolor_srgb(1.0 if alpha is None else alpha))))
        # Eternal's lifespan is seconds ("how long ribbons last for (s)", idDeclRibbon2 reflection); 2016's duration is
        # an int of milliseconds (idDeclRibbon +0x70: the node update VK 0x1418156a0 drops a node when its spawn time
        # plus duration is before the game ms; 0x141815930 takes 1 / (duration * 0.001)). Written as seconds, 0.5
        # parsed to 0 and the ribbon's nodes never aged out while it was active (R-DFA F2). A ribbon the laser
        # targeter redraws every think lives as 2016's own redrawn beams do (laser_ribbons): Eternal's lifespan there
        # would keep every think's line drawn for half a second, a fan of crooked lines behind a moving barrel.
        if name in redrawn:
            dur = str(REDRAWN_RIBBON_DURATION_MS)
            dur_rule = "a laser's ribbon, redrawn every think: 2016's redrawn-beam duration (ribbon/revenant/laser1)"
        else:
            dur = str(int(round((num(life) or 0.0) * 1000)))
            dur_rule = "seconds -> 2016's int milliseconds"
        edit = block("edit", kv("material", q(target)), kv("duration", dur), kv("startWidth", length(w0)),
                     kv("endWidth", length(w1)))
        rows += [("edit.duration", dur, "edit.lifespan", life, dur_rule),
                 ("edit.startWidth", length(w0), "edit.ribbonSegment.widthOnSpawn", w0, LENGTH_RULE),
                 ("edit.endWidth", length(w1), "edit.ribbonSegment.widthOnDeath", w1, LENGTH_RULE)]
        if tiling_mode and tile is not None and (num(tile) or 0.0) > 0:
            edit.children += [kv("textureRepeat", "true"), kv("textureRepeatDistance", length(tile))]
            rows.append(("edit.textureRepeatDistance", length(tile), "edit.textureTileLength", tile,
                         "a tile's length along the ribbon, " + LENGTH_RULE + "; textureRepeat true"))
        if pan:
            rows.append(("edit.material", target, "edit.texturePanSpeed", fmt(pan),
                         "the material's tiling.z (2016's ribbonblend scrolls the texture by time x tiling.zw)"))
        if color is not None:
            edit.children.append(color)
            if not age:
                for c in color.children:
                    rows.append((f"edit.color.{c.key}", c.value, "edit.ribbonSegment.colorOnSpawn", "",
                                 "sRGB text RGB; encode opacity for the stock ribbon vertex"))
        if age:
            edit.children += [kv("fadeInFraction", "0"), kv("fadeOutFraction", "1")]
            rows.append(("edit.material", target, "edit.ribbonSegment.colorOnDeath", str(age[1]),
                         "the mask interpolates the two linear colours by node age and applies both life fades"))
        else:
            for key in ("fadeInFraction", "fadeOutFraction"):
                value = e.scalar(key)
                if value is not None:
                    edit.children.append(kv(key, value))
                    rows.append((f"edit.{key}", value, f"edit.{key}", value, "fraction of node life"))
        if any(lengthfade):
            edit.children.append(kv("textureTangentStretch", "true"))
            rows.append(("edit.material", target, "edit.fadeInFractionLength / fadeOutFractionLength", str(lengthfade),
                         "the ribbon mask samples normalized segment position independently of texture tiling"))
        for key, why in (
            ("curvatureGeo", "2016's ribbon draws its node path and has no curve geometry setting"),
            ("tracerInfo.tracerSegmentCount", "2016's redrawn beam joins the supplied nodes; it has no segment-count range"),
            ("tracerInfo.tracerEnd", "2016 supplies one colour and width curve to the ribbon; it has no separate tracer-end style"),
        ):
            if e.find(*key.split(".")) is not None:
                ctx.drop(name, "ribbon", "edit." + key, None, src, why)
        trail = e.get("trailInfo") if unquote(e.scalar("ribbonType", default='""')) == "RIBBON_TRAIL" else None
        if trail is not None and _f(trail, "trailSpawnDistance", 0) > 0:
            fields = ("trailSpawnDistance", "trailSpawnDistanceFar", "farDistance")
            extra = [key for key in ("trailSpawnPeriod", "trailSpawnPeriodFar", "maxAngle", "maxAngleFar")
                     if _f(trail, key, 0) > 0]
            if extra:
                ctx.drop(name, "ribbon", "edit.trailInfo", None, src,
                         "combined distance, time or angle triggers use native emitter updates: " + ", ".join(extra))
            else:
                spacing = [length(trail.scalar(key, default="0")) for key in fields]
                edit.children.extend(trail_sampling("distance", *(float(v) for v in spacing)))
                for key, target, distance in zip(fields, ("distortion0.x", "distortion0.y", "distortion1.x"), spacing):
                    if trail.get(key) is not None:
                        rows.append(("edit.helix." + target, distance, "edit.trailInfo." + key, trail.scalar(key),
                                     "ribbon distance sampling in game units"))
        if unquote(e.scalar("ribbonType", default='""')) == "RIBBON_TRAIL" and _f(e, "drag", 0) == 0:
            motion = _ribbon_turbulence(e)
            if motion is not None:
                edit.children.append(motion)
                for axis in "xyz":
                    value = e.scalar("turbulenceMagnitude", axis)
                    if value is not None:
                        rows.append((f"edit.turbulence.magic.{axis}", motion.scalar("magic", axis),
                                     f"edit.turbulenceMagnitude.{axis}", value,
                                     "convert the sampled velocity from metres to game units per second"))
                for source, target in (("turbulenceScale", "frequency"), ("turbulenceScale", "magic.w"),
                                       ("turbulenceSpeedScale", "velocity"), ("turbulenceOnSpawnPos", "magnitude")):
                    value = e.scalar(source)
                    if value is not None:
                        rows.append((f"edit.turbulence.{target}", motion.scalar(*target.split(".")),
                                     f"edit.{source}", value, "sample world-space gradient noise at node birth"))
        else:
            for key in ("turbulenceMagnitude", "turbulenceScale", "turbulenceSpeedScale", "turbulenceOnSpawnPos"):
                if e.get(key) is not None:
                    ctx.drop(name, "ribbon", f"edit.{key}", None, src,
                             "sampled motion is verified for trail nodes without drag")
        for key in ("noiseAmplitude", "noiseFrequency", "noiseAnimSpeed"):
            if e.get(key) is not None or e.find("ribbonSegment", key) is not None:
                ctx.drop(name, "ribbon", f"edit.{key}", None, src,
                         "the source ribbon's separate noise field has no verified 2016 equivalent")
        root = Node("", children=[edit])
        for key, value, skey, svalue, rule in rows:
            ctx.row(name, "ribbon", key, value, src, skey, svalue, rule)
        from mounts.doom_eternal.eternal.rules.chassis.core import validate
        validate(ctx, root, "ribbon", name, src)
        ctx.add(OutDecl("ribbon", name, root, [src]))
    ctx.note("ribbons", "ribbon2 (segment widths, texture tiling and pan, trail info)",
             "2016 ribbon (start and end width, duration, colour, fades, textureRepeatDistance; the pan as the "
             "material's tiling.z); trail nodes follow the authored spawn distance")


def _unused_ribbon_materials(ctx: Ctx, ribbon: str) -> None:
    """A label-only ribbon's material and inherited templates are unused if their only reader is also unused."""
    owner = ("ribbon2", ribbon)
    material = unquote(ctx.src.tree(*owner).scalar("edit", "material") or "")
    seen = set()
    while material and material not in seen and ctx.src.has("material2", material):
        needle = f'"{material}"'.casefold()
        if any(source != owner and needle in ctx.src.text(*source).casefold() for source in ctx.src.rows):
            break
        seen.add(material)
        ctx.drop("", "material", "", None, "material2/" + material,
                 f"only {owner[0]}/{owner[1]} references this material; the FX group '{ribbon}' draws no such ribbon")
        owner = ("material2", material)
        material = unquote(ctx.src.tree(*owner).scalar("inherit") or "")


def _unused_stock_ribbon_material(ctx: Ctx, ribbon: str) -> str | None:
    from mounts.sdk.core.decl.decltext import parse
    try:
        root = parse(ctx.stock.read(ribbon).decode("utf-8", "replace"))
    except Exception:
        return None
    return unquote(root.scalar("edit", "material"))


# ------------------------------------------------------------------ impact tables
_SURFACES = {
    "defaultEffect": "defaultEffect", "metal.defaultEffect": "metalEffect", "rock.defaultEffect": "stoneEffect",
    "flesh": "fleshEffect", "wood": "woodEffect", "water.defaultEffect": "liquidEffect",
    "dirt": "dirtEffect", "plastic": "plasticEffect", "glass": "glassEffect", "forceField": "forceFieldEffect",
    "water.blood": "bloodPoolEffect", "water.sludge": "sludgeEffect", "rock.concrete": "concreteEffect",
    "rock.asphalt": "asphaltEffect", "ai.armor.defaultEffect": "armorEffect", "ai.skin.flesh": "mutantFleshEffect",
    "ai.null.sciFiShield": "shieldEffect",
}

# 2016 dispatches on a single surface enum. These Eternal subtypes share the indicated 2016 slot.
_SHARED_SURFACES = {
    "ai.defaultEffect": "the hit model's 2016 surface", "ai.skin.defaultEffect": "mutantFleshEffect",
    "ai.skin.metal": "metalEffect", "ai.skin.thickHide": "mutantFleshEffect",
    "ai.armor.metal": "armorEffect", "ai.armor.reinforcedHide": "armorEffect",
    "ai.null.defaultEffect": "shieldEffect", "ai.null.etherealShield": "shieldEffect",
    "ai.null.gladiatorShield": "shieldEffect", "bone": "fleshEffect", "metal.grate": "metalEffect",
    "metal.pipe": "metalEffect", "rock.marble": "stoneEffect", "water.lava": "liquidEffect",
}
# DOOM 2016 dispatches an impact through one fixed slot per surface type and plays nothing for an empty slot:
# its own tables fill every slot (footsteps/ai_baron writes all 27, with the same sound in each).  Eternal
# falls back to defaultEffect.  So a slot Eternal leaves out takes the effect of the Eternal surface it
# belongs to, else defaultEffect.  With only defaultEffect written the demon's steps were silent on
# stone and metal floors (owner, M6).
_SLOT_FALLBACK = {"rockEffect": "stoneEffect", "concreteEffect": "stoneEffect", "asphaltEffect": "stoneEffect",
                  "mutantFleshEffect": "fleshEffect", "bloodPoolEffect": "liquidEffect", "sludgeEffect": "liquidEffect",
                  "steamPipeEffect": "metalEffect", "waterPipeEffect": "metalEffect", "armorEffect": "metalEffect"}
_SLOTS = ("metalEffect", "stoneEffect", "fleshEffect", "woodEffect", "cardboardEffect", "liquidEffect", "glassEffect",
          "plasticEffect", "asphaltEffect", "dirtEffect", "concreteEffect", "foilageEffect", "linoleumEffect",
          "fabricEffect", "rubberEffect", "rockEffect", "steamPipeEffect", "waterPipeEffect", "armorEffect",
          "shieldEffect", "sludgeEffect", "bloodPoolEffect", "mutantFleshEffect", "thickPaddingEffect",
          "bloodReplacementEffect", "forceFieldEffect")


def fill_slots(edit: Node) -> list[tuple[str, str]]:
    """Give every 2016 surface slot of an impact table an effect; returns (slot, source slot) for each one added.
    A slot Eternal wrote in part (particles only) takes the missing keys of its source the same way."""

    have = {c.key: c for c in edit.children if c.is_block}
    default = have.get("defaultEffect")
    added = []
    if default is None:
        return added
    for slot in _SLOTS:
        src = have.get(_SLOT_FALLBACK.get(slot, "")) or default
        cur = have.get(slot)
        if cur is None:
            new = src.copy()
            new.key = slot
            edit.children.append(new)
            added.append((slot, src.key))
            continue
        keys = {c.key for c in cur.children}
        extra = [c.copy() for c in src.children if c.key not in keys]
        if extra:
            cur.children.extend(extra)
            added.append((slot, src.key + " (missing keys)"))
    return added


def build_impacts(ctx: Ctx) -> None:
    from mounts.sdk.core.decl.inherit import resolved

    for name in ctx.plan["impacts"]:
        src = f"impacteffect/{name}"
        e = resolved(lambda t, n: ctx.src.tree(t, n) if ctx.src.has(t, n) else None, "impacteffect", name).get("edit")
        edit = block("edit")
        if e is None:
            # A genuine empty impact table delegates the entire impact to the projectile's
            # FX_PROJECTILE_EXPLODE. Preserve the no-op for all surface slots, including default.
            if not ctx.src.has("impacteffect", name):
                raise ValueError(f"missing source impact table {name}")
            e = block("edit")
            edit.children.append(block("defaultEffect"))
        for path, slot in _SHARED_SURFACES.items():
            if e.find(*path.split(".")) is not None:
                ctx.drop(name, "projectileImpactEffect", f"edit.{path}", None, src,
                         f"2016 cannot distinguish Eternal's {path} variant here; it selects {slot}")
        for et, t16 in _SURFACES.items():
            eff = e.find(*et.split("."))
            if eff is not None and eff.get("defaultEffect") is not None:
                et += ".defaultEffect"
                eff = eff.get("defaultEffect")
            if eff is None:
                continue
            out = block(t16)
            for c in eff.children:
                if c.key == "particleImpact":
                    items = [unquote(i.value) for i in c.children if i.key.startswith("item[")]
                    for p in items:
                        ctx.carry("particle", p)
                    # an idList: 2016 sizes it from `num` and refuses item[i] past it
                    # ("array element 0 out of range"); stock footsteps write num = 1
                    out.children.append(block("particleImpact", kv("num", len(items)),
                                              *[kv(f"item[{i}]", q(PREFIX + p)) for i, p in enumerate(items)]))
                    if c.get("num") is not None:
                        ctx.row(name, "projectileImpactEffect", f"edit.{t16}.particleImpact.num", str(len(items)), src,
                                f"edit.{et}.particleImpact.num", c.scalar("num"), "resolved list length")
                    for i, p in enumerate(items):
                        ctx.row(name, "projectileImpactEffect", f"edit.{t16}.particleImpact.item[{i}]", q(PREFIX + p),
                                src, f"edit.{et}.particleImpact.item[{i}]", q(p), "reference renamed")
                elif c.key == "sndImpact":
                    s = ctx.sound(unquote(c.value))
                    if s:
                        out.children.append(kv("sndImpact", q(s)))
                        ctx.row(name, "projectileImpactEffect", f"edit.{t16}.sndImpact", q(s), src,
                                f"edit.{et}.sndImpact", c.value, "reference renamed")
                    else:
                        ctx.drop(name, "projectileImpactEffect", f"edit.{et}.sndImpact", c.value, src,
                                 "sound not in the demon's bank")
                elif c.key in ("decalSize", "decalDepth"):
                    out.children.append(kv(c.key, length(c.value)))
                    ctx.row(name, "projectileImpactEffect", f"edit.{t16}.{c.key}", length(c.value), src,
                            f"edit.{et}.{c.key}", c.value, LENGTH_RULE)
                elif c.key in ("decalDiffuseTint", "decalEmmissiveTint") and c.is_block:
                    # Eternal decodes idColor RGB before packing. Both games keep W as softness or emissive power.
                    defaults = ("1", "1", "1", "0") if c.key == "decalDiffuseTint" else ("0", "0", "0", "1")
                    vals = []
                    for ch, d in zip("rgba", defaults):
                        v = c.scalar(ch)
                        v = v if v is not None and num(v) is not None else d
                        vals.append(fmt(idcolor_linear(num(v))) if ch != "a" else v)
                    out.children.append(block(c.key, *[kv(k, v) for k, v in zip("xyzw", vals)]))
                    ctx.row(name, "projectileImpactEffect", f"edit.{t16}.{c.key}", " ".join(vals), src,
                            f"edit.{et}.{c.key}", None,
                            "RGB decoded from idColor, W unchanged, missing components use the source defaults")
                elif c.key in ("decalFadeInTime", "decalFadeOutTime", "decalEmissiveLifetime"):
                    out.children.append(kv(c.key, c.value))
                    ctx.row(name, "projectileImpactEffect", f"edit.{t16}.{c.key}", c.value, src,
                            f"edit.{et}.{c.key}", c.value, "copied (milliseconds both)")
                elif c.key == "decalMaterial":
                    items = [unquote(i.value) for i in c.children if i.key.startswith("item[")]
                    mats = [d for d in (ctx.effects.decal(m) for m in items) if d]
                    if mats:
                        out.children.append(block("decalMaterial", kv("num", len(mats)),
                                                  *[kv(f"item[{i}]", q(m)) for i, m in enumerate(mats)]))
                        ctx.row(name, "projectileImpactEffect", f"edit.{t16}.decalMaterial", ", ".join(mats), src,
                                f"edit.{et}.decalMaterial", ", ".join(items),
                                "the mod's own decals (Eternal's images in the engine decal atlas)")
                else:
                    ctx.drop(name, "projectileImpactEffect", f"edit.{et}.{c.key}", c.value, src, "no 2016 form")
            if out.children:
                edit.children.append(out)
        for slot, from_slot in fill_slots(edit):
            ctx.row(name, "projectileImpactEffect", f"edit.{slot}", f"copy of {from_slot}", src, "edit.defaultEffect", None,
                    "2016 plays nothing for an empty surface slot; Eternal falls back to defaultEffect")
        root = Node("", children=[edit])
        from mounts.doom_eternal.eternal.rules.chassis.core import validate
        validate(ctx, root, "projectileImpactEffect", name, src)
        ctx.add(OutDecl("projectileImpactEffect", name, root, [src]))


def strip_ownerless_tags(ctx: Ctx) -> list[str]:
    """An fx whose every owner is a model-less entity (effect emitters and explicitly model-less projectiles: no md6Def, so no
    animator) can resolve no tag: 2016 looks a tag up only in the ``_info`` prop of the owner's md6Def and starts
    the item at the entity origin when it is absent (R-M5-fx-editor-idle 1a).  Eternal's decal items there name
    ``orientation_aim`` (a tag of the demon, not of the emitter); the converter drops the tag list, which gives the
    same start (the origin) without a name that can never resolve.  Returns the fx names changed."""
    import re

    from mounts.doom_eternal.eternal.rules.chassis.core import write

    texts = {key: write(d.root) for key, d in ctx.out.items()}
    fx_names = {name for (t16, name) in ctx.out if t16 == "fx"}
    owners: dict[str, list[tuple[str, str]]] = {n: [] for n in fx_names}
    for key, text in texts.items():
        if key[0] == "fx":
            continue
        for fx in re.findall(r'"' + re.escape(PREFIX) + r'([^"]+)"', text):
            if fx in owners and key not in owners[fx]:
                owners[fx].append(key)
    changed = []
    for fx, refs in owners.items():
        if not refs:
            continue
        modelless = True
        for (t16, name) in refs:
            root = ctx.out[(t16, name)].root
            if t16 == "projectile":
                # Only a local projectile entity with an explicit empty model
                # is conclusive. An omitted model may be inherited.
                ref = unquote(root.scalar("edit", "notHitscanInfo", "entityDef") or "")
                entity = ctx.out.get(("entityDef", ref.removeprefix(PREFIX))) if ref.startswith(PREFIX) else None
                if entity and entity.root.scalar("edit", "renderModelInfo", "model") == '""':
                    continue
            inh = root.scalar("inherit")
            if t16 != "entityDef" or root.find("edit", "renderModelInfo", "model") is not None or \
                    (inh is not None and not unquote(inh).startswith("func/")):
                modelless = False
        if not modelless:
            continue
        events = ctx.out[("fx", fx)].root.find("edit", "editEvents")
        n = 0
        for ev in [c for c in (events.children if events is not None else []) if c.key.startswith("item[")]:
            tags = ev.get("tagNames")
            if tags is not None:
                names = [unquote(c.value) for c in tags.children if c.key.startswith("item[")]
                ev.children.remove(tags)
                n += 1
                key = f"edit.editEvents.{ev.key}.tagNames"
                rows = [r for r in ctx.table if r["decl"] == fx and r["type"] == "fx" and r["key"].startswith(key + ".")]
                sources = {(r["eternal_decl"], r["eternal_key"].rsplit(".", 1)[0]) for r in rows if r["eternal_decl"]}
                ctx.table[:] = [r for r in ctx.table if r not in rows]
                for source, original_key in sorted(sources) or [("", key)]:
                    ctx.drop(fx, "fx", original_key, ", ".join(names), source,
                         "the fx has only model-less owners, so no md6Def tag can resolve; "
                         "2016 starts the item at the entity origin either way")
        if n:
            changed.append(fx)
    return changed
