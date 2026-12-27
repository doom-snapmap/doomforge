"""The animation side of a glory kill: the sync animWeb, the sync model's md6Def, the player clips' event carrier and
the sync-clip events that act on a participant.

Rules (keyed on Eternal's sync web, its md6Defs and their events; DESIGN.md sections 1.1 and 5, DESIGN-clip-events.md
section 1):

* **The sync web** is Eternal's sync animWeb through the demon web's converter (doomforge.eternal.rules.animation.
  animweb), then: each ``modelInfos`` entry names the 2016 model the tree plays on (the mod's own md6Def, or for the
  player DOOM 2016's ``player/tp_body.md6``: the real player body matches it by its md6 parent chain); a tree on a
  model or with a clip the mod does not carry is left out and the model indices renumbered; only the kills that can
  play (doomforge.eternal.rules.sync.plan.node_status) and the ``null`` node stay; a clip the engine resolves itself
  (``_default.md6anim``, as every stock sync web's null node names it) or the game ships keeps its name.
* **The sync model's md6Def** is Eternal's (``syncentity11``) through the md6Def converter, so its sync events carry
  under 2016's own names (``ae_animSyncBoundsJointReference``, ``ae_animSyncStartDeltaCorrection``,
  ``ae_animSyncDeltaCorrectionEndPos``, ``ae_syncEnd``: the same commands in 2016's catalog).  Three Eternal sync-clip
  events act on a participant, and 2016's kills do that work on the target's own clip (every stock demon):
  ``ae_hideParticipant_ByIndex <target>`` becomes ``ae_hideRenderModel`` on the target's clip at Eternal's frame;
  ``ae_gloryKillDamage <decl>`` becomes ``ae_kill <decl>`` there, unless the target's clip already kills (then it is
  dropped: one kill); ``ae_dropFatLoot`` has no 2016 event and is dropped (2016 drops by the demon's own loot).
  A target hidden on its hold clip also starts its ragdoll there (``ae_aFBeginSync``, ``ae_aFStart``) at the
  stand-in's ragdoll start, as every stock 2016 kill that hides its target does (doomforge.eternal.rules.sync.hold).
* **The carrier** is an md6Def of the mod that inherits the player body (``player/mp/tp_body_mp.md6``) and lists, for
  each carried player clip, the events Eternal's player body md6Def (``tp_body.md6``) has for it (the camera attach,
  the release, the view angles), converted as every other event; the mod names it in ``gameplay/carriers.json`` under ``animation_events``.
  Eternal's ``blendMode_t BLEND_SNAP`` is a 2016 constant of the same name (enumvals; 24 stock rows write it), so it
  carries by name (stock kills write ``BLEND_SMOOTH_SNAP_SMOOTH``).

Checked on one demon's seven kills; grade: read for the forms, inferred for what the engine does with them (the
live checks are listed in the expected table).
"""

from __future__ import annotations

import re

from mounts.sdk.doom2016.anim import naming
from mounts.doom_eternal.eternal.rules.animation import md6grammar as legacy
from mounts.doom_eternal.eternal.rules.animation.decltree import Node, block, leaf, parse_text, q, unq, write
from mounts.doom_eternal.eternal.rules.animation.md6def import last_row_frame
from mounts.doom_eternal.eternal.rules.sync.plan import GAME_MODELS, Availability, Plan, node_status

#: Eternal sync-clip events that act on a participant (moved to or dropped from the target's own clip)
PARTICIPANT_EVENTS = ("ae_hideParticipant_ByIndex", "ae_gloryKillDamage", "ae_dropFatLoot")
#: the model the carrier inherits: DOOM 2016's player body (the one the real player entity shows)
PLAYER_BODY_2016 = "player/mp/tp_body_mp.md6"
KILL_EVENTS = ("ae_kill",)
RAGDOLL_EVENTS = ("ae_aFBeginSync", "ae_startRagdoll", "ae_aFStart")
#: clip names the engine itself resolves (a skeleton's own bind clip ``<skeleton>/_default.md6anim``): every stock 2016
#: sync web's null node names ``_default.md6anim`` as is
ENGINE_CLIPS = frozenset({"_default.md6anim"})


