"""Timeline comparator: what one entity did in the running 2016 game against what the decls say should happen.

The recording is the entity inspector's JSON list (anim.node, anim.event, fx.*, sound.start, proj.launch, ...).
``expected`` reads the emitted mod (and the Eternal source, when there is one) into the rows each clip should
fire; ``groups`` cuts the recording into one stay per animWeb node; ``compare`` sets the two against each other.

    python -m doomforge.eternal.audit timeline <demon> --mod <mod> --events <recording.json> --out <dir>
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from mounts.doom_eternal.eternal.rules.animation.decltree import Node, parse_text, unq
from mounts.sdk.doom2016.units import UNITS_PER_METRE

from mounts.doom_eternal.eternal.audit import events as ev
from mounts.doom_eternal.eternal.audit import fx as fxmod
from mounts.doom_eternal.eternal.audit import stoplaw

# an fx item placed further than this from its owner is flagged far_from_owner: 15.24 m (the 600 units this was
# before M17, written at the old three-quarter scale)
REACH = 15.24 * UNITS_PER_METRE

DEFAULT_FPS = 30.0
FPS_NOTE = "default 30 fps: the emitted md6def states no frame rate"
JUDGED = {"anim.node", "anim.event", "fx.start", "fx.item", "fx.stop", "fx.stop_all", "fx.begin", "fx.end", "sound.start",
          "proj.launch"}
OWN = ("self", "owned")
# the engine's enum values (name -> number); anim.event arguments record enums as numbers.  Tests point this elsewhere.
ENUMVALS_PATH = Path(__file__).resolve().parents[4] / "reference" / "snaphak_info" / "enumvals.hpp"
_ENUM_RE = re.compile(r"static\s+const\s+int\s+(\w+)\s*=\s*(-?\w+)\s*;")
_ENUM_CACHE: dict = {}
COUNT_KEYS = ("stays", "rows_seen", "rows_wrong_frame", "rows_missing", "rows_not_reached", "rows_extra",
              "fx_seen", "fx_missing", "fx_extra", "fx_far_from_owner", "fx_open_at_end", "fx_outlived_clip",
              "fx_autostop_late", "fx_stopped_by_later_row", "fx_owned", "fx_one_shot", "fx_without_event", "sounds_played", "sounds_refused", "sounds_unobserved", "sound_without_event", "projectiles")


# ------------------------------------------------------------------ 1. node clips
def _walk(n: Node, out: list[str]) -> None:
    for c in n.children:
        if c.key in ("name", "anim") and not c.block and len(c.head) > 1 and unq(c.head[1]).lower().endswith(".md6anim"):
            out.append(unq(c.head[1]))
        if c.block:
            _walk(c, out)


def node_clips(animweb_text: str) -> dict[str, list[str]]:
    """``{"subweb/node": [clip, ...]}``: the md6anim names under each node of an emitted animweb decl.

    The emitted animweb names a node's animations as ``name "md6/mods/<salt>/....md6anim"`` inside
    ``blendTrees { tree { anims { alias { ... } } } }`` (animlayer/animweb.py); an md6def keys its event block by
    the same string (``anim "md6/mods/<salt>/....md6anim"``), so the two join unchanged.
    """
    root = parse_text(animweb_text or "")
    out: dict[str, list[str]] = {}
    for subs in root.all("subWebs"):
        for sw in subs.all("subWeb"):
            for nd in sw.all("node"):
                found: list[str] = []
                _walk(nd, found)
                out[f"{sw.name}/{nd.name}"] = list(dict.fromkeys(found))
    return out


# ------------------------------------------------------------------ 2. expected
@dataclass
class Expected:
    clips: dict = field(default_factory=dict)          # clip -> {rows, frames, fps}
    node_clips: dict = field(default_factory=dict)     # "subweb/node" -> [clip]   (all animwebs merged)
    node_clips_by_web: dict = field(default_factory=dict)   # animweb ref -> node_clips
    fx: dict = field(default_factory=dict)             # fx decl ref -> [item]
    fx_law: dict = field(default_factory=dict)         # fx decl ref -> [stoplaw.item_law]: what the stop law needs
    fps: float = DEFAULT_FPS
    fps_source: str = FPS_NOTE
    eternal_source: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def _clip_meta(md6def_text: str) -> dict[str, dict]:
    """The frame count and rate an md6def's anim block states, when it does (the emitted ones do not)."""
    out: dict[str, dict] = {}
    root = parse_text(md6def_text or "")
    block = root.find("events")
    for anim in (block.all("anim") if block else []):
        meta = {}
        for c in anim.children:
            k = c.key.lower()
            if not c.block and k in ("framerate", "fps", "numframes", "frames", "framecount") and len(c.head) > 1:
                try:
                    meta[k] = float(c.head[1])
                except ValueError:
                    pass
        out[unq(anim.head[1])] = meta
    return out


