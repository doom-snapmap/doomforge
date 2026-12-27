"""The player's kill clips' events from the md6Def chain of the body the player uses.

Where they are (R-GK3, read): the sync web names Eternal's player body model (``plan.GAME_MODELS``,
``tp_body.md6``), but the body the player wears is the one its entityDef names: the host's (the sync entity's
``player`` participant's) ``edit.thirdPersonBodyDefault`` is an entityDef whose ``edit.renderModelInfo.model`` is an
md6Def that ``init { inherit }``s the web's model. Each md6Def of that chain has its own ``events`` block per clip,
and the engine plays the rows of the playing model's block and its parents' (a child's rows add to the parent's:
inferred, strong; of the 336 clips both of Eternal's player body md6Defs list, 328 have the player's release only in
the parent, so a replacing child would leave every kill without camera or release). The parent holds the camera
and release rows, the child the kill's sounds: the blade, impacts and gore (26 ``ae_sound`` rows over one demon's
five kills, none on the parent).

The rule: **for each carried player clip, the sound rows (``sounds.SOUND_EVENTS``) of every md6Def of the body's chain
other than the web's model are merged into the web model's block of that clip, in frame order, before the carrier
converts it** (doomforge.eternal.rules.sync.web.carrier). The web model's own rows (camera, release) are not touched,
so they convert as before. A sound row converts by the md6Def converter's own rule (``soundevent`` -> the mod's sound
decl); its event joins the sound requests so the bank ports it (doomforge.eternal.rules.sound). Not merged: a row
naming an event Eternal's catalogue does not have (it plays nothing), and the child's rows of other commands
(``ae_showKit``, ``ae_startFXCustomization``, ``ae_hide/showRenderModel``: they act on Eternal's body kits and suit
fx, which DOOM 2016's player body does not have; listed in the notes).

Frames: a merged row keeps its Eternal frame and is written as the converter writes every row of the clip (rounded
to the nearest whole frame, clamped to the clip). The clip's camera and release rows are on the same basis, so in
the product, which plays the player's clip at 2016's player clip rate, every row of the clip keeps its place relative
to the camera and the release (a sound lands at Eternal's frame of the clip, at the clip's 2016 play rate).

Keyed on: the host entityDef's ``thirdPersonBodyDefault``, the body entityDef's ``renderModelInfo.model``, each
md6Def's ``init.inherit``, the clips' ``events`` blocks, Eternal's sound catalogue. Checked on one demon's five kills.
Grade: read (data), inferred (that child rows add to the parent's; that the product posts them, to be watched).
A missing body, md6Def or catalogue is a note, not a refusal: the carrier then converts the web model alone.
"""

from __future__ import annotations

import re

from mounts.sdk.core.decl.decltext import Node, unquote
from mounts.doom_eternal.eternal.read.md6def import md6_chain, md6_inherit

BODY_KEY = "thirdPersonBodyDefault"


def body_model(host: Node | None, entity_of) -> tuple[str | None, list[dict]]:
    """The md6Def of the body the host wears: ``edit.<BODY_KEY>`` -> that entityDef (``entity_of(name)``: the resolved
    tree or None) -> its ``edit.renderModelInfo.model``. Returns (md6Def name or None, notes)."""
    if host is None:
        return None, [{"result": "none: the host entityDef is not readable"}]
    body = unquote(host.scalar("edit", BODY_KEY) or host.scalar(BODY_KEY) or "")
    if not body:
        return None, [{"result": "none: the host entityDef names no %s" % BODY_KEY}]
    tree = entity_of(body)
    if tree is None:
        return None, [{"result": "none: the body entityDef %s is not readable" % body, "body": body}]
    model = unquote(tree.scalar("edit", "renderModelInfo", "model") or tree.scalar("renderModelInfo", "model") or "")
    if not model:
        return None, [{"result": "none: the body entityDef %s names no renderModelInfo.model" % body, "body": body}]
    return model, [{"result": "body", "body": body, "md6def": model}]


def _block_end(text: str, start: int) -> int:
    """The index just past the ``}`` that closes the block whose ``{`` is at ``start - 1``."""
    depth, i = 1, start
    while depth and i < len(text):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    return i


def clip_block(text: str, clip: str) -> tuple[int, int] | None:
    """(body start, body end) of ``anim "<clip>" { ... }`` in an md6Def text, or None."""
    m = re.search(r'anim\s+"%s"\s*\{' % re.escape(clip), text or "")
    if not m:
        return None
    end = _block_end(text, m.end())
    return m.end(), end - 1


