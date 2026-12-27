"""The motion half of the picture instrument (audit/motion.py): Eternal's flight against an emitted stage's, the
verdicts, and the frames' swirl."""

from __future__ import annotations

import math

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.audit import motion as MO
from mounts.doom_eternal.eternal.rules.effects import fxbuild as F

VAR = "modifiers = { num = 1; item[0] = { className = \"idParticleScalarModifierVariance\"; object = { variance = %s; } } }"
EMBERS = """{
	edit = {
		stages = {
			num = 1;
			item[0] = {
				newSystem = true;
				systemPropertiesNEW = {
					material = "effect/debris/ash_clump";
					lifeTime = { baseValue = 0.4; %s }
					cycles = 1;
					spawnMode = "PSPAWN_MODE_AMOUNT";
					cpuSpawnRate = { baseValue = 1600; }
					emissionTime = 0.1;
				}
				offsetNEW = { offsetZ = { baseValue = 0.5; } }
				spawnDistributionNEW = {
					type = "PDIST_GPU_CYLINDER_SURFACE";
					size = { size[0] = { baseValue = 1.2; } size[1] = { baseValue = 1.2; } size[2] = { baseValue = 0.5; } }
				}
				velocityConeNEW = {
					pitchAngle = { baseValue = 40; %s }
					jawAngle = { baseValue = 40; %s }
					speed = { baseValue = 4; %s }
				}
				sizeNEW = { size = { baseValue = 0.02; } }
				vortexNEW = { velocity = 5; drag = 1; }
				brownianMotionNEW = { factor = { baseValue = 2; } }
			}
		}
	}
}""" % (VAR % "2", VAR % "1", VAR % "1", VAR % "2")


class _Ctx:
    src = None

    def drop(self, *a):
        pass

    def note(self, *a):
        pass


def _port(text: str, strip_motion: bool = False):
    """The emitted particle for an Eternal one: its NEW stage rebuilt by the converter's rule."""
    tree = parse(text)
    st = tree.find("edit", "stages", "item[0]")
    out = F._rebuild_new(_Ctx(), st, "p", "particle/p", {})
    if strip_motion:
        out.children = [c for c in out.children if not c.key.endswith("GPU")]
    return parse("{ edit = { stages = { num = 1; } } }"), out


def _rows(strip: bool, x_only: bool = False, scale: float = 1.0):
    etree = parse(EMBERS)
    ptree, out = _port(EMBERS, strip)
    if x_only:                                               # the first form of the rule: the launch on speed[0] alone
        sp = out.find("speed", "speed")
        sp.children = [c for c in sp.children if c.key == "speed[0]"]
    ptree.find("edit", "stages").children.append(out)
    return MO.motion_rows("p", etree, ptree, count=160, scale=scale)


def test_eternals_embers_turn_about_the_emitter_and_a_quarter_of_them_never_live():
    f = MO.eternal_flight(parse(EMBERS).find("edit", "stages", "item[0]"), count=400)
    assert 0.65 < len(f.paths) / 400 < 0.85                 # life 0.4 x (1 +- 2): a quarter at or under zero
    s = f.stats()
    assert s["turn"] > 10 and s["bend"] > 0.02              # the vortex: counter-clockwise about +z
    assert f.names == ["vortex", "brownian"] and 0.5 < f.span < 0.7


def test_a_stage_written_without_the_forces_is_called_straight_and_with_them_agrees():
    (row,) = _rows(strip=True)
    assert row.verdict == "straight" and row.carried == [] and "travel" not in row.why[0]
    assert abs(row.port["turn"]) < 5 and row.eternal["turn"] > 10
    (row,) = _rows(strip=False)
    assert row.verdict == "agree", row.why
    assert row.carried == ["vortex", "brownian"]
    assert row.port["turn"] == pytest.approx(row.eternal["turn"], abs=8)
    assert row.port["spread"] == pytest.approx(row.eternal["spread"], rel=0.25)
    assert "straight" in MO.table(_rows(strip=True)) and "agree" in MO.table([row])


