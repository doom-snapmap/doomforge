"""A mod's death path against DOOM 2016's single sequence, read from the installed game. Source-neutral.

DOOM 2016 ends every demon one way (read: R-TY7, R-LV8, R-AR4; docs/PLATFORM.md borrows the death fade and the
burn-away): the AI or the gore body a kill or a gib leaves dies; its own fx decl's items on ``FX_START_DEATH_2`` are
the burn (the engine raises the condition on its death timer); a gore body's ``fadeAndRemoval`` fades it from its spawn
(or its last hit) and removes it ``fadeAfterMS + removeAfterMS`` after that (doomforge.doom2016.effects.gorebody); the AI
goes 1.5 s after its burn; a body's clip starts its ragdoll
with ``ae_aFStart`` and writes nothing after it but what stock clips write there; a kill's body is shown no later than
the AI is hidden. This module reads each of those from the stock decls and clips (:class:`Stock`) and checks every
entity, fx decl and clip of a mod against them (:func:`check`), per death kind:

- **plain death** (the AI's own fx decl): the stock burn set with BFG support and the cancellable
  post-idle ramp. An unrelated early fade makes the body disappear and then reappear to burn;
- **gib remains and cut bodies** and **a sync kill's gore body** (an ``idGoreEntity``): the same burn on its fx decl;
  with a figure, the ``fadeAndRemoval`` most stock gore bodies with a figure write; its clips start their ragdoll with
  the event stock gore clips use, write after it only what stock gore clips write after it, and show the body no
  later than the AI's own clip of the same kill hides the AI (the lead, AI hide minus body show, inside the stock
  pairs' range);
- **ragdoll**: the ragdoll start is the clip's last row (as above), and the body's end is its timer.

Each finding names the stock rows beside the mod's.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Mapping

from mounts.sdk.core.decl.decltext import Node, parse, unquote

BURN = "FX_START_DEATH_2"
GORE_CLASS = "idGoreEntity"
RAGDOLL_STARTS = ("ae_aFStart", "ae_startRagdoll")
_ANIM = re.compile(r'^\s*anim\s+"([^"]+)"\s*\{', re.M)
_EVENT = re.compile(r'event\s+"([^"]+)"\s*\{([^{}]*)\}', re.S)
_FRAME = re.compile(r"\bframe\s+(-?[\d.]+)")
HIDE = re.compile(r"^ae_hide(RenderModel(WithFXControl)?)?$", re.I)
SHOW = re.compile(r"^ae_show(RenderModel)?$", re.I)


def md6_events(text: str) -> dict[str, list[tuple[float, str, str]]]:
    """{clip path: [(frame, event, body), ...] in file order} of an md6Def's events block."""
    out: dict[str, list] = {}
    marks = list(_ANIM.finditer(text or ""))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        rows = []
        for e in _EVENT.finditer(text[m.end():end]):
            f = _FRAME.search(e.group(2))
            rows.append((float(f.group(1)) if f else 0.0, e.group(1), e.group(2)))
        if rows:
            out[_clip_key(m.group(1))] = rows
    return out


def _clip_key(path: str) -> str:
    """A clip's name independent of the mod's prefix and layout (the part from the game's motion folders on)."""
    p = path.replace("\\", "/")
    p = re.sub(r"^(animations/|md6/)?(mods/[a-z0-9]{8}/)?", "", p)
    return p.lower()


def after_ragdoll(rows: list[tuple[float, str, str]]) -> tuple[str | None, list[str]]:
    """(the ragdoll start's event, the events at or after its frame that come after it in the clip)."""
    starts = [(f, n) for f, n, _b in rows if n in RAGDOLL_STARTS]
    if not starts:
        return None, []
    f0, name = min(starts)
    seen_start = False
    later = []
    for f, n, _b in sorted(rows, key=lambda r: r[0]):
        if n in RAGDOLL_STARTS and f == f0:
            seen_start = True
            continue
        if f > f0 or (f == f0 and seen_start):
            later.append(n)
    return name, later