def statuses(plan: Plan, avail: Availability, interaction_rules=None) -> dict[str, dict]:
    from mounts.doom_eternal.eternal.rules.sync.plan import unwritten_nodes

    status = {path: node_status(plan, node, avail, naming.PREFIX) for path, node in plan.nodes.items()}
    if interaction_rules is not None:
        for node, why in unwritten_nodes(plan, interaction_rules).items():
            if node in status and status[node]["playable"]:
                status[node]["playable"] = False
                status[node]["reason"] = "no interaction the mod writes plays it: " + why
    return status


def split_participant_events(md6_text: str, clips: set[str]) -> tuple[str, list[dict]]:
    """The md6Def text without :data:`PARTICIPANT_EVENTS` rows on ``clips``, and those rows."""
    blocks = legacy._top_level_blocks(md6_text)
    events = parse_text("{\n" + blocks["events"] + "\n}").find("events")
    removed = []
    for anim in events.all("anim"):
        clip = unq(anim.head[1])
        if clip not in clips:
            continue
        keep = []
        for ev in anim.children:
            name = unq(ev.head[1]) if ev.key == "event" and len(ev.head) > 1 else ""
            if name in PARTICIPANT_EVENTS:
                args = [" ".join(c.head) for c in ev.children if c.key not in ("frame", "row", "locked")]
                removed.append({"clip": clip, "command": name, "frame_eternal": float(ev.value("frame", "0")),
                                "args": args})
            else:
                keep.append(ev)
        anim.children = keep
    blocks["events"] = write(events).rstrip("\n")
    return "{\n" + "\n".join(v for v in blocks.values()) + "\n}\n", removed


def moves(plan: Plan, status: dict[str, dict], removed: list[dict], rows: list[dict], namer,
          damage_ok=None) -> tuple[dict, list[dict]]:
    """({target clip: [event rows to add]}, notes) for the participant events of the playable kills' sync clips.
    The target's clip is its own or its hold clip (doomforge.eternal.rules.sync.hold). ``damage_ok(decl)``: the
    closure carries the damage decl an ``ae_gloryKillDamage`` names; one it lacks is replaced by the decl the
    target's own kill clips of the same web kill with (``ae_kill`` rows of ``rows``), and the note says so."""
    by_clip: dict[str, list[dict]] = {}
    for r in removed:
        by_clip.setdefault(r["clip"], []).append(r)
    kills = {r["clip"] for r in rows if r.get("command_2016") in KILL_EVENTS}
    web_clips = {t.clip for n in plan.nodes.values() for t in n.trees if t.model == plan.target_model}
    own_kills = sorted({_bare_decl((a.split(" ", 1)[-1] if a.startswith("damage ") else a).strip('"'))
                        for r in rows if r.get("command_2016") in KILL_EVENTS and r["clip"] in web_clips
                        for a in (r.get("args") or [])} - {""})
    add: dict[str, list[dict]] = {}
    notes = []
    target_index = next((p["index"] for p in plan.participants if p.get("type") == "TARGET"), None)
    for path, st in status.items():
        if not st["playable"]:
            continue
        node = plan.nodes[path]
        sync_clip = next((t.clip for t in node.trees if t.model == plan.model), None)
        target_clip = next((t.clip for t, _m in st["kept"] if t.model == plan.target_model), None)
        for r in by_clip.get(sync_clip, []):
            f = r["frame_eternal"]
            note = {"kill": path, "clip": sync_clip, "command": r["command"], "frame_eternal": f, "args": r["args"]}
            if r["command"] == "ae_dropFatLoot":
                note["result"] = "dropped: DOOM 2016 has no loot event; the demon's 2016 loot rules drop its loot"
            elif r["command"] == "ae_hideParticipant_ByIndex":
                index = int(r["args"][0].split()[-1]) if r["args"] else -1
                if index == target_index and target_clip:
                    add.setdefault(target_clip, []).append({"command": "ae_hideRenderModel", "frame_eternal": f,
                                                            "args": []})
                    note["result"] = "moved: ae_hideRenderModel on the target's clip"
                else:
                    note["result"] = "dropped: participant %d is not a participant the mod writes" % index
            elif r["command"] == "ae_gloryKillDamage":
                if target_clip in kills:
                    note["result"] = "dropped: the target's own clip already kills (ae_kill)"
                elif target_clip:
                    decl = r["args"][0].split(" ", 1)[-1].strip('"') if r["args"] else ""
                    note["result"] = "moved: ae_kill on the target's clip"
                    if damage_ok is not None and not damage_ok(decl):
                        stand = next((d for d in own_kills if damage_ok(d)), None)
                        if stand is None:
                            note["result"] = f"not moved: the closure lacks {decl} and the web's own kills name none"
                            notes.append(note)
                            continue
                        note["result"] += (f" with {stand}: the closure lacks {decl} (the web's own target clips "
                                           f"kill with {stand})")
                        decl = stand
                    add.setdefault(target_clip, []).append({"command": "ae_kill", "frame_eternal": f,
                                                            "args": [f'damage "{namer("damage", decl)}"']})
            notes.append(note)
        hold = st.get("hold")
        if hold and target_clip == hold["clip"]:
            # the hidden target's ragdoll, at the stand-in's (doomforge.eternal.rules.sync.hold.ragdoll)
            from mounts.doom_eternal.eternal.rules.sync.hold import ragdoll

            kill = next((r["frame_eternal"] for r in add.get(target_clip, []) if r["command"] == "ae_kill"), None)
            extra = ragdoll(rows, hold["stand_in"], kill)
            if extra:
                add.setdefault(target_clip, []).extend(extra)
                notes.append({"kill": path, "clip": target_clip, "command": "ae_aFStart",
                              "frame_eternal": extra[-1]["frame_eternal"], "args": [],
                              "result": "added: the hidden target's ragdoll (ae_aFBeginSync %.2f, ae_aFStart %.2f) at "
                                        "the ragdoll start of %s" % (extra[0]["frame_eternal"],
                                                                     extra[-1]["frame_eternal"], hold["stand_in"])})
    return add, notes


