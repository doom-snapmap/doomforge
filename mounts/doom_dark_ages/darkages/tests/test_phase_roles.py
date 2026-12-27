import pytest

from mounts.doom_dark_ages.darkages.animation_assets import verify_phase_roles
from mounts.sdk.doom2016.anim.decltree import block, leaf, q, write


def test_projected_phase_slots_keep_the_owner_clock_inputs(tmp_path):
    motion = {"web": "web", "render_parts": [{"model": "body"}, {"model": "arm"}]}

    def tree(i, name, rate):
        slot = block("alias", children=[leaf("name", q(name)), leaf("rate", rate)])
        return block("tree", children=[leaf("modelIndex", str(i)), leaf("blendEq", q("anim0")),
                                       block("anims", children=[slot])])

    def model(name, frame):
        marker = block("event", q("ae_phaseMarker"), children=[leaf("frame", str(frame)), leaf("row", "1")])
        return write(block("events", children=[block("anim", q(name), children=[marker])]))

    def web(rate):
        props = block("props", children=[block("modelInfos", children=[leaf(q(n), q("")) for n in ("body", "arm")])])
        flags = block("props", children=[leaf("customFlags", "AW_CF_SYNCGROUP_LOCO")])
        trees = block("blendTrees", children=[tree(0, "walk_main", "0.75"), tree(1, "walk_arm", rate)])
        node = block("node", q("walk"), children=[flags, trees])
        return write(props) + write(block("subWebs", children=[block("subWeb", q("combat"), children=[node])]))

    (tmp_path / "web.decl").write_text(web("0.75"))
    (tmp_path / "body.decl").write_text(model("walk_main", 8))
    arm = tmp_path / "arm.decl"
    arm.write_text(model("walk_arm", 8))
    expected = {"combat/walk": {"models": ["body", "arm"], "phase_markers_per_slot": [1]}}
    assert verify_phase_roles(tmp_path, motion) == expected
    arm.write_text(model("walk_arm", 9))
    with pytest.raises(ValueError, match="combat/walk.*arm"):
        verify_phase_roles(tmp_path, motion)
    arm.write_text(model("walk_arm", 8))
    (tmp_path / "web.decl").write_text(web("1"))
    with pytest.raises(ValueError, match="combat/walk.*arm"):
        verify_phase_roles(tmp_path, motion)
