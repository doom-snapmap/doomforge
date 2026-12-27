"""mounts.doom_eternal.eternal.rules.gore.expected: the expected wound table is read from Eternal's data by rule (G2)."""
import numpy as np

from mounts.doom_eternal.eternal.rules.gore import expected as X
from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.units import UNITS_PER_METRE

MD6 = '''md6Def {
	edit {
		goreWoundHitGroup "arm_lower_left" {
			arm_lower_lf {
				offset ( 0.000000 0.000000 1.000000 )
				radius 0.550000
			}
			arm_lower_lf {
				offset ( 0.000000 0.000000 0.355843 )
				radius 0.600000
			}
		}
		goreWoundHitGroup "head" {
			head_part01_md {
				offset ( 0.000000 0.000000 0.000000 )
				radius 0.500000
			}
		}
'''


def test_hit_spheres_are_read_per_group_with_joint_offset_and_radius():
    s = X.hit_spheres(MD6)
    assert [x["radius_m"] for x in s["arm_lower_left"]] == [0.55, 0.6]
    assert s["arm_lower_left"][0] == {"joint": "arm_lower_lf", "offset_m": [0.0, 0.0, 1.0], "radius_m": 0.55}
    assert len(s["head"]) == 1


def test_a_sphere_goes_to_the_bind_pose_and_2016_adds_the_joint_radius_to_w():
    # inverse bind: x_joint = R x_model + t; a joint 2 m up the z axis, unrotated
    bind = {"arm_lower_lf": (np.eye(3), np.array([0.0, 0.0, -2.0]))}
    got = X.bind_sphere({"joint": "arm_lower_lf", "offset_m": [0.0, 0.0, 1.0], "radius_m": 0.55}, bind)
    assert got["centre"] == [0.0, 0.0, round(3.0 * UNITS_PER_METRE, 4)]
    assert abs(got["radius"] - 0.6 * UNITS_PER_METRE) < 1e-3
    assert abs(got["w"] - (0.6 * UNITS_PER_METRE - X.GORE_JOINT_RADIUS)) < 1e-3


def test_a_wound_without_flags_does_not_open_alive_and_a_wound_with_the_flag_does():
    tree = parse('{ edit = { woundType = "GORETYPE_SMALL_WOUND"; damageRequirements = { woundHitGroup = "head"; '
                 'damageRange = { minRange = 690; } } visuals = { meshKits = { num = 1; item[0] = "k"; } } } }')
    alive = parse('{ edit = { woundType = "GORETYPE_SMALL_WOUND"; woundFlags = "WOUND_FLAGS_ALLOW_WHEN_ALIVE"; '
                  'damageRequirements = { woundHitGroup = "arm_lower_left"; damageRange = { minRange = 3000; } } } }')
    container = parse('{ edit = { wounds = { num = 2; item[0] = "x/plain"; item[1] = "x/alive"; } } }')
    t = X.table("x", "c", container, {"plain": tree, "alive": alive}, MD6, None, ["origin"])
    rows = {r["wound"]: r for r in t["wounds"]}
    assert rows["plain"]["alive"] is False and rows["alive"]["alive"] is True
    assert rows["plain"]["threshold"] == 690.0 and rows["plain"]["shows"] == ["k"]
    assert len(rows["alive"]["spheres"]) == 2 and t["living"] == ["alive"]


HIT_TEST = MD6.replace("goreWoundHitGroup", "hitTestGroup")


def test_hit_test_shapes_are_read_and_a_wound_is_struck_through_every_shape_over_its_spheres():
    """R-SO1: Eternal counts any damage inside a wound's spheres; 2016 counts a hit for the wound only through a joint of
    its damage groups, and a shot into the spheres meets one of the shapes that overlap them first."""
    shapes = X.hit_test_spheres(HIT_TEST)
    assert [r["joint"] for r in shapes["arm_lower_left"]] == ["arm_lower_lf", "arm_lower_lf"]
    wound = [{"centre": [0.0, 0.0, 0.0], "radius": 10.0}]
    near = [{"centre": [15.0, 0.0, 0.0], "radius": 6.0, "joint": "spine_part04_md"},
            {"centre": [0.0, 0.0, 5.0], "radius": 2.0, "joint": "spine_part03_md"},
            {"centre": [40.0, 0.0, 0.0], "radius": 6.0, "joint": "arm_upper_rt"}]
    assert X.struck_joints(wound, near) == ["spine_part04_md", "spine_part03_md"]
