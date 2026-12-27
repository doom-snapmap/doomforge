"""The workbench's interface (doomforge.core): packages, kinds, source games, the enemy checklist."""

import json

import pytest

from mounts.sdk.core import kinds as enemy, package
from mounts.doom_eternal.eternal import source as sources
from mounts.sdk.core.check import main


def _write(tmp_path, body):
    p = tmp_path / "package.json"
    p.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    return p


BASE = {"schema": package.SCHEMA, "kind": "enemy", "id": "imp", "name": "Imp",
        "source": {"game": "doom-eternal"}, "target": {"game": "doom-2016"}, "facets": {}}


def test_the_shipped_packages_load_and_the_tyrant_checks_clean():
    tyrant = package.load("tyrant")
    assert tyrant.kind == "enemy" and tyrant.source["game"] == "doom-eternal"
    report = enemy.check(tyrant, read_source=False)
    assert report["problems"] == []
    assert report["facets"]["mind"] == "ported" and report["locomotion"] == [("ground", "lua", "live")]
    arach = package.load("arachnotron")
    report = enemy.check(arach, read_source=False)
    assert report["problems"] == []
    assert ("perch", "lua", "open") in report["locomotion"]
    assert arach.facet("motion").get("perch")["seconds_at_spot"] == 6


def test_a_package_is_refused_in_a_sentence_that_names_the_key(tmp_path):
    cases = [
        ("{", "is not valid JSON"),
        (dict(BASE, schema="v0"), 'schema must be "doomforge.package.v1"'),
        ({k: v for k, v in BASE.items() if k != "kind"}, "kind must be text"),
        (dict(BASE, source={}), "source.game must be text"),
        (dict(BASE, facets={"body": {"status": "done"}}), "facets.body.status must be one of ported, partial, open"),
        (dict(BASE, facets={"body": []}), "facets.body must be an object"),
    ]
    for body, words in cases:
        with pytest.raises(package.PackageError) as e:
            package.load(_write(tmp_path, body))
        assert words in str(e.value), str(e.value)
    with pytest.raises(package.PackageError) as e:
        package.load("no-such-demon")
    assert "There is no package named no-such-demon" in str(e.value)


def test_the_check_names_what_is_not_so(tmp_path):
    body = dict(BASE, target={"game": "quake"}, source={"game": "doom-3"}, facets={
        "body": {"status": "ported", "recipe": "nowhere/recipe.json"},
        "wings": {"status": "open"},
        "motion": {"status": "open", "locomotion": ["ground", "burrow"]}})
    report = enemy.check(package.load(_write(tmp_path, body)), read_source=False)
    text = "\n".join(report["problems"])
    assert "target.game is quake; the workbench ports to doom-2016" in text
    assert "No source game is named doom-3" in text
    assert "facets.body.recipe names nowhere/recipe.json, which does not exist" in text
    assert "facets.wings is not a facet of an enemy" in text
    assert "facets.motion.locomotion names burrow; the modes are ground, perch, fly" in text


def test_a_second_source_game_is_one_adapter(tmp_path, monkeypatch):
    assert set(sources.known()) >= {"doom-eternal", "doom-the-dark-ages"}
    game = sources.source("doom-the-dark-ages")
    monkeypatch.setenv("DARK_AGES_INSTALL", str(tmp_path))
    with pytest.raises(sources.SourceError, match="packagemapspec.json"):
        game.locate()
    (tmp_path / "base").mkdir()
    (tmp_path / "base" / "packagemapspec.json").touch()
    assert game.locate() == tmp_path
    report = enemy.check(package.load("cosmic-baron"), read_source=False)
    assert report["locomotion"] == [("ground", "lua", "live")]
    assert report["facets"]["mind"] == "partial" and not report["problems"]
    with pytest.raises(sources.SourceError, match="type and name"):
        game.read_decl("x")


def test_the_enemy_checklist_covers_the_editor_the_logic_and_the_ai():
    areas = {s.area for s in enemy.SURFACES}
    assert {"editor", "property", "output", "input", "logic", "ai", "combat", "reaction", "look", "sound"} <= areas
    props = {s.name for s in enemy.surfaces("property")}
    assert {"spawnBehavior", "gameTeam", "encounterMods.healthMod", "staggerEnabled", "onlyDieFromGK"} <= props
    assert all(s.who in ("engine", "emit", "lua", "brain") for s in enemy.SURFACES)
    assert all(s.proof in ("live", "offline", "stated", "partial", "open") for s in enemy.SURFACES)
    # every class the Tyrant's brain uses is implemented; a class nobody wrote is reported
    have = sources.implemented_classes()
    assert "Shared_ShouldAttack" in have["C"] and len(have["S"]) > 5 and len(have["N"]) > 5


def test_the_command_line(capsys):
    assert main(["surfaces", "enemy"]) == 0
    out = capsys.readouterr().out
    assert "spawnBehavior" in out and "walls and ceilings" in out
    assert main(["check", "tyrant", "--offline"]) == 0
    assert "Tyrant (enemy) from doom-eternal to doom-2016" in capsys.readouterr().out
    assert main(["check", "no-such-demon"]) == 2