def kill_with_ragdoll(md6_text: str, clips: set[str], frames: dict[str, int] | None = None) -> tuple[str, list[dict]]:
    """The target md6Def text with each kill clip's ``ae_kill`` moved to the clip's first ragdoll start after it.

    Eternal kills the target and starts its ragdoll later on the same clip (the from-above kill: ``ae_kill`` 150,
    ``ae_aFBeginSync`` 176, ``ae_startRagdoll`` 178); its death waits for the sync. DOOM 2016 puts a killed demon whose
    ragdoll is not running into its death node at once (watched, R-GK4: ``anim.node death`` at the kill frame, and
    from that frame the body's bounce sound posted every 300 ms with contacts of 81 to 285 units/s straight down for
    about 4 s, 7 to 12 posts a kill), and every stock 2016 kill clip that ragdolls its target has the ragdoll start and
    the kill on one frame (doomforge.eternal.rules.sync.hold: 138 of 231 stock clips). Rule: on a clip of ``clips``
    with an ``ae_kill`` before a ragdoll start (:data:`RAGDOLL_EVENTS` other than ``ae_aFBeginSync``), the kill goes
    one frame after that start (inside the clip), so the ragdoll is running when the demon dies. A clip whose ragdoll
    starts at or before its kill, or never, is left as it is. Returns (text, notes). Checked on one demon (the three
    target kill clips that kill before their ragdoll); grade: read (data), watched (R-GK4 section 1)."""
    root = parse_text(md6_text)
    top = root.children[0] if root.children and root.children[0].block and not root.children[0].head else root
    events = top.find("events")
    notes: list[dict] = []
    if events is None:
        return md6_text, notes
    wanted = {q(naming.resource(c)): c for c in clips}
    for anim in events.all("anim"):
        clip = wanted.get(anim.head[1]) if len(anim.head) > 1 else None
        if clip is None:
            continue
        rows = [ev for ev in anim.children if ev.key == "event" and len(ev.head) > 1]
        starts = sorted(float(ev.value("frame", "0")) for ev in rows
                        if unq(ev.head[1]) in RAGDOLL_EVENTS and unq(ev.head[1]) != "ae_aFBeginSync")
        for ev in rows:
            if unq(ev.head[1]) not in KILL_EVENTS:
                continue
            f = float(ev.value("frame", "0"))
            after = next((s for s in starts if s > f), None)
            if after is None or any(s <= f for s in starts):
                continue
            new = int(after) + 1
            if frames and clip in frames:
                new = min(new, last_row_frame(frames[clip]))
            frame = next(c for c in ev.children if c.key == "frame")
            frame.head = ["frame", str(new)]
            notes.append({"clip": clip, "command": "ae_kill", "from": int(f), "to": new,
                          "result": "moved: the kill one frame after the clip's ragdoll start (DOOM 2016 takes a "
                                    "killed demon's death node unless its ragdoll is running)"})
    return (write(root) if notes else md6_text), notes