def clip_events(text: str, clip: str) -> list[dict]:
    """The event rows of ``clip`` in an md6Def text: {command, frame, text} (``text``: the row verbatim)."""
    span = clip_block(text, clip)
    if span is None:
        return []
    body = text[span[0]:span[1]]
    rows = []
    for m in re.finditer(r'event\s+"([^"]+)"\s*\{', body):
        end = _block_end(body, m.end())
        inner = body[m.end():end - 1]
        f = re.search(r"\bframe\s+([-\d.]+)", inner)
        ev = re.search(r'\bsoundevent\s+"([^"]*)"', inner)
        rows.append({"command": m.group(1), "frame": float(f.group(1)) if f else 0.0,
                     "text": body[m.start():end], **({"soundevent": ev.group(1)} if ev else {})})
    return rows


def chain_sound_rows(chain: list[tuple[str, str]], web_model: str, clips, known, sound_events
                     ) -> tuple[dict[str, list[dict]], list[dict], list[str]]:
    """The sound rows the chain's md6Defs other than ``web_model`` hold for ``clips``.
    Returns ({clip: [row (clip_events form, plus ``md6def``)]}, notes, events to request), rows in frame order."""
    names = [n for n, _t in chain]
    if web_model not in names:
        return {}, [{"result": "none: the body's md6Def chain (%s) does not reach the web's player model %s"
                     % (" > ".join(names) or "empty", web_model)}], []
    adds: dict[str, list[dict]] = {}
    notes: list[dict] = []
    requests: list[str] = []
    for name, text in chain:
        if name == web_model:
            continue
        for clip in sorted(clips):
            for r in clip_events(text, clip):
                note = {"clip": clip, "md6def": name, "command": r["command"], "frame_eternal": r["frame"]}
                event = r.get("soundevent")
                if r["command"] not in sound_events:
                    note["result"] = "not carried: %s acts on Eternal's player body (kits, suit fx)" % r["command"]
                elif not event:
                    note["result"] = "not carried: the row names no soundevent"
                elif known is None or not known(event):
                    note.update(eternal=event, result="not carried: Eternal's sound catalogue has no event %s" % event
                                if known is not None else "not carried: no sound catalogue was given")
                else:
                    note.update(eternal=event, result="carried: merged into the web model's block")
                    adds.setdefault(clip, []).append({**r, "md6def": name, "eternal": event})
                    if event not in requests:
                        requests.append(event)
                notes.append(note)
    for rows in adds.values():
        rows.sort(key=lambda r: r["frame"])
    return adds, notes, requests


def merged_text(web_text: str, adds: dict[str, list[dict]]) -> str:
    """``web_text`` with each added row placed in its clip's block before the first row of a later frame (after the
    rows of the same frame), the block's own rows untouched; a clip the text has no block for is left alone."""
    out = web_text
    for clip, rows in adds.items():
        for r in rows:
            span = clip_block(out, clip)
            if span is None:
                continue
            start, end = span
            body = out[start:end]
            at = len(body)
            for m in re.finditer(r'event\s+"[^"]+"\s*\{', body):
                close = _block_end(body, m.end())
                f = re.search(r"\bframe\s+([-\d.]+)", body[m.end():close - 1])
                if f and float(f.group(1)) > r["frame"]:
                    at = m.start()
                    break
            if at == len(body):
                # after the last row: keep the block's closing indentation where it is
                stripped = body.rstrip()
                at = len(stripped)
                piece = "\n\t\t\t" + r["text"]
            else:
                piece = r["text"] + "\n\t\t\t"
            out = out[:start] + body[:at] + piece + body[at:] + out[end:]
    return out


def annotate(rows: list[dict], adds: dict[str, list[dict]], web_model: str) -> list[dict]:
    """The carrier's converted rows with each merged sound row marked: ``eternal`` (its event), ``body`` (the md6Def of
    the chain it came from) and ``md6def`` = ``web_model`` (the model the player's tree plays, so the kill rows keep it).
    A merged row is found by clip, command and Eternal frame."""
    index = {(clip, r["command"], round(r["frame"], 4)): r for clip, rs in adds.items() for r in rs}
    out = []
    for row in rows:
        src = index.get((row.get("clip"), row.get("command"), round(float(row.get("frame_eternal", -1)), 4)))
        out.append(dict(row, eternal=src["eternal"], body=src["md6def"], md6def=web_model) if src else row)
    return out


__all__ = ["BODY_KEY", "annotate", "body_model", "chain_sound_rows", "clip_block", "clip_events", "md6_chain", "md6_inherit",
           "merged_text"]