def _src_events(src) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    if src is None:
        return out
    for rel in src.decls("md6def"):
        out.update(ev.parse_events(src.text("md6def", rel) or ""))
    return out


def _item_row(i: int, it: dict) -> dict:
    f = it["flat"]
    dx, dy = f.get("delay.x", f.get("delayMin")), f.get("delay.y", f.get("delayMax"))
    return {"index": i, "name": it["name"], "type": it["type"], "start": list(it["start"]), "stop": list(it["stop"]),
            "delay": [dx, dy], "tag": list(it["tags"])}


def expected(mod, src=None, demon_cfg=None) -> Expected:
    """Everything the emitted mod says should happen: clip rows, node clips, fx items."""
    cfg = demon_cfg or {}
    out = Expected(eternal_source=src is not None)
    s_all = _src_events(src)
    s_norm = {mod.norm(k): v for k, v in s_all.items()}
    states: list[dict] = []
    for ref in mod.refs("md6def"):
        text = mod.text_of("md6def", ref) or ""
        meta = _clip_meta(text)
        for clip, rows in ev.parse_events(text).items():
            tags = ["unknown"] * len(rows)
            if src is not None:
                res = ev.match_clip(s_norm.get(mod.norm(clip), []), rows, mod) if mod.norm(clip) in s_norm else None
                tags = []
                for r in rows:
                    tags.append("added")
                if res is not None:
                    for r in res:
                        e = r.get("emitted")
                        if e is not None and r["status"] != "added" and r["status"] != "dropped":
                            tags[e["i"]] = "same" if r["status"] == "same" else "converted"
            m = meta.get(clip, {})
            fr = m.get("framerate", m.get("fps"))
            if fr:
                states.append({"fps": fr})
            out.clips[clip] = {
                "md6def": ref, "frames": m.get("numframes", m.get("frames", m.get("framecount"))),
                "fps": fr,
                "rows": [{"i": r["i"], "frame": r["frame"], "event": r["name"], "args": [list(a) for a in r["args"]],
                         "eternal": tags[k], "disabled": r["disabled"]} for k, r in enumerate(rows)]}
    out.fps = float(cfg.get("fps") or DEFAULT_FPS)
    out.fps_source = f"demon_cfg fps {out.fps:g}" if cfg.get("fps") else (
        "the md6def's own frame rate" if states and not cfg.get("fps") else FPS_NOTE)
    if states and not cfg.get("fps"):
        out.fps = float(states[0]["fps"])
    for ref in mod.refs("animweb"):
        nc = node_clips(mod.text_of("animweb", ref) or "")
        out.node_clips_by_web[ref] = nc
        for k, v in nc.items():
            merged = out.node_clips.setdefault(k, [])
            merged.extend(c for c in v if c not in merged)
    for ref in mod.refs("fx"):
        items = fxmod.fx_items(mod.text_of("fx", ref) or "")
        out.fx[ref] = [_item_row(i, it) for i, it in enumerate(items)]
        out.fx_law[ref] = [stoplaw.item_law(it) for it in items]
    return out


def _exp(x) -> Expected:
    if isinstance(x, Expected):
        return x
    return Expected(**{k: v for k, v in x.items() if k in Expected.__dataclass_fields__})


# ------------------------------------------------------------------ 3. groups
@dataclass
class Group:
    clip: str | None                 # "subweb/node", None before the first node
    start_t: int
    end_t: int | None
    records: list = field(default_factory=list)
    node: dict | None = None         # the anim.node record

    def to_dict(self) -> dict:
        return {"clip": self.clip, "start_t": self.start_t, "end_t": self.end_t, "records": self.records}


def _node_start(r: dict) -> int:
    return int(r["start"]) if r.get("start") else int(r["t"])


