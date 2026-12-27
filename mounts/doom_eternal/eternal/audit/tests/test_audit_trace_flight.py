"""The picture instrument's traced flight (motion.trace_flight, trace_spread_verdict): Snapmap+'s per-particle trace
lines read back as the drawn flight and judged against a flight (R-GK5)."""
from __future__ import annotations

from mounts.sdk.doom2016.units import UNITS_PER_METRE as U
from mounts.doom_eternal.eternal.audit import motion as MO


def _line(age, p, count=150, maxlife=1.2, origin=(0.0, 0.0, 0.0)):
    o = ",".join("%.3f" % c for c in origin)
    return ("[snapmap+] 2026-11-17 PARTICLES: trace stage=0000 count=%d maxlife=%.4f sorted=0 index=1 age=%.5f "
            "life=1.0 seed=7 scale=1.70000 origin=%s x=1,0,0 y=0,1,0 z=0,0,1 p0=0,0,0 v0=0,0,0 engine=0,0,0 "
            "p=%.3f,%.3f,%.3f v=0,0,0 dead=0\n" % (count, maxlife, age, o, p[0], p[1], p[2]))


def test_the_trace_is_read_back_in_the_emitters_axes_and_metres_for_its_own_stage_only():
    lines = [_line(0.1, (U, 0.0, 2 * U), origin=(100.0, 0.0, 10.0)), _line(0.1, (5.0, 5.0, 5.0), count=35),
             "[snapmap+] PARTICLES: trace context 0000 1111\n"]
    rows = MO.trace_flight(lines, 150, 1.2)
    assert len(rows) == 1 and rows[0]["age"] == 0.1
    want = [(U - 100.0) / U, 0.0, (2 * U - 10.0) / U]
    assert all(abs(a - b) < 1e-3 for a, b in zip(rows[0]["q"], want))


def test_the_verdict_agrees_inside_the_tolerance_and_judges_only_the_window():
    fl = MO.Flight(1.0, paths=[[[x, 0.0, 1.0]] * (MO.SAMPLES + 1) for x in (-1.0, 1.0) * 10], spans=[1.0] * 20)
    eye, emitter = (0.0, -20.0, 1.0), (0.0, 0.0, 0.0)
    near = [{"age": 0.12, "q": [x, 0.0, 1.05]} for x in (-1.0, 1.0) * 15]
    far = [{"age": 0.92, "q": [x, 0.0, 3.0]} for x in (-1.0, 1.0) * 15]
    v = MO.trace_spread_verdict(near + far, fl, fl, eye, emitter, until=0.8)
    assert v["verdict"] == "the traced particles fly as Eternal's do"
    assert [r.get("agrees") for r in v["rows"]] == [True, None]
    v = MO.trace_spread_verdict(near + far, fl, fl, eye, emitter)
    assert v["verdict"] == "the traced particles do not fly as Eternal's do"
