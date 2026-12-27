"""Snapmap+'s simulated particle motion as data (doom2016/effects/particle_motion.py): the decl keys a CPU stage
asks with, and the integrator, which is the product's arithmetic (the numbers below are also the expected values of
the product's tests/particlemotion_test.c: the two must stay equal)."""

from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import Node
from mounts.sdk.doom2016.effects import particle_motion as PM

FR = PM.Frame(origin=(100.0, 200.0, 50.0))
P0, V0 = (163.0, 200.0, 76.0), (100.0, 40.0, 200.0)
VORTEX = dict(vortex_axis=(0.0, 0.0, 1.0), vortex_falloff=524.934, vortex_speed=5.0, vortex_drag=1.0)
# run(m, FR, seed 12345, age 0.8, life 1.2, P0, V0): the same table as the product's test
CASES = [
    (PM.Motion(wind=(30.0, 0.0, 0.0), wind_drag=3.0, accel=(0.0, 0.0, -525.0)), (207.8104, 211.8917, 47.4842), (35.9680, 3.4103, -143.0284)),
    (PM.Motion(**VORTEX), (186.4942, 320.4793, 185.8152), (-88.1071, 244.5332, 89.2620)),
    (PM.Motion(brownian=104.9868), (255.6057, 227.5038, 200.3065), (149.3993, 29.4894, 122.9720)),
    (PM.Motion(noise_speed=0.8, noise_scale=0.019, noise_drag=2.0, noise_strength=2600.0, accel=(0.0, 0.0, 1050.0)),
     (239.2062, 168.8899, 363.7298), (-22.3358, -79.0408, 493.7647)),
    (PM.Motion(attract_kind=1.0, attract_strength=1050.0, attract_radius=157.5, attract_at=(0.0, 0.0, 52.5)),
     (43.0659, 202.1145, 139.2448), (-159.9304, -42.4805, -189.8022)),
    (PM.Motion(attract_kind=2.0, attract_strength=-52.5, attract_radius=105.0, attract_at=(0.0, 0.0, 1.0)),
     (252.6713, 232.8837, 236.0000), (121.0894, 42.5561, 200.0000)),
    (PM.Motion(attract_kind=3.0, attract_strength=300.0, attract_radius=105.0, attract_at=(0.0, 0.0, 1.0)),
     (243.0000, 232.0000, 166.6184), (100.0000, 40.0000, 46.7679)),
    (PM.Motion(emitter_drag0=5.0, emitter_drag1=0.0, emitter_drag_radius=105.0), (198.6844, 214.2737, 147.3687), (24.6156, 9.8462, 49.2312)),
    (PM.Motion(brownian=104.9868, **VORTEX), (199.6179, 321.3162, 159.0416), (-44.1007, 249.1868, 38.5853)),
]


def test_each_force_gives_the_numbers_the_products_test_expects():
    for m, p_want, v_want in CASES:
        p, v = PM.run(m, FR, 12345, 0.8, 1.2, P0, V0)
        assert p == pytest.approx(p_want, abs=2e-3) and v == pytest.approx(v_want, abs=2e-3)


def test_no_force_is_a_straight_flight_and_an_acceleration_the_closed_form():
    p, v = PM.run(PM.Motion(), FR, 1, 0.8, 1.2, P0, V0)
    assert p == pytest.approx([P0[i] + V0[i] * 0.8 for i in range(3)]) and v == pytest.approx(V0)
    p, v = PM.run(PM.Motion(accel=(0.0, 0.0, -800.0)), FR, 1, 0.8, 1.2, P0, V0)
    assert p[2] == pytest.approx(P0[2] + V0[2] * 0.8 - 800 * 0.32) and v[2] == pytest.approx(V0[2] - 640)
    assert PM.run(PM.Motion(**VORTEX), FR, 1, 0.0, 1.2, P0, V0) == (list(P0), list(V0))


def test_a_particle_is_in_the_same_place_whenever_it_is_asked_and_a_path_is_one_pass_of_the_same_places():
    m = CASES[-1][0]
    assert PM.run(m, FR, 777, 0.5, 1.2, P0, V0) == PM.run(m, FR, 777, 0.5, 1.2, P0, V0)
    assert PM.run(m, FR, 778, 0.5, 1.2, P0, V0)[0] != pytest.approx(PM.run(m, FR, 777, 0.5, 1.2, P0, V0)[0], abs=1e-3)
    times = [0.0, 0.1, 0.33, 0.5, 0.8, 1.1]
    assert PM.path(m, FR, 777, 1.2, P0, V0, times) == [PM.run(m, FR, 777, t, 1.2, P0, V0)[0] for t in times]


def test_the_step_is_the_life_over_96_between_a_sixtieth_and_a_twentieth_of_a_second():
    assert PM.step_of(0.4) == pytest.approx(1 / 60) and PM.step_of(3.0) == pytest.approx(0.03125) and PM.step_of(9.0) == 0.05