def groups(records: list[dict]) -> list[Group]:
    """One group per stay in an animWeb node.

    The node record is read a frame after the change, so a record whose game time is at or after the node's start
    belongs to that node even if the record precedes the node record in the list.
    """
    nodes = sorted((r for r in records if r.get("kind") == "anim.node" and r.get("rel") == "self"),
                   key=lambda r: (_node_start(r), r["seq"]))
    gs: list[Group] = [Group(None, int(records[0]["t"]) if records else 0, None)]
    for n in nodes:
        gs.append(Group(f"{n.get('subweb')}/{n.get('node')}", _node_start(n), None, [], n))
    for a, b in zip(gs, gs[1:]):
        a.end_t = b.start_t
    starts = [g.start_t for g in gs[1:]]
    for r in sorted(records, key=lambda r: r["seq"]):
        k = 0
        for i, s in enumerate(starts):
            if r["t"] >= s:
                k = i + 1
        gs[k].records.append(r)
    if not gs[0].records and len(gs) > 1:
        gs.pop(0)
    return gs


# ------------------------------------------------------------------ argument comparison
def _is_enum_key(k: str) -> bool:
    return k.endswith("_t") or "::" in k


def _num(x):
    if isinstance(x, bool):
        return float(x)
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, str):
        try:
            return float(x)
        except ValueError:
            return None
    return None


def _decl_norm(s: str) -> str:
    s = s.strip().lower().replace("\\", "/")
    m = re.match(r"^(?:md6/)?mods/([^/]+)/(.*)$", s)
    if m:
        salt, rest = m.groups()
        parts = rest.split("/")
        if parts[-1].endswith("_" + salt) and len(parts[-1]) > len(salt) + 1:
            parts[-1] = parts[-1][:-(len(salt) + 1)]
        elif parts[-1].startswith(salt + "_"):
            parts[-1] = parts[-1][len(salt) + 1:]
        return "/".join(parts)
    return s


def enum_table(path=None) -> dict[str, int]:
    """``{enum name: value}`` from enumvals.hpp lines ``static const int NAME = value;`` ({} when the file is absent)."""
    p = Path(path or ENUMVALS_PATH)
    key = str(p)
    if key not in _ENUM_CACHE:
        table: dict[str, int] = {}
        try:
            for m in _ENUM_RE.finditer(p.read_text(encoding="utf8", errors="replace")):
                try:
                    table[m.group(1)] = int(m.group(2), 0)
                except ValueError:
                    pass
        except OSError:
            pass
        _ENUM_CACHE[key] = table
    return _ENUM_CACHE[key]


def _name_of_cond(v) -> str:
    """An fx condition as its name: a number is looked up (FX_ names first) in the enum table."""
    n = _num(v)
    if n is not None:
        names = [k for k, x in enum_table().items() if x == int(n) and k.startswith("FX_")]
        if names:
            return sorted(names, key=lambda k: (not k.startswith("FX_CINEMATIC"), k))[0]
    return str(v)


def arg_equal(exp_key: str, exp_val: str, rec, wild: Counter | None = None) -> bool:
    """One expected md6def argument against one recorded argument."""
    if _is_enum_key(exp_key) and not isinstance(rec, str):
        if exp_val in ("B_FALSE", "B_TRUE"):
            return _num(rec) == (1.0 if exp_val == "B_TRUE" else 0.0)
        n = _num(exp_val)
        if n is not None:
            return _num(rec) is not None and abs(n - _num(rec)) <= 1e-3
        table = enum_table()
        if exp_val in table:
            return _num(rec) is not None and int(_num(rec)) == table[exp_val]
        if wild is not None:
            wild[exp_key] += 1
        return _num(rec) is not None          # a name the table does not hold: any number matches
    a, b = _num(exp_val), _num(rec)
    if a is not None and b is not None:
        return abs(a - b) <= 1e-3
    if isinstance(rec, str) or rec is None:
        x, y = str(exp_val), str(rec or "")
        if "/" in x or "/" in y:
            return _decl_norm(x) == _decl_norm(y)
        return x.lower() == y.lower()
    return False


def args_equal(exp_args, rec_args, wild: Counter | None = None) -> bool:
    rec_args = list(rec_args or [])
    if len(exp_args) != len(rec_args):
        return False
    return all(arg_equal(k, v, r, wild) for (k, v), r in zip(exp_args, rec_args))


# ------------------------------------------------------------------ 4. compare
def _dist(a, b) -> float | None:
    if not a or not b:
        return None
    return math.dist([float(x) for x in a[:3]], [float(x) for x in b[:3]])