def show_frame(rows) -> float:
    """When a body's clip makes it visible: its first show row after a hide at its start, else its first frame."""
    hides = [f for f, n, _b in rows if HIDE.match(n)]
    shows = [f for f, n, _b in rows if SHOW.match(n)]
    if hides and min(hides) <= 0.5 and shows:
        return min(shows)
    return 0.0


def hide_frame(rows) -> float | None:
    hides = [f for f, n, _b in rows if HIDE.match(n)]
    return min(hides) if hides else None


# ---------------------------------------------------------------- fx decls
def _item_row(it: Node) -> dict:
    from mounts.sdk.doom2016.effects import burnaway as BA

    return {"name": unquote(it.scalar("name") or ""), "type": unquote(it.scalar("type") or ""),
            "delay": it.scalar("delay", "x") or it.scalar("delay") or "0", "delay_y": it.scalar("delay", "y"),
            "starts": BA._conditions(it, "startCondition"), "stops": BA._conditions(it, "stopCondition"),
            "parm": unquote(it.scalar("renderParmParms", "declRenderParm") or ""),
            "duration": it.scalar("duration"), "fade": it.scalar("fadeInTime")}


def death_items(fx_text: str) -> tuple[list[dict], list[dict]]:
    """Separate the burn group (including its delayed ramp) from unrelated early fades."""
    from mounts.sdk.doom2016.effects import burnaway as BA

    try:
        root = parse(fx_text)
    except Exception:              # noqa: BLE001 - an fx outside the brace grammar has no items to judge
        return [], []
    burn, early = [], []
    for it in BA._items(root.find("edit", "editEvents")):
        row = _item_row(it)
        if BURN in row["starts"] or (row["name"] == BA.FALLBACK_NAME and BA.fades(it)):
            burn.append(row)
        elif BA.fades(it) and row["starts"]:
            early.append(row)
    return burn, early


def _sig(items: list[dict]) -> list[tuple]:
    return sorted((i["type"], i["name"].rstrip("0123456789").rstrip("_"),
                   tuple(i["starts"]), tuple(i.get("stops", ())), i.get("parm", ""),
                   *(str(i.get(k)) for k in ("delay", "delay_y", "duration", "fade"))) for i in items)


# ---------------------------------------------------------------- the stock sequence
@dataclass
class Stock:
    burn: list[dict] = field(default_factory=list)            # the burn set most stock SnapMap demons share
    burn_shared_by: int = 0
    body_end: tuple | None = None                             # (fadeAfterMS, removeAfterMS, fxCondition), most common
    body_end_counts: dict = field(default_factory=dict)
    ragdoll_start: Counter = field(default_factory=Counter)  # on stock gore clips
    after_start: Counter = field(default_factory=Counter)    # what stock gore clips write after their ragdoll start
    gore_clips: int = 0
    leads: list[float] = field(default_factory=list)          # stock pairs: the AI's hide frame minus the body's show

    @classmethod
    def read(cls, doom_root) -> "Stock":
        from mounts.sdk.doom2016.effects import burnaway
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
        from mounts.sdk.doom2016.snapmap import stock as S

        index = StockIndex(doom_root)
        st = S.StockText(index)
        s = cls()
        burn = burnaway.stock(index)
        s.burn = [_item_row(i) for i in burn.body_items()]
        s.burn_shared_by = len(burn.shared_by)
        # the body end is the gore-body rule's own reading of the stock timer (doomforge.doom2016.effects.gorebody)
        from mounts.sdk.doom2016.effects import gorebody

        end = gorebody.stock(index)
        s.body_end = (end.fade_after_ms, end.remove_after_ms, end.condition)
        s.body_end_counts = {str(s.body_end): end.shared_by, "gore bodies with a figure": end.bodies}
        bodies: set[str] = set()
        for name in st.names("entitydef"):
            text = st.text(f"entitydef/{name}")
            if GORE_CLASS not in text and "inherit" not in text:
                continue
            try:
                tree = st.merged(f"entitydef/{name}")
            except Exception:              # noqa: BLE001
                continue
            if unquote(tree.scalar("class") or "") != GORE_CLASS:
                continue
            edit = tree.get("edit")
            model = unquote(edit.scalar("renderModelInfo", "model") or "") if edit is not None else ""
            if model:
                bodies.add(model.lower())
        md6 = {}
        for row in index.rows:
            if row.type.lower() == "md6def" and row.path.endswith(".decl"):
                md6[row.name.lower()] = row.path
        gore_clips: dict[str, list] = {}
        other_clips: dict[str, list] = {}
        for name, path in md6.items():
            try:
                text = index.read(path).decode("utf-8", "replace")
            except Exception:              # noqa: BLE001
                continue
            is_body = "/gore/" in name or name in bodies or name.split(".md6")[0] + ".md6" in bodies
            for clip, rows in md6_events(text).items():
                (gore_clips if is_body else other_clips).setdefault(clip, rows)
        for clip, rows in gore_clips.items():
            start, later = after_ragdoll(rows)
            if start:
                s.gore_clips += 1
                s.ragdoll_start[start] += 1
                s.after_start.update(later)
            if clip in other_clips:
                ai_hide = hide_frame(other_clips[clip])
                if ai_hide is not None:
                    s.leads.append(ai_hide - show_frame(rows))
        return s


