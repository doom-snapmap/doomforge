"""The removal of a sync helper whose Eternal finish action is delete-after-time.

What DOOM Eternal does (build 25216728, Vulkan; read in Ghidra, evidence .local/shared-ghidra/gk3/helper-delete-jobs.md):

* ``idSyncEntity::finishAction_t`` is LEAVE 0, DELETE 1, ``FINISH_ACTION_DELETE_AFTER_TIME`` 2, UNBIND 3,
  UNBIND_AND_HIDE 4 (enum table 0x14407A360). The participant decl's ``finishAction`` is the 4-byte member at +0x90.
  No member of the participant type, of the sync entity or of the syncmelee decl holds a delay.
* At the sync's end (0x140D50060, the function that reports "SyncEnd found depthOfField still active") each
  participant's finish action is applied (0x140D46CB0). For DELETE (1) the entity is removed at once. For
  DELETE_AFTER_TIME (2) the participant is unbound, and the sync entity posts its event ``cleanUpAnimatedEnity``
  (event def 0x146C29B10, argument ``idAnimatedEntity*``). The delay is the cvar
  ``sync_removeChainsawGoreTimeInSeconds`` ("remove chainsaw gore sync entity x seconds after", default "10",
  registered at 0x1401BAC00), in seconds: the post multiplies by 1000 (0x1417DD770).
* So the helper is deleted 10 s after the sync's end (``ae_syncEnd`` on the sync entity's clip). That it is a plain
  delete is inferred from the event's name and from DELETE's own branch: the handler was not located.

What DOOM 2016 does with the copy (watched by the R-GK3 owner, front kill):

* The helper's own ``fadeAndRemoval`` timer runs from the helper's spawn, which is the sync's start
  (``fadeAfterMS 10000``). It starts a second burn-away on a body that Eternal's clip has already burnt away: the
  body reappears at about +10 s and fades again until about +16 s.
* A finish action 2016 lacks is written ``FINISHACTION_UNBIND`` (doomforge.eternal.rules.sync.entity).

The rule:

* For each kill node in which such a helper plays a clip, the helper's clip gets an ``ae_removeTime`` row at
  frame 0. Its ``float`` delay, in seconds, is Eternal's moment: the sync clip's ``ae_syncEnd`` frame / 30, plus
  :data:`DELETE_DELAY_S`. Stock 2016 gore bodies remove themselves the same way: the imp's chainsawed halves
  (``ai/demon/imp/attachments/*``, ``idGoreEntity``) carry ``ae_removeTime float 5.000000``.
  2016's handler (VK 0x1408185D0, event 153) posts a remove through 0x140B45DE0, which multiplies the float by
  1000: seconds.
* The helper entityDef's ``fadeAndRemoval.fadeAfterMS`` is raised to :data:`FADE_MARGIN_MS` past the latest such
  removal of any kill (:func:`fade_after`). 2016's own fade can then never restart the burn-away before the clip
  removes the body. Each value stays as Eternal writes it where it is already later.
* The removal comes after Eternal's burn-away (``FX_START_DEATH_2`` and the 1600 ms ``death_fade``) on every kill
  of the first demon, so nothing is cut short.

The removal is brought forward to the end of the helper's burn-away when that comes first (R-GK3, watched):

* Eternal's clip burns the helper away (an ``ae_startFX`` row whose condition starts the fx decl's
  ``deathfadeopacity`` render parm item: ``FX_START_DEATH_2``, 1600 ms in the entity's fx decl, 2500 ms in its
  gore container's). From the burn's end to the delete Eternal shows nothing of the body.
* DOOM 2016 draws a body's shadow with the stock ``shadowvmtrclipspheres`` program, which does not read
  ``deathfadeopacity``, and takes hits on it, until the entity goes: watched on the front kill, a lying body's
  shadow from about +5.6 s to the removal at +15.4 s, and rifle hits on the spot; with the removal at the fade
  item's end (2500 ms after the burn) the shadow still stood alone for about 1.4 s (``out/r1-shadow-front-burn.jpg``):
  the surfaces are gone at about half the ramp.
* The burn-away and the death fade are DOOM 2016's own (docs/PLATFORM.md, borrowed), and 2016 removes a burnt AI
  body ``ai_death_removeMSAfterBurn`` ms after the burn fx starts (default 1500, read live). Eternal's own death gore
  body of the first demon is removed in the same way (its signature death clip: the burn at frame 110,
  ``ae_removeTime float 0`` at frame 159, 1633 ms later).
* So a helper whose clip burns it (an ``ae_startFX`` row whose condition starts an fx item that fades the body, a
  ``deathfadeopacity`` ramp or a model fade: ``doomforge.doom2016.effects.burnaway.fades``, in any fx decl the helper
  names: its entityDef's or its gore container's) gets its
  ``ae_removeTime`` row on that burn row's frame (the latest such row), with :data:`REMOVE_AFTER_BURN_MS`, so the
  delay counts from the burn in game time whatever rate the clip plays at. Eternal's delete still applies when it
  comes first. A helper whose clip burns nothing keeps the frame-0 row at Eternal's delete.

Keyed on the sync entity's participants (``finishAction``, ``type HELPER``), the web's trees, the sync clip's
``ae_syncEnd``, the helper clip's ``ae_startFX`` rows and the helper's fx decls. Checked on one demon's three helper
kills. Grade: read (Eternal's code and data, 2016's handler and cvar), inferred (the delete is plain; the 2016 fade
timer starts at the helper's spawn, as watched), watched (the burnt body's shadow and hits in 2016).
"""

