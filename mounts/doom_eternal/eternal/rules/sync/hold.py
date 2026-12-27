"""The target's hold clip for a kill node in which Eternal gives the target no clip of its own.

Eternal's pre-cut kill model (a ``HELPER`` body of the demon, doomforge.eternal.rules.sync.plan.stand_ins) plays in
the target's place, and the sync clip hides the target (``ae_hideParticipant_ByIndex``) and kills it
(``ae_gloryKillDamage``). DOOM 2016's kills do that work on the target's own clip (``ae_hideRenderModel``,
``ae_kill``: every stock demon), so the rule of doomforge.eternal.rules.sync.web.moves needs a target clip in the node.
This module gives the target one (DESIGN.md "Sync-side events that act on a participant"):

* **Which clip.** The target's pose when the kill starts is not knowable offline; what is known is that the kill
  starts from the demon's stagger (the interactions' stagger filter): the demon is in the loop of its stagger. So the
  hold clip is the demon's own stagger loop: the clip of the ``WRAP_REPEAT`` node of the animWeb sub-web its pain
  graph's stagger reactions play (``webNode = animweb/<web>/<subweb>/<node>`` of the subgraphs whose ``painType`` is a
  stagger reaction; the first demon: ``stagger/loop_stagger``, 164 frames). It is a clip the converter
  already writes; the copy only takes a name of its own so its event block is the kill's alone (an md6Def's events
  are keyed by the clip's resource name: the stagger loop's own block must never hide or kill the demon). The target
  is hidden from Eternal's hide frame (frame 1), so the pose it plays is not seen; the loop's root stays in place.
* **Its name.** The stand-in's clip with ``_hold`` before the extension, in the same folder (one per node).
* **Its tree.** The stand-in's tree of the node (blend equation, wrap) on the target's model.

* **Its ragdoll.** DOOM 2016 never leaves a hidden target standing: every stock kill whose target clip hides the
  render model starts the target's ragdoll on that clip after the kill and before the sync ends
  (``ae_aFBeginSync`` then ``ae_aFStart``: 138 of the 231 such clips of ten demons' base md6Defs) or kills it with an
  ``instantRagdoll`` damage decl (``sync_kill_ragdoll``: 50 more); the other 43 are the Mancubus's kills, the zombies'
  berserk kills, the Cacodemon's chainsaw kills, two of the Imp's and one of the Revenant's (not read why); the engine's own diagnostic says a glory-killed demon's
  ragdoll "Must be activated in animation with glory kill" (VK string 0x142274350). Without it the dead target
  takes its death node, whose ``ae_aFStart`` is then refused and refires every frame while the invisible body
  stands with its collision and shadow until the corpse removal (live, R-GK2). Eternal's moment is the stand-in's:
  the pre-cut body's ``ae_startRagdoll`` (and the ``ae_aFBeginSync`` before it) on the clip it plays in the node.
  Rule (:func:`ragdoll`): the hold clip gets ``ae_aFBeginSync`` and ``ae_aFStart`` at the stand-in clip's first
  ragdoll start at or after the kill frame (its last ``ae_aFBeginSync`` between the kill and that start, else the
  start); a stand-in without one takes them at the kill frame (the stock form ``aFBeginSync``/``aFStart``/``kill``
  on one frame).

Checked on one demon (three nodes: kill_front_upper 163 frames, kill_back_upper 201, berserk_front_upper 71; the
events they move land at frames 1, 87.8, 98.4 and 41, inside the loop's 164; the ragdoll lands at 116.7/117.5,
159.6/160.5 and 40-43 -> 41/43); grade: read for the data, inferred for the engine (live: the target is hidden at
the hide frame, dies at the kill frame and ragdolls at the ragdoll frame, inspector sync and anim sections).
"""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import parse, unquote

#: the stagger reactions, in the stagger rule's order (doomforge.eternal.rules.sync.stagger.REACTIONS)
STAGGER_REACTIONS = ("PAIN_STAGGER_VULNERABLE", "PAIN_STAGGER")
SUFFIX = "_hold"


def _items(node):
    if node is None or not node.is_block:
        return []
    return sorted((c for c in node.children if c.key.startswith("item[")), key=lambda c: int(c.key[5:-1]))


def _obj(item):
    return item.get("object") if item.get("object") is not None else item


