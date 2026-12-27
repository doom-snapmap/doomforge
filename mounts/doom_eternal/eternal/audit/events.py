"""Section 1: animation events of the Eternal md6def against the emitted md6def."""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from mounts.doom_eternal.eternal.rules.animation.decltree import Node, parse_text, unq

META = {"frame", "row", "locked", "criticalFrameOffset", "disabled"}

# Eternal-only commands the converter rebuilds as ae_notify strings (doomforge/eternal/rules/animation/md6def.py NOTIFY_SCHEME)
HOOK_PREFIX = {
    "ae_fSM_SetInterruptWindow": "fsm_interrupt_window:",
    "ae_setBlackboardStringValue": "blackboard:",
    "ae_removeBlackboardEntry": "blackboard_remove:",
    "ae_endSplineTargetingSequence": "end_spline:",
    "ae_blendWindowOverride_StartFrame": "blend_window:",
    "ae_setLaserStateWithAutoStop": "laser_autostop:",
    # a laser collection or tag and its start delays are the script layer's (2016 switches a laser by its tag only)
    "ae_setLaserState": "laser_state:",
}
# strings the script layer understands, whoever wrote them (the converter also adds rows of its own)
HOOK_RE = re.compile(r"^(fsm_interrupt_window:|blackboard:|blackboard_remove:|end_spline:|blend_window:|"
                     r"laser_autostop:|laser_state:|pull_trigger:|equip:|eternal:|fx_stop)")

# what 2016 is expected to run by itself, by event name
RUNS_ITSELF = [
    ("fx", re.compile(r"FX")),
    ("sound", re.compile(r"ae_sound|playAIVO|voiceOver|ae_footstep|Foot|ae_land", re.I)),
    ("surface/model", re.compile(r"RenderModel|goreEnable|Surface|ae_show|ae_hide|Ragdoll|aFStart|aFBeginSync")),
    ("weapon/projectile", re.compile(r"Trigger|FireMode|equipInventory|radiusDamage|Projectile|ae_fire|makeAttackCheck|"
                                     r"SphereModelTrace|Laser", re.I)),
]


def event_class(name: str) -> str:
    for label, rx in RUNS_ITSELF:
        if rx.search(name):
            return label
    return "other"


def hook_prefix(name: str) -> str:
    return HOOK_PREFIX.get(name, "eternal:" + name[3:])


def parse_events(md6def_text: str) -> dict[str, list[dict]]:
    """``{clip path: [event, ...]}`` from an md6def's ``events`` block."""
    root = parse_text(md6def_text)
    block = root.find("events")
    out: dict[str, list[dict]] = {}
    for anim in (block.all("anim") if block else []):
        clip = unq(anim.head[1])
        evs = []
        for i, ev in enumerate(anim.all("event")):
            meta = {c.key: " ".join(c.head[1:]) for c in ev.children if c.key in META}
            flags = {flag for c in ev.children if c.key == "flags" for flag in c.head[1:]}
            if "ANIM_EVENT_FLAG_LOCKED" in flags:
                meta["locked"] = "1"
            if "ANIM_EVENT_FLAG_DISABLED" in flags:
                meta["disabled"] = "1"
            args = [(c.key, unq(" ".join(c.head[1:]))) for c in ev.children if c.key not in META
                    and not (c.key == "flags" and flags <= {"ANIM_EVENT_FLAG_LOCKED", "ANIM_EVENT_FLAG_DISABLED"})]
            evs.append({"i": i, "name": unq(ev.head[1]), "frame": float(meta.get("frame", "0")),
                        "row": int(float(meta.get("row", "0"))), "locked": meta.get("locked", "0"),
                        "disabled": meta.get("disabled") == "1", "args": args})
        out[clip] = evs
    return out


def _norm_args(args, mod):
    out = []
    for k, v in args:
        k = "sound" if k == "soundevent" else k
        out.append((k, mod.norm(v)))
    return out


