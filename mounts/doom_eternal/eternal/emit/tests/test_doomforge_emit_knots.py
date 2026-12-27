"""The emit pipeline's per-demon inputs: a second demon never silently runs on the Tyrant's data."""
from __future__ import annotations

import json

import pytest

from mounts.sdk.core import paths as P
from mounts.doom_eternal.eternal.rules.animation.table import AnimlayerTableError, load_table
from mounts.doom_eternal.eternal.emit.emitter import Emitter, EmitError
from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.doom_eternal.eternal.rules.brain import pack as brain_pack

SALT = "cm2x7cyj"
DEFAULT_TABLE = P.REPO / "doomforge" / "demons" / "tyrant" / "animation.json"     # the Tyrant's (these tests')


def _emitter(recipe: dict) -> Emitter:
    emitter = Emitter.__new__(Emitter)
    emitter.salt = SALT
    emitter.names = NameMap(SALT)
    emitter.files = {}
    emitter.strings = {}
    emitter.recipe = recipe
    emitter.report = {}
    emitter.logged = []
    emitter.log = emitter.logged.append
    emitter.run_generators = True
    emitter.contribs = []
    return emitter


def test_a_recipe_without_generators_or_scripts_skips_those_stages_and_says_so():
    emitter = _emitter({"demon": "x"})
    emitter._generators()
    emitter._scripts()
    assert emitter.report["generators"] == []
    assert emitter.report["scripts"] == {"skipped": "the recipe has no scripts key"}
    assert any("no generators key" in line for line in emitter.logged)
    assert any("no scripts key" in line for line in emitter.logged)


def test_the_tyrant_stage_modules_refuse_to_run_on_their_defaults():
    emitter = _emitter({"demon": "arachnotron"})
    with pytest.raises(EmitError, match="arachnotron.*--inventory, --sounds, --recipe"):
        emitter._stage_args({"module": "mounts.doom_eternal.eternal.rules.chassis.decls", "args": ["--seeker", "script"]}, "generator")
    with pytest.raises(EmitError, match="--brain"):
        emitter._stage_args({"module": "mounts.doom_eternal.eternal.rules.brain.scripts"}, "scripts module")
    args = emitter._stage_args({"module": "mounts.doom_eternal.eternal.rules.chassis.decls", "args": ["--seeker", "script"],
                                "inputs": {"--inventory": "a.json", "--sounds": "b.json", "--recipe": "c.json"}},
                               "generator")
    assert args[:2] == ["--seeker", "script"] and "--inventory" in args and "--recipe" in args


def test_a_recipe_without_string_keys_is_one_clear_error():
    entity = {"model": "m", "entitydef": "e", "encounter": "n", "placeable": "p"}
    emitter = _emitter({"demon": "arachnotron", "strings": {}, "entity": entity})
    with pytest.raises(EmitError, match="arachnotron.*string_keys"):
        emitter._encounter_chain()


def test_the_animlayer_table_errors_name_the_demon_and_the_key(tmp_path):
    with pytest.raises(AnimlayerTableError, match="'arachnotron'.*animlayer_table"):
        load_table(None, "arachnotron")
    with pytest.raises(AnimlayerTableError, match="'arachnotron'.*does not exist"):
        load_table(tmp_path / "none.json", "arachnotron")
    table = json.loads(DEFAULT_TABLE.read_text(encoding="utf-8"))
    table["demon"] = "arachnotron"
    del table["animweb"]
    path = tmp_path / "t.json"
    path.write_text(json.dumps(table), encoding="utf-8")
    with pytest.raises(AnimlayerTableError, match="'arachnotron'.*'animweb'"):
        load_table(path, "arachnotron")
    with pytest.raises(AnimlayerTableError, match="is for demon 'tyrant'"):
        load_table(DEFAULT_TABLE, "arachnotron")


def test_the_layer_builds_nothing_without_a_table(tmp_path):
    from mounts.doom_eternal.eternal.rules.animation.build import build

    with pytest.raises(AnimlayerTableError, match="needs a demon table"):
        build(tmp_path / "inventory.json", tmp_path / "out", tmp_path / "work")


def test_the_brain_description_is_what_the_pack_and_assembler_read(tmp_path):
    from mounts.doom_eternal.eternal.rules.brain import scripts as ts

    brain = brain_pack.load_brain(P.REPO / "doomforge" / "demons" / "tyrant" / "brain.json")
    assert brain["demon"] == "tyrant"
    assert ts.brain_library(brain) == ts.ETERNAL + tuple(brain["library"])
    assert [row[0] for row in brain_pack.sources_of(brain)] == [row["output"] for row in brain["sources"]]
    bad = tmp_path / "b.json"
    bad.write_text(json.dumps({"demon": "arachnotron"}), encoding="utf-8")
    with pytest.raises(brain_pack.BrainError, match="'arachnotron'.*no key"):
        brain_pack.load_brain(bad)
    with pytest.raises(brain_pack.BrainError, match="no brain description"):
        brain_pack.load_brain(None)
