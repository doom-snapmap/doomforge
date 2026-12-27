"""Eternal's NEW-system forces as Snapmap+'s simulated motion (rules/effects/motion.py), and the stage the rebuild
writes for a stage that carries them."""

from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.effects import particle_motion as PM
from mounts.sdk.doom2016.units import UNITS_PER_METRE as M
from mounts.doom_eternal.eternal.rules.effects import fxbuild as F
from mounts.doom_eternal.eternal.rules.effects import motion as MO

VAR = "modifiers = { num = 1; item[0] = { className = \"idParticleScalarModifierVariance\"; object = { variance = %s; } } }"
EMBERS = """{
	item[0] = {
		newSystem = true;
		systemPropertiesNEW = {
			material = "effect/debris/ash_clump";
			lifeTime = { baseValue = 0.4; %s }
			cycles = 1;
			spawnMode = "PSPAWN_MODE_AMOUNT";
			cpuSpawnRate = { baseValue = 1600; }
			emissionTime = 0.1;
			alignment = "PALIGN_TYPE_VELOCITY_STRETCH";
		}
		velocityConeNEW = {
			pitchAngle = { baseValue = 40; %s }
			jawAngle = { baseValue = 40; %s }
			speed = { baseValue = 4; %s }
		}
		sizeNEW = {
			size = { baseValue = 0.02; }
			stretch = { baseValue = 0.01; }
		}
		vortexNEW = {
			velocity = 5;
			drag = 1;
		}
		brownianMotionNEW = {
			factor = { baseValue = 2; }
		}
		collisionNEW = {
			collisionMode = "PCOLLISION_MODE_HARD_COLLISION";
			kill = false;
			flowDrag = 30;
			flowRadius = 1;
		}
	}
}""" % (VAR % "2", VAR % "1", VAR % "1", VAR % "2")


class _Ctx:
    def __init__(self):
        self.dropped, self.notes = [], []
        self.src = None

    def drop(self, decl, t16, key, value, src, reason):
        self.dropped.append((key, value, reason))

    def note(self, subject, eternal, built):
        self.notes.append((subject, eternal, built))


def _stage(body: str):
    return parse("{ item[0] = { newSystem = true; systemPropertiesNEW = { material = \"m\"; } %s } }" % body).get("item[0]")


def test_a_variance_runs_both_ways_about_the_base():
    s = parse("{ x = { baseValue = 4; %s } }" % (VAR % "2")).get("x")
    assert MO.variance_range(s, 4.0) == (-4.0, 12.0)
    s = parse("{ x = { baseValue = 0.1; %s } }" % (VAR % "0.35")).get("x")
    assert MO.variance_range(s, 0.1) == pytest.approx((0.065, 0.135))
    assert MO.variance_range(None, 3.0) == (3.0, 3.0)
    # a random modifier is a factor between its min and max; the text leaves the default min 0 out
    s = parse('{ x = { baseValue = 0.2; modifiers = { num = 1; item[0] = { className = "idParticleScalarModifierRandom"; '
              'object = { min = 0.1; max = 10; } } } } }').get("x")
    assert MO.variance_range(s, 0.2) == pytest.approx((0.02, 2.0))
    s = parse('{ x = { baseValue = 1; modifiers = { num = 1; item[0] = { className = "idParticleScalarModifierRandom"; '
              'object = { max = 360; } } } } }').get("x")
    assert MO.variance_range(s, 1.0) == (0.0, 360.0)


def test_the_embers_forces_with_the_resets_defaults():
    m, lost = MO.new_motion(parse(EMBERS).get("item[0]"), M)
    assert m.vortex_axis == (0.0, 0.0, 1.0) and m.vortex_falloff == pytest.approx(10 * M)      # the reset's axis and falloff
    assert m.vortex_speed == 5 and m.vortex_drag == 1 and m.brownian == pytest.approx(2 * M)
    assert MO.forces(m) == ["vortex", "brownian", "collision"] and m.moves()
    assert lost == ["collision with the scene's depth (drawn against the surfaces under and behind the emitter)"]
    # the embers' hard collision at the reset's defaults; their kill is off (kill = false)
    assert m.collide_thickness == pytest.approx(2 * M) and (m.collide_elasticity, m.collide_restitution) == (0.5, 0.5)
    assert (m.collide_penetration, m.collide_speed) == (0.0, 0.0)
    # in Eternal's own metres for the audit
    assert MO.new_motion(parse(EMBERS).get("item[0]"), 1.0)[0].vortex_falloff == 10


