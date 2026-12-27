"""Regression tests for logicEntity projectile launches, joint remapping, and health scaling."""

from types import SimpleNamespace

import pytest

from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import chassis, combat
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.read.logicentity import notify_projectiles
from mounts.doom_dark_ages.darkages.source import SOURCE


def test_resolve_radius_joints_walks_to_retained_ancestor_and_deduplicates():
    source = SimpleNamespace(
        joint_names=["origin", "head", "horn_01_lf", "horn_03_lf", "horn_01_rt", "horn_03_rt"],
        parents=[-1, 0, 1, 2, 1, 4],
    )
    role0 = SimpleNamespace(joint_names=["origin", "head", "horn_01_lf"])
    resolved = chassis.resolve_radius_joints(
        ("horn_03_lf", "horn_03_rt", "head", "horn_01_lf"),
        role0,
        source,
    )
    assert resolved == ("horn_01_lf", "head")


@pytest.mark.mounted
def test_painelemental_logicentity_wires_triple_fire_skull_parryable():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog:
        chain, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        launches = notify_projectiles(catalog, chain)
        assert set(launches) == {"triple_fire_1", "triple_fire_2", "triple_fire_3"}
        assert {k: (v[0]["tag"], v[0]["projectile"]) for k, v in launches.items()} == {
            "triple_fire_1": ("triple_tell_2", "projectile/ai/painelemental/skull_parryable"),
            "triple_fire_2": ("triple_tell_1", "projectile/ai/painelemental/skull_parryable"),
            "triple_fire_3": ("triple_tell_0", "projectile/ai/painelemental/skull_parryable"),
        }
        actor = chassis.read_actor(catalog, chain)
        plan = combat.read_combat(catalog, chain, actor)
        from mounts.doom_dark_ages.darkages.extract import model_binding
        from mounts.sdk.core.decl.decltext import parse

        definition, _ = model_binding(catalog, actor_inheritance(catalog, "ai/superheavy/painelemental")[1])
        plan.bind_throws(catalog, parse(definition.decode("utf-8-sig")))
        assert "projectile/ai/painelemental/skull_parryable" in plan.projectiles
        baron_chain, *_ = actor_inheritance(catalog, "ai/superheavy/baron")
        assert notify_projectiles(catalog, baron_chain) == {}
