"""Check the generated encounter through the public Doomforge entry point."""

import json

import pytest

from mounts.__main__ import main
from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse
from mounts.doom_dark_ages.darkages.chassis import read_actor
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.source import SOURCE


def test_compiled_chassis_for_two_actors():
    with SOURCE.open() as catalog:
        for source, hp, size, ranged in (("ai/superheavy/baron", 60000, 199.475, True),
                                         ("ai/heavy/hellknight", 12000, 131.234, False)):
            chain, *_ = actor_inheritance(catalog, source)
            actor = read_actor(catalog, chain)
            assert actor.health == actor.starting_health == hp
            assert actor.clip_size[2] == pytest.approx(size, abs=0.001)
            assert actor.has_projectile_remaps == ranged


@pytest.mark.slow
def test_combat_exchange_rebuilds_with_the_same_identity():
    with paths.work_directory() as work:
        folder = work / "exchange"
        args = ["emit", "cosmic-baron", "--combat-exchange", "--out", str(folder)]
        assert main(args) == 0
        path = folder.with_suffix(".exchange.json")
        receipt = json.loads(path.read_bytes())
        manifest = json.loads((folder / "mod.json").read_bytes())
        assert receipt["salt"] == manifest["snapmap-plus"]["salt"]
        actor = parse((folder / "entities/actor.decl").read_text())
        assert actor.scalar("class") == '"idAI2"'
        assert actor.scalar("edit", "aiHealth", "components", "components[0]", "max") == "3750"
        tile = json.loads((folder / "editor/toybox.json").read_bytes())["tiles"]["encounter"]
        assert tile["tab"] == "#str_snapentity_category_demons"
        template = parse((folder / tile["template"]).read_text())
        assert template.scalar("edit", "fxInfo", "fxDecl") == "NULL"
        placeable = parse((folder / "entities/encounter.decl").read_text())
        assert placeable.scalar("class") == '"idPlaceableSnapAIEncounter"'
        behavior = parse((folder / "decls/aibehavior/behavior.decl").read_text())
        assert behavior.scalar("edit", "movementBehaviors", "movementGraph") == '"decls/aimovementgraph/movement"'
        assert (folder / "decls/aimovementgraph/movement.decl").is_file()
        assert all((folder / p).with_suffix(".bmd6anim").is_file() for p in receipt["animation"]["clips"].values())
        (folder / "obsolete").touch()
        assert main(args) == 0
        assert json.loads(path.read_bytes()) == receipt
        assert not (folder / "obsolete").exists()
