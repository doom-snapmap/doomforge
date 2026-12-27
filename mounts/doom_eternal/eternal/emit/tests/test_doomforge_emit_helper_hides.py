"""The sync helper's mesh-kit hides (doomforge.eternal.emit.stages.brain.BrainStage.helper_kit_hides), offline."""
from __future__ import annotations

from types import SimpleNamespace

from mounts.doom_eternal.eternal.emit.stages.brain import BrainStage

MESH = "md6/k/precut.md6mesh"


def _stage(order):
    return SimpleNamespace(mesh_order={MESH: order, "md6/k/demon.md6mesh": ["plate_a", "skin"]})


def test_a_kit_becomes_the_helpers_own_surfaces_of_that_name_or_cut_from_it():
    st = _stage(["skin", "plate_a$0", "plate_a$1", "plate_b", "body_plate_a_other"])
    helper = {"mesh": MESH, "kits": {"armour_a": ["plate_a"], "armour_b": ["plate_b"], "gone": ["not_here"]}}
    assert BrainStage.helper_kit_hides(st, helper) == {"armour_a": ["plate_a$0", "plate_a$1"],
                                                         "armour_b": ["plate_b"]}


def test_no_mesh_or_no_kits_gives_nothing():
    st = _stage(["plate_a"])
    assert BrainStage.helper_kit_hides(st, {"mesh": "md6/k/other.md6mesh", "kits": {"w": ["plate_a"]}}) == {}
    assert BrainStage.helper_kit_hides(st, {"mesh": MESH, "kits": {}}) == {}
    assert BrainStage.helper_kit_hides(st, {"mesh": None}) == {}


def test_the_chunk_hole_cells_cut_from_the_helpers_mesh_join_its_hides():
    # R48 (R-GK4): the pre-cut body's own cells for each wound of its container, only names of its own mesh
    st = SimpleNamespace(mesh_order={MESH: ["skin", "skin@leg_upper_chunk_left", "plate_a$0"]},
                         gore_hides_by_mesh={MESH: {"leg_upper_chunk_left": ["skin@leg_upper_chunk_left", "gone@x"],
                                                    "armour_a": ["skin@armour_a"]}})
    helper = {"mesh": MESH, "kits": {"armour_a": ["plate_a"]}}
    assert BrainStage.helper_kit_hides(st, helper) == {"armour_a": ["plate_a$0"],
                                                         "leg_upper_chunk_left": ["skin@leg_upper_chunk_left"]}


def test_the_demons_table_leaves_out_a_helpers_mesh():
    st = SimpleNamespace(gore_hides_by_mesh={"md6/k/demon.md6mesh": {"w": ["skin@w"]}, MESH: {"w": ["cs@w"]}},
                         _sync_helpers=lambda: [{"mesh": MESH}])
    assert BrainStage._demon_gore_hides(st) == {"w": ["skin@w"]}


def test_cells_of_a_wound_outside_the_helpers_graph_are_left_out():
    # live R-GK4: head_horn_chunk_left is in the container, not in the helper's graph: "cannot hide" in the log
    st = SimpleNamespace(mesh_order={MESH: ["skin@a", "skin@b"]},
                         gore_hides_by_mesh={MESH: {"a": ["skin@a"], "b": ["skin@b"]}})
    assert BrainStage.helper_kit_hides(st, {"mesh": MESH, "wounds": ["a"]}) == {"a": ["skin@a"]}
