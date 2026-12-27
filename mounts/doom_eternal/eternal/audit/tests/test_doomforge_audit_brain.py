"""The brain comparator (doomforge.eternal.audit.brain) on a hand-built graph."""

from __future__ import annotations

import pytest

from mounts.doom_eternal.eternal.audit import brain


def _cond(cls="idAICondition_Shared_EnemyInRangeAndAngle", rng=(590.5, 2362.2), ang=60, use2d=True, inv=False):
    return {"class": cls, "invert": inv, "range": list(rng), "maxAngle": ang, "use2D": use2d}


def _link(to, cls, code=False, disabled=False, conds=(), rng=None, ang=None, secs=None):
    d = {"to": to, "class": cls, "code": code, "disabled": disabled, "conds": list(conds),
         "maxAngle": ang, "minSeconds": secs}
    if rng is not None:
        d["range"] = list(rng)
    return d


def _state(links=(), need=(), reach="", child=False, disabled=False, cls="idShared_State"):
    return {"class": cls, "child": child, "disabled": disabled, "reach": reach, "need": list(need),
            "links": list(links)}


def _graph():
    return {"root": "combat", "fsms": {
        "combat": {"default": "idle", "states": {
            "idle": _state(), "engage": _state(child="engage_fsm")}},
        "engage_fsm": {"default": "pick", "states": {
            "pick": _state(links=[
                _link("melee", "Shared_ShouldAttack"),
                _link("rain", "Shared_DefaultUse"),
                _link("never", "Shared_EnemyInRangeAndAngle", code="TRANSCODE_YES", rng=(393.7, 3937.0), ang=60),
            ]),
            "melee": _state(),
            "rain": _state(need=[_cond()]),
            "dead_state": _state(reach="the state is switched off", disabled=True),
            "never": _state(),
        }},
    }}


def _link_ev(t, to, cls, frm="pick", seq=0):
    return {"kind": "brain.link", "rel": "self", "t": t, "seq": seq, "fsm": "engage_fsm",
            "from": frm, "to": to, "cls": cls}


def _inp(t, rng, angle=0.0, r2=None):
    return {"kind": "brain.inputs", "rel": "self", "t": t, "range": rng,
            "range2d": rng if r2 is None else r2, "angle": angle}


def _rain(t):
    return _link_ev(t, "rain", "Shared_DefaultUse")


def test_census_entered_unreachable_open():
    g = _graph()
    ev = [_link_ev(1000, "melee", "Shared_ShouldAttack"),
          {"kind": "brain.enter", "rel": "self", "t": 1, "fsm": "combat", "state": "idle"}]
    c = brain.census(g, ev)
    assert c["entered"]["engage_fsm/melee"] == 1
    assert c["entered"]["combat/idle"] == 1
    assert c["states"] == 7
    assert c["unreachable"]["engage_fsm/dead_state"] == "the state is switched off"
    assert "engage_fsm/never" in c["open"]
    gate = c["open"]["engage_fsm/never"][0]
    assert gate == "pick -> Shared_EnemyInRangeAndAngle == YES"
    assert "engage_fsm/melee" not in c["open"]
    assert c["open"]["engage_fsm/rain"] == ["pick -> Shared_DefaultUse"]


def test_census_default_state_open():
    c = brain.census(_graph(), [])
    assert c["open"]["combat/idle"] == ["the default state of its FSM"]


def test_gates_pass_in_band():
    r = brain.gates(_graph(), [_inp(900, 900), _rain(1000)])
    assert r["violations"] == []
    assert r["checked"] == {"engage_fsm: pick > rain": 1}
    assert r["unsampled"] == 0


def test_gates_under_and_over():
    ev = [_inp(1000, 300), _rain(1100), _inp(5000, 2600), _rain(5100)]
    r = brain.gates(_graph(), ev)
    whys = [v["why"] for v in r["violations"]]
    assert whys == ["range 300 under 590", "range 2600 over 2362"]
    assert all(v["gate"] == "state requirement" for v in r["violations"])


def test_gates_angle():
    r = brain.gates(_graph(), [_inp(1000, 900, angle=90), _rain(1100)])
    assert [v["why"] for v in r["violations"]] == ["angle 90 over 60"]


def test_gates_angle_within_tolerance():
    r = brain.gates(_graph(), [_inp(1000, 900, angle=70), _rain(1100)])
    assert r["violations"] == []


