import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_dark_ages.darkages import particle_kinematics, particle_stage, particles
from mounts.sdk.doom2016.effects import particle_motion
from mounts.sdk.doom2016.units import metres_to_units


@pytest.mark.parametrize("shape,expected", [("SPHERE", "-32766"), ("SPHERE_SURFACE", None), ("BOX", None)])
def test_only_the_authored_filled_sphere_uses_a_random_interior_radius(shape, expected):
    src = parse('{ spawnDistribution = { type = "PDIST_GPU_' + shape + '"; size = { '
                'size[0] = { baseValue = 2; } size[1] = { baseValue = 3; } size[2] = { baseValue = 5; } } } }')
    target = parse("{}")
    particle_kinematics.apply(src, target, False, {}, {})
    assert target.scalar("colorGPU", "initialOverbright") == expected
    for index, metres in enumerate((2, 3, 5)):
        for name in ("val0", "val1"):
            assert float(target.scalar("distribution", "size", f"size[{index}]", name)) == pytest.approx(metres_to_units(metres))


def test_screen_sized_velocity_sprite_retains_bounds_orientation_and_authored_force():
    src = parse("""{
        systemProperties = { alignment = "PALIGN_TYPE_VELOCITY"; }
        spawnDistribution = { type = "PDIST_GPU_SPHERE"; size = {
            size[0] = { baseValue = 200; } size[1] = { baseValue = 200; } size[2] = { baseValue = 200; }
        } }
        curlNoise = { force = { baseValue = 0.05; } }
        screenSize = { minPixels = 6; maxPixels = 18; }
    }""")
    target = parse("{}")
    limits = {}
    particle_kinematics.apply(src, target, False, {}, limits)
    assert target.scalar("orientation", "type") == '"POR_VIEW"'
    assert target.scalar("texAnimationGPU", "startFrame") == "-32767"
    assert target.scalar("colorGPU", "initialOverbright") == "-32766"
    assert [float(target.scalar("colorGPU", "finalColor", c)) for c in "xyzw"] == [6,18,1,1]
    assert float(target.scalar("bounds", "b", "b[0]", "x")) == pytest.approx(-metres_to_units(200))
    system = parse("{ bounds = { b = { b[0] = { x = -20000; } b[1] = { x = 12; } } } }")
    stages = parse("{ num = 1; }")
    target.key = "item[0]"
    stages.children.append(target)
    particles._include_screen_spawn_bounds(system, stages)
    assert float(system.scalar("bounds", "b", "b[0]", "x")) == -20000
    assert float(system.scalar("bounds", "b", "b[1]", "x")) == pytest.approx(metres_to_units(200))
    motion = particle_motion.read(target)
    assert motion.normalized_curl and motion.noise_strength == pytest.approx(metres_to_units(.05))
    assert motion.noise_scale == pytest.approx(.02 / metres_to_units(1),abs=0.00000051)
    assert "curlNoise.field" in limits


def test_a_mesh_or_an_invalid_interval_does_not_enable_the_screen_quad_writer():
    source = parse('{ screenSize = { minPixels = 6; maxPixels = 18; } }')
    assert particle_stage.screen_size(source, True) is None
    source.get("screenSize").set("maxPixels", "4")
    assert particle_stage.screen_size(source, False) is None