def _dn(s: str) -> str:
    return _decl_norm(s or "")


def _web_nc(exp: Expected, node_rec: dict | None) -> dict:
    web = (node_rec or {}).get("web")
    if web:
        for ref, nc in exp.node_clips_by_web.items():
            if _dn(ref) == _dn(web):
                return nc
    return exp.node_clips


def _choose_clip(exp: Expected, clips: list[str], evrecs: list[dict], wild: Counter) -> str | None:
    if not clips:
        return None
    if len(clips) == 1:
        return clips[0]
    best, score = clips[0], -1
    for c in clips:
        rows = exp.clips.get(c, {}).get("rows", [])
        used: set[int] = set()
        n = 0
        for r in evrecs:
            for j, row in enumerate(rows):
                if j not in used and row["event"] == r["event"] and args_equal(row["args"], r.get("args"), wild):
                    used.add(j)
                    n += 1
                    break
        if n > score:
            best, score = c, n
    return best


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    n = len(xs)
    return 0.0 if not n else (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0)


def _match_rows(rows: list[dict], evrecs: list[dict], fps: float, tol: float, wild: Counter):
    """Pair rows with recorded events by name and arguments in time order, then judge the times against the offset."""
    rows = sorted(rows, key=lambda r: (r["frame"], r["i"]))
    evrecs = sorted(evrecs, key=lambda r: (r["node_ms"], r["seq"]))
    used: set[int] = set()
    pair: list[int | None] = [None] * len(rows)
    for ri, row in enumerate(rows):
        for k, r in enumerate(evrecs):
            if k not in used and r["event"] == row["event"] and args_equal(row["args"], r.get("args"), wild):
                used.add(k)
                pair[ri] = k
                break
    ms = [row["frame"] * 1000.0 / fps for row in rows]
    offset = round(_median([evrecs[k]["node_ms"] - ms[ri] for ri, k in enumerate(pair) if k is not None]), 1)
    out = []
    for ri, row in enumerate(rows):
        res = None
        if pair[ri] is not None:
            raw = evrecs[pair[ri]]["node_ms"] - ms[ri]
            res = {"verdict": "seen" if abs(raw - offset) <= tol else "wrong_frame", "delta_ms": round(raw - offset, 1),
                   "raw_delta_ms": round(raw, 1), "seq": evrecs[pair[ri]]["seq"]}
        out.append({**{k: row[k] for k in ("i", "frame", "event", "args", "eternal")}, "time_ms": round(ms[ri], 1), "res": res})
    extra = [r for k, r in enumerate(evrecs) if k not in used]
    return out, extra, offset


def _stop_set(items: list[dict], cond: str) -> set[str]:
    s: set[str] = set()
    for it in items:
        if cond in it["start"]:
            s.update(it["stop"])
    return s


