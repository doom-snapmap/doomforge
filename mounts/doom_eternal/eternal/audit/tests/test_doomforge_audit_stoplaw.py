"""Eternal's fx stop law (doomforge.eternal.audit.stoplaw) and the comparator's judgement of recorded actions by it."""

from __future__ import annotations

from mounts.doom_eternal.eternal.audit import stoplaw as SL

DECL = "mods/salt/character/x"


def _item(name, type_, stop=("FX_NONE", "FX_CINEMATIC_5"), **flat):
    return {"name": name, "type": type_, "stop": list(stop), "flat": {k: str(v) for k, v in flat.items()}}


# the Tyrant's blade group as the emitted decl has it (seconds)
BLADE = _item("blade", "FX_MODEL", **{"delay.x": 0.15, "delay.y": 0.15, "fadeInTime": 0.2, "fadeOutTime": 1.0})
GLOW = _item("blade_glow", "FX_PARTICLE", **{"delay.x": 0.15, "delay.y": 0.15, "fadeInTime": 0.05, "fadeOutTime": 0.15})
BURST = _item("blade_in", "FX_PARTICLE", **{"delay.x": 1.99, "delay.y": 1.99, "fadeOutTime": 0.15, "duration": 2.2})
SOUND = _item("blade_on_sound", "FX_SOUND", stop=("FX_NONE",))
RIBBON = _item("blade_ribbon", "FX_RIBBON", duration=0.5)
LOOP = _item("idle_glow", "FX_PARTICLE", looping="true", fadeOutTime=0.3)
SCREEN = _item("splat", "FX_PARTICLE", fadeOutTime=0.5, **{"particleParms.isScreenPrt": "true"})
PARM = _item("flash", "FX_RENDERPARM", fadeOutTime=0.4)
ITEMS = [BLADE, GLOW, BURST, SOUND, RIBBON, LOOP, SCREEN, PARM]
LAWS = SL.laws({DECL: ITEMS})


def test_item_law_reads_seconds_as_ms_and_the_default_duration():
    law = SL.item_law(BLADE)
    assert law["delay_ms"] == [150.0, 150.0] and law["duration_ms"] == 2000.0 and law["fade_out_ms"] == 1000.0
    assert SL.item_law(BURST)["duration_ms"] == 2200.0 and SL.item_law(LOOP)["looping"] and SL.item_law(SCREEN)["screen"]


def test_a_model_ends_at_the_stop_and_fades_only_by_its_own_duration():
    law = SL.item_law(BLADE)
    assert SL.eternal_life(law, [932.0]) == {"begin": 150.0, "end": 932.0, "why": "a stop ends this type at once"}
    assert SL.eternal_life(law, []) == {"begin": 150.0, "end": 2150.0, "why": "its own duration"}
    assert SL.eternal_life(law, [3000.0])["end"] == 2150.0                 # a stop after its end changes nothing
    assert SL.eternal_life(law, [100.0])["begin"] is None                  # stopped inside its delay: never shown
    for type_ in SL.ENDS_AT_STOP:
        assert SL.ends_at_stop(SL.item_law(_item("x", type_, fadeOutTime=1.0)))
    assert SL.ends_at_stop(SL.item_law(SCREEN)) and not SL.ends_at_stop(SL.item_law(GLOW))
    assert SL.eternal_life(SL.item_law(PARM), [200.0])["end"] == 200.0


def test_a_particle_fades_from_the_stop_and_a_second_stop_ends_it():
    law = SL.item_law(GLOW)
    assert SL.eternal_life(law, [932.0])["end"] == 1082.0
    assert SL.eternal_life(law, [932.0, 1000.0])["end"] == 1000.0
    assert SL.eternal_life(law, [932.0, 1500.0])["end"] == 1082.0
    assert SL.eternal_life(law, [2100.0])["end"] == 2150.0                 # inside its own last fade: the natural end
    assert SL.eternal_life(SL.item_law(RIBBON), [900.0])["end"] == 500.0   # already over by its duration
    assert SL.eternal_life(SL.item_law(_item("p", "FX_PARTICLE")), [400.0])["end"] == 400.0   # no fade time