def test_gates_unsampled():
    r = brain.gates(_graph(), [_inp(100, 900), _rain(1000)])
    assert r["unsampled"] == 1
    assert r["checked"] == {}


def test_gates_range_tolerance():
    assert brain.gates(_graph(), [_inp(1000, 520), _rain(1100)])["violations"] == []
    assert brain.gates(_graph(), [_inp(1000, 500), _rain(1100)])["violations"]


def test_gates_uses_2d_range_for_use2d_gate():
    r = brain.gates(_graph(), [_inp(1000, 900, r2=300), _rain(1100)])
    assert [v["why"] for v in r["violations"]] == ["range 300 under 590"]


def test_gates_ignores_links_without_range_gate():
    r = brain.gates(_graph(), [_inp(1000, 10), _link_ev(1100, "melee", "Shared_ShouldAttack")])
    assert r == {"checked": {}, "violations": [], "unsampled": 0}


def test_band_edges_sorted_distinct():
    assert brain.band_edges(_graph()) == [393.7, 590.5, 2362.2, 3937.0]


def test_mix_time_and_entries():
    g = _graph()
    ev = [_inp(0, 100), _link_ev(10, "melee", "Shared_ShouldAttack"),
          _inp(20, 100), _inp(270, 100),
          _inp(300, 900), _rain(310), _inp(320, 900)]
    rows = {tuple(r["band"]): r for r in brain.mix(g, ev, "engage_fsm")}
    low = rows[(0.0, 393.7)]
    assert low["seconds"] == 0.75
    assert low["time"] == {"melee": 0.5}
    assert low["entries"] == {"melee": 1}
    mid = rows[(590.5, 2362.2)]
    assert mid["seconds"] == 0.5
    assert mid["time"] == {"melee": 0.25, "rain": 0.25}
    assert mid["entries"] == {"rain": 1}


def test_mix_extra_edges():
    ev = [_inp(0, 100), _link_ev(10, "melee", "Shared_ShouldAttack"), _inp(20, 100), _inp(30, 200)]
    rows = {tuple(r["band"]) for r in brain.mix(_graph(), ev, "engage_fsm", extra_edges=[150.0])}
    assert (0.0, 150.0) in rows
    assert (150.0, 393.7) in rows


def test_default_level():
    assert brain.default_level(_graph()) == "engage_fsm"


def test_report_keys():
    rep = brain.report(_graph(), [_inp(0, 900)])
    assert set(rep) == {"census", "gates", "level", "mix"}
    assert rep["level"] == "engage_fsm"


TINY = """\
return {
  root = "main",
  fsms = {
    main = {
      name = "main", default = "start",
      states = {
        start = { name = "start", class = "idShared_State", links = { 1, 2 }, params = {} },
        ok = { name = "ok", class = "idShared_State", links = {}, params = {} },
        gone = { name = "gone", class = "idShared_State", links = {}, params = {} },
        pass = { name = "pass", class = "idShared_Passthrough_Immediate", links = { 3 }, params = {} },
        off = { name = "off", class = "idShared_State", links = {}, disabled = true, params = {} },
      },
    },
  },
  links = {
    { from = "start", to = "ok", class = "Shared_DefaultUse", disabled = false, params = {} },
    { from = "start", to = "gone", class = "Shared_DefaultUse", disabled = true, params = {} },
    { from = "pass", to = "ok", class = "Shared_DefaultUse", disabled = true, params = {} },
  },
}
"""


def test_load_graph_reach(tmp_path):
    if not brain.lua_exe():
        pytest.skip("no Lua interpreter")
    (tmp_path / "tinygraph.lua").write_text(TINY, encoding="utf-8")
    g = brain.load_graph(tmp_path, "tinygraph")
    st = g["fsms"]["main"]["states"]
    assert g["root"] == "main"
    assert st["start"]["reach"] == ""
    assert st["ok"]["reach"] == ""
    assert st["gone"]["reach"]
    assert st["pass"]["reach"]
    assert st["off"]["disabled"] is True
    assert st["off"]["reach"]
    assert st["ok"]["disabled"] is False
    assert [l["to"] for l in st["start"]["links"]] == ["ok", "gone"]
    assert st["start"]["links"][1]["disabled"] is True