def add_events(md6_text: str, additions: dict[str, list[dict]], frames: dict[str, int], in_order: bool = False) -> str:
    """The md6Def text with ``additions`` (Eternal clip -> rows) appended to each clip's event block; ``in_order``:
    each row goes before the first row of a later frame instead (the block stays in frame order, as stock blocks are)."""
    if not additions:
        return md6_text
    root = parse_text(md6_text)
    top = root.children[0] if root.children and root.children[0].block and not root.children[0].head else root
    events = top.find("events")
    for clip, rows in additions.items():
        res = q(naming.resource(clip))
        anim = next((a for a in events.all("anim") if a.head[1] == res), None)
        if anim is None:
            anim = block("anim", res)
            events.children.append(anim)
        for r in rows:
            f = int(r["frame_eternal"] + 0.5)
            if clip in frames:
                f = min(f, last_row_frame(frames[clip]))
            body = [leaf("frame", f), leaf("row", 9), leaf("locked", 0)] + [Node(head=a.split(" ", 1)) for a in r["args"]]
            row = block("event", q(r["command"]), children=body)
            later = next((i for i, ev in enumerate(anim.children) if ev.key == "event"
                          and float(ev.value("frame", "0")) > f), None) if in_order else None
            if later is None:
                anim.children.append(row)
            else:
                anim.children.insert(later, row)
    return write(root)


#: the sync model's row that ends a sync, and the player clip's row that lets the player go
SYNC_END = "ae_syncEnd"
RELEASE = "ae_releasePlayerFromSync"


def sync_ends(plan: Plan, sync_rows: list[dict]) -> dict[str, int]:
    """{Eternal player clip: the 2016 frame of the ``ae_syncEnd`` on its node's sync-model clip} for every web node that
    plays a clip on the player's body and one on the sync model. ``sync_rows``: the sync model's converted rows
    (convert_events records)."""
    end_of: dict[str, int] = {}
    for r in sync_rows:
        if r.get("command") == SYNC_END:
            end_of[r["clip"]] = min(end_of.get(r["clip"], 10 ** 9), int(r["frame_2016"]))
    out: dict[str, int] = {}
    for node in plan.nodes.values():
        ends = [end_of[t.clip] for t in node.trees if t.model == plan.model and t.clip in end_of]
        if not ends:
            continue
        for t in node.trees:
            if t.model in GAME_MODELS:
                out[t.clip] = min(min(ends), out.get(t.clip, 10 ** 9))
    return out


