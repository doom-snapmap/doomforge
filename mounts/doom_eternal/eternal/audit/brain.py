"""Brain comparator: what a ported demon's state machine did in the running game against its Eternal graph.

The recording is the entity inspector's JSON list with the brain section's records (brain.link, brain.enter,
brain.eval, brain.attack, brain.inputs). The graph is the demon's converted combat FSM (the generated Lua module of
its mod), read through ``doomforge/eternal/lua/graph_json.lua``.

    python -m doomforge.eternal.audit brain --lib <mod>/scripts/lib --graph <demon>combat \
        --events <recording.json> [...] [--out <dir>]

Three checks:

* census: every state of the graph with the times it was entered; a state never entered is either statically
  unreachable in the source data (the state or every link into it is switched off: the reason is printed) or is
  listed as OPEN with the gates of the enabled links that lead to it.
* gates: every link taken into a state whose own conditions, or whose link, name a range (and angle) to the enemy
  is set against the inputs the brain recorded within 300 ms of the link: a link taken outside its range is a
  violation (tolerance 80 units and 15 degrees: the demon and the player move between the sample and the link).
* mix: per range band of the inputs (edges from the graph's own ranges) the share of time in each state of the
  FSM named by --level (default: the first child FSM of the root's states), and the attack states entered there.
"""
from __future__ import annotations

import argparse
import bisect
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from mounts.sdk.doom2016.units import UNITS_PER_METRE

HERE = Path(__file__).resolve().parent
LUA_DIR = HERE.parent / "lua"
RANGE_TOL, ANGLE_TOL, INPUT_AGE_MS = 80.0, 15.0, 300
RANGE_CLASSES = ("Shared_EnemyInRangeAndAngle", "idAICondition_Shared_EnemyInRangeAndAngle")
OWN = ("self",)


def lua_exe():
    import os
    import shutil
    from mounts.sdk.core import paths as P

    cand = [os.environ.get("DOOMFORGE_LUA"), str(P.lua_host()),
            shutil.which("lua5.4"), shutil.which("lua54"), shutil.which("lua")]
    return next((c for c in cand if c and Path(c).is_file()), None)


def load_graph(lib: Path, module: str) -> dict:
    exe = lua_exe()
    if not exe:
        raise RuntimeError("no Lua 5.4 interpreter (DOOMFORGE_LUA, or .local/doomforge/tools/lua/lua54.exe: doomforge/tools/luahost/build.ps1)")
    from mounts.sdk.local_paths import lua_env

    r = subprocess.run([exe, str(LUA_DIR / "graph_json.lua"), str(lib), module], capture_output=True, text=True, timeout=120,
                       env=lua_env())
    if r.returncode:
        raise RuntimeError("graph_json.lua failed: " + r.stderr[-400:])
    return json.loads(r.stdout)


def load_events(paths, rels=OWN) -> list:
    out = []
    for p in paths:
        out.extend(e for e in json.load(open(p)) if e.get("t", 0) > 0 and e.get("kind", "").startswith("brain.")
                   and e.get("rel") in rels)
    out.sort(key=lambda e: (e["t"], e.get("seq", 0)))
    return out


def census(graph: dict, events: list) -> dict:
    """{entered: {fsm/state: n}, unreachable: {fsm/state: why}, open: {fsm/state: [gates of the links into it]}}."""
    entered = Counter()
    for e in events:
        if e["kind"] == "brain.link":
            entered["%s/%s" % (e.get("fsm"), e.get("to"))] += 1
        elif e["kind"] == "brain.enter":
            entered["%s/%s" % (e.get("fsm"), e.get("state"))] += 1
    into = defaultdict(list)
    for fname, f in graph["fsms"].items():
        for sname, s in f["states"].items():
            for l in s["links"]:
                if not l["disabled"]:
                    gates = [("!" if c["invert"] else "") + c["class"].replace("idAICondition_", "") for c in l["conds"]]
                    into["%s/%s" % (fname, l["to"])].append("%s -> %s%s%s" % (
                        sname, l["class"], (" == " + l["code"].replace("TRANSCODE_", "")) if l["code"] else "",
                        (" if " + " & ".join(gates)) if gates else ""))
    unreachable, open_ = {}, {}
    for fname, f in graph["fsms"].items():
        for sname, s in f["states"].items():
            key = "%s/%s" % (fname, sname)
            if entered[key]:
                continue
            if s["reach"]:
                unreachable[key] = s["reach"]
            else:
                open_[key] = into.get(key) or ["the default state of its FSM"]
    total = sum(len(f["states"]) for f in graph["fsms"].values())
    return {"states": total, "entered": dict(entered), "unreachable": unreachable, "open": open_}


