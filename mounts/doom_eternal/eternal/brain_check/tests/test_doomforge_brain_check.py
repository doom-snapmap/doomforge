"""The brain checker (doomforge.eternal.brain_check): Eternal's answers from Eternal's data, the comparison with the
port's, and the trace checks. Each case seeds the fault it must catch. The last cases run the whole checker on the
second ported demon's emitted brain when its closure, its emit and the Lua host are present (they skip plainly
otherwise) and require R-AR5's divergences to be found from the data, not from the port."""

from __future__ import annotations

import json  # noqa: F401
from pathlib import Path

import pytest

from mounts.doom_eternal.eternal.brain_check import check as C
from mounts.doom_eternal.eternal.brain_check import oracle as O
from mounts.doom_eternal.eternal.brain_check import trace as T

ATTACKS = {"default": {"name": "default", "nodes": [{"name": "swipes", "attackList": [
    {"attackName": "swipe", "validationCriteria": {"distanceRange": {"maxRange": 4}, "arcHalfLength": {"value": 60}}}]}]},
    "moving": {"name": "moving", "nodes": [{"name": "rush", "attackList": [
        {"attackName": "rush", "validationCriteria": {"distanceRange": {"minRange": -1, "maxRange": 2}}}]}]}}


def graph(links, states=None):
    states = states or [{"fsm": "f", "name": n, "class": "idAIState", "disabled": False, "params": {}}
                        for n in sorted({l["from"] for l in links} | {l["to"] for l in links})]
    for i, l in enumerate(links):
        l.setdefault("pos", i + 1)
        l.setdefault("index", i)
        l.setdefault("order", i)
        l.setdefault("fsm", "f")
        l.setdefault("disabled", False)
        l.setdefault("params", {})
    return {"fsms": [{"name": "f", "default": states[0]["name"], "states": [s["name"] for s in states]}],
            "states": states, "links": links, "objects": []}


def test_a_link_naming_no_attack_category_is_eternals_default_category():
    d = O.EternalData(attackgraph=ATTACKS)
    assert O.should_attack(d, {}, O.Situation(3, 0)) is True             # FUN_14212bc50: "default"
    assert O.should_attack(d, {}, O.Situation(6, 0)) is False
    assert O.should_attack(d, {}, O.Situation(3, 90)) is False           # outside the 60-degree arc
    assert O.should_attack(d, {"categoryName": "moving"}, O.Situation(3, 0)) is False


def test_the_oracle_reads_metres_facing_memory_and_positioning_as_eternal_does():
    d = O.EternalData(positioning={"x/aggressive": {"maxDistanceFromEnemy": 15, "maxOptimalDistanceFromEnemy": 10},
                                   "x/default": {"maxDistanceFromEnemy": 40, "maxOptimalDistanceFromEnemy": 32}},
                      default_positioning="x/default", min_throw_dot=0.5)
    assert O.distance_filter({"cardinalDistanceRange": {"minRange": 3, "maxRange": 10}}, O.Situation(12, 0)) is False
    assert O.throw_facing(d, {}, O.Situation(20, 150)) is False
    assert O.throw_facing(d, {}, O.Situation(20, 10)) is None             # inside the gate: not judged here
    assert O.memory_key({"keyName": "k"}, O.Situation(memory=(("k", 2.0),))) is True     # acceptGreaterThan default
    assert O.memory_key({"keyName": "k", "acceptGreaterThan": False}, O.Situation(memory=(("k", 2.0),))) is False
    assert O.viable_position(d, {"positioningParmsDecl": "x/aggressive"}, O.Situation(14, 0)) is False
    assert O.viable_position(d, {}, O.Situation(14, 0)) is True


def test_a_port_class_that_answers_otherwise_is_a_divergence_with_both_answers():
    g = graph([{"name": "idle_To_melee", "from": "idle", "to": "melee", "class": "Shared_ShouldAttack"}])
    cases = O.class_cases(g, O.EternalData(attackgraph=ATTACKS))
    assert cases and all(c["id"] == "link 1 idle_To_melee" for c in cases)
    # the seeded fault: the port reads a missing category as no attack
    rows = C.compare_classes(cases, [{"id": c["id"], "answer": "false"} for c in cases])
    assert rows[0]["verdict"] == "DIVERGE" and rows[0]["diverge"][0]["eternal"] is True
    ok = C.compare_classes(cases, [{"id": c["id"], "answer": "TRANSCODE_ATTACK" if c["eternal"] else "false"}
                                   for c in cases])
    assert ok[0]["verdict"] == "AGREE"