def test_a_launch_on_one_speed_axis_turns_but_neither_rises_nor_spreads_and_the_instrument_says_so():
    # 2016 multiplies the direction's x, y and z by speed[0], [1] and [2]: with speed[0] alone the embers move along
    # the emitter's x axis, the vortex still turns them, and they do not rise (what the owner saw live)
    (row,) = _rows(strip=False, x_only=True)
    said = " ".join(row.why)
    assert row.verdict != "agree" and "low: rises" in said and "narrow" in said
    assert row.port["turn"] > 10 and row.port["rise"] < 0.2 < row.eternal["rise"]
    # the port's particle, one axis at a time
    import random
    _, out = _port(EMBERS, strip_motion=True)
    prt = MO.PortParticle(out, random.Random(3))
    a, b = prt.at(0.0), prt.at(prt.life)
    assert all(abs((b[i] - a[i]) - prt.dir[i] * 5 * MO.UNITS_PER_METRE * prt.life) < 1e-3 for i in range(3))
    sp = out.find("speed", "speed")
    sp.children = [c for c in sp.children if c.key == "speed[0]"]
    prt = MO.PortParticle(out, random.Random(3))
    a, b = prt.at(0.0), prt.at(prt.life)
    assert b[1] == a[1] and b[2] == a[2] and b[0] != a[0]


def test_the_emitters_scale_is_on_eternals_whole_flight_and_on_the_ports_simulated_one():
    one, big = _rows(strip=False)[0], _rows(strip=False, scale=1.7)[0]
    assert big.verdict == "agree", big.why
    assert big.eternal["out"] > 1.5 * one.eternal["out"] and big.eternal["rise"] == pytest.approx(1.7 * one.eternal["rise"], rel=0.05)
    # 2016's own closed form scales the particle's whole place too (the fx item's size is the particle model's scale)
    bare = _rows(strip=True, scale=1.7)[0]
    assert bare.port["rise"] == pytest.approx(1.7 * _rows(strip=True)[0].port["rise"], rel=0.05)


def test_the_verdicts():
    e = {"spread": 3.0, "out": 1.0, "rise": 1.0, "turn": 24.0, "bend": 0.04, "speed": 4.4, "flat": 0.9}
    assert MO.judge(e, dict(e, rise=0.05))[0] == "low" and MO.judge(e, dict(e, rise=2.0))[0] == "high"
    assert MO.judge(e, dict(e, out=0.1))[0] == "held" and MO.judge(e, dict(e, out=-0.5))[0] == "held"
    assert MO.judge(e, dict(e, out=2.0))[0] == "flung" and MO.judge(e, dict(e, flat=0.1))[0] == "lopsided"
    assert MO.judge(dict(e, rise=0.0), dict(e, rise=0.1))[0] == "agree"   # under the least move that counts
    assert MO.judge(e, dict(e))[0] == "agree"
    assert MO.judge(e, dict(e, turn=-2.0, bend=0.0))[0] == "straight"
    assert MO.judge(e, dict(e, turn=-24.0))[0] == "straight"            # the other way round is not Eternal's turn
    assert MO.judge(e, dict(e, spread=5.0))[0] == "wide" and MO.judge(e, dict(e, spread=1.5))[0] == "narrow"
    assert MO.judge(e, dict(e, speed=7.3))[0] == "fast" and MO.judge(e, dict(e, speed=2.0))[0] == "slow"
    straight = {"spread": 3.0, "out": 1.0, "rise": 1.0, "turn": 0.5, "bend": 0.0, "speed": 4.4, "flat": 0.9}
    assert MO.judge(straight, dict(straight))[0] == "agree"            # nothing to bend: nothing to miss


SPARKS = """{
	edit = {
		stages = {
			num = 1;
			item[0] = {
				newSystem = true;
				systemPropertiesNEW = {
					material = "effect/spark";
					lifeTime = { baseValue = 1.5; }
					cycles = 1;
					spawnMode = "PSPAWN_MODE_AMOUNT";
					cpuSpawnRate = { baseValue = 200; }
				}
				velocityConeNEW = {
					pitchAngle = { baseValue = 60; }
					jawAngle = { baseValue = 60; }
					speed = { baseValue = 6; }
				}
				sizeNEW = { size = { baseValue = 0.02; } }
				gravityNEW = { gravity = 9.8; }
				velocityFieldNEW = { drag = { baseValue = 1; } }
				collisionNEW = { collisionMode = "PCOLLISION_MODE_HARD_COLLISION"; elasticity = 0.25; }
			}
		}
	}
}"""