def release_before_end(md6_text: str, ends: dict[str, int]) -> tuple[str, list[dict]]:
    """The carrier text with each player clip's release on a frame before its sync's end.

    When the sync model's ``ae_syncEnd`` row ends the sync, DOOM 2016 stops the participant clips, so a player row on
    the end's frame races the end within one game tick: R-LV9 lv9-roster2 and lv9-roster3 watched the second ported
    demon's kill_above_back, its release, detach and view rows and the sync end all on frame 88 of 90, record the sync
    end and none of the three ("ae_releasePlayerFromSync not fired") in both runs, while every one of its kills whose
    release is two frames or more before the end released. The game's own md6Defs put the release and the end on one
    frame in 28 of 131 player and sync clip pairs matched by name (why those release is not read); a port does not
    rely on the race. Eternal writes the release and the end on one frame (its last, 89 of 90 there; six kills of the
    three ported demons: the from-above kills and berserk_above_front), which the last-frame clamp
    (md6def.last_row_frame) puts on one 2016 frame. Rule: on a player clip of ``ends`` whose first
    ``ae_releasePlayerFromSync`` is on or after the end's frame, every row on or after that frame goes to the frame
    before it, in the order the clip lists them (so the release still comes where Eternal's time order put it among the
    camera rows). A release already before its end is left as it is. ``ends``: :func:`sync_ends`. Returns (text,
    notes). Keyed on the sync's rows; checked on three demons (six such kills); grade: watched (the loss), inferred (that
    one frame before suffices: a clip frame is longer than a game tick; a live check)."""
    if not ends:
        return md6_text, []
    root = parse_text(md6_text)
    top = root.children[0] if root.children and root.children[0].block and not root.children[0].head else root
    events = top.find("events")
    notes: list[dict] = []
    if events is None:
        return md6_text, notes
    wanted = {q(naming.resource(c)): c for c in ends}
    for anim in events.all("anim"):
        clip = wanted.get(anim.head[1]) if len(anim.head) > 1 else None
        if clip is None:
            continue
        end = ends[clip]
        rows = [ev for ev in anim.children if ev.key == "event" and len(ev.head) > 1]
        releases = [int(float(ev.value("frame", "0"))) for ev in rows if unq(ev.head[1]) == RELEASE]
        if not releases or min(releases) < end:
            continue
        to = max(0, end - 1)
        moved = []
        for ev in rows:
            f = int(float(ev.value("frame", "0")))
            if f >= end:
                frame = next(c for c in ev.children if c.key == "frame")
                frame.head = ["frame", str(to)]
                moved.append(f"{f} {unq(ev.head[1])}")
        order = sorted(range(len(rows)), key=lambda i: int(float(rows[i].value("frame", "0"))))
        others = [c for c in anim.children if not (c.key == "event" and len(c.head) > 1)]
        anim.children[:] = others + [rows[i] for i in order]
        notes.append({"clip": clip, "sync_end": end, "to": to, "moved": moved,
                      "result": "moved: the player's rows from the sync's end frame to the frame before it (DOOM 2016 "
                                "stops the player's clip at the sync's end, so a release there is never dispatched)"})
    return (write(root) if notes else md6_text), notes


def carrier(tp_body_text: str, clips: set[str], frames: dict[str, int], namer) -> tuple[str, list[dict], dict]:
    """The carrier md6Def text: ``init { inherit PLAYER_BODY_2016 }`` and Eternal's player-body events of ``clips``."""
    from mounts.doom_eternal.eternal.rules.animation.md6def import convert_events

    blocks = legacy._top_level_blocks(tp_body_text)
    events, report, rows = convert_events(parse_text("{\n" + blocks["events"] + "\n}").find("events"),
                                          set(clips), frames, namer)
    root = Node(head=[], block=True)
    root.children += [block("init", children=[leaf("inherit", q(PLAYER_BODY_2016))]), block("userProps"),
                      block("jointGroups"), events, block("aliases")]
    # then every section the 2016 parser requires after the aliases (doom2016.anim.editor.md6def_tail): without
    # ``props`` the engine refused the carrier ("expected 'props' but found '}'", live R-GK4 and R-GK5)
    from mounts.sdk.doom2016.anim.editor import md6def_tail
    text = write(root)
    end = text.rstrip().rfind("}")
    return text[:end] + md6def_tail() + text[end:], rows, report


#: The scalar DOOM 2016's StartSync sets on a sync's animWeb (1.0 x the suit's glory-kill speed, capped by the
#: interaction's ``maxAnimRate``; VK 0x140A478C0, read).  Every tree of the 120 stock 2016 sync webs reads it
#: (``blendEq "anim0 * scaledAnimRate"``); Eternal's webs declare the scalar and write ``anim0``.  A tree is written
#: in the stock form so each participant's clip takes the sync's rate as a stock kill's does (R-GK3: a stock gore
#: body runs with the player's clip, 0.915 of the 30 fps time, where a body whose tree read no rate ran at 1.0 and
#: fell 8 % behind the arms that strike it).  Grade: read (stock webs, StartSync), the effect to be watched.
SYNC_RATE = "scaledAnimRate"