def compare(expected_, records: list[dict], tolerance_ms: float = 100, reach: float = REACH) -> dict:
    exp = _exp(expected_)
    fps = exp.fps or DEFAULT_FPS
    wild: Counter = Counter()
    recs = sorted(records, key=lambda r: r["seq"])
    horizon = max((r["t"] for r in recs), default=0)
    gs = groups(recs)
    fx_decls = {_dn(k): v for k, v in exp.fx.items()}
    notes = [
        "Records are assigned to a node by game time: one at or after the node's start belongs to that node even when "
        "it comes before the (one frame late) anim.node record.",
        "Event times are the record's t minus the node's start; a row's time is frame * 1000 / fps.",
        f"Frame rate: {exp.fps_source}.",
        "The last stay has no end_t; its end is taken as the last record's time, so rows after it are not_reached.",
        "An fx.start is stopped by an fx.stop whose condition is in the stop list of an item that start began, or by "
        "an fx.stop_all, for the same entity and decl; when the decl is unknown any stop of that entity and decl counts. "
        "The data holds no explicit pairing of start and stop conditions beyond the items' stopCondition lists.",
        "anim.event arguments carry enums as numbers; an md6def enum name equals a recorded number when the enum table "
        f"({'loaded, ' + str(len(enum_table())) + ' names' if enum_table() else 'absent'}) maps it to that number; "
        "B_TRUE/B_FALSE are 1/0.",
        "clip_offset_ms: the events of a clip run from when it starts blending in, while the anim.node start is when the "
        "node became current, so a stay is shifted by a constant; it is the median over the stay's paired rows (paired by "
        "event name and arguments in time order) of recorded node_ms minus expected ms, 0 when nothing pairs. A paired row "
        "is seen when |delta - offset| <= tolerance (delta_ms is relative to the offset, raw_delta_ms is not); not_reached "
        "and missing are judged on expected ms + offset against the stay. The summary's offset is the median over the "
        "clip's stays that paired at least one row.",
        "one_shot: an fx start whose items have no stop condition other than FX_NONE; it is never open_at_end or outlived_clip.",
        "An effect of an entity the target owns (a projectile) is judged against that entity: its items' distance is "
        "from where that entity's fx started, and it is counted fx_owned, never outlived_clip. A target's own start is "
        "judged by the event that started it: ae_startFXWithAutoStop must be stopped by the clip's exit "
        "(fx_autostop_late otherwise); a plain start stopped by a stop row of a later clip is fx_stopped_by_later_row "
        "(the data's own pairing across clips); only a start stopped after its clip by no clip row is fx_outlived_clip.",
        "A row within the tolerance of the stay's end, or lying before the stay's start by the clip offset (a node "
        "entered in phase with the node before it), is not_reached.",
        "A sound.start requires the immediate playing ID to judge its result. Older samples are unobserved.",
    ]
    if not exp.eternal_source:
        notes.append("No Eternal source: every row is tagged unknown.")

    fx_starts_all = [r for r in recs if r["kind"] == "fx.start"]
    fx_items_all = [r for r in recs if r["kind"] == "fx.item"]
    stops_all = [r for r in recs if r["kind"] in ("fx.stop", "fx.stop_all")]
    events_all = [r for r in recs if r["kind"] == "anim.event" and r.get("rel") == "self"]

    def ent_name(r):
        return (r.get("ent") or {}).get("name", "")

    gout = []
    for g in gs:
        at = (g.node or {}).get("at") or next((r.get("at") for r in g.records if r.get("at")), None)
        stay_ms = (g.end_t if g.end_t is not None else horizon) - g.start_t
        evrecs = []
        for r in g.records:
            if r["kind"] == "anim.event" and r.get("rel") == "self":
                evrecs.append({**r, "node_ms": r["t"] - g.start_t})
        entry = {"clip": g.clip, "start_t": g.start_t, "end_t": g.end_t, "stay_ms": stay_ms, "at": at,
                 "clip_offset_ms": 0.0, "paired": 0, "clip_chosen": None, "clip_candidates": [], "rows": [], "extra": [], "no_eternal_row": [],
                 "fx": [], "fx_without_event": [], "sounds": [], "sound_without_event": [], "projectiles": [], "other": {}}
        other: Counter = Counter()
        for r in g.records:
            if r["kind"] not in JUDGED:
                other[r["kind"]] += 1
            elif r["kind"] in ("fx.start", "fx.item", "fx.stop", "fx.stop_all") and r.get("rel") not in OWN:
                other[f"{r['kind']}[{r.get('rel')}]"] += 1
            elif r["kind"] in ("sound.start", "anim.event") and r.get("rel") != ("self"):
                other[f"{r['kind']}[{r.get('rel')}]"] += 1
            elif r["kind"] == "proj.launch" and r.get("rel") != "owned":
                other[f"{r['kind']}[{r.get('rel')}]"] += 1
        entry["other"] = dict(other)
        if g.clip is not None:
            cands = list(_web_nc(exp, g.node).get(g.clip, []))
            entry["clip_candidates"] = cands
            chosen = _choose_clip(exp, cands, evrecs, wild)
            entry["clip_chosen"] = chosen
            rows = exp.clips.get(chosen, {}).get("rows", []) if chosen else []
            rows = [r for r in rows if not r.get("disabled")]
            matched, extra, offset = _match_rows(rows, evrecs, fps, tolerance_ms, wild)
            entry["clip_offset_ms"] = offset
            entry["paired"] = sum(1 for m in matched if m["res"] is not None)
            for m in matched:
                res = m.pop("res")
                if res is None:
                    # a row the stay ended on (within the tolerance) was not reached: the node was left
                    # nor was a row that lies before the stay: a locomotion node entered in phase with the node before
                    # it starts its clip part way in (clip_offset_ms negative), and that row fired in the node before
                    at_ms = m["time_ms"] + offset
                    v = "not_reached" if at_ms > stay_ms - tolerance_ms or at_ms < tolerance_ms else "missing"
                    m["verdict"], m["delta_ms"], m["raw_delta_ms"] = v, None, None
                else:
                    m["verdict"], m["delta_ms"], m["raw_delta_ms"] = res["verdict"], res["delta_ms"], res["raw_delta_ms"]
                entry["rows"].append(m)
                if m["verdict"] == "seen" and m["eternal"] == "added":
                    entry["no_eternal_row"].append({k: m[k] for k in ("i", "frame", "event", "args")})
            entry["extra"] = [{"seq": r["seq"], "t": r["t"], "node_ms": r["node_ms"], "event": r["event"],
                               "args": r.get("args", [])} for r in extra]
        # effects
        for s in [r for r in g.records if r["kind"] == "fx.start" and r.get("rel") in OWN]:
            cond = _name_of_cond(s.get("cond"))
            decl = s.get("decl", "")
            known = _dn(decl) in fx_decls
            items = fx_decls.get(_dn(decl), [])
            exp_items = [it for it in items if cond in it["start"]]
            nxt = min((r["seq"] for r in fx_starts_all if r["seq"] > s["seq"] and ent_name(r) == ent_name(s)
                       and r.get("decl") == decl), default=None)
            got = [r for r in fx_items_all if r["seq"] > s["seq"] and (nxt is None or r["seq"] < nxt)
                   and ent_name(r) == ent_name(s) and r.get("decl") == decl
                   and (r["f"] == s["f"] or 0 <= r["t"] - s["t"] <= 20)]
            ivs = []
            have = {r.get("name") for r in got}
            for it in exp_items:
                if it["name"] not in have:
                    ivs.append({"name": it["name"], "verdict": "missing"})
            # the reference of an item's place: the target for its own effects; for an entity it owns (a projectile)
            # the place that entity's fx started (the projectile itself), never the target it left long ago
            ref = at if s.get("rel") == "self" else (s.get("origin") or at)
            for r in got:
                d = _dist(r.get("origin"), ref)
                v = "seen" if any(it["name"] == r.get("name") for it in exp_items) else ("extra" if known else "unchecked")
                iv = {"name": r.get("name"), "verdict": v, "origin": r.get("origin")}
                if d is not None and d > reach:
                    iv["far_from_owner"] = round(d, 1)
                ivs.append(iv)
            stopset = _stop_set(items, cond) if known else set()
            stop = None
            for r in stops_all:
                if r["seq"] > s["seq"] and ent_name(r) == ent_name(s) and r.get("decl") == decl:
                    if r["kind"] == "fx.stop_all" or not stopset or r.get("cond") in stopset:
                        stop = r
                        break
            one_shot = known and all(set(it["stop"]) <= {"FX_NONE"} for it in exp_items)
            rec = {"seq": s["seq"], "t": s["t"], "ent": ent_name(s), "rel": s.get("rel"), "decl": decl, "cond": cond,
                   "decl_known": known, "items": ivs, "one_shot": one_shot, "open_at_end": stop is None and not one_shot,
                   "stopped_t": stop["t"] if stop else None}
            fx_events = [e for e in events_all if ev.event_class(e["event"]) == "fx"
                         and (e["f"] == s["f"] or 0 <= s["t"] - e["t"] <= 50)]
            rec["started_by"] = fx_events[0]["event"] if fx_events else None
            late = (not one_shot and stop is not None and g.end_t is not None and stop["t"] > g.end_t + tolerance_ms)
            if s.get("rel") != "self":
                rec["owned"] = True                     # a projectile's effect lives with the projectile, not the clip
            elif late:
                # which clip row, if any, stopped it: a stop event of the target in the stop's frame
                by = next((e for e in events_all if "stop" in e["event"].lower() and ev.event_class(e["event"]) == "fx"
                           and (e["f"] == stop["f"] or 0 <= stop["t"] - e["t"] <= 50)), None)
                if rec["started_by"] and "autostop" in rec["started_by"].lower():
                    rec["autostop_late"] = stop["t"] - g.end_t
                elif by is not None:
                    node = next((x for x in gs if x.start_t <= by["t"] and (x.end_t is None or by["t"] < x.end_t)), None)
                    rec["stopped_by"] = {"event": by["event"], "clip": node.clip if node else None,
                                         "node_ms": by["t"] - node.start_t if node else None,
                                         "after_clip_ms": stop["t"] - g.end_t}
                else:
                    rec["outlived_clip"] = stop["t"] - g.end_t
            entry["fx"].append(rec)
            if not fx_events:
                entry["fx_without_event"].append({"seq": s["seq"], "t": s["t"], "decl": decl, "cond": cond, "rel": s.get("rel")})
        for s in [r for r in g.records if r["kind"] == "sound.start" and r.get("rel") == "self"]:
            verdict = "unobserved"
            if s.get("playing_source") == "post_result" and isinstance(s.get("playing"), int):
                verdict = "played" if s["playing"] else "refused"
            entry["sounds"].append({"seq": s["seq"], "t": s["t"], "decl": s.get("decl"), "verdict": verdict})
            if not [e for e in events_all if ev.event_class(e["event"]) == "sound"
                    and (e["f"] == s["f"] or 0 <= s["t"] - e["t"] <= 50)]:
                entry["sound_without_event"].append({"seq": s["seq"], "t": s["t"], "decl": s.get("decl")})
        for s in [r for r in g.records if r["kind"] == "proj.launch" and r.get("rel") == "owned"]:
            d = _dist(s.get("origin"), at)
            entry["projectiles"].append({"seq": s["seq"], "t": s["t"], "decl": s.get("decl"),
                                         "distance": round(d, 1) if d is not None else None})
        gout.append(entry)

    if wild:
        notes.append("Enum names absent from the enum table matched any number: " +
                     ", ".join(f"{k} x{v}" for k, v in sorted(wild.items())) + ".")

    def count(entry: dict) -> Counter:
        c: Counter = Counter()
        c["stays"] += 1
        for r in entry["rows"]:
            c["rows_" + r["verdict"]] += 1
        c["rows_extra"] += len(entry["extra"])
        for f in entry["fx"]:
            for i in f["items"]:
                if i["verdict"] in ("seen", "missing", "extra"):
                    c["fx_" + i["verdict"]] += 1
                if "far_from_owner" in i:
                    c["fx_far_from_owner"] += 1
            c["fx_open_at_end"] += bool(f["open_at_end"])
            c["fx_outlived_clip"] += "outlived_clip" in f
            c["fx_autostop_late"] += "autostop_late" in f
            c["fx_stopped_by_later_row"] += "stopped_by" in f
            c["fx_owned"] += bool(f.get("owned"))
            c["fx_one_shot"] += bool(f["one_shot"])
        c["fx_without_event"] += len(entry["fx_without_event"])
        for s in entry["sounds"]:
            c["sounds_" + s["verdict"]] += 1
        c["sound_without_event"] += len(entry["sound_without_event"])
        c["projectiles"] += len(entry["projectiles"])
        return c

    summary: dict[str, Counter] = {}
    offsets: dict[str, list[float]] = {}
    totals: Counter = Counter()
    for e in gout:
        c = count(e)
        name = e["clip_chosen"] or e["clip"] or "(before the first node)"
        summary.setdefault(name, Counter()).update(c)
        if e["paired"]:
            offsets.setdefault(name, []).append(e["clip_offset_ms"])
        totals.update(c)
    full = lambda c: {k: c.get(k, 0) for k in COUNT_KEYS}
    # Eternal's stop law: every fx action's end (the inspector's fx.begin / fx.end) against what Eternal's FX manager
    # does with that item type at a stop, at its natural end and inside its delay (doomforge.eternal.audit.stoplaw)
    law = stoplaw.judge(getattr(exp, "fx_law", None) or {}, recs, tolerance_ms, cond_name=_name_of_cond)
    return {"tolerance_ms": tolerance_ms, "reach": reach, "fps": fps, "fps_source": exp.fps_source,
            "records": len(recs), "notes": notes, "groups": gout, "stop_law": law,
            "summary": {k: {**full(v), "clip_offset_ms": round(_median(offsets.get(k, [])), 1)} for k, v in summary.items()}, "totals": full(totals)}