def test_each_force_block_by_its_command():
    m, lost = MO.new_motion(_stage("velocityFieldNEW = { velocity = { x = 2; } drag = { baseValue = 1.7; } } gravityNEW = { gravity = 10; } "
                                   "accelerationNEW = { acceleration = { z = -1.905; } }"), M)
    assert m.wind == pytest.approx((2 * M, 0, 0)) and m.wind_drag == 1.7
    assert m.accel == pytest.approx((0, 0, (-1.905 - 10) * M))              # gravity is the world acceleration (0, 0, -g)
    assert MO.forces(m) == ["drag", "acceleration"] and lost == []
    m, _ = MO.new_motion(_stage("vortexGridNEW = { speed = 0.1; scale = { baseValue = 0.5; } drag = { baseValue = 0.07; } "
                                "factor = { baseValue = 952.5; } }"), M)
    assert (m.noise_speed, m.noise_drag) == (0.1, 0.07) and m.noise_scale == pytest.approx(0.5 / M)
    assert m.noise_strength == pytest.approx(952.5 * M)
    # a vortex grid, a velocity field or a vortex without drag emits no command in Eternal
    m, _ = MO.new_motion(_stage("vortexGridNEW = { factor = { baseValue = 50; } } vortexNEW = { velocity = 5; } "
                                "velocityFieldNEW = { velocity = { x = 2; } }"), M)
    assert MO.forces(m) == [] and not m.moves()
    # an attractor: a point is a place (a length), an axis a direction; a target the game supplies is not carried
    m, _ = MO.new_motion(_stage('attractorNEW = { type = "PATTRACT_TYPE_POINT"; factor = 20; radius = 3; }'), M)
    assert (m.attract_kind, m.attract_strength, m.attract_radius) == pytest.approx((1.0, 20 * M, 3 * M))
    assert m.attract_at == pytest.approx((0, 0, 0.02 * M))                  # the reset's position
    m, _ = MO.new_motion(_stage('attractorNEW = { type = "PATTRACT_TYPE_AXIS"; factor = -1; radius = 2; position = { z = 1; } }'), M)
    assert m.attract_kind == 2.0 and m.attract_at == (0.0, 0.0, 1.0)
    m, lost = MO.new_motion(_stage('attractorNEW = { type = "PATTRACT_TYPE_TARGET"; factor = 1; }'), M)
    assert m.attract_kind == 0 and lost == ["attractor PATTRACT_TYPE_TARGET"]
    # the emitter drag with its ramp over the particle's life
    m, lost = MO.new_motion(_stage("emitterDragNEW = { drag = { baseValue = 5; modifiers = { num = 1; item[0] = { className = "
                                   "\"idParticleScalarModifierLinearRamp\"; object = { initialValue = 1; finalValue = 0; } } } } "
                                   "influenceRadius = { baseValue = 2; } }"), M)
    assert (m.emitter_drag0, m.emitter_drag1) == (5.0, 0.0) and m.emitter_drag_radius == pytest.approx(2 * M)
    assert lost == ["the emitter's own velocity in the emitter drag (taken at rest)"]


def test_2016s_cone_has_the_mean_polar_angle_of_eternals():
    a = MO.cone_angle((40, 40), (40, 40))
    assert 55 < a < 60                      # Eternal's reaches 40 degrees, densest at its rim: mean 28.7
    assert MO.cone_angle((0, 80), (0, 80)) == pytest.approx(61.4, abs=0.5)
    assert MO.cone_angle((10, 10), (10, 10)) < MO.cone_angle((20, 20), (20, 20))