from __future__ import annotations

import math
import re

from mounts.sdk.doom2016.effects.burnaway import REMOVE_MS_AFTER_BURN as REMOVE_AFTER_BURN_MS
from mounts.doom_eternal.eternal.rules.animation.md6def import last_row_frame

DELETE_AFTER_TIME = "FINISH_ACTION_DELETE_AFTER_TIME"
#: Eternal's ``sync_removeChainsawGoreTimeInSeconds`` default (0x1401BAC00, the default string at 0x142A60220)
DELETE_DELAY_S = 10.0
#: what 2016's fade waits past the latest clip removal (the helper spawns at about the sync's start)
FADE_MARGIN_MS = 1000
EVENT = "ae_removeTime"
SYNC_END = "ae_syncEnd"
START_FX = "ae_startFX"
#: a body's ragdoll start in Eternal's clip, and the row 2016's gore bodies answer (md6def RAGDOLL_START, AF_START)
RAGDOLL_STARTS = ("ae_startRagdoll", "ae_aFStart")
FPS = 30.0


def _sync_end(sync_md6_text: str | None, clip: str) -> float | None:
    from mounts.doom_eternal.eternal.rules.sync.body import clip_events

    ends = [r["frame"] for r in clip_events(sync_md6_text or "", clip) if r["command"] == SYNC_END]
    return max(ends) if ends else None


def burn_conditions(fx_trees) -> set[str]:
    """The fx conditions that start a burn-away (an item fading the body: ``doomforge.doom2016.effects.burnaway.fades``)
    in Eternal fx decl trees (``edit.editEvents``)."""
    from mounts.sdk.doom2016.effects.burnaway import fade_conditions

    burn: set[str] = set()
    for tree in fx_trees:
        burn |= fade_conditions(tree.find("edit", "editEvents") if tree is not None else None)
    return burn


def helper_fx_trees(text_of, entity: str) -> list:
    """The fx decls a helper names: its entityDef's ``fxDecl`` and its gore container's."""
    from mounts.sdk.core.decl.decltext import unquote
    from mounts.doom_eternal.eternal.rules.sync.plan import resolved

    tree = resolved(text_of, "entitydef", entity)
    if tree is None:
        return []
    names = [unquote(tree.scalar("edit", "fxDecl") or "")]
    container = unquote(tree.scalar("edit", "goreComponent", "goreContainer") or "")
    ctree = resolved(text_of, "gorecontainer", container) if container else None
    if ctree is not None:
        names.append(unquote(ctree.scalar("edit", "fxDecl") or ""))
    return [t for t in (resolved(text_of, "fx", n) for n in dict.fromkeys(n for n in names if n)) if t is not None]


def burn_frame(helper_md6_text: str | None, clip: str, burns: set[str]) -> float | None:
    """The Eternal frame of the latest ``ae_startFX`` row of ``clip`` whose condition starts a burn-away; None when
    the clip burns nothing."""
    from mounts.doom_eternal.eternal.rules.sync.body import clip_events

    out = None
    for r in clip_events(helper_md6_text or "", clip):
        m = re.search(r"\bfxCondition_t\s+(\w+)", r["text"]) if r["command"] == START_FX else None
        if m and m.group(1) in burns:
            out = r["frame"] if out is None else max(out, r["frame"])
    return out