# ------------------------------------------------------------------ 5. render
def _short(x, n=70) -> str:
    s = json.dumps(x, default=str)
    return s if len(s) <= n else s[: n - 3] + "..."


def render(report: dict) -> str:
    o = [f"timeline: {report['records']} records, tolerance {report['tolerance_ms']} ms, reach {report['reach']}, "
         f"fps {report['fps']:g} ({report['fps_source']})", ""]
    hdr = ("clip", "stays", "seen", "wrong", "missing", "notreached", "extra", "fxseen", "fxmiss", "fxextra",
           "open", "outlived", "snd_ok", "snd_refused", "offset")
    keys = ("stays", "rows_seen", "rows_wrong_frame", "rows_missing", "rows_not_reached", "rows_extra", "fx_seen",
            "fx_missing", "fx_extra", "fx_open_at_end", "fx_outlived_clip", "sounds_played", "sounds_refused")
    o.append(" ".join(f"{h:>8}" if i else f"{h:<60}" for i, h in enumerate(hdr)))
    for clip, c in sorted(report["summary"].items()):
        o.append(f"{clip[-60:]:<60} " + " ".join(f"{c[k]:>8}" for k in keys) + f" {c.get('clip_offset_ms', 0):>8g}")
    t = report["totals"]
    o.append(f"{'TOTAL':<60} " + " ".join(f"{t[k]:>8}" for k in keys) + f" {'':>8}")
    o += ["", "Rows not seen:"]
    n = 0
    for g in report["groups"]:
        for r in g["rows"]:
            if r["verdict"] != "seen":
                n += 1
                d = "" if r["delta_ms"] is None else f" delta {r['delta_ms']:+g} ms (offset {g['clip_offset_ms']:g})"
                o.append(f"  {g['clip_chosen'] or g['clip']} t={g['start_t']} frame {r['frame']:g} {r['event']} "
                         f"{_short(r['args'])} {r['verdict']}{d}")
    if not n:
        o.append("  none")
    o += ["", "Extra recorded events:"]
    n = 0
    for g in report["groups"]:
        for r in g["extra"]:
            n += 1
            o.append(f"  {g['clip_chosen'] or g['clip']} t={g['start_t']} +{r['node_ms']} ms {r['event']} {_short(r['args'])} extra")
    if not n:
        o.append("  none")
    if report.get("stop_law"):
        o += [""] + stoplaw.render(report["stop_law"])
    o += ["", "Notes:"] + [f"  {x}" for x in report["notes"]]
    return "\n".join(o).encode("ascii", "replace").decode("ascii")


