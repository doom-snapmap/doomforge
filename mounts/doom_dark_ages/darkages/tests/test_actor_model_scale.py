"""Tests for entityDef renderModelInfo.scale across Dark Ages and Eternal pipelines."""

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_dark_ages.darkages import effects, reactions
from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.animation import md6def as eternal_md6def
from mounts.doom_eternal.eternal.rules.model.kits import entity_scale


def test_darkages_joint_groups_scales_hittest_offset_and_radius():
    model = parse(
        """{
            edit = {
                jointGroupCollection = {
                    jointGroupsByType = {
                        ptr = {
                            ptr[0] = {
                                num = 1;
                                item[0] = {
                                    type = "JOINTGROUP_HITTEST";
                                    groupName = "chest";
                                    joints = { num = 1; item[0] = "spine_md"; }
                                    jointOffsets = { num = 1; item[0] = { x = 0.5; y = -0.25; z = 1.0; } }
                                    jointScalars = { num = 1; item[0] = 0.6; }
                                }
                            }
                        }
                    }
                }
            }
        }"""
    )
    unscaled = reactions.joint_groups(model, model_scale=1.0).text
    scaled = reactions.joint_groups(model, model_scale=8.0).text
    t1 = parse_text("{\n" + unscaled + "\n}").find("hitTestGroup", "chest").find("spine_md")
    t8 = parse_text("{\n" + scaled + "\n}").find("hitTestGroup", "chest").find("spine_md")
    off1 = [float(v) for v in t1.value("offset").strip("() ").split()]
    off8 = [float(v) for v in t8.value("offset").strip("() ").split()]
    rad1 = float(t1.value("radius"))
    rad8 = float(t8.value("radius"))
    assert off8 == pytest.approx([v * 8.0 for v in off1], rel=1e-6)
    assert rad8 == pytest.approx(rad1 * 8.0, rel=1e-6)
    assert rad8 == pytest.approx(0.6 * UNITS_PER_METRE * 8.0, rel=1e-6)


def test_darkages_md6_props_scales_tag_translation():
    model = parse(
        """{
            edit = {
                tagInfoList = {
                    tags = {
                        "fx_tip" = {
                            tagName = "fx_tip";
                            tagData = {
                                parentJoint = "tip_md";
                                trans = { x = 0.0; y = 0.5; z = 1.25; }
                            }
                        }
                    }
                }
            }
        }"""
    )
    p1 = parse_text("{\n" + effects.md6_props(model, model_scale=1.0) + "\n}").find("prop", "_info").find("tag", "fx_tip")
    p8 = parse_text("{\n" + effects.md6_props(model, model_scale=8.0) + "\n}").find("prop", "_info").find("tag", "fx_tip")
    v1 = [float(x) for x in p1.value("trans").strip("() ").split()]
    v8 = [float(x) for x in p8.value("trans").strip("() ").split()]
    assert v8 == pytest.approx([x * 8.0 for x in v1], rel=1e-6)
    assert p8.value("rot") == p1.value("rot")


def test_eternal_entity_scale_inheritance_and_validation():
    trees = {
        "ai/base": parse('{ edit = { renderModelInfo = { scale = { x = 2; y = 2; z = 2; } } } }'),
        "ai/child": parse('{ inherit = "ai/base"; edit = {} }'),
        "ai/default": parse('{ edit = {} }'),
        "ai/nonuniform": parse('{ edit = { renderModelInfo = { scale = { x = 2; y = 3; z = 2; } } } }'),
        "ai/zero": parse('{ edit = { renderModelInfo = { scale = { x = 0; y = 0; z = 0; } } } }'),
    }
    tree_of = lambda kind, name: trees.get(name) if kind == "entitydef" else None  # noqa: E731
    assert entity_scale(tree_of, "ai/default") == pytest.approx(1.0)
    assert entity_scale(tree_of, "ai/base") == pytest.approx(2.0)
    assert entity_scale(tree_of, "ai/child") == pytest.approx(2.0)
    with pytest.raises(ValueError, match="Non-uniform"):
        entity_scale(tree_of, "ai/nonuniform")
    with pytest.raises(ValueError, match="Invalid"):
        entity_scale(tree_of, "ai/zero")


def test_eternal_md6def_scales_joint_groups_and_props():
    jg = parse_text(
        """{
            hitTestGroup "chest" {
                spine {
                    offset ( 0.25 0.5 -0.5 )
                    radius 0.4
                }
            }
        }"""
    )
    props = parse_text(
        """{
            prop "_info" {
                tag "fx_hand" {
                    trans ( 0.1 0.2 0.3 )
                    rot ( 0 0 0 1 )
                    parent "hand"
                }
            }
        }"""
    )
    assert eternal_md6def._scale_joint_groups(jg, scale=3.0) == 2
    assert eternal_md6def._scale_props(props, scale=3.0) == 1
    spine = jg.find("hitTestGroup", "chest").find("spine")
    off = [float(v) for v in spine.value("offset").strip("() ").split()]
    rad = float(spine.value("radius"))
    assert off == pytest.approx([v * UNITS_PER_METRE * 3.0 for v in (0.25, 0.5, -0.5)], rel=1e-5)
    assert rad == pytest.approx(0.4 * UNITS_PER_METRE * 3.0, rel=1e-5)
    tag = props.find("prop", "_info").find("tag", "fx_hand")
    tr = [float(v) for v in tag.value("trans").strip("() ").split()]
    assert tr == pytest.approx([v * UNITS_PER_METRE * 3.0 for v in (0.1, 0.2, 0.3)], rel=1e-5)