def _spark_rows(strip_collision: bool):
    etree = parse(SPARKS)
    ptree, out = _port(SPARKS)
    if strip_collision:                                      # the converter before R-FXD: no collision keys
        out.children = [c for c in out.children if c.key not in ("colorGPU", "isTransparencySorted")]
    ptree.find("edit", "stages").children.append(out)
    return MO.motion_rows("p", etree, ptree, count=160)


def test_sparks_that_fall_through_the_floor_are_named_and_bouncing_ones_agree():
    (row,) = _spark_rows(strip_collision=True)
    assert row.verdict == "through" and "pass under the surface" in row.why[0]
    assert row.eternal["below"] < 0.1 < row.port["below"]
    assert "collision" in row.forces and "collision" not in row.carried
    (row,) = _spark_rows(strip_collision=False)
    assert "collision" in row.carried and row.port["below"] < 0.1, row.why
    assert row.verdict == "agree", row.why
    # a stage that does not collide in Eternal (this fixture's embers have no collisionNEW) is flown with no surface
    (row,) = _rows(strip=False)
    assert "below" not in row.eternal and "below" not in row.port


def test_the_through_verdict():
    e = {"spread": 3.0, "out": 1.0, "rise": 1.0, "turn": 0.5, "bend": 0.0, "speed": 4.4, "flat": 0.9, "below": 0.02}
    assert MO.judge(e, dict(e, below=0.4))[0] == "through"
    assert MO.judge(e, dict(e, below=0.03))[0] == "agree"
    assert MO.judge(dict(e, below=0.3), dict(e, below=0.4))[0] == "agree"   # Eternal's go under as much


def _streaks(tangential: bool):
    np = pytest.importorskip("numpy")
    h, w = 180, 320
    lum = np.zeros((h, w))
    cx, cy = w / 2, h / 2
    for k in range(40):
        a = 2 * math.pi * k / 40
        r = 30 + (k * 7) % 45
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        dx, dy = (-math.sin(a), math.cos(a)) if tangential else (math.cos(a), math.sin(a))
        for t in range(-6, 7):
            for off in (-0.5, 0.5):
                px, py = int(round(x + dx * t - dy * off)), int(round(y + dy * t + dx * off))
                if 0 <= px < w and 0 <= py < h:
                    lum[py, px] = 1.0
    return lum, lum > 0.5


def test_the_frames_swirl_tells_streaks_that_point_at_the_centre_from_streaks_that_run_around_it():
    radial, _, _ = MO.swirl_of(*_streaks(False))
    around, size, centre = MO.swirl_of(*_streaks(True))
    assert radial < 0.25 and around > 0.75
    assert centre == pytest.approx((160, 90), abs=4) and 0.2 < size < 0.4