def stagger_subwebs(pain_graph_text: str) -> list[str]:
    """The animWeb sub-webs the pain graph's stagger subgraphs play (``webNode`` values, in order)."""
    tree = parse(pain_graph_text)
    e = tree.get("edit") if tree.get("edit") is not None else tree
    out = []
    for sg in _items(e.get("subGraphs")):
        o = _obj(sg)
        if unquote(o.scalar("painType") or "") not in STAGGER_REACTIONS:
            continue
        for n in _items(o.get("nodes")):
            for a in _items(_obj(n).get("anims")):
                node = unquote(a.scalar("webNode") or "")
                parts = node.split("/")
                if len(parts) >= 3 and parts[-2] not in out:
                    out.append(parts[-2])
    return out


def source_clip(pain_graph_text: str, web_text: str) -> str | None:
    """The demon's stagger loop: the first clip of the first node of a stagger sub-web whose aliases all repeat (one
    loop, or several the web picks among at random, as the third ported demon's two stagger loops: the target is hidden
    from the hold clip's first frame, so which loop it plays is not seen)."""
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq

    subwebs = stagger_subwebs(pain_graph_text)
    root = parse_text(web_text)
    webs = root.find("subWebs")
    for name in subwebs:
        sw = next((s for s in (webs.all("subWeb") if webs else []) if s.name == name), None)
        for n in (sw.all("node") if sw else []):
            bt = n.find("blendTrees")
            aliases = [a for t in (bt.all("tree") if bt else []) for a in (t.find("anims").all("alias")
                                                                        if t.find("anims") else [])]
            if aliases and all(a.value("wrap") == "WRAP_REPEAT" for a in aliases) and aliases[0].find("name"):
                return unq(aliases[0].find("name").head[1])
    return None


def hold_name(stand_in_clip: str) -> str:
    stem, dot, ext = stand_in_clip.rpartition(".")
    return f"{stem}{SUFFIX}.{ext}" if dot else stand_in_clip + SUFFIX


def apply(plan, status: dict, source: str | None, target_2016: str) -> dict:
    """Give every playable node whose target has no clip a hold tree (mutates ``status``: the tree joins ``kept``,
    ``status[node]["hold"]`` names it). Returns {hold clip: source clip}. A node whose stagger loop is unknown is made
    unplayable with the reason."""
    from mounts.doom_eternal.eternal.rules.sync.plan import Tree

    holds = {}
    index = plan.models.index(plan.target_model) if plan.target_model in plan.models else None
    for path, st in status.items():
        stand_in = st.get("stand_in")
        if not st["playable"] or stand_in is None:
            continue
        if source is None or index is None:
            st["playable"] = False
            st["reason"] = ("the target plays no clip in this node and its hold clip cannot be chosen (no stagger "
                            "loop in the demon's pain graph and animWeb, or the sync web names no target model)")
            continue
        hold = hold_name(stand_in.clip)
        st["kept"].append((Tree(index, plan.target_model, hold, stand_in.wrap), target_2016))
        st["hold"] = {"clip": hold, "source": source, "stand_in": stand_in.clip}
        holds[hold] = source
    return holds


#: Eternal's ragdoll starts on a clip (2016 writes ``ae_aFStart`` on a target's kill clip)
RAGDOLL_STARTS = ("ae_startRagdoll", "ae_aFStart")


def ragdoll(rows: list[dict], stand_in_clip: str, kill_frame: float | None) -> list[dict]:
    """The hold clip's ragdoll rows (Eternal frames): ``ae_aFBeginSync`` and ``ae_aFStart`` at the stand-in's first
    ragdoll start at or after ``kill_frame`` (``rows``: the converted frame-event rows, ``clip``/``command``/
    ``frame_eternal``), at the kill frame when the stand-in has none; nothing when neither is known."""
    after = kill_frame if kill_frame is not None else float("-inf")
    on = [r for r in rows if r.get("clip") == stand_in_clip and r.get("frame_eternal") is not None]
    starts = sorted(float(r["frame_eternal"]) for r in on if r.get("command") in RAGDOLL_STARTS
                    and float(r["frame_eternal"]) >= after)
    if starts:
        start = starts[0]
    elif kill_frame is not None:
        start = float(kill_frame)
    else:
        return []
    begins = [float(r["frame_eternal"]) for r in on if r.get("command") == "ae_aFBeginSync"
              and after <= float(r["frame_eternal"]) <= start]
    begin = max(begins) if begins else start
    return [{"command": "ae_aFBeginSync", "frame_eternal": begin, "args": []},
            {"command": "ae_aFStart", "frame_eternal": start, "args": []}]


__all__ = ["RAGDOLL_STARTS", "SUFFIX", "STAGGER_REACTIONS", "apply", "hold_name", "ragdoll", "source_clip",
           "stagger_subwebs"]