def test_timer_and_gate_machines_come_from_the_graph_and_a_short_hold_diverges():
    g = graph([{"name": "check_To_aim", "from": "check", "to": "aim", "class": "Shared_DefaultUse",
                "params": {"timers_setOnTaken": [{"name": "t", "range": {"minRange": 0.9, "maxRange": 0.9}}]}},
               {"name": "aim_To_shot", "from": "aim", "to": "shot", "class": "Shared_DefaultUse",
                "params": {"timers_required": [{"name": "t"}], "minSecondsInState": {"value": 0.5}}}])
    cases = O.evaluator_cases(g)
    rules = {c["rule"] for c in cases}
    assert rules == {"timers on taken", "min seconds"}
    taken = next(c for c in cases if c["rule"] == "timers on taken")
    assert taken["eternal"] == [0.9, 0.9] and taken["graph"]["links"][0]["params"]["timers_setOnTaken"]
    rows = C.compare_evaluator([taken], [{"id": taken["id"], "answer": 1 / 60}])      # the port ignored the timer
    assert rows[0]["verdict"] == "DIVERGE"
    assert C.compare_evaluator([taken], [{"id": taken["id"], "answer": 0.91}])[0]["verdict"] == "AGREE"


def ev(kind, st, **kw):
    return {"kind": kind, "st": st, "fsm": "f", "depth": kw.pop("depth", 0), **kw}


def test_a_state_held_past_its_action_and_gates_broken_are_found_in_a_trace():
    g = graph([{"name": "a_To_throw", "from": "a", "to": "throw", "class": "Shared_DefaultUse",
                "params": {"minSecondsInState": {"value": 1.0},
                           "timers_setOnTaken": [{"name": "cool", "range": {"minRange": 3, "maxRange": 6}}]}},
               {"name": "throw_To_done", "from": "throw", "to": "done", "class": "Shared_ChildFinished"},
               {"name": "done_To_a", "from": "done", "to": "a", "class": "Shared_TargetVisible",
                "params": {"timers_required": [{"name": "cool"}]}}],
              states=[{"fsm": "f", "name": "a", "class": "idAIState", "disabled": False, "params": {}},
                      {"fsm": "f", "name": "throw", "class": "idShared_ThrowProjectile", "disabled": False,
                       "params": {}},
                      {"fsm": "f", "name": "done", "class": "idAIState", "disabled": False,
                       "params": {"minReEnterSeconds": {"value": 2}}}])
    events = [ev("brain.enter", 0.0, state="a"),
              ev("brain.link", 0.2, **{"from": "a", "to": "throw", "link": "a_To_throw"}),    # before its 1 s
              ev("brain.link", 0.5, **{"from": "throw", "to": "done", "link": "throw_To_done"}),
              ev("brain.link", 1.0, **{"from": "done", "to": "a", "link": "done_To_a"}),      # its timer runs to 3.2
              ev("brain.link", 2.5, **{"from": "a", "to": "throw", "link": "a_To_throw"}),
              ev("brain.link", 63.0, **{"from": "throw", "to": "done", "link": "throw_To_done"})]  # a minute's throw
    rows = T.check(events, g, longest_clip=4.0, until=64.0)
    checks = {r["check"] for r in rows}
    assert {"min seconds", "held too long", "timer"} <= checks
    held = next(r for r in rows if r["check"] == "held too long")
    assert held["state"] == "throw" and held["bound"] == 4.0
    good = [ev("brain.enter", 0.0, state="a"),
            ev("brain.link", 1.1, **{"from": "a", "to": "throw", "link": "a_To_throw"}),
            ev("brain.link", 3.0, **{"from": "throw", "to": "done", "link": "throw_To_done"}),
            ev("brain.link", 4.2, **{"from": "done", "to": "a", "link": "done_To_a"})]
    assert T.check(good, g, longest_clip=4.0, until=4.5) == []