def _inputs_at(inputs, times, t):
    i = bisect.bisect_right(times, t)
    best = None
    for k in (i - 1, i):
        if 0 <= k < len(inputs) and abs(inputs[k]["t"] - t) <= INPUT_AGE_MS:
            if best is None or abs(inputs[k]["t"] - t) < abs(best["t"] - t):
                best = inputs[k]
    return best


def _range_gates(graph, fsm, frm, to, cls):
    """The range conditions that had to hold for the link frm -> to (the link's own class and conditions, and the
    entered state's requirements): [(what, min, max, max angle, use 2D)]."""
    out = []
    f = graph["fsms"].get(fsm) or {}
    s = (f.get("states") or {}).get(frm)
    for l in (s or {}).get("links", []):
        if l["to"] != to or l["disabled"] or l["class"] != cls:
            continue
        if l["class"] in RANGE_CLASSES and l.get("range") and l.get("code") in ("TRANSCODE_YES", False, None):
            out.append(("link", l["range"][0], l["range"][1], l.get("maxAngle"), False))
        for c in l["conds"]:
            if c["class"] in RANGE_CLASSES and c.get("range") and not c["invert"]:
                out.append(("link condition", c["range"][0], c["range"][1], c.get("maxAngle"), c.get("use2D")))
        break
    t = (f.get("states") or {}).get(to) or {}
    for c in t.get("need", []):
        if c["class"] in RANGE_CLASSES and c.get("range") and not c["invert"]:
            out.append(("state requirement", c["range"][0], c["range"][1], c.get("maxAngle"), c.get("use2D")))
    return out


def gates(graph: dict, events: list) -> dict:
    inputs = [e for e in events if e["kind"] == "brain.inputs" and e.get("range") is not None]
    times = [e["t"] for e in inputs]
    checked, violations, unsampled = Counter(), [], 0
    for e in events:
        if e["kind"] != "brain.link":
            continue
        gs = _range_gates(graph, e.get("fsm"), e.get("from"), e.get("to"), e.get("cls"))
        if not gs:
            continue
        inp = _inputs_at(inputs, times, e["t"])
        if inp is None:
            unsampled += 1
            continue
        key = "%s: %s > %s" % (e.get("fsm"), e.get("from"), e.get("to"))
        checked[key] += 1
        for what, lo, hi, ang, use2d in gs:
            d = inp.get("range2d") if use2d and inp.get("range2d") is not None else inp["range"]
            bad = None
            if lo and d < lo - RANGE_TOL:
                bad = "range %.0f under %.0f" % (d, lo)
            elif hi and d > hi + RANGE_TOL:
                bad = "range %.0f over %.0f" % (d, hi)
            elif ang and inp.get("angle") is not None and abs(inp["angle"]) > ang + ANGLE_TOL:
                bad = "angle %.0f over %.0f" % (abs(inp["angle"]), ang)
            if bad:
                violations.append({"t": e["t"], "link": key, "gate": what, "why": bad, "input_age_ms": e["t"] - inp["t"]})
    return {"checked": dict(checked), "violations": violations, "unsampled": unsampled}


def band_edges(graph: dict) -> list:
    edges = set()
    for f in graph["fsms"].values():
        for s in f["states"].values():
            for c in s["need"]:
                for v in (c.get("range") or []):
                    if v:
                        edges.add(round(float(v), 1))
            for l in s["links"]:
                for v in (l.get("range") or []):
                    if v:
                        edges.add(round(float(v), 1))
                for c in l["conds"]:
                    for v in (c.get("range") or []):
                        if v:
                            edges.add(round(float(v), 1))
    return sorted(edges)