def test_a_stage_with_forces_is_written_with_simulated_motion():
    ctx = _Ctx()
    out = F._rebuild_new(ctx, parse(EMBERS).get("item[0]"), "embers", "particle/embers", {})
    m = PM.read(out)
    assert m is not None and MO.forces(m) == ["vortex", "brownian", "collision"]
    assert out.get("isTransparencySorted") is None               # the game derives it from the material (R-GK5)
    assert m.vortex_falloff == pytest.approx(10 * M, rel=1e-5) and m.brownian == pytest.approx(2 * M, rel=1e-5)
    # the speed runs -4 .. 12 m/s per particle: its mean size, 5 m/s, on 2016's three speed axes (2016 multiplies the
    # direction per axis; a launch on speed[0] alone moves along x only), the range as the launch speed factor; the
    # stretch is 1 / the mean
    speeds = [out.find("speed", "speed", "speed[%d]" % i) for i in range(3)]
    assert all(sp is not None and float(sp.scalar("val0")) == float(sp.scalar("val1")) == pytest.approx(5 * M, rel=1e-5) for sp in speeds)
    assert (m.launch_lo, m.launch_hi) == pytest.approx((-0.8, 2.4)) and m.stretch == pytest.approx(1 / (5 * M), rel=1e-4)
    # three quarters of the 1,600 live (0.4 x (1 +- 2) s), from 0 to 1.2 s; the cone at the mean polar angle
    assert out.scalar("systemProperties", "totalParticles") == "1200"
    assert float(out.scalar("direction", "parms", "parms[0]")) == pytest.approx(61.4, abs=0.5)
    assert out.get("gravity") is None and out.get("acceleration") is None
    said = {n[0]: n[2] for n in ctx.notes}
    assert "vectorFieldGPU.repeat" in said["particle simulated motion"]
    assert any(n[1].endswith("not carried") and "collision with the scene" in n[2] for n in ctx.notes)
    assert ctx.dropped == []


def test_a_stage_is_simulated_when_2016s_keys_cannot_say_its_flight_and_a_mesh_per_particle_never():
    # gravity alone, and a stage with no force: 2016's own keys (gravity at half: 2016 adds gravity x age^2)
    out = F._rebuild_new(_Ctx(), _stage("gravityNEW = { gravity = 30; }"), "x", "particle/x")
    assert PM.read(out) is None and float(out.scalar("gravity", "gravity", "val0")) == pytest.approx(30 * M / 2, rel=1e-5)
    assert PM.read(F._rebuild_new(_Ctx(), _stage(""), "x", "particle/x")) is None
    # a speed that differs per particle, alone, needs the launch speed factor; gravity then rides as the acceleration
    out = F._rebuild_new(_Ctx(), _stage("gravityNEW = { gravity = 30; } velocityConeNEW = { speed = { baseValue = 4; %s } }" % (VAR % "0.5")),
                         "x", "particle/x")
    m = PM.read(out)
    assert (m.launch_lo, m.launch_hi) == pytest.approx((0.5, 1.5)) and out.get("gravity") is None
    assert m.accel == pytest.approx((0, 0, -30 * M), rel=1e-5)
    # a mesh per particle is not moved by the product: 2016's gravity key at half (2016 adds gravity x age^2), the
    # speed's mean size on the three axes, a velocity sphere as every direction at two thirds of its radius
    mesh = parse('{ item[0] = { newSystem = true; systemPropertiesNEW = { material = "m"; staticData = "models/x.lwo"; } '
                 'gravityNEW = { gravity = 30; } velocitySphereNEW = { radius = { baseValue = 3; } } '
                 'velocityFieldNEW = { drag = { baseValue = 3; } } } }').get("item[0]")
    ctx = _Ctx()
    out = F._rebuild_new(ctx, mesh, "x", "particle/x")
    assert PM.read(out) is None
    assert float(out.scalar("gravity", "gravity", "val0")) == pytest.approx(30 * M / 2, rel=1e-5)
    assert out.scalar("direction", "parms", "parms[0]") == "180"
    assert [float(out.scalar("speed", "speed", "speed[%d]" % i, "val0")) for i in range(3)] == pytest.approx([2 * M] * 3, rel=1e-5)
    assert any("on a mesh particle: drag" in n[2] for n in ctx.notes)
    out = F._rebuild_new(_Ctx(), _stage("gravityNEW = { gravity = 30; } velocityFieldNEW = { drag = { baseValue = 3; } }"), "x", "particle/x")
    m = PM.read(out)
    assert out.get("gravity") is None and m.accel == pytest.approx((0, 0, -30 * M), rel=1e-5) and m.wind_drag == 3
    # an acceleration needs the simulation too (2016's own key adds acceleration x age, a velocity)
    out = F._rebuild_new(_Ctx(), _stage("accelerationNEW = { acceleration = { z = -5; } }"), "x", "particle/x")
    assert PM.read(out).accel == pytest.approx((0, 0, -5 * M), rel=1e-5)