def _int(v):
    try:
        return int(round(float(unquote(v) if isinstance(v, str) else v)))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- the mod
@dataclass
class Entity:
    name: str
    cls: str
    fx: str | None
    model: str | None
    figure: str | None
    fade: tuple | None


def _merged_mod(decls: Mapping, stock_text, name: str, depth: int = 0) -> Node | None:
    text = decls.get(("entitydef", name))
    if text is None:
        if stock_text is not None and stock_text.has(f"entitydef/{name}") and depth < 12:
            return stock_text.merged(f"entitydef/{name}")
        return None
    own = parse(text)
    parent = unquote(own.scalar("inherit") or "")
    if parent and depth < 12:
        base = _merged_mod(decls, stock_text, _own(parent), depth + 1)
        if base is not None:
            from mounts.sdk.doom2016.snapmap.stock import _merge
            _merge(base, own)
            return base
    return own


def _own(ref: str) -> str:
    return re.sub(r"^mods/[a-z0-9]{8}/", "", ref or "")


def entities(decls: Mapping, stock_text=None) -> list[Entity]:
    out = []
    for (t, name) in sorted(decls):
        if t != "entitydef":
            continue
        tree = _merged_mod(decls, stock_text, name)
        if tree is None:
            continue
        edit = tree.get("edit")
        cls = unquote(tree.scalar("class") or "") or ""
        fx = unquote(edit.scalar("fxDecl") or "") if edit is not None else ""
        model = unquote(edit.scalar("renderModelInfo", "model") or "") if edit is not None else ""
        fig = unquote(edit.scalar("afProperties", "articulatedFigure") or "") if edit is not None else ""
        fade = None
        if edit is not None and edit.get("fadeAndRemoval") is not None:
            f = edit.get("fadeAndRemoval")
            fade = (_int(f.scalar("fadeAfterMS")), _int(f.scalar("removeAfterMS")), unquote(f.scalar("fxCondition") or ""))
        out.append(Entity(name, cls, _own(fx) or None, _own(model) or None, _own(fig) or None, fade))
    return out


