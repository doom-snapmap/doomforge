"""Eternal md6Def -> DOOM 2016 md6Def for an owner's own model, all clips.

What is converted and why (each a fact checked against 2016, see vocab.py):

* ``init``: mesh -> the salted mesh resource; ``offset`` and
  ``calcRefBoundsFromJoints`` kept.
* ``jointGroups``: Eternal-only group kinds dropped and surfType/args tokens
  conformed (Doomforge's reviewed translators in ``scaffold/md6def.py``), then
  every length converted metres -> units: per-joint ``offset`` and ``radius``
  (shipped 2016 demons write units: cyberdemon hitTestGroup head radius 24).
* ``events``: every frame-command row of every clip the owner ships (see
  ``convert_events``).
* ``aliases``: one alias per md6Def entry whose clip exists in the converted
  set, alias name unchanged (twitch pain and code look clips up by alias),
  ``anim`` -> the salted clip resource.  An entry naming a clip that exists in
  no archive is dropped, which is what Eternal's own loader ends with: the
  alias resolves to no animation.
* ``props``: Eternal ``visibleByDefault`` dropped (reviewed translator), tag
  ``trans`` metres -> units (2016 cyberdemon muzzle trans 103.97 units).
* ``eyeInfoCollection``, ``userChannelWeightGroupOverride`` kept; ``meshKits``
  conformed to 2016's five slots (reviewed translator); ``rigs`` and
  ``discreteCollection`` are Eternal-only and dropped.

md6Def aliases carry no per-clip loop, blend, root-motion or additive fields
in either game (both corpora: ``name``, optional ``flags``, ``anim``).  Those
properties live where both engines keep them and are carried there exactly:
loop = animWeb alias ``wrap``; blend times = animWeb edge ``blendParms``;
root motion = animWeb node ``delta`` plus the clip's own origin channel and
start/end deltas; additive layers = the clip's additive flag plus animWeb
``addR`` and the twitchPain decl.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

from mounts.doom_eternal.eternal.rules.animation.frame_commands import ETERNAL_ONLY_FRAME_COMMANDS as ETERNAL_ONLY
from mounts.doom_eternal.eternal.rules.animation import md6grammar as legacy
from mounts.doom_eternal.eternal.rules.effects.status import daze_rows

from mounts.sdk.doom2016.anim import naming, vocab
from mounts.doom_eternal.eternal.rules.animation.decltree import Node, block, leaf, parse_text, q, unq, write
from mounts.doom_eternal.eternal.rules.animation.pain_location import model_groups

from mounts.sdk.doom2016.units import UNITS_PER_METRE

# Eternal-only frame commands rebuilt as `ae_notify "<message>"` rows for the
# owner's script (SC1 section 3.4 scheme; laser_autostop added by TY5).
NOTIFY_SCHEME = {
    "ae_fSM_SetInterruptWindow": ("fsm_interrupt_window:{0}:{1}", ("string", "float")),
    "ae_setBlackboardStringValue": ("blackboard:{0}={1}", ("string", "string")),
    "ae_removeBlackboardEntry": ("blackboard_remove:{0}", ("string",)),
    "ae_endSplineTargetingSequence": ("end_spline:{0}", ("string",)),
    "ae_blendWindowOverride_StartFrame": ("blend_window:{0}", ("int",)),
    "ae_setLaserStateWithAutoStop": ("laser_autostop:{0}:{1}", ("string", "float")),
}

# Reviewed trims: Eternal added a trailing argument to these commands; 2016's
# registered format ends earlier.  Each trimmed argument is named by its
# Eternal parameter (Eternal executable signature table) and carries no
# information on the demon (value recorded in the report).
REVIEWED_TRIMS = {
    ("ae_setFireMode", "equipSlot_t"): "slot (Eternal default EQUIP_NONE)",
    ("ae_land", "footStepType_t"): "animForcedFootStepType (Eternal default FOOTSTEP_INVALID)",
    ("ae_jointKeyframe", "string"): "jointTag",
    ("ae_animDeltaCorrectionGoal", "string"): "jointTag",
    ("ae_hideRenderModelWithFXControl", "bool"): "stopGoreFX",
    ("ae_throwProjectile", "aimPoint_t"): "2016 throws from the joint with native target selection (42d)",
}
_META = ("frame", "row", "locked")
_ENUM_WORDS = re.compile(r"[A-Z][A-Z0-9_]*(?: [A-Z][A-Z0-9_]*)*")
# Row attributes only Eternal's row parser reads: 2016's reads ``frame``, ``row`` and ``locked`` and takes any other
# token for an argument. ``skipAnimTotalWeight`` (the row is skipped under that blend weight; 45 rows of Eternal's
# first-person hands md6Def, none in the 1,302 stock 2016 md6Defs) sits before the row's arguments: read as an
# argument it took the sound's place, and the row reached 2016 as ``ae_soundWeapon { skipAnimTotalWeight 0.5 }``.
_META_DROP = ("criticalFrameOffset", "skipAnimTotalWeight")

# A clip's ragdoll start, by the entity that plays it (R-TY7, read on VK and GL 13954591). Eternal starts every
# body's ragdoll with ``ae_startRagdoll``. In 2016 an event reaches a handler only through its class's dispatcher
# (vtable +0x20, switch on the event number): ``ae_startRagdoll`` (579) is read by the AI's death (VK 0x1403E74B0
# finds its frame in the clip; live: the first ported demon's above kills ragdoll on it), and no dispatcher of idGoreEntity's
# chain has a case for it (VK 0x1413301C0 -> 0x1414A5950 -> 0x1413AE0E0 -> 0x1414267A0, GL 0x141330060 ->
# 0x1414A5AF0 -> 0x1413ADF00 -> 0x141426800): on a gore body it does nothing and the body holds its clip's pose.
# ``ae_aFStart`` (289) is idAnimatedEntity's (VK 0x1414A5950 case -> vtable +0xA60, the ragdoll start) and is what
# 2016's own gore bodies write (1,128 of their 1,130 ragdoll clips; ``ae_startRagdoll`` on none). So a row on a model
# that is not the demon's own (``actor`` False: a body a kill or a gib leaves) is written ``ae_aFStart`` with no
# arguments (Eternal's three, the velocity and slow-motion times, are 0 on every row of the two ported demons).
RAGDOLL_START = "ae_startRagdoll"
AF_START = "ae_aFStart"

# Eternal commands whose work is DOOM 2016's own in a port, borrowed (docs/PLATFORM.md "Fidelity"): not carried.
# ``ae_forceStartBurnFade``: Eternal starts the burn-away of a sync-killed target from its clip (the second ported
# demon's front kill, frame 160); in 2016 the burn-away starts on the engine's own death timing (VK 0x140402B90,
# R-TY7), so the row has no 2016 meaning (it was an ``ae_notify`` nothing handled).
BORROWED_FROM_2016 = {"ae_forceStartBurnFade": "the death burn-away starts on DOOM 2016's own timing (borrowed)"}

# Commands 2016 has whose 2016 handler acts on a system of the 2016 AI that a port's brain does in its place, so the
# row goes to the brain alone (``eternal:<command without ae_>[:<arg>...]``) and not to the engine. ``ae_updateTrajectories``
# (R-AR4, read): Eternal's handler (FUN_14070eea0) re-tests the stored throw against the AI's current aim; 2016's (VK
# 0x1403EF560) submits an anim query from the native throw's node (ai+0x4b59) and anim index (ai+0x25acc), which only
# 2016's own throw state sets. A port's throw is its brain's (Shared_CanThrowProjectile in the behaviour library), so
# the engine's query names an anim index the node does not have: "anim query contains anim index larger than node has
# anims" (VK 0x140483AD0), and each failed query stays in the AI's pendingAnimQueries list until it is "exhausted"
# (VK 0x140524F90), two warnings about once a second while the second ported demon threw (R-LV7, the console window).
BRAIN_ROWS = {"ae_updateTrajectories": "the throw's trajectory is the brain's: 2016's handler queries the native "
                                       "throw's node and anim index, which a port's brain throw never sets"}


# Commands Eternal legitimately places on or past a clip's last frame that DOOM 2016 must still
# execute at ``last_row_frame(nframes)`` (sync-kill completion, camera/player release, ragdoll
# start, and kill/gore/visibility/removal sentinels). Any other command placed strictly past EOF
# (``frame >= nframes``, e.g. a dead ``ae_ejectShell`` at frame 17 of a 6-frame shoot clip or dead
# footsteps/VO past a trimmed clip's end) is unreachable in Eternal and is dropped instead of
# clamped onto an active frame.
PAST_EOF_CLAMP_COMMANDS: frozenset[str] = frozenset({
    "ae_syncEnd",
    "ae_animSyncBoundsJointReference",
    "ae_releasePlayerFromSync",
    "ae_detachCamera",
    "ae_setViewAnglesFromCamera",
    "ae_aFBeginSync",
    "ae_startRagdoll",
    "ae_aFStart",
    "ae_kill",
    "ae_goreEnableByName",
    "ae_hideRenderModel",
    "ae_hideRenderModelWithFXControl",
    "ae_removeTime",
    "ae_stopFX",
})


def last_row_frame(nframes: int | None) -> int | None:
    """The last frame of a clip of ``nframes`` frames a row may sit on in DOOM 2016: the frame before its last.

    A row on a clip's last frame misfires in 2016 either way the clip ends. Stopped at its end (a sync's player clip),
    the row is passed by the clip's end and never dispatched (watched, R-GK3 and R-GK4: ``ae_releasePlayerFromSync``
    at frame 105 of 106 never fired). Held on its last frame (a killed target's clip), the row is dispatched again on
    every think while it holds (watched, R-AR3 and R-LV7: the second ported demon's front kill target clip fired its
    frame-77 rows, a wound enable and a notify, 164 times in 5.35 s after the sync). A row placed on the clip's last
    frame (``nframes - 1``), or a sentinel command in :data:`PAST_EOF_CLAMP_COMMANDS` placed past the clip's end, is
    written on the frame before the last, which is passed once. Non-sentinel events strictly past EOF
    (``frame >= nframes``) are dropped. Clips of fewer than three frames keep their last frame. ``None`` for an unknown
    length. Grade: watched (both misfires), inferred (that the frame before the last fires once)."""
    if nframes is None:
        return None
    return nframes - 2 if nframes >= 3 else max(0, nframes - 1)


def empty_trace_damage(command: str, args) -> bool:
    """2016 rejects a sphere trace with a null damage decl before it starts."""
    return command.startswith("ae_startSphereModelTrace") and any(
        token == "damage" and (value is None or not str(value).strip('"')) for token, value in args
    )


def enum_unknown(token: str, value: str) -> bool:
    """Whether an argument is an enum (its token is no plain or decl token of the row grammar) none of whose words
    is a 2016 constant of it (doomforge.doom2016.anim.vocab.enum_value_known). Eternal flags 2016's enums lack:
    ``AICONTEXT_HANGOUT`` (aiContextFlags_t, the hangout context the brain holds itself) and
    ``DC_GROUND_TRACE_FROM_ORIGIN`` (aiAnimDCFlags_t) on the second ported demon's perch clips; 2016 reads such a value
    as no member and warns. Keyed on 2016's enum; checked on three demons (28 rows, one demon); grade: read."""
    tok = "sound" if token == "soundevent" else token
    if not vocab.is_enum_token(tok) or tok in _META or tok in ("disabled",):
        return False
    words = unq(value).split()
    if not words or not all(re.fullmatch(r"[A-Z][A-Z0-9_]*", w) for w in words):
        return False
    return not any(vocab.enum_value_known(w, tok) for w in words)


def focus_tracking(tree, actor):
    """Named servos selected implicitly by Eternal's aim effectors."""
    from mounts.sdk.core.decl.decltext import unquote
    from mounts.doom_eternal.eternal.rules.aim import read_graph

    entity = tree("entitydef", actor)
    behavior = entity and entity.scalar("edit", "aiEditable", "behaviors", "decl")
    settings = behavior and tree("aibehavior", unquote(behavior))
    reference = settings and settings.scalar("edit", "animation", "fkGraph")
    graph = reference and tree("fkgraph", unquote(reference))
    if not graph:
        return {}
    for sub in read_graph(graph)["graphs"]:
        if sub["name"] == "aim":
            available = {p["name"] for p in sub["parms"]}
            return {e["name"]: e["trackingParmsName"] for e in sub["effectors"]
                    if e.get("name") and e.get("trackingParmsName") in available}
    return {}


def _draw_tracking(anim, records, tracking, draws):
    """2016 selects the tracking entry separately from the focus effector."""
    events = anim.all("event")
    if not tracking or any(e.name in {"ae_setOverrideTrackingParms", "ae_clearOverrideTrackingParms"}
                           for e in events):
        return
    focus = [(e, r) for e, r in zip(events, records, strict=True)
             if e.name in {"ae_setOverrideFocusTagName", "ae_clearOverrideFocusTag"}
             and e.value("aiFoci_t") == "AIFOCI_AIM"]
    if len(focus) != 2:
        return
    (start, first), (stop, last) = sorted(focus, key=lambda pair: pair[1]["frame_2016"])
    entry = tracking.get(unq(start.value("string", "")))
    if not entry or stop.name != "ae_clearOverrideFocusTag" or not any(
            first["frame_2016"] <= f < last["frame_2016"] for f in draws):
        return
    # Keep each selector beside the matching focus command, including its reset.
    for r, command, values in ((first, "ae_setOverrideTrackingParms", [entry]),
                               (last, "ae_clearOverrideTrackingParms", [])):
        anim.children.append(block("event", q(command), children=[
            leaf("frame", r["frame_2016"]), leaf("row", r["row"]), leaf("locked", 0),
            leaf("aiFoci_t", "AIFOCI_AIM"), *(leaf("string", q(v)) for v in values)]))
        records.append(dict(r, command=command, command_2016=command,
                            args=["AIFOCI_AIM", *values], synthesized=True))


def _sequence_host_commands(anim, records, tracking=None):
    """Set up a hand or a delta correction before the engine consumes it.

    On a single frame 2016 can dispatch the pull before the equip. A draw
    with an explicit FK aim pose must reach it before the immediate scripted
    discharge. Without that cue leave a short lead for the slot.
    An X-only stretch needs a positive scale limit and the per-frame cap
    before the start. A NOOP direction inherits the previous rotation.
    Let its end and goal finish before starting that translation.
    """
    events = list(anim.all("event"))
    pairs = list(zip(events, records, strict=True))
    pulls = {r["frame_2016"] for e, r in pairs if e.name == "ae_aIPullTrigger"}
    draws = {r["frame_2016"] for e, r in pairs if e.name == "ae_equipInventoryItem"} & pulls
    def move(e, r, frame):
        r["frame_2016"] = frame
        e.find("frame").head[1] = str(frame)
    if draws and any(e.name == "ae_holsterItem" for e in events):
        _draw_tracking(anim, records, tracking, draws)
        for draw in draws:
            # The source trigger requests fire control. The host notify fires immediately.
            # Use only a nearby aim pose in this draw, never one after a reset or another shot.
            stop = min((r["frame_2016"] for e, r in pairs if r["frame_2016"] > draw and e.name in {
                "ae_clearOverrideFocusTag", "ae_holsterItem", "ae_aIPullTrigger", "ae_equipInventoryItem"
            }), default=math.inf)
            pose = min((r["frame_2016"] for e, r in pairs if e.name == "ae_fKPoseFrame"
                        and draw < r["frame_2016"] < stop and r["frame_2016"] <= draw + 3), default=None)
            for e, r in pairs:
                if r["frame_2016"] != draw:
                    continue
                # Both the native command and its adjacent notify have the same source command.
                if pose is not None and r["command"] == "ae_aIPullTrigger":
                    move(e, r, pose)
                elif pose is None and r["command"] in {"ae_equipInventoryItem", "ae_setFireMode"}:
                    move(e, r, max(0, draw - 3))
    starts = [(e, r) for e, r in pairs if e.name == "ae_animDeltaCorrection"
              and "IDEALPOINT_X_SCALE_TO_ATTACK" in r["args"]]
    if not starts:
        return
    scale = "ae_aDC_TranslationMaxScale"
    if not any(e.name == scale for e in events):
        anim.children.append(block("event", q(scale), children=[
            leaf("frame", 0), leaf("row", 0), leaf("locked", 0), leaf("float", 10)]))
        records.append(dict(starts[0][1], command=scale, command_2016=scale,
                            frame_eternal=0, frame_2016=0, row=0, args=["10"], synthesized=True))
    for e, r in starts:
        f = r["frame_2016"]
        for cap, cr in pairs:
            if cap.name == "ae_aDC_TranslationMaxCorrectionPerFrame" and f - 1 <= cr["frame_2016"] <= f:
                move(cap, cr, max(0, cr["frame_2016"] - 2))
        if "IDEALDIR_NOOP" in r["args"] and any(
                end.name in {"ae_animDeltaCorrectionEnd", "ae_animDeltaCorrectionGoal"}
                and er["args"][:2] == ["B_FALSE", "B_TRUE"] and er["frame_2016"] == f + 1
                for end, er in pairs):
            move(e, r, f + 2)


def _time_order(anim: Node, records: list[dict]) -> list[dict]:
    """A clip's rows in Eternal's time order: by the frame they are written on, then the frame Eternal placed them on,
    then Eternal's row. A row moved onto the frame before the last (:func:`last_row_frame`) stays after the rows Eternal
    placed earlier on that frame and before the ones it placed later; rows of one Eternal frame keep their row order.
    2016 dispatches the rows a frame passes in the order the decl lists them (inferred from the watched loss below),
    and Eternal's decl lists a frame's rows in any row order: the first ported demon's berserk_above_front player clip lists
    ae_detachCamera (row 2), ae_releasePlayerFromSync (row 1) and ae_setViewAnglesFromCamera (row 3), all at its last
    frame 105 of 106; moved to frame 104 in that order the release was lost (R-LV8, watched), released first it fires
    (R-LV7: the release alone on 104 fired). The notify a row is heard by (BRAIN_HEARS, the fire control's) stays
    right after it. ``records``: the clip's conversion records, one per written row in writing order; returned in
    the new order."""
    events = [c for c in anim.children if c.key == "event"]
    if len(events) != len(records) or len(events) < 2:
        return records
    keyed = sorted(((r["frame_2016"], r["frame_eternal"], r["row"]), i) for i, r in enumerate(records))
    order = [i for _k, i in keyed]
    if order == list(range(len(records))):
        return records
    others = [c for c in anim.children if c.key != "event"]
    anim.children[:] = others + [events[i] for i in order]
    return [records[i] for i in order]


def _ragdoll_last(anim: Node, rows: list[dict], first_row: int) -> list[str]:
    """On a body's clip (a model that is not the demon's AI), the ragdoll start is the clip's last row.

    2016 stops a body's clip at its ``ae_aFStart``: no row after it fires (R-LV8, watched: nothing recorded on the body
    after it, so a burn or removal row there never ran and the body stayed 18 to 20 s), and every stock gore clip puts
    the row last (R-LV8, 1,120 clips read; what follows it there is sounds and no-ops). So the rows Eternal places later
    than the clip's first ragdoll start are not carried (the body's end is its entity's timer, as 2016's gore bodies':
    doomforge.doom2016.effects.gorebody), and the start goes after the other rows of its frame. Returns the dropped
    rows as "<frame> <command>"; ``rows`` (the conversion records) loses them too. A clip that starts no ragdoll is
    left as it is. Grade: watched (2016's stop), read (the stock order)."""
    events = [c for c in anim.children if c.key == "event"]
    starts = [int(float(e.value("frame", "0"))) for e in events if unq(e.head[1]) == AF_START]
    if not starts:
        return []
    at = min(starts)
    dropped = [e for e in events if int(float(e.value("frame", "0"))) > at]
    last = [e for e in events if unq(e.head[1]) == AF_START and int(float(e.value("frame", "0"))) == at][:1]
    keep = [c for c in anim.children if c not in dropped and c not in last]
    anim.children = keep + last
    gone = [f"{int(float(e.value('frame', '0')))} {unq(e.head[1])}" for e in dropped]
    for i in range(len(rows) - 1, first_row - 1, -1):
        if rows[i]["frame_2016"] > at:
            del rows[i]
    return gone


def _num(v: float) -> str:
    s = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _g(v: str) -> str:
    return _num(float(v))


class DeclNamer:
    """Maps decl and sound values named by frame-command rows."""

    def __init__(self, owner_decls: dict[str, str], *, voice_aliases=None):
        # owner_decls: Eternal decl name -> scope ("owner"/"shared") for every
        # decl in the owner's extracted closure.
        self.owner_decls = owner_decls
        self.remaps = {}
        self.voice_aliases = voice_aliases or {}
        self.seen: dict[tuple[str, str], str] = {}

    def __call__(self, kind: str, value: str) -> str:
        if value == "":
            return value
        if kind == "sound":
            out = naming.sound_decl(value)
        elif kind == "aiVoiceOver":
            voice = self.voice_aliases.get(value, value)
            out = naming.decl("aivoiceover/" + voice).replace("aivoiceover/", "")
        else:  # damage or projectile
            out = naming.decl(self.remaps.get((kind, value), value))
        self.seen[(kind, value)] = out
        return out



_GORE_SLOT = re.compile(r"(?m)^([ 	]*)Gore[ 	]+(\d+)[ 	]*\{[ 	]*$")
_KIT_PAIR = re.compile(r'(?m)^[ 	]*"([^"]+)"[ 	]*=[ 	]*"([^"]*)"[ 	]*$')


def inventory_slots(tree, actor):
    """Resolve inventory indices to the two attachment tags on a holsterable weapon."""
    from mounts.sdk.core.decl.decltext import unquote

    entity = tree("entitydef", actor)
    items = entity.find("edit", "startingInventory") if entity else None
    slots = {}
    for item in items.children if items else ():
        index = re.fullmatch(r"item\[(\d+)\]", item.key)
        if not index or not item.scalar("inventoryDecl"):
            continue
        weapon = tree("weapon", unquote(item.scalar("inventoryDecl")))
        if not weapon:
            continue
        hand, hip = (unquote(weapon.scalar("edit", k) or "") for k in ("equipSlot", "holsterSlot"))
        if hand in ("EQUIP_LEFT_HAND", "EQUIP_RIGHT_HAND") and hip.startswith("EQUIP_HOLSTER_"):
            slots[int(index[1])] = (hand[6:].lower(), hip[6:].lower())
    return slots


def convert_events(events_node: Node, converted: set[str], frame_counts: dict[str, int],
                   namer: DeclNamer, seeker: str = "script", actor: bool = True,
                   body: bool | None = None, script_sound_events: frozenset[str] = frozenset(),
                   script_commands: frozenset[str] = frozenset(), counter_sound: str | None = None,
                   slots: dict | None = None, tracking: dict | None = None) -> tuple[Node, dict, list[dict]]:
    """``seeker``: ``script`` (the default, as ``doomforge.eternal.rules.chassis.decls``) turns
    each ``ae_waveBlastTelegraph`` row into an ``ae_notify
    "eternal:waveBlastTelegraph:<wave>:<delay>:<tag>"`` row on the same frame
    and row (the brain launches the wave: <demon>_brain.lua ``route_frame``), so
    the native wave is not launched as well; ``native`` keeps the native row
    and adds no notify. ``actor``: the clips are the demon's own (an AI); False for a body a kill or a gib leaves,
    whose ``ae_startRagdoll`` rows are written ``ae_aFStart`` (``RAGDOLL_START``). ``body`` (default: not ``actor``): the
    clips are a gore body's, which 2016 stops at their ragdoll start (``_ragdoll_last``); False for a non-AI model with
    no figure (the sync model)."""
    stops_at_ragdoll = (not actor) if body is None else body
    if seeker not in ("script", "native"):
        raise ValueError(f"seeker must be script or native, not {seeker!r}")
    fmts = vocab.formats()
    out = block("events")
    stats = Counter()
    by_cmd = Counter()
    trims = Counter()
    notify = Counter()
    borrowed = Counter()
    past_eof_dropped = Counter()
    unknown_enum = Counter()               # rows (or flags) left out for an enum value 2016 lacks (enum_unknown)
    after_ragdoll: dict[str, list[str]] = {}
    dropped_missing_clips: list[str] = []
    rows: list[dict] = []
    problems: list[str] = []
    transferred_sounds = set()
    for anim in events_node.all("anim"):
        path = unq(anim.head[1])
        evs = anim.all("event")
        counter = counter_sound and any(
            unq(ev.head[1]) == "ae_sound" and any(
                c.key == "soundevent" and unq(c.head[1]) == counter_sound for c in ev.children)
            and not any(c.key == "disabled" and c.head[1:] == ["1"] for c in ev.children) for ev in evs)
        stats["source_events"] += len(evs)
        if path not in converted:
            dropped_missing_clips.append(path)
            stats["dropped_missing_clip_events"] += len(evs)
            continue
        nframes = frame_counts.get(path)
        first_row = len(rows)
        a_out = block("anim", q(naming.resource(path)))
        indicators = daze_rows(
            (ev.name, [unq(" ".join(c.head[1:])) for c in ev.children])
            if ev.value("disabled") != "1" else ("", []) for ev in evs)
        for i, ev in enumerate(evs):
            if i in indicators:
                stats["dropped_hammer_daze"] += 1
                continue
            name = unq(ev.head[1])
            fields = {c.key: c for c in ev.children if c.key in _META}
            args = [c for c in ev.children if c.key not in _META and c.key not in _META_DROP]
            if any(c.key == "disabled" and c.head[1:] == ["1"] for c in ev.children):
                stats["dropped_disabled_in_eternal"] += 1
                continue
            args = [c for c in args if c.key != "disabled"]
            # Row flags precede the typed arguments on newer clips. Read on
            # two ground actors. The host spells the lock as a separate field.
            flags = {flag for c in args if c.key == "flags" for flag in c.head[1:]}
            if "ANIM_EVENT_FLAG_DISABLED" in flags:
                stats["dropped_disabled_in_eternal"] += 1
                continue
            if flags == {"ANIM_EVENT_FLAG_LOCKED"}:
                fields["locked"] = leaf("locked", "1")
                args = [c for c in args if c.key != "flags"]
            if name == "ae_throwProjectile" and any(c.key == "projectile" and c.head[1:] == ['""'] for c in args):
                stats["dropped_empty_projectile"] += 1
                continue
            if name.startswith("ae_sound") and any(
                    c.key == "soundevent" and c.head[1:] == ['"_emptyname"'] for c in args):
                # Sync carriers can author a placeholder at the final impact.
                # Salting this sentinel invents a reference to an absent event.
                stats["dropped_empty_sound"] += 1
                continue
            # The collection viewer owns its loose display props. The game's
            # MD6 reader resolves entityDef arguments even for unplayed clips.
            if "model_viewer" in path.split("/") and name in ("ae_spawnEntityAtTag", "ae_detachEntity"):
                stats["dropped_viewer_props"] += 1
                continue
            if script_sound_events and name.startswith("ae_sound") and len(args) == 1 and args[0].key == "soundevent":
                source_sound = unq(args[0].head[1])
                if source_sound in script_sound_events:
                    # The package posts this cue on an accepted action. Keep its bank dependency
                    # while preventing the animation from starting a second Wwise instance.
                    namer("sound", source_sound)
                    transferred_sounds.add(source_sound)
                    stats["script_sound_events"] += 1
                    continue
            for c in ev.children:
                if c.key in _META_DROP:
                    stats[f"meta_dropped_{c.key}"] += 1
            if name in BORROWED_FROM_2016:
                stats["dropped_borrowed_from_2016"] += 1
                borrowed[name] += 1
                continue
            f_et = float(fields["frame"].head[1])
            f16 = int(math.floor(f_et + 0.5))
            clamped = False
            last = last_row_frame(nframes)
            if nframes is not None and f_et >= nframes and name not in PAST_EOF_CLAMP_COMMANDS:
                stats["dropped_past_eof"] += 1
                past_eof_dropped[name] += 1
                continue
            if last is not None and f16 > last:
                f16 = last
                clamped = True
                stats["frames_moved_before_last"] += 1
            body: list[Node] = [leaf("frame", f16), leaf("row", fields["row"].head[1]),
                                leaf("locked", fields.get("locked", leaf("locked", "0")).head[1])]
            out_name = name
            stop_gore_fx = False
            record = {"clip": path, "command": name, "frame_eternal": f_et, "frame_2016": f16,
                      "clamped": clamped, "row": int(fields["row"].head[1])}
            if slots and name in ("ae_holsterInventoryItem", "ae_hideInventory"):
                # The holster command takes the occupied hand. During a kill
                # the gun is stowed. Hiding both slots warns on the empty hand.
                if name == "ae_holsterInventoryItem":
                    hand, _ = slots[int(args[0].head[1])]
                    tags, command = [hand], "ae_holsterItem"
                else:
                    tags = sorted({hip for _, hip in slots.values()})
                    command = "ae_hideAttachment"
                for tag in tags:
                    a_out.children.append(block("event", q(command), children=body + [leaf("string", q(tag))]))
                    by_cmd[command] += 1
                    stats["emitted_events"] += 1
                    rows.append({**record, "command_2016": command, "args": [tag], "replaces": name})
                continue
            if name in BRAIN_ROWS or name in script_commands:
                if name in script_commands:
                    if any(c.key == "flags" and "ANIM_EVENT_FLAG_DISABLED" in c.head[1:] for c in args):
                        stats["dropped_disabled_in_eternal"] += 1
                        continue
                    args = [c for c in args if c.key != "flags"]
                vals = [unq(" ".join(c.head[1:])) for c in args]
                msg = ":".join(["eternal", name[3:]] + [_g(v) if c.key == "float" else v for c, v in zip(args, vals)])
                if counter and name == "ae_featureCategory" and vals[:1] == ["DEFLECT"]:
                    msg += ":counter"
                body.append(leaf("string", q(msg)))
                out_name = "ae_notify"
                notify[name + " (the brain's)"] += 1
                record.update(command_2016="ae_notify", args=[msg], replaces=name)
            elif name == RAGDOLL_START and not actor:
                if any(unq(" ".join(c.head[1:])) not in ("0", "") for c in args):
                    problems.append(f"{path}: {name} with arguments other than 0 on a body: ae_aFStart has none")
                out_name = AF_START
                stats["ragdoll_start_written_af_start"] += 1
                record.update(command_2016=AF_START, args=[], replaces=RAGDOLL_START)
            elif name in NOTIFY_SCHEME:
                pattern, types = NOTIFY_SCHEME[name]
                vals = []
                for (c, t) in zip(args, types):
                    if c.key != t:
                        problems.append(f"{path}: {name} arg token {c.key} != {t}")
                    v = unq(" ".join(c.head[1:]))
                    vals.append(_g(v) if t == "float" else v)
                if len(args) != len(types):
                    problems.append(f"{path}: {name} has {len(args)} args, expected {len(types)}")
                msg = pattern.format(*vals)
                body.append(leaf("string", q(msg)))
                out_name = "ae_notify"
                notify[name] += 1
                record.update(command_2016="ae_notify", args=[msg])
            elif empty_trace_damage(name, ((c.key, unq(" ".join(c.head[1:]))) for c in args)):
                stats["dropped_empty_trace_damage"] += 1
                continue
            elif name == "ae_voiceOver" and all(unq(" ".join(c.head[1:])) == "" for c in args):
                stats["dropped_empty_voiceover"] += 1
                continue
            elif (name == "ae_startFX_CheckContext" and len(args) == 3 and args[0].key == "fxCondition_t"
                  and args[1].key == "aiFXContext_t"
                  and args[1].head[1:] in (["AIFX_SUPPRESS_ANIM_BLEND_OUT"], ["AIFX_PHASE_SHIFT_TRAVERSAL_CHECK"])
                  and args[2].head == ["bool", "0"] and not enum_unknown("fxCondition_t", args[0].head[1])):
                # 2016 lacks these contexts. Raise the same condition at the
                # authored frame. The ordinary stop commands still end the effect.
                out_name = "ae_startFX"
                body.append(args[0])
                metric = ("fx_without_blend_context" if args[1].head[1] == "AIFX_SUPPRESS_ANIM_BLEND_OUT"
                          else "fx_without_traversal_context")
                stats[metric] += 1
                record.update(command_2016=out_name, args=[args[0].head[1]], replaces=name)
            elif name in fmts and any(enum_unknown(c.key, " ".join(c.head[1:])) for c in args):
                # an engine row whose enum argument names only values 2016's enum lacks does nothing in 2016 but warn
                # ("reading unknown value ... for enum"): not written (enum_unknown)
                stats["dropped_enum_unknown_to_2016"] += 1
                unknown_enum[name] += 1
                continue
            elif name in fmts:
                fmt = fmts[name][1:]
                kept = []
                for i, c in enumerate(args):
                    tok = "sound" if c.key == "soundevent" else c.key
                    if i < len(fmt):
                        if not vocab.token_accepts(tok, fmt[i]):
                            problems.append(f"{path}: {name} arg {i + 1} token {tok} does not fit format {fmt[i]}")
                        val = " ".join(c.head[1:])
                        if tok in vocab.DECL_TOKENS:
                            val = q(namer(tok, unq(val)))
                        elif vocab.is_decl_token(tok):
                            problems.append(f"{path}: {name} arg {i + 1} names a {tok} decl the converter does not name")
                        elif (vocab.is_enum_token(tok) and _ENUM_WORDS.fullmatch(val)
                              and not vocab.enum_value_known(val, tok)):
                            # some words of a flag set 2016 has, some it lacks: the ones it has are written. Only an
                            # enum's words are filtered: a value of any other token (a vec3's "( x y z )") is kept.
                            val = " ".join(w for w in val.split() if vocab.enum_value_known(w, tok))
                            unknown_enum[name + " (some flags)"] += 1
                        kept.append(Node(head=[tok] + val.split(" ") if tok not in vocab.DECL_TOKENS else [tok, val]))
                    else:
                        why = REVIEWED_TRIMS.get((name, tok))
                        if why is None:
                            problems.append(f"{path}: {name} extra arg {tok} not reviewed")
                        trims[(name, tok, " ".join(c.head[1:]))] += 1
                        if (name, tok) == ("ae_hideRenderModelWithFXControl", "bool") and c.head[1:] == ["1"]:
                            stop_gore_fx = True
                if len(args) < len(fmt):
                    problems.append(f"{path}: {name} has {len(args)} args, format needs {len(fmt)}")
                body.extend(kept)
                record.update(command_2016=name, args=[" ".join(k.head[1:]) for k in kept])
                if name == "ae_waveBlastTelegraph" and seeker == "script":
                    vals = [unq(" ".join(k.head[1:])) for k in kept]
                    msg = ":".join(["eternal", "waveBlastTelegraph"] +
                                   [_g(v) if k.key == "float" else v for k, v in zip(kept, vals)])
                    body = body[:3] + [leaf("string", q(msg))]
                    out_name = "ae_notify"
                    notify["ae_waveBlastTelegraph (script seeker)"] += 1
                    record.update(command_2016="ae_notify", args=[msg], replaces="ae_waveBlastTelegraph")
            elif name in ETERNAL_ONLY:
                # any other recognised Eternal-only command: generic notify,
                # "eternal:<command without ae_>[:<arg>...]"
                vals = [unq(" ".join(c.head[1:])) for c in args]
                msg = ":".join(["eternal", name[3:]] + [_g(v) if c.key == "float" else v for c, v in zip(args, vals)])
                body.append(leaf("string", q(msg)))
                out_name = "ae_notify"
                notify[name] += 1
                record.update(command_2016="ae_notify", args=[msg])
            else:
                problems.append(f"{path}: {name} is neither a 2016 command nor a recognised Eternal-only command")
                continue
            if out_name == "ae_setLaserState":
                # Eternal's row names a laser collection of the targeting decl or a tag, and each laser of the
                # name goes on after its own start delay (FUN_14096d760).  2016's handler switches the entries
                # of its laser list whose name IS the row's string and knows no collection and no delay
                # (VK FUN_1403ED2B0), so a row left native switches nothing for a collection name.  The row
                # goes to the script layer, which switches each laser of the name on the engine's laser
                # targeter ("laser_state:<name>:<0|1>", enemy_brain route_frame).
                vals = {c.key: unq(" ".join(c.head[1:])) for c in body[3:]}
                on = "1" if vals.get("bool") in ("1", "true") else "0"
                msg = f"laser_state:{vals.get('string', '')}:{on}"
                body = body[:3] + [leaf("string", q(msg))]
                out_name = "ae_notify"
                notify["ae_setLaserState (laser_state)"] += 1
                record.update(command_2016="ae_notify", args=[msg], replaces="ae_setLaserState")
            by_cmd[out_name] += 1
            stats["emitted_events"] += 1
            a_out.children.append(block("event", q(out_name), children=body))
            rows.append(record)
            if out_name in ("ae_aIPullTrigger", "ae_equipInventoryItem"):
                # TL4: 2016 fires a demon's weapon only with its aim tracker on target, which the demon
                # (Eternal fkGraph aim) never reports, so the brain's script-side fire control fires;
                # these rows tell it of the clip's own pulls and equips ("pull_trigger:<hand>:<0|1>",
                # "equip:<item>"), beside the engine rows
                vals = [unq(" ".join(c.head[1:])) for c in body[3:]]
                if out_name == "ae_equipInventoryItem":
                    msg = "equip:" + (vals[0] if vals else "0")
                else:
                    msg = "pull_trigger:" + ":".join(vals)
                a_out.children.append(block("event", q("ae_notify"), children=body[:3] + [leaf("string", q(msg))]))
                notify[out_name + " (script fire control)"] += 1
                rows.append({**record, "command_2016": "ae_notify", "args": [msg]})
            if out_name in BRAIN_HEARS:
                # the engine's own row stays; the brain hears it too, in the generic form the script SDK already
                # delivers ("eternal:<command without ae_>[:<arg>...]", BRAIN_HEARS for why each)
                msg = ":".join(["eternal", out_name[3:]] + [_g(v) if k.key == "float" else unq(v)
                                                           for k, v in ((k, " ".join(k.head[1:])) for k in body[3:])])
                a_out.children.append(block("event", q("ae_notify"), children=body[:3] + [leaf("string", q(msg))]))
                notify[out_name + " (" + BRAIN_HEARS[out_name] + ")"] += 1
                rows.append({**record, "command_2016": "ae_notify", "args": [msg]})
            if stop_gore_fx:
                # Eternal stops the wound effects as it hides the model (stopGoreFX); 2016's command has no such
                # argument, so the row tells the brain to stop them (lane TY12: fx_stop on the gore condition)
                a_out.children.append(block("event", q("ae_notify"), children=body[:3] + [leaf("string", q(GORE_FX_STOP))]))
                notify["ae_hideRenderModelWithFXControl stopGoreFX"] += 1
                rows.append({**record, "command_2016": "ae_notify", "args": [GORE_FX_STOP]})
        records = rows[first_row:]
        _sequence_host_commands(a_out, records, tracking)
        for added in records[len(rows) - first_row:]:
            by_cmd[added["command_2016"]] += 1
            stats["emitted_events"] += 1
        rows[first_row:] = _time_order(a_out, records)
        if stops_at_ragdoll:
            after = _ragdoll_last(a_out, rows, first_row)
            if after:
                stats["dropped_after_ragdoll_start"] += len(after)
                after_ragdoll[path] = after
        if a_out.children:
            out.children.append(a_out)
    missing = script_sound_events - transferred_sounds
    if missing:
        raise ValueError(f"script_sound_events missing from converted clips: {sorted(missing)}")
    report = {
        "stats": dict(stats),
        "enum_values_2016_lacks": dict(unknown_enum),
        "emitted_by_command": dict(sorted(by_cmd.items())),
        "notify_rows_by_eternal_command": dict(notify),
        "dropped_borrowed_from_2016": {k: {"rows": v, "why": BORROWED_FROM_2016[k]} for k, v in borrowed.items()},
        "dropped_past_eof": dict(sorted(past_eof_dropped.items())),
        "dropped_after_ragdoll_start": after_ragdoll,
        "trimmed_args": {f"{k[0]} {k[1]} {k[2]}": v for k, v in sorted(trims.items())},
        "dropped_event_blocks_for_missing_clips": len(dropped_missing_clips),
        "problems": problems,
        "max_frame_rounding_error": max((abs(r["frame_2016"] - r["frame_eternal"]) for r in rows), default=0.0),
    }
    return out, report, rows


def _scale_joint_groups(node: Node, *, scale: float = 1.0) -> int:
    unit_scale = UNITS_PER_METRE * scale
    n = 0
    for grp in node.children:
        if not grp.block:
            continue
        for j in grp.children:
            if not j.block or j.key == "args":
                continue
            for c in j.children:
                if c.key == "offset" and len(c.head) == 2:
                    xs = c.head[1].strip("() ").split()
                    c.head[1] = "( " + " ".join(f"{float(x) * unit_scale:.6f}" for x in xs) + " )"
                    n += 1
                elif c.key == "radius":
                    c.head[1] = f"{float(c.head[1]) * unit_scale:.6f}"
                    n += 1
    return n


def _scale_props(node: Node, *, scale: float = 1.0) -> int:
    unit_scale = UNITS_PER_METRE * scale
    n = 0
    for prop in node.all("prop"):
        for tag in prop.all("tag"):
            for c in tag.children:
                if c.key == "trans":
                    xs = c.head[1].strip("() ").split()
                    c.head[1] = "( " + " ".join(_num(float(x) * unit_scale) for x in xs) + " )"
                    n += 1
    return n


# Tags the 2016 engine looks up by name on an AI's md6Def that the Eternal
# first ported demon keeps elsewhere (TL1 run log: ``InitAimTargeting INVALID Tag`` for
# the targeting decl's tag names; ``can't find focus tracking tag
# focus_aim_precise in md6def``).  2016 demons define each as a zero-offset
# tag on one of their own joints (Baron: aimassist_head on head,
# aimassist_body on spine1, fx_arm_left/right on the forearm rolls); here
# each is a tag on the demon's own joint.  The joints follow the demon's
# own data: aimassist_head / aimassist_body are its entityDef aimPointJoints
# HEAD (head_part01_md) and TORSO (spine_part04_md); target_origin is the
# origin; fx_arm_left / fx_arm_right are its forearms (arm_lower_lf/_rt,
# radiusDamageJoints).  focus_aim_precise / focus_look_precise are Eternal
# FK effectors (fkgraph/<demon>: focus_aim_precise -> tag "rocket"); 2016
# tracks focus on md6Def tags, so the effector becomes a copy of the tag it
# names.  A tag already defined is never replaced.


# Tag names the engine itself looks up, which the two games spell differently: the rear feet's footstep
# position (Eternal "fx_foot_left_rear" / "fx_foot_right_rear", strings of DOOMEternalx64vk 25216728; DOOM 2016
# "fx_left_rear_foot" / "fx_right_rear_foot", VK FUN_14074B200).  A demon's Eternal tag is carried under the 2016
# name as well, or its rear footsteps play at the entity origin.
ENGINE_TAG_NAMES = {"fx_foot_left_rear": "fx_left_rear_foot", "fx_foot_right_rear": "fx_right_rear_foot"}


def add_engine_named_tags(props: Node) -> list[str]:
    """For each tag of ``ENGINE_TAG_NAMES`` the md6Def defines, add a copy under DOOM 2016's name (beside it,
    in the same prop).  A 2016 name already defined is left alone.  Returns the names added."""
    added = []
    have = {unq(t.head[1]) for p in props.all("prop") for t in p.all("tag")}
    for prop in props.all("prop"):
        for tag in list(prop.all("tag")):
            want = ENGINE_TAG_NAMES.get(unq(tag.head[1]))
            if want is None or want in have:
                continue
            copy = block("tag", q(want), children=[Node(head=list(c.head)) for c in tag.children if not c.block])
            prop.children.insert(prop.children.index(tag) + 1, copy)
            have.add(want)
            added.append(want)
    return added


def _parse_tag_vec3(tag: Node) -> tuple[float, float, float] | None:
    raw = tag.value("trans")
    if not raw:
        return None
    parts = raw.strip("() ").split()
    if len(parts) != 3:
        return None
    try:
        return (float(parts[0]), float(parts[1]), float(parts[2]))
    except ValueError:
        return None


def reconcile_weapon_muzzle_tags(props: Node) -> list[str]:
    """Reconcile Eternal 1P weapon ``muzzle`` vs ``fx_muzzle`` tags in ``prop "_info"``.

    DOOM Eternal 1P weapon md6Defs move ``tag "muzzle"`` back to the receiver/camera origin
    (for hitscan trace start) and add ``tag "fx_muzzle"`` at the actual barrel tip for 1P weapon FX.
    DOOM 2016 weapon FX decls and ``idHandsItem::GetMuzzlePos`` query ``tag "muzzle"`` exclusively,
    so leaving Eternal's receiver-placed ``muzzle`` makes muzzle flash particles spawn near the gun
    butt. When ``prop "_info"`` defines both ``fx_muzzle`` and ``muzzle`` with ``fx_muzzle`` at least
    5 DOOM units further forward (+X) than ``muzzle``, align ``muzzle`` to ``fx_muzzle``'s transform
    and parent while keeping ``fx_muzzle`` intact.
    """
    info = props.find("prop", "_info")
    if info is None:
        return []
    by_name = {unq(t.head[1]): t for t in info.all("tag")}
    fx_tag = by_name.get("fx_muzzle")
    muz_tag = by_name.get("muzzle")
    if fx_tag is None:
        return []
    reconciled: list[str] = []
    if muz_tag is None:
        copy = block("tag", q("muzzle"), children=[Node(head=list(c.head)) for c in fx_tag.children if not c.block])
        info.children.append(copy)
        reconciled.append("muzzle(added_from_fx_muzzle)")
        return reconciled
    fx_xyz = _parse_tag_vec3(fx_tag)
    muz_xyz = _parse_tag_vec3(muz_tag)
    if fx_xyz is not None and muz_xyz is not None and (fx_xyz[0] - muz_xyz[0]) > 5.0:
        muz_tag.children = [Node(head=list(c.head)) for c in fx_tag.children if not c.block]
        reconciled.append(f"muzzle({muz_xyz[0]:.2f}->{fx_xyz[0]:.2f})")
    return reconciled


def ensure_empty_info_origin_tag(props: Node) -> bool:
    """Ensure a non-actor model with an empty ``prop "_info"`` (e.g. a projectile MD6 whose
    ``targetingDecl`` queries tag ``"origin"`` via ``idAnimatedEntity::InitAimTargeting``) defines
    ``tag "origin"`` on ``parent "origin"``."""
    info = props.find("prop", "_info")
    if info is None or list(info.all("tag")):
        return False
    info.children.append(block(
        "tag",
        q("origin"),
        children=[
            leaf("trans", "( 0 0 0 )"),
            leaf("rot", "( 0 0 0 1 )"),
            leaf("parent", q("origin")),
        ],
    ))
    return True


def _joint_names(jg: Node, props: Node) -> set[str]:
    names = {"origin"}
    for grp in jg.children:
        for j in grp.children:
            if not j.block and j.head:
                names.add(unq(j.head[0]))
    for prop in props.all("prop"):
        for tag in prop.all("tag"):
            par = tag.value("parent")
            if par:
                names.add(unq(par))
    return names


def add_engine_tags(props: Node, jg: Node, engine_tags, *, scale: float = 1.0) -> dict:
    """Add the demon's engine tags (the animlayer table's ``engine_tags``: pairs of
    name and ``{"parent": joint}`` or ``{"copy": tag}``) to the ``_info`` prop; returns {added, skipped}."""
    if not isinstance(engine_tags, (list, tuple)):
        raise ValueError("add_engine_tags needs the demon's engine tags (its animation table's engine_tags)")
    info = props.find("prop", "_info")
    if info is None:
        info = block("prop", q("_info"))
        props.children.insert(0, info)
    have = {t.name: t for p in props.all("prop") for t in p.all("tag")}
    joints = _joint_names(jg, props)
    added, skipped = [], []
    for name, how in engine_tags:
        if name in have:
            continue
        if "copy" in how:
            src = have.get(how["copy"])
            if src is None:
                skipped.append(f"{name}: no tag {how['copy']}")
                continue
            tag = block("tag", q(name), children=[Node(head=list(c.head)) for c in src.children if not c.block])
        else:
            if how["parent"] not in joints:
                skipped.append(f"{name}: no joint {how['parent']}")
                continue
            trans = how.get("trans", (0, 0, 0))
            rot = how.get("rot", (0, 0, 0, 1))
            if (len(trans) != 3 or len(rot) != 4 or not all(math.isfinite(v) for v in (*trans, *rot))
                    or abs(math.hypot(*rot) - 1) > 1e-4):
                raise ValueError(f"invalid engine tag transform for {name}")
            offset = "( " + " ".join(_num(v * scale * UNITS_PER_METRE) for v in trans) + " )"
            rotation = "( " + " ".join(_num(v) for v in rot) + " )"
            tag = block("tag", q(name), children=[leaf("trans", offset), leaf("rot", rotation),
                                                  leaf("parent", q(how["parent"]))])
        info.children.append(tag)
        have[name] = tag
        added.append(name)
    return {"added": added, "skipped": skipped}


GORE_HIT_PREFIX = "gore_"
GORE_FX_STOP = "gore_fx_stop"
#: clip rows the engine plays and the brain also hears as "eternal:<name>[:<arg>...]", with what the brain keeps:
#: the pending attack check of Shared_ShouldAttack (Eternal waits for the clip's ae_makeAttackCheck before it weighs
#: the next attack: waitForPendingAttackCheck on a node flagged AW_CF_ATTACK, waitForPendingAttackCheckAlways on any
#: node, FUN_140a06a90; the attack's start clears the flag, FUN_14076db90), and the aim a throw is solved to (a clip
#: re-aims between its launch rows: the second ported demon's grenade cycle sets the aim to the enemy at frame 10,
#: selects a point 0.1 s ahead at 22 and re-tests the throw at 23, R-AR4; 2016's own rows aim the body).
BRAIN_HEARS = {"ae_makeAttackCheck": "attack check", "ae_clearAttackCheck": "attack check",
               "ae_selectAimFocusPoint": "aim", "ae_setAimFocusToEnemy": "aim"}


def add_gore_hit_groups(jg: Node | None, eternal_block: str | None) -> list[str]:
    """Eternal's ``goreWoundHitGroup`` spheres as 2016 ``hitTestGroup
    "gore_<name>"`` groups (lane TY12).

    Eternal gates each wound on a gore hit group (spheres on joints) that 2016
    does not have as a kind; 2016 demons author the same thing as extra
    hit-test groups named ``gore_*`` that a wound names in
    ``damageRequirements.hitTestGroup`` (the hellified soldier's
    ``gore_chest_left`` .. ``gore_back_right``).  Offsets and radii are in
    metres here; the caller's joint-group scaling makes them units."""
    if jg is None or not eternal_block:
        return []
    src = parse_text("{\n" + eternal_block + "\n}")
    groups = src.find("jointGroups") or src
    added = []
    for g in groups.all("goreWoundHitGroup"):
        name = GORE_HIT_PREFIX + g.name
        if jg.find("hitTestGroup", name) is not None:
            continue
        jg.children.append(Node(head=["hitTestGroup", q(name)], block=True, children=g.children))
        added.append(name)
    return added


ROOT_JOINT = "origin"
ROOT_GROUP_ORDER = ("chest", "torso", "gut", "groin", "base")


def damage_from_hit_groups(jg):
    """An ambient AI may have only collision spheres. Keep each sphere's
    joint in the same region when creating the host's damage groups."""
    if jg is None or jg.find("damageGroup"):
        return
    assigned = set()
    groups = []
    for hit in jg.all("hitTestGroup"):
        joints = []
        for child in hit.children:
            key = child.key
            if key != "args" and child.find("radius") and key.lower() not in assigned:
                joints.append(leaf(key))
                assigned.add(key.lower())
        if joints:
            groups.append(block("damageGroup", hit.head[1], children=joints))
    jg.children[:0] = groups


def add_root_to_damage_group(jg: Node | None) -> str | None:
    """2016 reports some hits on the model's root joint (``origin``: 229 shotgun pellets on the demon in
    M22's run r1) and warns "model ... has no damage group containing joint 'origin'" for each one when no
    damageGroup lists it; Eternal's hit tests never resolve to the root, so its md6Defs leave it out.  2016's own
    demons list ``origin`` in their torso group (23 of 132 stock md6Defs: chest 18, gut, torso, groin, base).
    The root joins the first of those groups the demon has, else its first damageGroup.  Returns the group."""
    if jg is None:
        return None
    groups = [g for g in jg.children if g.head and g.head[0] == "damageGroup"]
    for g in groups:
        if any(c.head and c.head[0] == ROOT_JOINT for c in g.children or ()):
            return None
    if not groups:
        return None
    by_name = {unq(g.head[1]): g for g in groups if len(g.head) > 1}
    target = next((by_name[n] for n in ROOT_GROUP_ORDER if n in by_name), groups[0])
    target.children.append(Node(head=[ROOT_JOINT]))
    return unq(target.head[1])


def fix_null_tag_parents(props: Node) -> list[str]:
    """Rewrite Eternal ``parent "(null)"`` (or empty) tag parents to ``parent "origin"``.

    Eternal's binary md6Def serializer writes ``parent "(null)"`` on tags attached directly to the
    model root. DOOM 2016's ``idTagInfo::FindJoint`` looks up a literal joint named ``(null)``,
    logs ``joint <(null)> not found on tag <...>`` at boot, and falls back to the model root.
    Keyed on the literal ``(null)`` parent token across Eternal md6Defs; grade: watched + read."""
    fixed: list[str] = []
    for prop in props.all("prop"):
        for tag in prop.all("tag"):
            for c in tag.children:
                if c.key == "parent" and len(c.head) >= 2:
                    raw = unq(c.head[1]).strip()
                    if not raw or raw.lower() == "(null)":
                        c.head[1] = q(ROOT_JOINT)
                        fixed.append(tag.name or "")
    return fixed


def rename_attachment_props(props: Node, carried_md6: frozenset[str]) -> list[str]:
    """A per-attachment prop (its tags for an attached model) is found by the attached model's
    md6Def name (stock: prop "zion/objects/weapons/ai/hellified_marine_rifle.md6" beside the
    weapon's thirdPersonMD6 of that name).  Eternal names it "md6def/<path>"; a model the mod
    carries is served as mods/<salt>/<path>, so the prop takes that name (TL3 live:
    "AddAttachment ... has no tag info for 'mods/<salt>/objects/weapons/ai/<demon>_rocket_base.md6'"
    and the weapon never fired)."""
    renamed = []
    for prop in props.all("prop"):
        name = prop.name or ""
        bare = name[len("md6def/"):] if name.startswith("md6def/") else name
        if bare in carried_md6 or name in carried_md6:
            prop.head[1] = q(naming.decl(bare))
            renamed.append(bare)
    return renamed


def _apply_clip_event_supplements(
    events_node: Node,
    supplements: dict[str, list[dict]] | None,
    converted: set[str],
    frame_counts: dict[str, int],
) -> int:
    """Append authored supplemental clip events into ``events_node`` before 2016 conversion.

    Each event's frame index is validated against the clip's known frame count (``0 <= frame <= nframes``),
    and the resulting rows flow through ``convert_events`` so command format checks, sound-event salting,
    last-frame clamping, and time ordering apply identically to source rows.
    """
    if not supplements:
        return 0
    by_clip = {unq(a.head[1]): a for a in events_node.all("anim")}
    added = 0
    for clip_key, specs in supplements.items():
        if clip_key in converted:
            clip_path = clip_key
        else:
            matches = sorted(c for c in converted if c == clip_key or c.endswith("/" + clip_key))
            if len(matches) != 1:
                raise ValueError(
                    f"clip_event_supplements: clip {clip_key!r} matched {len(matches)} converted clip(s)"
                )
            clip_path = matches[0]
        nframes = frame_counts.get(clip_path)
        anim = by_clip.get(clip_path)
        if anim is None:
            anim = block("anim", q(clip_path))
            events_node.children.append(anim)
            by_clip[clip_path] = anim
        for spec in specs:
            cmd = str(spec["command"])
            frame = int(spec["frame"])
            if frame < 0:
                raise ValueError(f"clip_event_supplements: {clip_path} {cmd} frame {frame} < 0")
            if nframes is not None and frame > nframes:
                raise ValueError(
                    f"clip_event_supplements: {clip_path} {cmd} frame {frame} exceeds clip frame count {nframes}"
                )
            row = int(spec.get("row", 0))
            children: list[Node] = [
                leaf("frame", f"{float(frame):.4f}"),
                leaf("row", str(row)),
            ]
            if spec.get("locked"):
                children.append(leaf("locked", str(int(spec["locked"]))))
            if spec.get("sound"):
                children.append(leaf("soundevent", q(str(spec["sound"]))))
            for arg_tok, arg_val in (spec.get("args") or ()):
                val_s = str(arg_val)
                if arg_tok in ("sound", "soundevent", "string", "damage", "aiVoiceOver", "projectile"):
                    val_s = q(val_s)
                children.append(leaf(str(arg_tok), val_s))
            anim.children.append(block("event", q(cmd), children=children))
            added += 1
    return added


def convert_md6def(text: str, converted: set[str], frame_counts: dict[str, int],
                   namer: DeclNamer, engine_tags: "bool | list" = False,
                   seeker: str = "script", carried_md6: frozenset[str] = frozenset(),
                   actor: bool = True, body: bool | None = None, pain_location: str | None = None,
                   model_scale: float = 1.0, surface_overrides: dict[str, str] | None = None,
                   clip_event_supplements: dict[str, list[dict]] | None = None,
                   script_sound_events: frozenset[str] = frozenset(), script_commands: frozenset[str] = frozenset(),
                   counter_sound: str | None = None, companion: bool = False, slots: dict | None = None,
                   tracking: dict | None = None) -> tuple[str, dict, list[dict]]:
    """``actor``: the md6Def is the demon's own model (its AI); False for another model of it (a body a kill or a
    gib leaves, a weapon), whose clip rows follow the entity class that plays them (``convert_events``)."""
    blocks = legacy._top_level_blocks(text)
    report: dict = {"blocks_in": sorted(blocks)}

    init = parse_text("{\n" + blocks["init"] + "\n}").find("init")
    for c in init.children:
        if c.key == "mesh":
            c.head[1] = q(naming.resource(unq(c.head[1])))
        elif c.key == "inherit":
            c.head[1] = q(naming.decl(unq(c.head[1])))

    jg_text, removed_kinds = legacy._translate_joint_groups(blocks.get("jointGroups"))
    jg_text, token_disp = legacy._translate_joint_group_tokens(jg_text, surface_overrides=surface_overrides)
    jg = parse_text("{\n" + jg_text + "\n}").find("jointGroups")
    if companion:
        damage_from_hit_groups(jg)
    model_groups(jg, pain_location)
    gore_groups = add_gore_hit_groups(jg, blocks.get("jointGroups"))
    report["jointGroups"] = {"removed_kinds": removed_kinds, "token_dispositions": token_disp,
                             "gore_hit_groups": gore_groups,
                             "root_joint_group": add_root_to_damage_group(jg),
                             "lengths_scaled": _scale_joint_groups(jg, scale=model_scale)}

    events_src = parse_text("{\n" + blocks["events"] + "\n}").find("events")
    supplemented = _apply_clip_event_supplements(events_src, clip_event_supplements, converted, frame_counts)
    events, ev_report, rows = convert_events(events_src,
                                             converted, frame_counts, namer, seeker, actor=actor, body=body,
                                             script_sound_events=script_sound_events, script_commands=script_commands,
                                             counter_sound=counter_sound, slots=slots, tracking=tracking)
    report["events"] = ev_report
    if supplemented:
        report["supplemented_events"] = supplemented

    al_src = parse_text("{\n" + blocks["aliases"] + "\n}").find("aliases")
    aliases = block("aliases")
    kept, missing = [], []
    for a in al_src.all("alias"):
        path = unq(a.value("anim"))
        if path in converted:
            for c in a.children:
                if c.key == "anim":
                    c.head[1] = q(naming.resource(path))
            aliases.children.append(a)
            kept.append((unq(a.value("name")), path))
        else:
            missing.append((unq(a.value("name")), path))
    report["aliases"] = {"source": len(kept) + len(missing), "kept": len(kept), "dropped_missing_clip": len(missing)}

    props_text, removed_vbd = legacy._translate_props(blocks.get("props"))
    props = parse_text("{\n" + props_text + "\n}").find("props")
    report["props"] = {"visibleByDefault_removed": removed_vbd, "tag_trans_scaled": _scale_props(props, scale=model_scale)}
    report["props"]["null_tag_parents_fixed"] = fix_null_tag_parents(props)
    report["props"]["attachment_props_renamed"] = rename_attachment_props(props, carried_md6)
    report["props"]["engine_named_tags"] = add_engine_named_tags(props)
    if not actor:
        report["props"]["muzzle_tags_reconciled"] = reconcile_weapon_muzzle_tags(props)
        if ensure_empty_info_origin_tag(props):
            report["props"]["origin_tag_added"] = True
    if actor and engine_tags is not True:
        # A signature gib spawns its replacement body in the actor's own frame.
        # 2016 treats an empty fxTagJoint as a literal tag lookup.
        engine_tags = [*(engine_tags or []), ("origin", {"parent": "origin"})]
    if engine_tags:
        # True: the default (demon) table; a list: the demon's animlayer table
        report["props"]["engine_tags"] = add_engine_tags(props, jg, engine_tags, scale=model_scale)

    mk_text, mk_removed = legacy._translate_mesh_kits(blocks.get("meshKits"))
    # a weapon md6Def has no meshKits block.  The translation leaves the destructible surfaces out of ``Gore``:
    # DOOM 2016 hides every surface of that kit when the demon is built, and those are the INTACT pieces (the gun's
    # end, the crotch cover, the leg armour: Eternal's wounds name them in ``disableMeskKits``, drawn until the
    # wound opens).  Listed there, the demon spawned without its gun tip (seen live, M6).  The wound that breaks
    # a piece hides it with clipping spheres (doomforge.synthesis.gore).
    mesh_kits = parse_text("{\n" + mk_text + "\n}").find("meshKits") if mk_text is not None else None
    report["meshKits"] = {"removed": mk_removed}
    report["mesh_kits_text"] = mk_text

    root = Node(head=[], block=True)
    root.children.append(init)
    root.children.append(block("userProps"))
    root.children.append(jg)
    root.children.append(events)
    root.children.append(aliases)
    root.children.append(props)
    for name in ("eyeInfoCollection", "meshKits", "userChannelWeightGroupOverride"):
        if name == "meshKits":
            if mesh_kits is not None:
                root.children.append(mesh_kits)
        elif name == "userChannelWeightGroupOverride":
            # 2016 reads a weight group name inside the block and refuses an empty one ("expected a string but found
            # '}'"); an md6Def Eternal writes without the block, or with none named, takes the group every stock
            # md6Def of a whole model names
            own = parse_text("{\n" + blocks[name] + "\n}").children[0] if name in blocks else block(name)
            if not own.children:
                own.children.append(leaf(q("MD6_WEIGHTGROUP_ALL")))
            root.children.append(own)
        elif name in blocks:
            root.children.append(parse_text("{\n" + blocks[name] + "\n}").children[0])
        elif name == "eyeInfoCollection":
            root.children.append(parse_text("{\n\teyeInfoCollection 0 {\n\t}\n}").children[0])
    report["blocks_dropped"] = sorted(set(blocks) & {"rigs", "discreteCollection"})
    report["alias_table"] = {"kept": kept, "dropped": missing}
    return write(root), report, rows


def gore_kit_surfaces(md6def_text: str) -> set[str]:
    """The mesh surfaces an md6Def's ``Gore`` kit hides at construction (the ``= "<surface>" ...`` side of each pair,
    R-M5-fx-editor-idle 2: the animator clears the bit of every mesh named in a kit entry)."""

    root = parse_text(md6def_text)
    kits = root.find("meshKits")
    out: set[str] = set()
    for kit in (kits.children if kits is not None else []):
        if kit.head and kit.head[0] == "Gore":
            for pair in kit.children:
                for t in pair.head[2:]:
                    if t != "=":
                        out.update(p for p in unq(t).split(" ") if p)   # a value names meshes split on spaces
    return out


def wound_gore_gaps(surface_materials: dict[str, str], md6def_text: str, suffix: str = "_wounds") -> list[str]:
    """Wound-layer surfaces (material name ending ``_wounds``) of the mesh that the md6Def's ``Gore`` kit does not
    name: each would draw at spawn, in the game and in the SnapMap editor preview (both run the md6Def through
    idTreeAnimator, which hides only the kit members)."""

    gore = gore_kit_surfaces(md6def_text)
    return sorted(s for s, m in surface_materials.items()
                  if m.lower().rsplit("/", 1)[-1].endswith(suffix) and s not in gore)


def empty_gore_kits(md6def_text: str, surfaces) -> list[str]:
    """The ``Gore`` kit keys whose value names no surface of the mesh. A wound that shows such a kit shows nothing
    (VK 0x1415F0A70 prints ``'%s' has no meshes for shown mesh kit '%s'``) while the skin it hides is gone: a hole
    with no flesh in it (R-GW1)."""

    present = set(surfaces)
    m = re.search(r"\n\t\tGore \d+ \{\n(.*?)\n\t\t\}", md6def_text, re.S)
    if not m:
        return []
    return sorted({k for k, v in re.findall(r'(?m)^\t*"([^"]+)" = "([^"]*)"', m.group(1))
                   if v and not any(p in present for p in v.split(" "))})


_SPLIT_SUFFIX = re.compile(r"\$\d+$")


def add_duplicate_surface_names(md6def_text: str, surfaces, *, cut_cells=()) -> tuple[str, list[str]]:
    """Each ``Gore`` kit pair names every surface the mesh converter made of the surface it names.

    A source mesh may carry several surfaces of one name (one per material: the pre-cut kill model of the first ported
    demon has ``abdomen_chunk_base`` twice, the wound flesh and the cut's cap); the mesh converter names them
    ``<name>$<n>``. A kit pair's value is a list of mesh names split on spaces, and every surface whose name equals one
    of them joins the entry (DOOM 2016's md6Def parser, VK 0x1416da1e0, separator 0x20; ``FUN_1415f0a70`` shows the
    first entry of the key, all its meshes; 26 stock md6Defs write such lists, e.g. ``"head2" = "head2_glorykill head2
    head2_highlight"``). Eternal's pair ``"abdomen_chunk_base" = "abdomen_chunk_base"`` therefore shows both of its
    surfaces in Eternal; written as it is in 2016 it names no surface (the parser reports an unknown mesh, the wound
    shows nothing, ``'%s' has no meshes for shown mesh kit``) and the skin the wound hides leaves a hole with no flesh
    in it (R-GW1: the see-through waist in the back glory kill). So each value part ``p`` with surfaces ``p$<n>`` is
    rewritten to name them (``p`` itself kept only when a surface of that exact name exists): the wound shows all of
    them and the animator still hides them all at spawn. Keyed on the mesh's own names; checked on two demons, a pre-cut
    kill model of each needs it (five kits of one, ``wound_glorykill`` of the other's vertical cut). Grade read
    (engine, both games; the data of both demons). Returns (text, the names added)."""

    # A skin-mask cut can split a named kit surface into @wound cells, even
    # leaving no uncut surface. Preserve the source kit on every such cell,
    # including repeated materials ($n) and consecutive mask bakes.
    names = list(surfaces)
    base = {s: s.partition("@")[0] if s in cut_cells else s for s in names}
    present = set(names)
    m = re.search(r"(\n\t\tGore \d+ \{\n)(.*?)(\n\t\t\})", md6def_text, re.S)
    if not m:
        return md6def_text, []
    added: list[str] = []

    def widen(pm: re.Match) -> str:
        indent, key, eq, value = pm.group(1), pm.group(2), pm.group(3), pm.group(4)
        parts = [p for p in value.split(" ") if p]
        out: list[str] = []
        for p in parts:
            split = [s for s in names if s != p and (base[s] == p or _SPLIT_SUFFIX.sub("", base[s]) == p)]
            if p in present or not split:
                out.append(p)
            for s in split:
                if s not in out and s not in parts:
                    out.append(s)
                    added.append(s)
        return '%s"%s"%s"%s"' % (indent, key, eq, " ".join(out))

    body = re.sub(r'(?m)^(\t*)"([^"]+)"( = )"([^"]*)"', widen, m.group(2))
    if not added:
        return md6def_text, []
    return md6def_text[:m.start()] + m.group(1) + body + m.group(3) + md6def_text[m.end():], sorted(added)


def prune_dropped_gore_kits(md6def_text: str, dropped_surfaces) -> tuple[str, list[str]]:
    """Remove body-kit-dropped surfaces from an md6Def's ``Gore`` kit block.

    When a shared Eternal mesh drops another ``Body`` kit's surfaces (for example
    ``shield_meshes`` dropped from ``eternal-chaingunner``), any ``Gore`` kit
    pair naming those dropped surfaces would trigger DOOM 2016's
    ``Gore <kit> specifies an unknown mesh <mesh>`` parse warning. Removes exact
    names and base stems (``stem$n`` / ``stem@wound``) in ``dropped_surfaces``,
    drops any pair whose originally non-empty value becomes empty (leaving
    intentionally empty ``""`` pairs untouched), and updates the ``Gore <N>``
    pair count. Returns ``(updated_text, sorted_removed)``.
    """
    dropped = {s for s in dropped_surfaces if s}
    if not dropped:
        return md6def_text, []
    dropped_stems = {re.split(r"[$@]", s, 1)[0] for s in dropped}
    m = re.search(r"(\n\t\tGore )(\d+)( \{)(.*?)(\n\t\t\})", md6def_text, re.S)
    if not m:
        return md6def_text, []
    body = m.group(4)
    if body.startswith("\n"):
        body = body[1:]
    removed: list[str] = []
    kept_lines: list[str] = []
    kept_pairs = 0
    for line in (body.split("\n") if body else []):
        pm = re.match(r'^(\t*)"([^"]+)"( = )"([^"]*)"(.*)$', line)
        if not pm:
            kept_lines.append(line)
            continue
        indent, key, eq, value, tail = pm.groups()
        parts = [p for p in value.split(" ") if p]
        if not parts:
            kept_lines.append(line)
            kept_pairs += 1
            continue
        out = [p for p in parts if p not in dropped and re.split(r"[$@]", p, 1)[0] not in dropped_stems]
        for p in parts:
            if p not in out:
                removed.append(f"{key}:{p}")
        if not out:
            continue
        kept_lines.append(f'{indent}"{key}"{eq}"{" ".join(out)}"{tail}')
        kept_pairs += 1
    if not removed:
        return md6def_text, []
    inner = ("\n" + "\n".join(kept_lines)) if kept_lines else ""
    new_block = f"{m.group(1)}{kept_pairs}{m.group(3)}{inner}{m.group(5)}"
    return md6def_text[:m.start()] + new_block + md6def_text[m.end():], sorted(removed)