def mix(graph: dict, events: list, level: str, extra_edges=()) -> list:
    """Per range band: seconds of inputs samples (0.25 s each) per state of the FSM `level`, and entries."""
    edges = sorted(set(band_edges(graph)) | set(extra_edges))
    cur = None
    rows = defaultdict(lambda: {"s": Counter(), "entries": Counter(), "samples": 0})

    def band(d):
        i = bisect.bisect_right(edges, d)
        return (edges[i - 1] if i else 0.0, edges[i] if i < len(edges) else None)
    last_range = None
    for e in events:
        if e["kind"] in ("brain.link", "brain.enter") and e.get("fsm") == level:
            cur = e.get("to") or e.get("state")
            if last_range is not None:
                rows[band(last_range)]["entries"][cur] += 1
        elif e["kind"] == "brain.inputs" and e.get("range") is not None:
            last_range = e["range"]
            r = rows[band(last_range)]
            r["samples"] += 1
            if cur:
                r["s"][cur] += 0.25
    return [{"band": list(b), "seconds": r["samples"] * 0.25, "time": dict(r["s"].most_common()),
             "entries": dict(r["entries"].most_common())} for b, r in sorted(rows.items(), key=lambda kv: kv[0][0])]


def default_level(graph: dict) -> str:
    root = graph["fsms"][graph["root"]]
    for s in root["states"].values():
        if s["child"]:
            return s["child"]
    return graph["root"]


def report(graph: dict, events: list, level=None, extra_edges=()) -> dict:
    level = level or default_level(graph)
    return {"census": census(graph, events), "gates": gates(graph, events), "level": level,
            "mix": mix(graph, events, level, extra_edges)}


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit brain")
    ap.add_argument("--lib", type=Path, required=True, help="the mod's scripts/lib folder (the generated graph module)")
    ap.add_argument("--graph", required=True, help="the graph module's name (the brain spec's graph)")
    ap.add_argument("--events", type=Path, nargs="+", required=True)
    ap.add_argument("--level", help="the FSM whose states are the attack choice (default: the root's first child FSM)")
    ap.add_argument("--others", action="store_true", help="also count another demon's notes (a recording armed on the player)")
    ap.add_argument("--edges", default="", help="more band edges in units, comma separated (ranges the graph does not "
                    "name itself: the attack graph's melee reach, the positioning decl's min and max distance)")
    ap.add_argument("--edges-m", default="", help="more band edges in Eternal metres, comma separated (converted "
                    "by doomforge.doom2016.units: compare a band with Eternal's data directly)")
    ap.add_argument("--out", type=output_arg)
    a = ap.parse_args(argv)
    graph = load_graph(a.lib, a.graph)
    events = load_events(a.events, rels=("self", "other") if a.others else OWN)
    extra = [float(x) for x in a.edges.split(",") if x.strip()]
    extra += [round(float(x) * UNITS_PER_METRE, 1) for x in a.edges_m.split(",") if x.strip()]
    rep = report(graph, events, a.level, extra)
    c, g = rep["census"], rep["gates"]
    n_in = sum(1 for k in c["entered"] if c["entered"][k])
    print("states %d: entered %d, unreachable in the source data %d, OPEN (reachable, not entered) %d" % (
        c["states"], n_in, len(c["unreachable"]), len(c["open"])))
    for k, why in sorted(c["open"].items()):
        print("  OPEN %-44s <- %s" % (k, "; ".join(why)[:150]))
    print("gates: %d links with a range gate checked, %d violations, %d without an inputs sample within %d ms" % (
        sum(g["checked"].values()), len(g["violations"]), g["unsampled"], INPUT_AGE_MS))
    for v in g["violations"][:20]:
        print("  VIOLATION at %d ms %s (%s): %s" % (v["t"], v["link"], v["gate"], v["why"]))
    print("mix by range band (states of %s; seconds of 0.25 s samples, entries):" % rep["level"])
    for r in rep["mix"]:
        if r["seconds"] < 1:
            continue
        hi = "%.0f" % r["band"][1] if r["band"][1] else "more"
        him = "%.1f" % (r["band"][1] / UNITS_PER_METRE) if r["band"][1] else "more"
        print("  %5.0f..%-5s (%4.1f..%-4s m) %6.1f s  %s | entered %s" % (r["band"][0], hi, r["band"][0] / UNITS_PER_METRE,
              him, r["seconds"],
              ", ".join("%s %.0f%%" % (k, 100 * v / max(r["seconds"], 0.25)) for k, v in list(r["time"].items())[:6]),
              ", ".join("%s %d" % kv for kv in list(r["entries"].items())[:8])))
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "brain-audit.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
