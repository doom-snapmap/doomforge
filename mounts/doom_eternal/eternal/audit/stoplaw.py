"""Eternal's fx stop law, and every recorded fx action judged by it.

The law (DOOM Eternal 25216728: the single stop FUN_1404D9B60 with its type switch at 0x1404D9CAC, the update
FUN_1404DB440, the fade FUN_1404CD660, the CPU particle writer FUN_141956FC0; R-M15R sections 1, 4 and 5).  An
action is requested at R, starts at R + delay and, when it does not loop, reaches its natural end at R + delay +
duration.  A stop of a condition in its stop list (the `ae_stopFX` row and the auto-stop both post the same
non-immediate stop) reaches it at S:

* FX_MODEL, FX_RENDERPARM, FX_BLUR_GAUSSIAN, the screen overlay kinds and a screen particle end at
  S, at once.  Their fadeOutTime acts only in the last part of their own duration.
* any other type with a fadeOutTime fades from S: it ends at S + fadeOutTime, or at its natural end when the stop
  came inside its own last fadeOutTime, or at a second stop if one comes first; without a fadeOutTime it ends at S.
* an action stopped inside its delay (S before R + delay) is not cancelled when it has a fadeOutTime: it is started
  at R + delay with a fade factor below zero.  A CPU particle then writes no vertices: on screen it never begins.
  (Without a fadeOutTime, and for the first group, it is ended at S.)
* an entity that is removed takes its effects with it in both games; that is no stop (verdict `owner_gone`).
* at its natural end a model is hidden at once; the other types linger a further fadeOutTime with a factor from 0
  down to -1, which draws nothing: on screen they end at the natural end.

`eternal_life` gives what Eternal shows of one action (when it begins and ends on screen); `judge` compares the
entity inspector's fx.item / fx.begin / fx.end / fx.stop records of every action with it.  The records carry the
2016 item's own numbers (the emitted decl's seconds), so the law is applied to the data the port runs.
"""

from __future__ import annotations

from collections import Counter

#: the types Eternal's stop sends straight to the end (its index bytes at 0x1404DA838), by the names both games use
ENDS_AT_STOP = frozenset({"FX_MODEL", "FX_RENDERPARM", "FX_BLUR_GAUSSIAN", "FX_SCREEN_OVERLAY"})
DEFAULT_DURATION_S = 2.0          # the item constructor's 2000 ms (Eternal 0x141916D0F; 2016 reads 2.0 live)
#: 2016 keeps a ribbon's action for as long as its trail decays, at least 500 ms after its end (the single stop's
#: case FX_RIBBON, VK 0x1416EEEF0); Eternal ends the action and leaves the trail to its ribbon manager ("deferred").
#: The trail on screen is the ribbon decl's own in both, so an action that outlives its end by this is no fault.
RIBBON_DECAY_MS = 500.0
VERDICTS = ("end_ok", "end_late", "end_early", "began_after_stop", "never_began", "never_ended", "owner_gone", "not_ended_yet",
            "unjudged")


