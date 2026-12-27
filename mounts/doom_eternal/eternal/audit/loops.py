"""``python -m doomforge.eternal.audit loops <demon> --mod <folder> [--recording <events.json> ...] [--out <file>]``

A demon's looping sounds: every event of its Eternal bank that holds an endless loop, what starts each in the emitted
mod, the stop that ends it, and a loop with no stop that lands flagged.  With inspector recordings: every start of a
loop, how it ended, and the ones that outlived the state that started them.

The law (``doomforge.eternal.rules.sound_loops``, read in both games): a loop started by an fx sound item ends with
the item's action in Eternal, and a new request of the item is ignored while the action lives.  DOOM 2016 stops the
sound by its handle at the action's own end, but (a) re-arms the action when the item is requested again and keeps
only the second sound's handle, so the first is never stopped, and (b) leaves a sound that is neither ``stopSound``
nor ``looping`` playing at a stop of everything and at the manager's teardown.  (a) is closed by Snapmap+'s
``fx_hard_stops`` (the request is ignored for a mod's decls), (b) by ``stopSound true`` in the emitted item.

Static verdicts per starter: ``ok`` (a stop lands however the action ends), ``self_stopping`` (the event carries its
own stop), ``engine_owned`` (a key whose sound the game ends with its entity), ``teardown_leaves_it`` (an fx item
without ``stopSound``), ``no_stop_route`` (a clip row or a key with no stop event named anywhere), ``unreferenced``
(carried in the bank, named by nothing).

Recording verdicts per start of a loop: ``ended_with_item`` (the fx action reached its end, where the game stops the
sound by its handle; with ``sound.end`` records: the emitter was freed within ``TOLERANCE_MS`` of it),
``orphaned_by_restart`` (the item was requested again before its action ended: the game overwrote the handle),
``outlives`` (``sound.end`` records exist and none came for it though its action ended or its entity went),
``open`` (the recording ended first), ``end_not_recorded`` (a loop no fx item started, in a recording made before
the inspector wrote ``sound.end``).
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from mounts.doom_eternal.eternal.audit.core import Mod, child, items, list_values, tree, unq
from mounts.doom_eternal.eternal.rules import sound_loops

TOLERANCE_MS = 150.0
DEFAULT_DURATION_S = 2.0
#: decl keys whose sound the game ends with the entity that plays it (2016's projectile stops its fly sound when
#: it is removed; inferred from the stock rockets, which name looping events there, and from the port's recordings)
ENGINE_OWNED_KEYS = {"flySound": "the projectile's fly sound ends with the projectile"}


def _val(node, key: str) -> str:
    c = child(node, key)
    return unq(c.value) if c is not None and not c.is_block else ""


def _bool(node, key: str) -> bool:
    return _val(node, key).lower() == "true"


def starters(mod, event: str) -> list[dict]:
    """Every place of the emitted mod that names the sound decl of ``event``."""

    ref = mod.ref(f"{event}_{mod.salt}").lower()
    out = []
    for type_ in mod.types():
        for name in mod.refs(type_):
            text = mod.text_of(type_, name)
            if text is None or ref not in text.lower():
                continue
            if type_ == "fx":
                for ev in items(child(tree(text), "edit", "editEvents")):
                    sp = child(ev, "soundParms")
                    if sp is None or _val(sp, "sound").lower() != ref:
                        continue
                    out.append({"kind": "fx item", "decl": f"fx/{name}", "item": _val(ev, "name") or ev.key,
                                "duration_s": float(_val(ev, "duration") or DEFAULT_DURATION_S),
                                "looping": _bool(ev, "looping"), "stopSound": _bool(sp, "stopSound"),
                                "stop_list": list_values(child(ev, "stopCondition"))})
                continue
            for m in re.finditer(r"(\w+)\s*=?\s*\"" + re.escape(ref) + "\"", text, re.I):
                key = m.group(1)
                kind = "clip row" if type_ in ("md6def", "animweb") else "key"
                out.append({"kind": kind, "decl": f"{type_}/{name}", "key": key})
    return out


def judge_static(loops, where: list[dict], named_stops: bool) -> list[dict]:
    rows = []
    if not where:
        return [{"kind": "none", "verdict": "unreferenced", "why": "carried in the bank, named by nothing in the mod"}]
    for s in where:
        row = dict(s)
        if sound_loops.self_stopping(loops):
            row.update(verdict="self_stopping", why="the event carries the stop of its own loop")
        elif s["kind"] == "fx item":
            if s["stopSound"] or s["looping"]:
                row.update(verdict="ok", why="the item's end, a stop of everything and the teardown stop its handle; "
                                             "a second request while it plays is ignored under fx_hard_stops")
            else:
                row.update(verdict="teardown_leaves_it",
                           why="2016 leaves a sound item that is neither stopSound nor looping playing at a stop of "
                               "everything and at the manager's teardown")
        elif s.get("key") in ENGINE_OWNED_KEYS:
            row.update(verdict="engine_owned", why=ENGINE_OWNED_KEYS[s["key"]])
        elif named_stops:
            row.update(verdict="ok", why="a stop event of the loop is named in the mod: " + ", ".join(loops.stop_events))
        else:
            row.update(verdict="no_stop_route", why="nothing in the mod names a stop of this loop")
        rows.append(row)
    return rows


def static(demon: str, mod) -> dict:
    """The static half: loops of the demon's bank against the emitted mod."""

    from mounts.sdk.core import paths as P

    inv = json.loads((P.sources(demon) / "inventory.json").read_text(encoding="utf-8"))
    table = mod.root.parent / f"{mod.root.name}.emit.json"
    extra = []
    for type_ in mod.types():
        if type_ == "sound":
            extra = [n.rsplit("/", 1)[-1][len(mod.salt) + 1:] for n in mod.refs(type_)]
    found = sound_loops.scan_inventory(inv, extra)
    out = {"demon": demon, "mod": str(mod.root), "emit_report": str(table) if table.is_file() else None, "loops": []}
    for event in sorted(found):
        loops = found[event]
        where = starters(mod, event)
        named = any(starters(mod, s.casefold()) for s in loops.stop_events if s.casefold() != event)
        out["loops"].append({"event": event, "objects": [lp.object_id for lp in loops.loops],
                             "eternal_stop_events": loops.stop_events,
                             "starters": judge_static(loops, where, named)})
    out["counts"] = dict(Counter(r["verdict"] for lp in out["loops"] for r in lp["starters"]))
    return out


