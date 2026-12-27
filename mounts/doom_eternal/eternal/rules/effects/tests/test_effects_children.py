"""Eternal's child stages as Snapmap+'s parents and children (rules/effects/children.py)."""

from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.effects import particle_motion as PM
from mounts.sdk.doom2016.effects.particle_budget import split_over_budget
from mounts.doom_eternal.eternal.rules.effects import children as CH

ETERNAL = """{
	stages = {
		num = 3;
		item[0] = { stageName = "outward_sparks_new"; newSystem = true;
			spawnChildren1NEW = { condition = "PSPAWN_CONDITION_IN_TIMESPAN"; stage = "Spark_Trail_child"; duration = 1; rate = { baseValue = 100; } }
			spawnChildren2NEW = { condition = "PSPAWN_CONDITION_ON_BIRTH"; stage = "Spark_Trail_child"; }
		}
		item[1] = { stageName = "flash"; newSystem = true; }
		item[2] = { stageName = "Spark_Trail_child"; newSystem = true; systemPropertiesNEW = { maxGpuSpawnedParticles = 50; } }
	}
}"""

PORT = """{
	num = 3;
	item[0] = { stageName = "outward_sparks_new"; systemProperties = { totalParticles = 7; cycles = 1; particleLife = { val0 = 1; val1 = 1.5; } spawnBunching = 0; } }
	item[1] = { stageName = "flash"; systemProperties = { totalParticles = 1; } }
	item[2] = { stageName = "Spark_Trail_child"; systemProperties = { totalParticles = 1; particleLife = { val0 = 0.2; val1 = 0.3; } spawnBunching = 0; }
		gravity = { gravity = { val0 = -100; val1 = -100; } world = true; } }
}"""


def test_links_are_read_from_eternals_blocks_and_other_conditions_are_named():
    found, lost = CH.links(parse(ETERNAL).get("stages"))
    assert found == [{"parent": 0, "child": 2, "delay": 0.0, "duration": 1.0, "rate": 100.0, "pool": 50.0}]
    assert lost == ["item[0] spawnChildren2NEW: condition PSPAWN_CONDITION_ON_BIRTH (children are carried for IN_TIMESPAN)"]


def test_a_child_named_by_the_particles_instance_table():
    # how the Tyrant's particles name their stages: edit.instances, not a stageName on the child
    tree = parse(ETERNAL.replace('item[2] = { stageName = "Spark_Trail_child";', 'item[2] = {'))
    inst = parse('{ instances = { num = 1; item[0] = { type = "PARTICLE_STAGE_EMBEDDED"; name = "Spark_Trail_child"; '
                 'stageIndex = 2; } } }').get("instances")
    assert CH.links(tree.get("stages"))[0] == []
    found, _ = CH.links(tree.get("stages"), inst)
    assert [(f["parent"], f["child"]) for f in found] == [(0, 2)]


def test_a_child_stage_is_timed_to_its_parents_window_in_copies_no_longer_than_its_life():
    found, _ = CH.links(parse(ETERNAL).get("stages"))
    st = parse(PORT)
    said = CH.apply(st, found)
    # 7 parents x 100 a second x 1 s = 700, held to the pool: 50 alive over a 0.3 s life is 167 over the window;
    # a 1 s window over a 0.3 s life is 4 copies of 0.25 s (2016 spreads a stage's births over at most one life)
    assert said and "167 children" in said[0] and "4 windows" in said[0]
    items = [c for c in st.children if c.is_block and c.key.startswith("item[")]
    assert len(items) == 6 and st.scalar("num") == "6"
    kids = [items[2]] + items[3:]
    assert [k.scalar("systemProperties", "timeOffset") for k in kids] == ["0", "0.25", "0.5", "0.75"]
    assert all(k.scalar("systemProperties", "totalParticles") == "42" for k in kids)
    assert all(float(k.scalar("systemProperties", "spawnBunching")) == pytest.approx(0.25 / 0.3, abs=1e-5) for k in kids)
    assert all(k.scalar("systemProperties", "cycles") == "1" for k in kids)
    assert [k.scalar("stageName") for k in kids[1:]] == ['"Spark_Trail_child~2"'] * 3
    assert len({k.scalar("systemProperties", "diversity") for k in kids[1:]}) == 3
    # the parent and every child ask for simulated motion in world axes; a child's gravity is its acceleration
    assert PM.read(items[0]).family == -1 and items[0].get("isTransparencySorted") is None
    assert kids[0].get("gravity") is None and PM.read(kids[0]).accel == (0.0, 0.0, 200.0)
    # each child points at its parent from its own index once relinked
    CH.relink(st)
    assert [PM.read(k).family for k in kids] == [1000 - 2, 1000 - 3, 1000 - 4, 1000 - 5]
    assert PM.read(items[1]) is None                          # the flash is no one's


def test_the_budget_split_of_a_child_keeps_its_link():
    found, _ = CH.links(parse(ETERNAL).get("stages"))
    found[0]["pool"] = None                                   # 700 children in 4 windows of 175: over 170 quads
    st = parse(PORT)
    CH.apply(st, found)
    split = split_over_budget(st)
    assert split                                              # each window over budget is cut in two
    CH.relink(st)
    for c in [c for c in st.children if c.is_block and c.key.startswith("item[")][2:]:
        own = int(c.key[5:-1])
        assert own + int(round(PM.read(c).family - 1000)) == 0, (c.key, c.scalar("stageName"))


def test_the_products_family_arithmetic():
    # the same numbers as tests/particlemotion_test.c of the product
    c = dict(count=700, bunching=2.0, bunch_time=0.5, time_offset=0.25)
    p = dict(count=7, bunching=0.0, bunch_time=1.5, time_offset=0.0)
    assert PM.family_link(c, p, 0) == (0, 0.25)
    assert PM.family_link(c, p, 9) == (2, pytest.approx(0.262))
    assert PM.family_link(c, p, 699) == (6, pytest.approx(1.248))
    assert PM.family_link(c, p, 353) == (3, pytest.approx(0.754))
    assert PM.family_link(dict(c, count=0), p, 3) is None