def test_a_stage_asks_through_its_gpu_blocks_and_reads_back_what_was_written():
    stage = Node("item[0]", children=[])
    m = PM.Motion(accel=(0.0, 0.0, -525.0), wind=(1.0, 2.0, 3.0), wind_drag=1.7, vortex_axis=(0.0, 0.0, 1.0),
                  vortex_falloff=524.934, vortex_speed=5.0, vortex_drag=1.0, noise_speed=0.8, noise_scale=0.019,
                  noise_drag=2.0, noise_strength=2600.0, brownian=105.0, stretch=0.00381, attract_kind=1.0,
                  attract_strength=1050.0, attract_radius=157.5, attract_at=(0.0, 0.0, 52.5), emitter_drag0=5.0,
                  emitter_drag1=0.5, emitter_drag_radius=105.0)
    PM.write(stage, m)
    assert stage.scalar("vectorFieldGPU", "repeat") == "true"                    # the opt-in
    assert stage.scalar("vectorFieldGPU", "initialRotation", "yaw") == "5"       # the vortex's angular speed
    assert stage.scalar("accelerationGPU", "acceleration", "z") == "-525"
    assert stage.scalar("physicsGPU", "massVariation") == "105"
    assert PM.read(stage) == m
    # a second write replaces the first; a stage that does not ask, and a GPU stage, are not read
    PM.write(stage, PM.Motion(brownian=10.0))
    assert PM.read(stage) == PM.Motion(brownian=10.0) and stage.get("accelerationGPU") is None
    assert PM.read(Node("item[1]", children=[])) is None
    gpu = Node("item[2]", children=[])
    PM.write(gpu, PM.Motion(brownian=10.0))
    from mounts.sdk.doom2016.decls.build import kv
    gpu.children.append(kv("gpuStage", "true"))
    assert PM.read(gpu) is None


def test_moves_says_whether_any_force_is_on():
    assert not PM.Motion().moves() and not PM.Motion(stretch=0.01).moves()
    assert PM.Motion(brownian=1.0).moves() and PM.Motion(accel=(0, 0, -1)).moves() and PM.Motion(**VORTEX).moves()
    assert not PM.Motion(vortex_speed=5.0).moves()                 # a vortex without drag is no force (as in Eternal)


def test_the_launch_speed_factor_is_one_number_per_particle_and_keeps_the_direction():
    m = PM.Motion(launch_lo=-0.8, launch_hi=2.4)
    v = PM.launch_velocity(m, 12345, (1.0, 2.0, 3.0))
    assert v == PM.launch_velocity(m, 12345, (1.0, 2.0, 3.0))                 # the same for the same seed
    assert v[1] / v[0] == pytest.approx(2.0) and v[2] / v[0] == pytest.approx(3.0)
    assert -0.8 <= v[0] <= 2.4 and v != PM.launch_velocity(m, 54321, (1.0, 2.0, 3.0))
    assert PM.launch_velocity(PM.Motion(launch_lo=0.5, launch_hi=0.5), 7, (1.0, 2.0, 3.0)) == pytest.approx((0.5, 1.0, 1.5))
    out = Node("item[0]", children=[])
    PM.write(out, m)
    back = PM.read(out)
    assert (back.launch_lo, back.launch_hi) == pytest.approx((-0.8, 2.4)) and m.moves()


def test_the_emitters_scale_multiplies_each_step_and_not_the_velocity():
    p0, v0 = (163.0, 200.0, 76.0), (100.0, 40.0, 200.0)
    g = PM.Motion(accel=(0.0, 0.0, -800.0))
    p, v = PM.run(g, FR, 1, 0.8, 1.2, p0, v0, 1.7)
    assert p == pytest.approx([p0[i] + v0[i] * 0.8 * 1.7 + (-800.0 * 0.32 * 1.7 if i == 2 else 0.0) for i in range(3)], rel=1e-5)
    assert v[2] == pytest.approx(v0[2] - 640.0, rel=1e-5)
    # the forces see the scaled places: a vortex turns a scaled flight further than an unscaled one
    turn = PM.Motion(**VORTEX)
    far, _ = PM.run(turn, FR, 1, 0.8, 1.2, p0, v0, 1.7)
    near, _ = PM.run(turn, FR, 1, 0.8, 1.2, p0, v0, 1.0)
    assert far != pytest.approx(near)
    assert PM.scale_of((1.7, 1.7, 1.7)) == 1.7 and PM.scale_of((0.0, 0.0, 0.0)) == 1.0 and PM.scale_of((1e9, 1.0, 1.0)) == 1.0