def ragdoll_frame(helper_md6_text: str | None, clip: str) -> float | None:
    """The Eternal frame of the clip's first ragdoll start (``ae_startRagdoll``, or 2016's ``ae_aFStart``); None
    when the clip starts none."""
    from mounts.doom_eternal.eternal.rules.sync.body import clip_events

    frames = [r["frame"] for r in clip_events(helper_md6_text or "", clip) if r["command"] in RAGDOLL_STARTS]
    return min(frames) if frames else None


def _has_figure(text_of, entity: str) -> bool:
    from mounts.sdk.core.decl.decltext import unquote
    from mounts.doom_eternal.eternal.rules.sync.plan import resolved

    tree = resolved(text_of, "entitydef", entity) if text_of is not None else None
    return tree is not None and bool(unquote(tree.scalar("edit", "afProperties", "articulatedFigure") or ""))


def removals(plan, sync_md6_text: str | None, text_of=None, body_end=None) -> list[dict]:
    """One row per kill node in which a helper whose Eternal finish action is delete-after-time plays a clip:
    {node, entity, model, clip, sync_end_frame, delete_ms (Eternal's, after the sync's start), burn_frame (the
    clip's burn row, None without ``text_of`` or a burn on the clip), frame (the Eternal frame the ae_removeTime row
    goes on), delay_ms (its delay), remove_ms (frame at 30 fps plus the delay: when the body goes after the sync's
    start, see the module's text), ends ("clip" or "timer")}. A node whose sync clip has no ``ae_syncEnd`` row gives
    none.

    ``body_end`` (doomforge.doom2016.effects.gorebody.BodyEnd, 2016's own gore bodies' ``fadeAndRemoval``): a helper
    with an articulated figure whose clip starts its ragdoll (before any burn row of the clip) ends as 2016's gore
    bodies end, by that timer (R-LV8, watched: a body's clip stops at its ragdoll start, so a burn or removal row after
    it never fires and the body stayed 18 to 20 s). The timer runs from the body's spawn, the sync's start, whenever
    the clip ragdolls (VK 0x1408E9CA0; watched on the port's and on stock bodies). Its row is ``ends`` "timer", with no
    clip row (:func:`rows`), ``remove_ms`` the body's removal after the sync's start (``BodyEnd.gone_ms``)."""
    helpers = {p["entityDef"]: p for p in plan.participants
               if p.get("type") == "HELPER" and p.get("finishAction") == DELETE_AFTER_TIME and p.get("entityDef")}
    if not helpers:
        return []
    burns = {e: burn_conditions(helper_fx_trees(text_of, e)) for e in helpers} if text_of is not None else {}
    figures: dict[str, bool] = {}
    out = []
    for path, node in sorted(plan.nodes.items()):
        sync_clip = next((t.clip for t in node.trees if t.model == plan.model), None)
        end = _sync_end(sync_md6_text, sync_clip) if sync_clip else None
        if end is None:
            continue
        for t in node.trees:
            entity = next((e for e, p in helpers.items() if p.get("model") == t.model), None)
            if entity is None:
                continue
            delete = int(round(end * 1000.0 / FPS + DELETE_DELAY_S * 1000.0))
            burn = (burn_frame(text_of("md6def", t.model), t.clip, burns.get(entity) or set())
                    if text_of is not None and burns.get(entity) else None)
            rag = ragdoll_frame(text_of("md6def", t.model), t.clip) if text_of is not None else None
            # a clip that burns its body before the ragdoll keeps its own end (the removal after that burn); one
            # whose burn comes after the ragdoll start, or that burns nothing, ends by the timer
            ragdolls_first = rag is not None and (burn is None or burn > rag)
            if body_end is not None and ragdolls_first and figures.setdefault(entity, _has_figure(text_of, entity)):
                frame, delay, ends = 0.0, float(body_end.gone_ms), "timer"
            else:
                frame, delay, ends = 0.0, float(delete), "clip"
                if burn is not None and burn * 1000.0 / FPS + REMOVE_AFTER_BURN_MS < delete:
                    frame, delay = burn, float(REMOVE_AFTER_BURN_MS)
            out.append({"node": path, "entity": entity, "model": t.model, "clip": t.clip, "sync_end_frame": end,
                        "delete_ms": delete, "burn_frame": burn, "ragdoll_frame": rag, "frame": frame,
                        "delay_ms": delay, "remove_ms": int(round(frame * 1000.0 / FPS + delay)), "ends": ends})
    return out