def test_the_directions_a_flight_would_show_through_a_camera_tell_eternals_from_a_straight_one():
    st = parse(EMBERS).find("edit", "stages", "item[0]")
    eye, emitter = (0.0, 7.6, 1.6), (0.0, 0.0, 0.0)              # side on, as a player sees the effect
    ef = MO.eternal_flight(st, count=400)
    eternal = MO.predicted(ef, eye, emitter, 0.4)
    _, bare = _port(EMBERS, strip_motion=True)
    _, moved = _port(EMBERS, strip_motion=False)
    straight = MO.predicted(MO.port_flight(bare, ef.span, count=400), eye, emitter, 0.4)
    carried = MO.predicted(MO.port_flight(moved, ef.span, count=400), eye, emitter, 0.4)
    assert abs(sum(eternal["directions"]) - 1) < 0.02 and len(eternal["directions"]) == MO.BINS
    # a straight flight out of the cone keeps its streaks upright; Eternal's drag and vortex lay them over
    assert sum(straight["directions"][4:8]) > sum(eternal["directions"][4:8]) + 0.15
    assert MO.apart(eternal["directions"], straight["directions"]) > MO.TELL
    assert MO.apart(eternal["directions"], carried["directions"]) < MO.apart(eternal["directions"], straight["directions"])
    # what a recording's directions say
    assert "do not tell" in MO.frames_verdict({"directions": carried["directions"]}, eternal, straight)   # both even
    assert "do not move as Eternal's do" in MO.frames_verdict({"directions": straight["directions"]}, eternal, straight)
    assert "cannot tell" in MO.frames_verdict({"directions": eternal["directions"]}, eternal, dict(eternal))
    assert MO.frames_verdict({"directions": None}, eternal, straight).startswith("no directions")
    # even directions against a flight that is even from here: no verdict by direction
    even = [1.0 / MO.BINS] * MO.BINS
    lean = [0.4] + [0.6 / (MO.BINS - 1)] * (MO.BINS - 1)
    assert "do not tell" in MO.frames_verdict({"directions": even}, {"directions": even}, {"directions": lean})
    assert MO.frames_verdict({"directions": lean}, {"directions": lean}, {"directions": even}).endswith("move as Eternal's do")


def test_the_frames_directions_are_the_way_the_streaks_run():
    np = pytest.importorskip("numpy")
    lum = np.zeros((120, 200))
    for k in range(12):                                          # streaks rising to the right at 45 degrees
        x0, y0 = 20 + k * 13, 100 - (k % 4) * 8
        for t in range(14):
            lum[y0 - t, x0 + t] = lum[y0 - t, x0 + t + 1] = 1.0
    _, _, _, dirs = MO.frame_motion(lum, lum > 0.5)
    share = [d / sum(dirs) for d in dirs]
    assert share[2] + share[3] > 0.8                             # 30 to 60 degrees, counter-clockwise from level
    flipped = lum[:, ::-1]
    _, _, _, dirs = MO.frame_motion(flipped, flipped > 0.5)
    share = [d / sum(dirs) for d in dirs]
    assert share[8] + share[9] > 0.8                             # 120 to 150 degrees


def test_the_frames_spread_is_judged_against_both_flights_and_a_flight_that_does_not_spread_is_named():
    st = parse(EMBERS).find("edit", "stages", "item[0]")
    eye, emitter = (0.0, 7.6, 1.6), (0.0, 0.0, 0.0)
    ef = MO.eternal_flight(st, count=400, span=10.0, scale=1.7)
    _, moved = _port(EMBERS, strip_motion=False)
    good = MO.port_flight(moved, 10.0, count=400, scale=1.7)
    sp = moved.find("speed", "speed")
    sp.children = [c for c in sp.children if c.key == "speed[0]"]
    flat = MO.port_flight(moved, 10.0, count=400, scale=1.7)
    at = lambda f, t: MO.predicted_spread(f, eye, emitter, t)
    assert at(ef, 0.4)["height"] > at(ef, 0.1)["height"] + 0.5 and at(ef, 0.4)["width"] > at(ef, 0.1)["width"]
    assert at(flat, 0.4)["height"] < at(flat, 0.1)["height"] + 0.2            # x only: no rise
    frames = lambda f: [dict(t=ms, pixels=100, **{k: v for k, v in at(f, ms / 1000).items() if k != "alive"}) for ms in (100, 200, 300, 400)]
    said = MO.spread_verdict(frames(good), ef, flat, eye, emitter)
    assert said["verdict"].endswith("spread as Eternal's do") and "do not" not in said["verdict"] and len(said["rows"]) == 4
    said = MO.spread_verdict(frames(flat), ef, flat, eye, emitter)
    assert said["verdict"].endswith("the particles do not spread as Eternal's do") and said["to_port"] < said["to_eternal"]
    assert MO.spread_verdict([{"t": 100, "pixels": 3}], ef, flat, eye, emitter)["verdict"].startswith("too few frames")