# ------------------------------------------------------------------ 6. CLI
def run_timeline(demon: str, mod_path, events_path, out_dir, tolerance_ms: float = 100, reach: float = REACH,
                 no_source: bool = False, source=None, mod=None, repo=None) -> dict:
    from mounts.doom_eternal.eternal.audit.core import REPO, Mod, Source
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    mod = mod or Mod(Path(mod_path))
    src = None
    if not no_source:
        try:
            src = source or Source(demon, repo or REPO)
        except Exception:
            src = None
    cfg = getattr(src, "recipe", None) if src is not None else None
    exp = expected(mod, src, cfg)
    records = json.loads(Path(events_path).read_text(encoding="utf8"))
    rep = compare(exp, records, tolerance_ms, reach)
    rep["demon"] = demon
    rep["eternal_source"] = src is not None
    rep["expected_counts"] = {"clips": len(exp.clips), "node_clips": len(exp.node_clips), "fx_decls": len(exp.fx)}
    (out / "timeline.json").write_text(json.dumps(rep, indent=1, default=str), encoding="utf8")
    (out / "timeline.md").write_text(f"# Timeline: {demon}\n\n```\n{render(rep)}\n```\n", encoding="utf8")
    return rep


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit timeline",
                                 description="What the entity inspector recorded against what the decls say.")
    ap.add_argument("demon")
    ap.add_argument("--mod", required=True)
    ap.add_argument("--events", required=True, help="the entity inspector's JSON recording")
    ap.add_argument("--out", type=output_arg, required=True)
    ap.add_argument("--tolerance-ms", type=float, default=100)
    ap.add_argument("--reach", type=float, default=REACH, help="units (default 15.24 m)")
    ap.add_argument("--no-source", action="store_true", help="skip the Eternal source: rows are tagged unknown")
    a = ap.parse_args(argv)
    rep = run_timeline(a.demon, a.mod, a.events, a.out, a.tolerance_ms, a.reach, a.no_source)
    print(f"wrote {Path(a.out) / 'timeline.json'} and {Path(a.out) / 'timeline.md'}")
    print("totals: " + ", ".join(f"{k}={v}" for k, v in rep["totals"].items()))
    print("stop law: " + ", ".join(f"{k}={v}" for k, v in (rep.get("stop_law") or {}).get("totals", {}).items() if v))
    return 0