def sync_web(plan: Plan, status: dict[str, dict], converted: set[str], game_has) -> tuple[str, dict]:
    """The sync animWeb text (salt token) and a report."""
    from mounts.doom_eternal.eternal.rules.animation.animweb import convert_animweb

    text, rep = convert_animweb(plan.web_text, converted)
    r = parse_text(text)
    # the web declares the sync rate scalar (Eternal's and 2016's sync webs both do): its single-clip trees are
    # written in the stock 2016 form, see SYNC_RATE
    sync_rate = re.search(r"^\s*" + SYNC_RATE + r"\s", text, re.M) is not None
    keep_nodes = {p for p, st in status.items() if st["playable"]}
    kept_trees = {p: {(t.model_index, t.clip) for t, _m in st["kept"]} for p, st in status.items()}
    null_nodes = {p for p, n in plan.nodes.items() if n.state == "null"}
    for p in null_nodes:            # the idle node: the sync entity's own tree
        kept_trees[p] = {(t.model_index, t.clip) for t in plan.nodes[p].trees if t.model == plan.model}
    used = sorted({i for p in keep_nodes | null_nodes for i, _c in kept_trees.get(p, set())})
    renumber = {old: new for new, old in enumerate(used)}
    model_of = {t.model_index: m for st in status.values() for t, m in st["kept"]}
    mi = r.find("props").find("modelInfos")
    infos = []
    for old in used:
        model = model_of.get(old) or naming.PREFIX + plan.model_path(plan.models[old])
        infos.append(Node(head=[q(model), mi.children[old].head[1] if len(mi.children[old].head) > 1 else q("")]))
    mi.children = infos
    states = r.find("states")
    states.children = [s for s in states.children if s.key != "state" or unq(s.head[1]) in
                       {plan.nodes[p].state for p in keep_nodes | null_nodes}]
    subwebs = r.find("subWebs")
    for sw in list(subwebs.all("subWeb")):
        for n in list(sw.all("node")):
            path = f"{sw.name}/{n.name}"
            if path not in keep_nodes and path not in null_nodes:
                sw.children.remove(n)
                continue
            bt = n.find("blendTrees")
            clips = {x.model_index: x.clip for x in plan.nodes[path].trees}
            for t in list(bt.all("tree") if bt else []):
                index = int(t.value("modelIndex", "0"))
                anims = t.find("anims")
                alias = anims.all("alias")[0] if anims and anims.all("alias") else None
                clip = clips.get(index, "")
                if (index, clip) not in kept_trees.get(path, set()):
                    bt.children.remove(t)
                    continue
                t.find("modelIndex").head[1] = str(renumber[index])
                eq = t.find("blendEq")
                if sync_rate and eq is not None and len(eq.head) > 1 and unq(eq.head[1]) == "anim0":
                    eq.head[1] = q(f"anim0 * {SYNC_RATE}")
                if alias is not None and (clip in ENGINE_CLIPS or (clip not in converted and game_has(clip))):
                    alias.find("name").head[1] = q(clip)
                elif (alias is not None and path in null_nodes and clip not in converted
                      and re.fullmatch(r"default_sync\d+\.md6anim", clip)):
                    # A null pose on an unanimated sync model uses the host skeleton's bind clip.
                    alias.find("name").head[1] = q("_default.md6anim")
            hold = (status.get(path) or {}).get("hold")
            if hold and bt is not None:
                # the target's hold clip (doomforge.eternal.rules.sync.hold): the stand-in's tree on the target's model
                import copy

                stand = next((x for x in bt.all("tree") if (x.find("anims") and x.find("anims").all("alias")
                              and unq(x.find("anims").all("alias")[0].find("name").head[1])
                              == q_resource(hold["stand_in"]))), None)
                if stand is not None:
                    tree = copy.deepcopy(stand)
                    tree.find("modelIndex").head[1] = str(renumber[plan.models.index(plan.target_model)])
                    tree.find("anims").all("alias")[0].find("name").head[1] = q(naming.resource(hold["clip"]))
                    bt.children.append(tree)
        if not sw.all("node"):
            subwebs.children.remove(sw)
    report = {"nodes": sorted(keep_nodes | null_nodes), "model_infos": [unq(i.head[0]) for i in infos],
              "converter": {k: v for k, v in rep.items() if k != "aliases_naming_missing_clips"}}
    return write(r), report