# ------------------------------------------------------------------ recordings
def _event_of(decl: str) -> str:
    """``mods/<salt>/<salt>_<event>`` -> ``<event>`` (casefolded)."""

    last = decl.rsplit("/", 1)[-1]
    parts = decl.split("/")
    if len(parts) >= 3 and parts[0] == "mods" and last.startswith(parts[1] + "_"):
        last = last[len(parts[1]) + 1:]
    return last.casefold()


def judge_recording(records: list[dict], loop_events: set[str]) -> dict:
    """Every start of a loop in one inspector recording and how it ended."""

    has_ends = any(r.get("kind") == "sound.end" for r in records)
    last_t = records[-1].get("t", 0) if records else 0
    ends = {r["handle"]: r for r in records if r.get("kind") == "sound.end" and r.get("handle")}
    runs, current, pending = [], {}, {}
    for r in records:
        kind = r.get("kind")
        if kind == "fx.item" and r.get("type") == "FX_SOUND":
            # the request of a sound item; its sound starts at once or after the item's delay
            pending[r.get("decl")] = ((r.get("ent") or {}).get("name"), r.get("decl"), r.get("item"), r.get("name"))
        elif kind == "sound.start" and _event_of(r.get("decl", "")) in loop_events:
            run = {"t": r["t"], "decl": r["decl"], "playing": r.get("playing"), "handle": r.get("handle"),
                   "for": r.get("for"), "verdict": None}
            key = pending.pop(r.get("for"), None)
            if key is not None:
                run["item"] = key[3]
                prev = current.get(key[:3])
                if prev is not None and prev["verdict"] is None:
                    # the item's sound started again before its action ended: the game kept only the new handle
                    prev["verdict"] = "orphaned_by_restart"
                    prev["restart_after_ms"] = r["t"] - prev["t"]
                current[key[:3]] = run
            runs.append(run)
        elif kind == "fx.end" and r.get("type") == "FX_SOUND":
            key = ((r.get("ent") or {}).get("name"), r.get("decl"), r.get("item"))
            run = current.pop(key, None)
            if run is not None and run["verdict"] is None:
                run["item_end_ms"] = r["t"] - run["t"]
                run["removed"] = bool(r.get("removed"))
                if not has_ends:
                    run["verdict"] = "ended_with_item"
    for run in runs:
        end = ends.get(run.get("handle")) if run.get("handle") else None
        if end is not None:
            run["sound_end_ms"] = end["t"] - run["t"]
            run["live_at_end"] = end.get("live")
            if run["verdict"] == "orphaned_by_restart":
                # freed after all; late when it outlived the restart by more than the item's own duration
                late = run["sound_end_ms"] > 1000 * DEFAULT_DURATION_S + TOLERANCE_MS
                run["verdict"] = "outlives" if late else "ended_with_item"
            elif "item_end_ms" in run and abs(run["sound_end_ms"] - run["item_end_ms"]) > TOLERANCE_MS:
                run["verdict"] = "outlives" if run["sound_end_ms"] > run["item_end_ms"] else "ended_with_item"
            else:
                run["verdict"] = "ended_with_item"
        elif run["verdict"] is None:
            if has_ends and ("item_end_ms" in run or last_t - run["t"] > 1000 * DEFAULT_DURATION_S + TOLERANCE_MS):
                run["verdict"] = "outlives"
            elif not has_ends and "item" not in run:
                run["verdict"] = "end_not_recorded"       # no fx action to read its end from, and no sound.end records
            else:
                run["verdict"] = "open"
    by_event: dict[str, Counter] = {}
    for run in runs:
        by_event.setdefault(_event_of(run["decl"]), Counter())[run["verdict"]] += 1
    return {"sound_end_records": has_ends, "starts": len(runs),
            "counts": dict(Counter(r["verdict"] for r in runs)),
            "by_event": {e: dict(c) for e, c in by_event.items()}, "runs": runs}