def with_models(plan, text_of) -> None:
    """Fill each helper participant's ``model`` (its entityDef's ``renderModelInfo.model``) for :func:`removals`."""
    from mounts.sdk.core.decl.decltext import unquote
    from mounts.doom_eternal.eternal.rules.sync.plan import resolved

    for p in plan.participants:
        if p.get("type") != "HELPER" or not p.get("entityDef") or p.get("model"):
            continue
        tree = resolved(text_of, "entitydef", p["entityDef"])
        if tree is not None:
            p["model"] = unquote(tree.scalar("edit", "renderModelInfo", "model") or "")


def rows(rem: list[dict], playable=None) -> dict[str, list[dict]]:
    """{helper clip: [ae_removeTime row in doomforge.eternal.rules.sync.web.add_events' form]} for the nodes in
    ``playable`` (all when None). The row is on the clip's burn row (that row's delay counts from the burn in game
    time) or at frame 0 with Eternal's whole delay, so it never depends on the clip still running at the sync's end
    (the helper ragdolls before it). A helper its entity's timer ends (``ends`` "timer") gets none."""
    out: dict[str, list[dict]] = {}
    for r in rem:
        if (playable is not None and r["node"] not in playable) or r.get("ends") == "timer":
            continue
        out.setdefault(r["clip"], []).append({"command": EVENT, "frame_eternal": float(r.get("frame") or 0.0),
                                              "args": ["float %.6f" % (r.get("delay_ms", r["remove_ms"]) / 1000.0)]})
    return out


def hidden_target_rows(rem: list[dict], status: dict, frames: dict) -> dict[str, list[dict]]:
    """{the target's hold clip: [ae_removeTime row]}: a target that a helper body stands in for through the whole
    kill (doomforge.eternal.rules.sync.hold: hidden from its first frame, killed and ragdolled on its hold clip) goes
    when that helper goes. Watched (R-GK3): the hidden, dead target took rifle hits on its spot until 2016's corpse
    flow removed it about 9.4 s after the sync's start, 3.8 s after its stand-in had burnt away; nothing of it is
    ever drawn, so going with the stand-in shows nothing different. The row sits at the helper row's frame when
    the hold clip is that long, else at the last frame a row may sit on (md6def.last_row_frame) with the delay made up. Grade: watched (the hits), inferred
    (nothing reads the hidden target after its stand-in goes)."""
    out: dict[str, list[dict]] = {}
    for r in rem:
        hold = (status.get(r["node"]) or {}).get("hold")
        if not hold or not hold.get("clip"):
            continue
        last = last_row_frame(int(frames.get(hold["clip"], 10 ** 9)))
        frame = min(float(r.get("frame") or 0.0), float(last))
        delay = float(r.get("delay_ms", r["remove_ms"])) + (float(r.get("frame") or 0.0) - frame) * 1000.0 / FPS
        out.setdefault(hold["clip"], []).append({"command": EVENT, "frame_eternal": frame,
                                                 "args": ["float %.6f" % (delay / 1000.0)]})
    return out


def fade_after(fade_after_ms, rem: list[dict], entity: str) -> int | None:
    """The helper entityDef's ``fadeAfterMS`` so that 2016's fade cannot start before the clip removes the body:
    the latest removal of ``entity`` plus :data:`FADE_MARGIN_MS`, or Eternal's value when that is later. None when
    ``entity`` has no removal (the value is left as written)."""
    times = [r["remove_ms"] for r in rem if r["entity"] == entity and r.get("ends") != "timer"]
    if not times:
        return None
    need = max(times) + FADE_MARGIN_MS
    try:
        have = int(math.ceil(float(fade_after_ms)))
    except (TypeError, ValueError):
        have = None
    return need if have is None or have < need else have


__all__ = ["DELETE_AFTER_TIME", "DELETE_DELAY_S", "EVENT", "FADE_MARGIN_MS", "REMOVE_AFTER_BURN_MS",
           "burn_conditions", "burn_frame", "fade_after", "helper_fx_trees", "ragdoll_frame", "removals", "rows",
           "with_models"]