def _bare_decl(name: str) -> str:
    """An event's decl operand without the mod's prefix (the Eternal name the converter salted)."""
    return name[len(naming.PREFIX):] if name.startswith(naming.PREFIX) else name


def q_resource(clip: str) -> str:
    """The name a converted web alias carries for an Eternal clip (the animWeb converter's form)."""
    return naming.resource(clip)


def kill_rows(plan: Plan, status: dict[str, dict], rows: list[dict], rates: dict[str, float]) -> dict:
    """The test bench's per-kill rows of the animation side: participants, clips, frames, events (2016 frame and ms).
    ``rows``: every converted event row (doomforge.eternal.rules.animation.md6def.convert_events records)."""
    by_clip: dict[str, list[dict]] = {}
    for r in rows:
        by_clip.setdefault(r["clip"], []).append(r)
    out = {}
    for path, st in status.items():
        node = plan.nodes[path]
        if node.state == "null":
            continue
        parts = []
        for t, model in st["kept"]:
            fps = rates.get(t.clip, 30.0)
            # only the rows of the md6Def the tree plays on: a row that names its md6Def (``md6def``) and names
            # another fires on that other model only (Eternal's base md6Def can hold rows for a clip the web plays on
            # a helper body; the engine reads the playing model's table and its parents')
            evs = sorted(({"frame": r["frame_2016"], "ms": round(r["frame_2016"] * 1000 / fps),
                           "frame_eternal": r["frame_eternal"], "event": r.get("command_2016", r["command"]),
                           "args": r.get("args", []), **({"eternal": r["eternal"]} if r.get("eternal") else {}),
                           **({"host": True} if r.get("host") else {})}
                          for r in by_clip.get(t.clip, []) if r.get("md6def") in (None, t.model)),
                         key=lambda e: (e["frame"], e["event"]))
            role = ("sync" if t.model == plan.model else "target" if t.model == plan.target_model
                    else "player" if t.model in GAME_MODELS else "helper")
            parts.append({"role": role, "model": model, "clip": naming.resource(t.clip), "events": evs})
        def first(role, names):
            for p in parts:
                if p["role"] == role:
                    for e in p["events"]:
                        if e["event"] in names:
                            return e["frame"]
            return None
        wounds = [{"wound": e["args"][0].strip('"') if e["args"] else "", "frame": e["frame"], "ms": e["ms"],
                   "on": p["role"]} for p in parts for e in p["events"] if e["event"] == "ae_goreEnableByName"]
        out[path] = {"playable": st["playable"], "reason": st["reason"], "participants": parts,
                     "trees_left_out": [{"model": t.model, "clip": t.clip, "reason": why} for t, why in st["dropped"]],
                     "wounds": wounds, "kill_frame": first("target", KILL_EVENTS),
                     "ragdoll_frames": [e["frame"] for p in parts if p["role"] == "target" for e in p["events"]
                                        if e["event"] in RAGDOLL_EVENTS],
                     "player_release_frame": first("player", ("ae_releasePlayerFromSync",)),
                     # the helper's removal from its own clip, ms after the sync's start
                     # (doomforge.eternal.rules.sync.finish)
                     "helper_removal_ms": next((e["ms"] + round(float(a.split()[-1]) * 1000) for p in parts
                                                if p["role"] == "helper" for e in p["events"]
                                                if e["event"] == "ae_removeTime" for a in e["args"][:1]), None),
                     "target_hold": st.get("hold")}
    return out


__all__ = ["PARTICIPANT_EVENTS", "PLAYER_BODY_2016", "add_events", "carrier", "kill_rows", "moves",
           "split_participant_events", "statuses", "sync_web"]