def test_a_state_entered_again_too_soon_and_a_link_eternal_takes_that_was_never_taken():
    g = graph([{"name": "idle_To_melee", "from": "idle", "to": "melee", "class": "Shared_ShouldAttack"},
               {"name": "melee_To_idle", "from": "melee", "to": "idle", "class": "Shared_DefaultUse"}],
              states=[{"fsm": "f", "name": "idle", "class": "idAIState", "disabled": False, "params": {}},
                      {"fsm": "f", "name": "melee", "class": "idAIState", "disabled": False,
                       "params": {"minReEnterSeconds": {"value": 1}}}])
    d = O.EternalData(attackgraph=ATTACKS)
    never = [ev("brain.enter", 0.0, state="idle")]
    rows = T.check(never, g, situation=O.Situation(3, 0), data=d, until=10.0)
    assert [r["check"] for r in rows] == ["absent"] and rows[0]["link"] == "idle_To_melee"
    again = [ev("brain.enter", 0.0, state="idle"),
             ev("brain.link", 0.1, **{"from": "idle", "to": "melee", "link": "idle_To_melee"}),
             ev("brain.link", 0.2, **{"from": "melee", "to": "idle", "link": "melee_To_idle"}),
             ev("brain.link", 0.5, **{"from": "idle", "to": "melee", "link": "idle_To_melee"})]
    assert "re-entry" in {r["check"] for r in T.check(again, g, until=1.0)}


def test_the_lua_literal_writer_round_trips_through_the_host(tmp_path):
    from mounts.doom_eternal.eternal.audit.brain import lua_exe

    exe = lua_exe()
    if not exe:
        pytest.skip("no Lua 5.4 interpreter")
    import subprocess

    f = tmp_path / "v.lua"
    f.write_text("local v = " + C.lua_literal({"a": [1, 2.5, "x\"y"], "b": {"c": True, "d": None}}) +
                 "\nprint(v.a[1], v.a[2], v.a[3], v.b.c, v.b.d)", encoding="utf-8")
    r = subprocess.run([exe, str(f)], capture_output=True, text=True)
    assert r.stdout.split() == ["1", "2.5", 'x"y', "true", "nil"]


def _demon_brain(demon: str) -> Path | None:
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.audit.brain import lua_exe

    lib = P.mods(demon) / "scripts" / "lib"
    if not lua_exe() or not P.inventory(demon).is_file() or not lib.is_dir():
        return None
    return lib


def test_the_second_ported_demon_is_judged_on_every_reading_and_agrees_with_its_acceptance_facts():
    """On the second ported demon's emitted brain the checker judges links under every reading it has, and its verdict
    on each agrees with the independent acceptance fact of the same rule (R-AR5's brain_facts.lua): both diverge on the
    brain of R-AR5's audit (the default category, the facing, the cardinal range, the positioning parms, the timers set
    on taken), both agree once the brain owner fixes it. A checker and a fact that disagree is the fault this finds."""
    lib = _demon_brain("arachnotron")
    if lib is None:
        pytest.skip("the second demon's closure, its emit or the Lua host is not present")
    r = C.run("arachnotron", lib, replay=False)
    judged = {row["reading"] for row in r["classes"]}
    for key in ("default category", "throw facing", "cardinal range", "viable position", "memory key", "range and angle"):
        assert O.READINGS[key] in judged, key
    diverge = {row["reading"] for row in r["classes"] if row["verdict"] == "DIVERGE"}
    facts = {c["case"]: c["verdict"] for c in r["acceptance"]["cases"]}
    assert len(facts) >= 10          # R-AR5's ten, extended by one case per fix since (R-AR6, R-AR7)

    def fact(prefix):
        return next(v for k, v in facts.items() if k.startswith(prefix))

    assert (O.READINGS["default category"] in diverge) == (fact("melee from the idle") == "DIVERGE")
    assert (O.READINGS["throw facing"] in diverge) == (fact("grenade at a target 20 m behind") == "DIVERGE")
    assert (O.READINGS["viable position"] in diverge) == (fact("no-cannon advance stops at 14 m") == "DIVERGE")
    taken = any(row["rule"] == "timers on taken" and row["verdict"] == "DIVERGE" for row in r["evaluator"])
    assert taken == (fact("big shot aim hold") == "DIVERGE")
    assert not any(row["verdict"] == "DIVERGE" for row in r["evaluator"] if row["rule"] in ("min seconds", "passthrough"))