def match_clip(src_evs: list[dict], emit_evs: list[dict], mod) -> list[dict]:
    """One result per source event: status same/changed/hook/dropped, the emitted event it became."""
    used: set[int] = set()
    results: list[dict | None] = [None] * len(src_evs)

    def free(j):
        return j not in used

    # pass 1: the same command on the same row within half a frame
    for si, s in enumerate(src_evs):
        if s["disabled"]:
            continue
        best = None
        for j, e in enumerate(emit_evs):
            if free(j) and e["name"] == s["name"] and e["row"] == s["row"] and abs(e["frame"] - s["frame"]) <= 0.5001:
                best = j
                break
        if best is None:    # the frame was clamped or moved further: the nearest of the same command and row
            cand = [(abs(e["frame"] - s["frame"]), j) for j, e in enumerate(emit_evs)
                    if free(j) and e["name"] == s["name"] and e["row"] == s["row"]]
            if cand and min(cand)[0] <= 3:
                best = min(cand)[1]
        if best is not None:
            used.add(best)
            e = emit_evs[best]
            sa, ea = _norm_args(s["args"], mod), _norm_args(e["args"], mod)
            note = []
            status = "same"
            if sa == ea:
                pass
            elif len(ea) < len(sa) and ea == sa[:len(ea)]:
                note.append(f"trailing args trimmed: {[a for a in sa[len(ea):]]}")
            else:
                status = "changed"
                note.append(f"args {sa} -> {ea}")
            if abs(e["frame"] - s["frame"]) > 1e-4:
                note.append(f"frame {s['frame']:g} -> {e['frame']:g}")
            results[si] = {"status": status, "emitted": e, "notes": note}
    # pass 2: an Eternal-only command rebuilt as an ae_notify string on the same row and frame
    for si, s in enumerate(src_evs):
        if results[si] is not None or s["disabled"]:
            continue
        pre = hook_prefix(s["name"])
        for j, e in enumerate(emit_evs):
            if free(j) and e["name"] == "ae_notify" and e["row"] == s["row"] and abs(e["frame"] - s["frame"]) <= 0.5001:
                text = e["args"][0][1] if e["args"] else ""
                if text.startswith(pre):
                    used.add(j)
                    results[si] = {"status": "hook", "emitted": e, "notes": [f"script hook {text!r}"]}
                    break
    for si, s in enumerate(src_evs):
        if results[si] is None:
            results[si] = {"status": "dropped", "emitted": None,
                           "notes": ["disabled in Eternal (converter skips it)"] if s["disabled"] else []}
    for j, e in enumerate(emit_evs):
        if j not in used:
            results.append({"status": "added", "emitted": e, "src_index": None})
    return results  # type: ignore[return-value]


def audit_events(src_text: str, emit_text: str | None, mod, stock, registry: set[str] | None = None,
                 anim_present=lambda clip: True) -> dict:
    """The whole of section 1.  ``registry``: the engine's registered ``ae_*`` names (dumpevent), if known."""
    vocab = set(stock.vocab()["events"])
    src = parse_events(src_text)
    emit_raw = parse_events(emit_text) if emit_text else {}
    emit = {mod.norm(k): v for k, v in emit_raw.items()}
    rows: list[dict] = []
    added: list[dict] = []
    by_type: dict[str, Counter] = defaultdict(Counter)
    for clip, evs in src.items():
        clip_present = clip in emit
        res = match_clip(evs, emit.get(clip, []), mod)
        for r in res:
            if r["status"] == "added":
                e = r["emitted"]
                added.append({"clip": clip, "name": e["name"], "frame": e["frame"], "row": e["row"], "args": e["args"]})
                continue
        for s, r in zip(evs, res):
            e = r["emitted"]
            status, notes = r["status"], list(r["notes"])
            if status == "dropped" and not s["disabled"]:
                notes.append("the clip's event block is absent from the emitted md6def" if not clip_present
                             else "no event of this command on this row and frame in the emitted clip")
            row = {"section": "events", "id": f"{clip.rsplit('/', 1)[-1][:-7]}#{s['i']}", "clip": clip,
                   "source": {"name": s["name"], "frame": s["frame"], "row": s["row"], "args": s["args"],
                              "disabled": s["disabled"]},
                   "emitted": ({"name": e["name"], "frame": e["frame"], "row": e["row"], "args": e["args"]}
                               if e else None),
                   "status": status, "notes": notes, "class": event_class(s["name"])}
            if e is not None:
                row["emitted_name_in_stock_md6defs"] = e["name"] in vocab
                if registry is not None:
                    row["emitted_name_in_engine_registry"] = e["name"] in registry
                row["emitted_clip_has_cooked_anim"] = anim_present(clip)
            if status == "same" and e is not None and e["name"] != s["name"]:
                row["status"] = "renamed"
            rows.append(row)
            by_type[s["name"]][row["status"]] += 1
    # every emitted event name against the vocabulary
    names = Counter(e["name"] for evs in emit_raw.values() for e in evs)
    outside = []
    for n, c in sorted(names.items()):
        if n in vocab:
            continue
        bad_strings = 0
        if n == "ae_notify":
            continue
        outside.append({"name": n, "count": c, "in_engine_registry": (n in registry) if registry is not None else None})
    notify_unknown = Counter()
    for evs in emit_raw.values():
        for e in evs:
            if e["name"] == "ae_notify":
                text = e["args"][0][1] if e["args"] else ""
                if not HOOK_RE.match(text):
                    notify_unknown[text] += 1
    return {"rows": rows, "added": added, "by_type": {k: dict(v) for k, v in sorted(by_type.items())},
            "emitted_names_outside_stock_vocab": outside,
            "ae_notify_in_stock_vocab": "ae_notify" in vocab,
            "ae_notify_strings_not_a_known_hook": dict(notify_unknown),
            "source_clips": len(src), "emitted_clips": len(emit),
            "clips_missing_from_emitted": sorted(set(src) - set(emit)),
            "emitted_event_names": dict(names)}