def test_every_launch_velocity_a_stage_adds_is_carried():
    # a cone and a velocity sphere: the cone is 2016's (its speed on all three axes), the sphere Snapmap+'s launch ball
    out = F._rebuild_new(_Ctx(), _stage("velocityConeNEW = { pitchAngle = { baseValue = 10; } jawAngle = { baseValue = 10; } "
                                        "speed = { baseValue = 1; } } velocitySphereNEW = { radius = { baseValue = 3; } }"), "x", "particle/x")
    m = PM.read(out)
    assert m.launch == pytest.approx(3 * M, rel=1e-5) and (m.launch_lo, m.launch_hi) == (0.0, 0.0)
    assert [float(out.scalar("speed", "speed", "speed[%d]" % i, "val0")) for i in range(3)] == pytest.approx([M] * 3, rel=1e-5)
    # a velocity sphere and a constant velocity: the launch ball, and the constant as 2016's acceleration key in the
    # emitter's axes (acceleration x age), which the product measures as part of the launch velocity
    out = F._rebuild_new(_Ctx(), _stage("velocitySphereNEW = { radius = { baseValue = 3; } } "
                                        "velocityOffsetNEW = { offsetZ = { baseValue = 2; } }"), "x", "particle/x")
    assert PM.read(out).launch == pytest.approx(3 * M, rel=1e-5) and out.get("direction") is None
    assert float(out.scalar("acceleration", "acceleration", "acceleration[2]", "val0")) == pytest.approx(2 * M, rel=1e-5)
    assert out.scalar("acceleration", "acceleration", "acceleration[0]", "val0") is None and out.scalar("acceleration", "world") is None
    # a sphere surface's own velocity: away from its centre at its size x the scale
    out = F._rebuild_new(_Ctx(), _stage('spawnDistributionNEW = { type = "PDIST_GPU_SPHERE_SURFACE"; size = { size[0] = { baseValue = 0.1; } '
                                        'size[1] = { baseValue = 0.1; } size[2] = { baseValue = 0.1; } } velocityScale = 25; }'), "x", "particle/x")
    assert out.scalar("direction", "type") == '"PDIR_OUTWARD"'
    assert [float(out.scalar("speed", "speed", "speed[%d]" % i, "val0")) for i in range(3)] == pytest.approx([2.5 * M] * 3, rel=1e-5)
    # a place offset on every axis
    out = F._rebuild_new(_Ctx(), _stage("offsetNEW = { offsetX = { baseValue = 1; } offsetZ = { baseValue = 0.5; } }"), "x", "particle/x")
    assert float(out.scalar("offset", "offset", "offset[0]", "val0")) == pytest.approx(M, rel=1e-5)
    assert float(out.scalar("offset", "offset", "offset[2]", "val0")) == pytest.approx(0.5 * M, rel=1e-5)
    assert out.scalar("offset", "offset", "offset[1]", "val0") is None


RAMP = 'modifiers = { num = 1; item[0] = { className = "idParticleScalarModifierLinearRamp"; object = { initialValue = %s; finalValue = %s; } } }'


def test_a_scalar_without_a_base_value_holds_the_stage_resets():
    # overbright 1, opacity 1, size 0.02 m (the reset): a ramp on an unwritten base is a ramp on that default
    carry = {}
    out = F._rebuild_new(_Ctx(), _stage("colorNEW = { overbright = { %s } opacity = { %s } } sizeNEW = { size = { %s } }" % (
        RAMP % ("3", "0"), RAMP % ("1", "0"), VAR % "0.5")), "x", "particle/x", carry)
    assert carry == {"overbright": 3.0}                               # the ramp's peak on a base of 1
    a = out.find("colorAttributes", "baseColor", "baseColor[3]")
    assert (a.scalar("val0"), a.scalar("val1"), a.scalar("calcType")) == ("1", "0", '"PARTICLE_CALC_PARAMETRIC_EVAL"')
    s0 = out.find("size", "size", "size[0]")
    assert float(s0.scalar("val0")) == pytest.approx(0.01 * M, rel=1e-5) and float(s0.scalar("val1")) == pytest.approx(0.03 * M, rel=1e-5)
    # a stage with no size at all is the reset's 0.02 m, not 2016's 4 units
    out = F._rebuild_new(_Ctx(), _stage(""), "x", "particle/x")
    assert float(out.scalar("size", "size", "size[0]", "val0")) == pytest.approx(0.02 * M, rel=1e-5)