def test_an_item_stopped_inside_its_delay_is_never_on_screen():
    life = SL.eternal_life(SL.item_law(BURST), [932.0])
    assert life["begin"] is None and life["end"] == 932.0 and "below zero" in life["why"]
    assert SL.eternal_life(SL.item_law(BURST), [])["begin"] == 1990.0      # no stop: the end burst plays


def test_a_looping_item_runs_until_a_stop():
    law = SL.item_law(LOOP)
    assert SL.eternal_life(law, [])["end"] is None
    assert SL.eternal_life(law, [5000.0])["end"] == 5300.0


def _rec(seq, t, kind, **kw):
    return {"seq": seq, "f": seq, "t": t, "kind": kind, "rel": "self", "ent": {"name": "tyrant_1"}, "decl": DECL, **kw}


def _swipe(t0, seq0, blade_end, burst_begins=False, burst_end=None, glow_end=1082):
    """One swipe: the condition starts at t0, its stop row comes 932 ms later."""

    r = [_rec(seq0, t0, "fx.start", cond="FX_CINEMATIC_5")]
    for k, idx in enumerate((0, 1, 2, 3)):
        r.append(_rec(seq0 + 1 + k, t0, "fx.item", item=idx, name=ITEMS[idx]["name"], type=ITEMS[idx]["type"]))
    r += [_rec(seq0 + 10, t0 + 5, "fx.begin", item=3, name="blade_on_sound", type="FX_SOUND"),
          _rec(seq0 + 11, t0 + 150, "fx.begin", item=0, name="blade", type="FX_MODEL"),
          _rec(seq0 + 12, t0 + 150, "fx.begin", item=1, name="blade_glow", type="FX_PARTICLE"),
          _rec(seq0 + 20, t0 + 932, "fx.stop", cond="FX_CINEMATIC_5"),
          _rec(seq0 + 30, t0 + blade_end, "fx.end", item=0, name="blade", type="FX_MODEL"),
          _rec(seq0 + 31, t0 + glow_end, "fx.end", item=1, name="blade_glow", type="FX_PARTICLE"),
          _rec(seq0 + 40, t0 + 2005, "fx.end", item=3, name="blade_on_sound", type="FX_SOUND")]
    if burst_begins:
        r.append(_rec(seq0 + 35, t0 + 1992, "fx.begin", item=2, name="blade_in", type="FX_PARTICLE"))
    if burst_end is not None:
        r.append(_rec(seq0 + 36, t0 + burst_end, "fx.end", item=2, name="blade_in", type="FX_PARTICLE"))
    return sorted(r, key=lambda x: x["seq"])


def _verdicts(rep):
    return {a["name"]: a["verdict"] for a in rep["actions"]}


def test_the_ports_old_stop_is_judged_late_and_its_delayed_burst_as_begun():
    """2016's own stop: the model fades 1,000 ms after the stop; the burst stopped inside its delay starts anyway."""

    rep = SL.judge(LAWS, _swipe(10000, 100, blade_end=1928, burst_begins=True, burst_end=2124) + [_rec(900, 20000, "mark")])
    v = _verdicts(rep)
    assert v == {"blade": "end_late", "blade_glow": "end_ok", "blade_in": "began_after_stop", "blade_on_sound": "end_ok"}
    blade = next(a for a in rep["actions"] if a["name"] == "blade")
    assert blade["late_ms"] == 996 and blade["eternal"]["end"] == 932.0 and blade["stops_ms"] == [932]
    assert rep["totals"]["end_late"] == 1 and rep["totals"]["began_after_stop"] == 1
    text = "\n".join(SL.render(rep))
    assert "blade (FX_MODEL)" in text and "late by 996 to 996 ms" in text and "blade_in" in text


def test_the_hard_stop_rule_is_judged_ok():
    rep = SL.judge(LAWS, _swipe(10000, 100, blade_end=940, burst_end=936) + [_rec(900, 20000, "mark")])
    assert set(_verdicts(rep).values()) == {"end_ok"}
    assert "every ended action ended when Eternal ends it" in "\n".join(SL.render(rep))