def check(decls: Mapping[tuple[str, str], str], stock: Stock, stock_text=None) -> list[dict]:
    """Every place the mod's death path differs from 2016's sequence: ``{kind, what, entity, mine, stock, why}``."""
    rows: list[dict] = []
    ents = entities(decls, stock_text)
    ai = [e for e in ents if e.cls.startswith("idAI")]
    bodies = [e for e in ents if e.cls == GORE_CLASS]
    want = _sig(stock.burn)
    for kind, group in (("plain death", ai), ("gore body", bodies)):
        for e in group:
            if not e.fx or ("fx", e.fx) not in decls:
                continue
            burn, early = death_items(decls[("fx", e.fx)])
            if _sig(burn) != want:
                rows.append({"kind": kind, "what": "burn", "entity": e.name, "fx": e.fx,
                             "mine": [f"{i['type']} {i['name']} +{i['delay']}" for i in burn],
                             "stock": [f"{i['type']} {i['name']} +{i['delay']}" for i in stock.burn],
                             "why": "expected the stock burn group "
                                    f"({stock.burn_shared_by} of 18) with DEATH_2 and BFG triggers "
                                    "and a cancellable delayed DEATH_1 ramp"})
            for i in early:
                rows.append({"kind": kind, "what": "fade before the burn", "entity": e.name, "fx": e.fx,
                             "mine": [f"{i['type']} {i['name']} on {', '.join(i['starts'])}"], "stock": [],
                             "why": "an additional fade can hide the body before the burn and reveal it again"})
    for e in bodies:
        if e.figure and stock.body_end and e.fade != stock.body_end:
            rows.append({"kind": "ragdoll", "what": "body end", "entity": e.name, "mine": [str(e.fade)],
                         "stock": [str(stock.body_end)],
                         "why": f"a gore body with a figure ends by the fadeAndRemoval most stock ones write "
                                f"({stock.body_end_counts}); the timer counts from the body's spawn"})
    ai_models = {e.model.lower() for e in ai if e.model}
    body_models = {e.model.lower() for e in bodies if e.model}
    ai_clips: dict[str, list] = {}
    for (t, name), text in decls.items():
        if t == "md6def" and name.lower() in ai_models:
            ai_clips.update(md6_events(text))
    allowed = set(stock.after_start)
    good_start = stock.ragdoll_start.most_common(1)[0][0] if stock.ragdoll_start else "ae_aFStart"
    lead_lo, lead_hi = (min(stock.leads), max(stock.leads)) if stock.leads else (0.0, None)
    for (t, name), text in sorted(decls.items()):
        if t != "md6def" or name.lower() not in body_models:
            continue
        for clip, evs in md6_events(text).items():
            start, later = after_ragdoll(evs)
            if start and start != good_start:
                rows.append({"kind": "gore body", "what": "ragdoll start", "entity": name, "clip": clip,
                             "mine": [start], "stock": [f"{k} x {v}" for k, v in stock.ragdoll_start.most_common()],
                             "why": f"stock gore clips start the ragdoll with {good_start}; a gore entity ignores "
                                    f"{start} (R-TY7)"})
            bad = [n for n in later if n not in allowed]
            if bad:
                rows.append({"kind": "ragdoll", "what": "rows after the ragdoll start", "entity": name, "clip": clip,
                             "mine": bad, "stock": sorted(allowed),
                             "why": "a body's clip stops at its ragdoll start: these rows never fire (R-LV8), and "
                                    f"stock gore clips write after it only the events listed ({stock.gore_clips} clips)"})
            if clip in ai_clips:
                hide = hide_frame(ai_clips[clip])
                show = show_frame(evs)
                if hide is not None:
                    lead = hide - show
                    if lead < lead_lo or (lead_hi is not None and lead > lead_hi):
                        rows.append({"kind": "gore body", "what": "visibility handoff", "entity": name, "clip": clip,
                                     "mine": [f"body shown at {show:g}, AI hidden at {hide:g} (lead {lead:g})"],
                                     "stock": [f"lead {lead_lo:g} .. {lead_hi if lead_hi is not None else '?'} frames "
                                               f"({len(stock.leads)} stock pairs)"],
                                     "why": "the AI must hide no sooner than its body shows, and not long after "
                                            "(nothing drawn, or two bodies drawn)"})
    return rows


def text(rows: list[dict]) -> str:
    out = [f"death path: {len(rows)} difference(s) from 2016's sequence"]
    for r in rows:
        out.append(f"  {r['kind']}: {r['what']} on {r['entity']}{' ' + r['clip'] if r.get('clip') else ''}: "
                   f"mine {r['mine']}; stock {r['stock'][:6]}. {r['why']}")
    return "\n".join(out)


__all__ = ["Stock", "check", "text", "md6_events", "after_ragdoll", "death_items", "entities"]