# ---------------------------------------------------------------------------------------- collision with the scene
FLOOR = (((0.0, 0.0, 1.0), 40.0),)
WALL = (((-1.0, 0.0, 0.0), -180.0),)
G = (0.0, 0.0, -1050.0)
# run_ex(m, FR, seed 12345, age 0.8, life 1.2, P0, V0, scale 1, planes): the same table as the product's test
HITS = [
    ("bounce", PM.Motion(accel=G, collide_thickness=104.987), FLOOR,
     (223.8333, 224.3333, 43.6667), (25.0, 10.0, -29.0625), False),
    ("bounce, wall", PM.Motion(accel=G, collide_thickness=104.987), FLOOR + WALL,
     (167.1667, 214.6667, 41.6510), (-6.25, 5.0, -73.5938), False),
    ("drag", PM.Motion(accel=G, wind_drag=3.0, collide_thickness=104.987, collide_elasticity=0.25, collide_restitution=1.0),
     FLOOR, (188.8063, 210.3225, 41.4194), (0.0796, 0.0318, 2.7067), False),
    ("kill", PM.Motion(accel=G, wind_drag=6.0, collide_thickness=104.987, collide_penetration=1.05, collide_speed=7.39,
                       collide_elasticity=0.25), FLOOR, (178.2798, 206.1119, 40.6895), (0.0045, 0.0018, -6.6129), True),
]


@pytest.mark.parametrize("name,m,planes,p,v,dead", HITS, ids=[h[0] for h in HITS])
def test_collision_against_the_products_table(name, m, planes, p, v, dead):
    got_p, got_v, got_dead = PM.run_ex(m, FR, 12345, 0.8, 1.2, P0, V0, 1.0, planes)
    assert got_p == pytest.approx(p, abs=2e-3) and got_v == pytest.approx(v, abs=2e-3) and got_dead is dead


def test_a_bounce_is_eternals_response():
    # one step: the place ahead is 1 unit behind the floor, the particle steps back, its velocity is reflected
    # times the elasticity and keeps the restitution's share of its part along the normal
    m = PM.Motion(collide_thickness=10.0, collide_elasticity=0.5, collide_restitution=0.5)
    p, v = [0.0, 0.0, 1.0], [10.0, 0.0, -20.0]
    assert PM.collide(m, (((0.0, 0.0, 1.0), 0.0),), 0.0, 0.1, 1.0, p, v) is False
    assert p == pytest.approx([-1.0, 0.0, 3.0])
    assert v == pytest.approx([5.0, 0.0, 5.0])          # reflected (10, 0, 20) x 0.5, then the normal part x 0.5
    # deeper than the thickness: the surface is not this one (Eternal's depth test), no response
    p, v = [0.0, 0.0, -50.0], [0.0, 0.0, -20.0]
    assert PM.collide(m, (((0.0, 0.0, 1.0), 0.0),), 0.0, 0.1, 1.0, p, v) is False and v == [0.0, 0.0, -20.0]
    # younger than minimalLifeTime: passes
    m.collide_min_life = 0.5
    p, v = [0.0, 0.0, 1.0], [10.0, 0.0, -20.0]
    assert PM.collide(m, (((0.0, 0.0, 1.0), 0.0),), 0.4, 0.1, 1.0, p, v) is False and v == [10.0, 0.0, -20.0]


def test_without_planes_a_colliding_stage_flies_as_before():
    m = PM.Motion(accel=G, collide_thickness=104.987)
    assert PM.run(m, FR, 12345, 0.8, 1.2, P0, V0) == PM.run(PM.Motion(accel=G), FR, 12345, 0.8, 1.2, P0, V0)


def test_collision_keys_round_trip():
    stage = Node("item[0]", children=[])
    m = PM.Motion(vortex_drag=1.0, vortex_falloff=10.0, vortex_speed=5.0, collide_thickness=104.987, collide_min_life=0.2,
                  collide_penetration=1.05, collide_speed=7.39, collide_elasticity=0.25, collide_restitution=1.0,
                  collide_offset=2.0)
    PM.write(stage, m)
    assert stage.get("isTransparencySorted") is None        # derived from the material by the game (R-GK5)
    assert stage.scalar("colorGPU", "fadeColor", "x") == "104.987" and stage.scalar("physicsGPU", "elasticity") == "0.25"
    back = PM.read(stage)
    assert back.collides() and back.collide_min_life == pytest.approx(0.2) and back.collide_speed == pytest.approx(7.39)
    assert (back.collide_elasticity, back.collide_restitution, back.collide_offset) == pytest.approx((0.25, 1.0, 2.0))
    # a stage that does not collide writes none of it, and reads Eternal's defaults back
    stage = Node("item[0]", children=[])
    PM.write(stage, PM.Motion(vortex_drag=1.0))
    assert stage.get("colorGPU") is None and stage.get("isTransparencySorted") is None
    assert not PM.read(stage).collides() and PM.read(stage).collide_elasticity == 0.5