def test_an_action_that_lingers_past_its_end_is_never_ended_and_one_still_due_is_not_judged():
    recs = _swipe(10000, 100, blade_end=940)                                # the burst has no end record
    late = SL.judge(LAWS, recs + [_rec(900, 30000, "mark")])
    burst = next(a for a in late["actions"] if a["name"] == "blade_in")
    assert burst["verdict"] == "never_ended" and burst["late_ms"] > 15000
    # a looping item nobody stopped is not due
    loop = [_rec(1, 1000, "fx.item", item=5, name="idle_glow", type="FX_PARTICLE"),
            _rec(2, 1005, "fx.begin", item=5, name="idle_glow", type="FX_PARTICLE"),
            _rec(3, 9000, "fx.end", item=0, name="blade", type="FX_MODEL"), _rec(4, 60000, "mark")]
    assert _verdicts(SL.judge(LAWS, loop))["idle_glow"] == "not_ended_yet"


def test_a_ribbon_may_outlive_its_end_by_its_trails_decay():
    recs = [_rec(1, 1000, "fx.item", item=4, name="blade_ribbon", type="FX_RIBBON"),
            _rec(2, 1005, "fx.begin", item=4, name="blade_ribbon", type="FX_RIBBON"),
            _rec(3, 1636, "fx.end", item=4, name="blade_ribbon", type="FX_RIBBON"), _rec(4, 9000, "mark")]
    rep = SL.judge(LAWS, recs)
    a = rep["actions"][0]
    assert a["verdict"] == "end_ok" and a["ribbon_decay_ms"] == 136
    recs[2]["t"] = 3000                                                     # far beyond the decay
    assert SL.judge(LAWS, recs)["actions"][0]["verdict"] == "end_late"


def test_a_recording_without_end_records_is_not_judged():
    recs = [r for r in _swipe(10000, 100, blade_end=1928) if r["kind"] not in ("fx.begin", "fx.end")]
    rep = SL.judge(LAWS, recs)
    assert set(_verdicts(rep).values()) == {"unjudged"} and not rep["has_end_records"]
    assert "no fx.end records" in "\n".join(SL.render(rep))


def test_stops_of_other_conditions_and_other_decls_do_not_reach_an_action():
    recs = _swipe(10000, 100, blade_end=2150, glow_end=2150)
    for r in recs:
        if r["kind"] == "fx.stop":
            r["cond"] = "FX_CINEMATIC_6"                                    # not in the blade's stop list
    rep = SL.judge(LAWS, recs + [_rec(900, 20000, "mark")])
    v = _verdicts(rep)
    assert v["blade"] == "end_ok" and v["blade_glow"] == "end_ok"           # both by their own duration
    assert next(a for a in rep["actions"] if a["name"] == "blade")["stops_ms"] == []


def test_an_action_whose_owner_left_the_recording_is_not_a_dead_slot():
    """An effect entity removed with its effects on: no record of it follows, or the fx section says removed."""

    recs = [_rec(1, 1000, "fx.item", item=1, name="blade_glow", type="FX_PARTICLE"),
            _rec(2, 1150, "fx.begin", item=1, name="blade_glow", type="FX_PARTICLE"),
            # another entity's records: the recording has end records, and runs on long after
            {"seq": 3, "f": 3, "t": 60000, "kind": "fx.end", "rel": "near", "ent": {"name": "someone_else"}, "decl": DECL,
             "item": 3, "name": "blade_on_sound", "type": "FX_SOUND"}]
    assert _verdicts(SL.judge(LAWS, recs))["blade_glow"] == "owner_gone"
    recs.append(_rec(4, 50000, "anim.node"))                                # the owner is still there long after
    assert _verdicts(SL.judge(LAWS, sorted(recs, key=lambda r: r["seq"])))["blade_glow"] == "never_ended"
    removed = [_rec(1, 1000, "fx.item", item=1, name="blade_glow", type="FX_PARTICLE"),
               _rec(2, 1150, "fx.begin", item=1, name="blade_glow", type="FX_PARTICLE"),
               _rec(3, 1400, "fx.end", item=1, name="blade_glow", type="FX_PARTICLE", removed=True), _rec(4, 9000, "mark")]
    rep = SL.judge(LAWS, removed)
    assert _verdicts(rep)["blade_glow"] == "owner_gone" and rep["totals"]["owner_gone"] == 1