def recording_files(paths) -> list[Path]:
    out = []
    for p in map(Path, paths):
        out += sorted(p.rglob("*-events.json")) if p.is_dir() else [p]
    return out


def render(doc: dict) -> str:
    lines = [f"loops of {doc['demon']} in {doc['mod']}", ""]
    for lp in doc["loops"]:
        lines.append(f"{lp['event']}  (Eternal's stops: {', '.join(lp['eternal_stop_events']) or 'none'})")
        for s in lp["starters"]:
            what = s.get("item") or s.get("key") or ""
            lines.append(f"   {s['verdict']:<18} {s.get('kind', ''):<8} {s.get('decl', '')} {what}  -- {s['why']}")
    lines += ["", "static: " + ", ".join(f"{k} {v}" for k, v in sorted(doc["counts"].items()))]
    for rec in doc.get("recordings", []):
        counts = ", ".join(f"{k} {v}" for k, v in sorted(rec["counts"].items())) or "no loop started"
        lines.append(f"{rec['file']}: {rec['starts']} loop starts: {counts}"
                     + ("" if rec["sound_end_records"] else "  (no sound.end records: ends by the fx action only)"))
        for run in rec["runs"]:
            if run["verdict"] in ("orphaned_by_restart", "outlives"):
                lines.append(f"      t {run['t']} {run['verdict']} {run.get('item', '')} "
                             f"{'restart +%d ms' % run['restart_after_ms'] if 'restart_after_ms' in run else ''}")
    if doc.get("recordings"):
        total = Counter()
        for rec in doc["recordings"]:
            total.update(rec["counts"])
        lines.append("recordings: " + ", ".join(f"{k} {v}" for k, v in sorted(total.items())))
        events: dict[str, Counter] = {}
        for rec in doc["recordings"]:
            for event, counts in rec["by_event"].items():
                events.setdefault(event, Counter()).update(counts)
        for event in sorted(events):
            lines.append(f"   {event}: " + ", ".join(f"{k} {v}" for k, v in sorted(events[event].items())))
    return "\n".join(lines)


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit loops", description=__doc__.split("\n\n")[1])
    ap.add_argument("demon")
    ap.add_argument("--mod", required=True, help="the emitted mod folder (mod.json and its folders; an old engine-layout folder with assets/ is read too)")
    ap.add_argument("--recording", action="append", default=[], help="an inspector events file, or a folder of them")
    ap.add_argument("--out", type=output_arg, default=None, help="write the JSON document here")
    a = ap.parse_args(argv)
    doc = static(a.demon, Mod(Path(a.mod)))
    loop_events = {lp["event"] for lp in doc["loops"]}
    doc["recordings"] = []
    for path in recording_files(a.recording):
        try:
            records = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(records, list) and records:
            doc["recordings"].append({"file": str(path), **judge_recording(records, loop_events)})
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print(render(doc))
    bad = sum(v for k, v in doc["counts"].items() if k in ("teardown_leaves_it", "no_stop_route"))
    return 1 if bad else 0