def _f(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _true(v) -> bool:
    return str(v).strip().lower() in ("true", "1")


def item_law(it: dict) -> dict:
    """The numbers of one emitted fx item the law needs, in ms (`it` is doomforge.eternal.audit.fx.fx_items' row)."""

    f = it.get("flat", {})
    dmin = _f(f.get("delay.x", f.get("delayMin")))
    dmax = max(dmin, _f(f.get("delay.y", f.get("delayMax")), dmin))
    return {"name": it.get("name"), "type": it.get("type"), "stop": list(it.get("stop", [])),
            "delay_ms": [dmin * 1000.0, dmax * 1000.0],
            "duration_ms": _f(f.get("duration"), DEFAULT_DURATION_S) * 1000.0,
            "fade_out_ms": _f(f.get("fadeOutTime")) * 1000.0, "fade_in_ms": _f(f.get("fadeInTime")) * 1000.0,
            "looping": _true(f.get("looping")), "restart": _true(f.get("restart")),
            "screen": _true(f.get("particleParms.isScreenPrt"))}


def ends_at_stop(law: dict) -> bool:
    return law["type"] in ENDS_AT_STOP or (law["type"] == "FX_PARTICLE" and law["screen"])


def eternal_life(law: dict, stops_ms: list[float], delay_ms: float | None = None) -> dict:
    """What Eternal shows of one action: {"begin": ms after the request or None (never on screen), "end": ms after
    the request or None (runs on: a looping action nobody stopped), "why"}.  `stops_ms`: the stops that reach it,
    ms after the request, in order.  `delay_ms`: the delay drawn (default: the item's least)."""

    delay = law["delay_ms"][0] if delay_ms is None else delay_ms
    natural = None if (law["looping"] or law["restart"]) else delay + law["duration_ms"]
    stops = sorted(s for s in stops_ms if s >= 0 and (natural is None or s < natural))
    if not stops:
        if natural is None:
            return {"begin": delay, "end": None, "why": "loops until a stop"}
        return {"begin": delay, "end": natural, "why": "its own duration"}
    s = stops[0]
    if ends_at_stop(law):
        return {"begin": delay if s > delay else None, "end": s, "why": "a stop ends this type at once"}
    if s < delay:
        if law["fade_out_ms"] > 0:
            return {"begin": None, "end": s,
                    "why": "stopped inside its delay: started later with a fade below zero, which draws nothing"}
        return {"begin": None, "end": s, "why": "stopped inside its delay with no fade time: ended"}
    if law["fade_out_ms"] <= 0:
        return {"begin": delay, "end": s, "why": "stopped with no fade time"}
    end = s + law["fade_out_ms"]
    why = "fades from the stop"
    if natural is not None and s >= natural - law["fade_out_ms"]:
        end, why = natural, "stopped inside its own last fade: its natural end"
    if len(stops) > 1 and stops[1] < end:
        end, why = stops[1], "a second stop ends a fading action at once"
    return {"begin": delay, "end": end, "why": why}


def _dn(s) -> str:
    return (s or "").lower().replace("\\", "/")


#: the types whose start the inspector's fx section sees (the started bit, or the light, model or particle held)
BEGIN_SEEN = frozenset({"FX_LIGHT", "FX_PARTICLE", "FX_MODEL", "FX_SOUND", "FX_DECAL", "FX_RIBBON"})


def laws(fx_items_by_decl: dict) -> dict:
    """{fx decl: [item_law]} from {fx decl: [doomforge.eternal.audit.fx.fx_items rows]}."""

    return {decl: [item_law(it) for it in items] for decl, items in fx_items_by_decl.items()}


def judge(laws_by_decl: dict, records: list[dict], tolerance_ms: float = 100.0, cond_name=str) -> dict:
    """Every action of the recording (one fx.item request with its fx.begin, fx.end and the fx.stop records that
    reach it) against Eternal's law.

    laws_by_decl: {fx decl name: [item_law]} of the emitted mod (`laws`).  Returns {"actions":
    [...], "totals": {verdict: n}, "by_item": {decl item: {verdict: n, "late_ms": [...]}}}.  A recording without
    fx.end records (an inspector older than them) gives every action `unjudged`."""

    laws = {_dn(decl): items for decl, items in laws_by_decl.items()}
    recs = sorted((r for r in records if r.get("kind", "").startswith("fx.")), key=lambda r: r["seq"])
    has_ends = any(r["kind"] == "fx.end" for r in recs)
    horizon = max((r["t"] for r in records if r.get("t")), default=0)

    def ent(r):
        return (r.get("ent") or {}).get("name")

    last_seen: dict = {}                       # entity -> the time of its last record of any kind
    for q in records:
        n = (q.get("ent") or {}).get("name")
        if n and q.get("t"):
            last_seen[n] = max(last_seen.get(n, 0), q["t"])
    actions = []
    reqs = [r for r in recs if r["kind"] == "fx.item" and r.get("t")]
    for i, r in enumerate(reqs):
        items = laws.get(_dn(r.get("decl")))
        idx = r.get("item")
        if items is None or idx is None or not 0 <= idx < len(items):
            continue
        law = items[idx]
        key = (ent(r), r.get("decl"), idx)
        # the next request of the same action bounds this one's records
        nxt = next((q for q in reqs[i + 1:] if (ent(q), q.get("decl"), q.get("item")) == key), None)
        hi = nxt["seq"] if nxt is not None else None
        mine = [q for q in recs if q["seq"] > r["seq"] and (hi is None or q["seq"] < hi) and ent(q) == key[0]
                and q.get("decl") == key[1]]
        begin = next((q for q in mine if q["kind"] == "fx.begin" and q.get("item") == idx), None)
        end = next((q for q in mine if q["kind"] == "fx.end" and q.get("item") == idx), None)
        stops = [q["t"] - r["t"] for q in mine if q["kind"] == "fx.stop_all"
                 or (q["kind"] == "fx.stop" and cond_name(q.get("cond")) in law["stop"])]
        if end is not None:
            stops = [s for s in stops if s <= end["t"] - r["t"] + 5]
        measured_begin = begin["t"] - r["t"] if begin is not None else None
        delay = None
        if measured_begin is not None and law["delay_ms"][0] - 60 <= measured_begin <= law["delay_ms"][1] + 60:
            delay = min(max(measured_begin, law["delay_ms"][0]), law["delay_ms"][1])
        want = eternal_life(law, stops, delay)
        row = {"seq": r["seq"], "t": r["t"], "ent": key[0], "decl": r.get("decl"), "item": idx, "name": law["name"],
               "type": law["type"], "stops_ms": [round(s) for s in stops], "eternal": want,
               "begin_ms": measured_begin, "end_ms": end["t"] - r["t"] if end is not None else None}
        if not has_ends:
            row["verdict"] = "unjudged"
        elif end is None:
            if want["end"] is None or r["t"] + want["end"] + tolerance_ms > (nxt["t"] if nxt is not None else horizon):
                row["verdict"] = "not_ended_yet"
            elif nxt is None and last_seen.get(key[0], 0) < r["t"] + want["end"] + tolerance_ms:
                # no record of this entity after Eternal's end: it left the recording (an effect entity removed, a
                # projectile gone) and its effects went with it; a dead slot is one whose owner is still there
                row["verdict"] = "owner_gone"
            else:
                row["verdict"] = "never_ended"
                row["late_ms"] = round((nxt["t"] if nxt is not None else horizon) - r["t"] - want["end"])
        elif end.get("removed"):
            row["verdict"] = "owner_gone"               # the fx section saw the manager freed or rebound
        elif want["begin"] is None and begin is not None and begin["t"] <= end["t"]:
            row["verdict"] = "began_after_stop"
        elif want["end"] is None:
            row["verdict"] = "end_early"
            row["early_ms"] = None
        else:
            d = row["end_ms"] - want["end"]
            row["delta_ms"] = round(d)
            if law["type"] == "FX_RIBBON" and 0 < d <= RIBBON_DECAY_MS + tolerance_ms:
                row["verdict"], row["ribbon_decay_ms"] = "end_ok", round(d)
            elif d > tolerance_ms:
                row["verdict"], row["late_ms"] = "end_late", round(d)
            elif d < -tolerance_ms:
                row["verdict"], row["early_ms"] = "end_early", round(-d)
            else:
                row["verdict"] = "end_ok"
        if (row["verdict"] == "end_ok" and want["begin"] is not None and begin is None and law["type"] in BEGIN_SEEN
                and any(q["kind"] == "fx.begin" for q in recs)):
            row["verdict"] = "never_began"
        actions.append(row)
    totals: Counter = Counter(a["verdict"] for a in actions)
    by_item: dict[str, dict] = {}
    for a in actions:
        b = by_item.setdefault(f"{a['decl']} {a['name']} ({a['type']})", {"n": 0, "late_ms": [], "early_ms": []})
        b["n"] += 1
        b[a["verdict"]] = b.get(a["verdict"], 0) + 1
        if a.get("late_ms") is not None:
            b["late_ms"].append(a["late_ms"])
        if a.get("early_ms") is not None:
            b["early_ms"].append(a["early_ms"])
    return {"actions": actions, "totals": {k: totals.get(k, 0) for k in VERDICTS}, "by_item": by_item,
            "tolerance_ms": tolerance_ms, "has_end_records": has_ends}


def render(rep: dict) -> list[str]:
    t = rep["totals"]
    o = ["Eternal's stop law (every fx action's end against FUN_1404D9B60's law; tolerance %g ms):" % rep["tolerance_ms"],
         "  " + ", ".join(f"{k} {t[k]}" for k in VERDICTS if t[k])]
    if not rep["has_end_records"]:
        o.append("  the recording has no fx.end records (arm an inspector with the fx section's begin and end records)")
        return o
    bad = {k: v for k, v in rep["by_item"].items()
           if any(v.get(x) for x in ("end_late", "end_early", "began_after_stop", "never_began", "never_ended"))}
    for k in sorted(bad):
        v = bad[k]
        parts = [f"{x} {v[x]}" for x in ("end_ok", "end_late", "end_early", "began_after_stop", "never_began", "never_ended",
                                         "not_ended_yet") if v.get(x)]
        late = v["late_ms"]
        more = f"; late by {min(late)} to {max(late)} ms" if late else ""
        early = [e for e in v["early_ms"] if e is not None]
        more += f"; early by {min(early)} to {max(early)} ms" if early else ""
        o.append(f"  {k}: {v['n']} actions: " + ", ".join(parts) + more)
    if not bad:
        o.append("  every ended action ended when Eternal ends it")
    return o


__all__ = ["ENDS_AT_STOP", "BEGIN_SEEN", "item_law", "laws", "ends_at_stop", "eternal_life", "judge", "render", "VERDICTS"]
