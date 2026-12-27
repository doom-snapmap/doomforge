"""The gore expected table's hides are the demon's own model's (doomforge.eternal.emit.stages.gore._gore_expected),
offline. R-LK1: the table took the combined hides of every recipe mesh, so a sync helper's cut-model cells
(``head_low_csbase@chest_chunk_left``) stood under the demon's wound and the inspector's trace counted them missing
on the demon's model, which never has them."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.doom_eternal.eternal.emit.stages.animation import AnimationStage
from mounts.doom_eternal.eternal.emit.stages.brain import BrainStage
from mounts.doom_eternal.eternal.emit.stages.gore import GoreStage

DEMON = "md6/k/demon.md6mesh"
HELPER = "md6/k/precut.md6mesh"


def _stage(tmp_path: Path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "gore-expected.json").write_text(json.dumps({
        "wounds": [{"wound": "w"}, {"wound": "v"}],
        "event_wounds": [],
        "helpers": [{"mesh": HELPER}]}), encoding="utf-8")
    side = tmp_path / "demon"
    st = SimpleNamespace(
        run_generators=True, _run_folder=lambda: run, names=NameMap("abcdefgh"), salt="abcdefgh", files={},
        recipe={"demon": "soldier_blaster", "entity": {"entitydef": "ai/demon/soldier"}},
        side=side, report={}, mesh_order={DEMON: ["skin", "skin@w"], HELPER: ["cs", "cs@w"]},
        gore_hides={"w": ["skin@w", "cs@w"], "v": ["cs@v"]},
        gore_hides_by_mesh={DEMON: {"w": ["skin@w"]}, HELPER: {"w": ["cs@w"], "v": ["cs@v"]}})
    st._sync_helpers = lambda: BrainStage._sync_helpers(st)
    st._demon_gore_hides = lambda: BrainStage._demon_gore_hides(st)
    return st, side


def test_gore_and_sync_tables_identify_the_actor_under_its_cooked_name(tmp_path):
    st, side = _stage(tmp_path)
    st.sync_layer = {}
    GoreStage._gore_expected(st)
    AnimationStage._sync_expected(st)
    for name in ("gore", "sync"):
        table = json.loads(side.with_suffix(f".{name}-expected.json").read_bytes())
        assert table["entity_def"] == "mods/abcdefgh/ai/demon/soldier"


def test_the_table_lists_the_demons_own_hides_and_the_helpers_apart(tmp_path):
    st, side = _stage(tmp_path)
    GoreStage._gore_expected(st)
    doc = json.loads(side.with_name(side.name + ".gore-expected.json").read_text(encoding="utf-8"))
    rows = {r["wound"]: r["port"] for r in doc["wounds"]}
    assert rows["w"]["hidden_meshes"] == ["skin@w"]
    assert rows["w"]["helper_hidden_meshes"] == {HELPER: ["cs@w"]}
    assert rows["v"]["hidden_meshes"] == []
    assert rows["v"]["helper_hidden_meshes"] == {HELPER: ["cs@v"]}


def test_without_per_mesh_hides_the_table_keeps_the_combined_ones(tmp_path):
    st, side = _stage(tmp_path)
    del st.gore_hides_by_mesh
    GoreStage._gore_expected(st)
    doc = json.loads(side.with_name(side.name + ".gore-expected.json").read_text(encoding="utf-8"))
    rows = {r["wound"]: r["port"] for r in doc["wounds"]}
    assert rows["w"] == {"decl": None, "hidden_meshes": ["skin@w", "cs@w"]}
