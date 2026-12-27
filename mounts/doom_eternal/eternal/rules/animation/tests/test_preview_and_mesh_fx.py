"""Preview and legacy particle contract regressions using synthetic data."""

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.anim import decltree as md
from mounts.sdk.doom2016.image import bimage as B
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.animation.preview import attachment, editor_events
from mounts.doom_eternal.eternal.rules.effects import fxbuild, fximages


def test_figure_binding_normalizes_only_interned_joint_names():
    from mounts.doom_eternal.eternal.rules.animation.preview import bind_figure_joints
    from mounts.doom_eternal.eternal.rules.animation.tests.legrig_fixtures import cooked_skeleton
    from mounts.sdk.doom2016.model import md6_codec

    skeleton = cooked_skeleton([(name, i - 1, (0., 0., 0., 1.), (0., 0., 0.))
                                for i, name in enumerate(("origin", "Hips", "Arm", "Hand"))])
    figure = 'body "base" { joint "Hips" } body "other" { joint "ARM" }'
    adjusted = bind_figure_joints(skeleton, figure)
    model = md6_codec.parse_skl(adjusted)
    assert model.names[:4] == [b"origin", b"hips", b"arm", b"Hand"]
    assert model.data == md6_codec.parse_skl(skeleton).data
    assert bind_figure_joints(adjusted, figure) == adjusted


def test_af_case_keeps_group_hit_volume_and_socket_on_the_same_joint():
    from mounts.doom_eternal.eternal.rules.animation.preview import bind_joint_references

    root = md.parse_text('''{
        jointGroups {
            damageGroup "Head" { Head }
            hitTestGroup "Head" { Head { radius 3 } }
            damageGroup "torso" { Hips }
        }
        props { prop "_info" { tag "Head" { parent "Head" } } }
        events { anim "Head" {
            event "ae_testBounds" { string "Head" }
            event "ae_sound" { string "Head" }
        } }
    }''')
    assert bind_joint_references(root, {"head"})
    groups = root.find("jointGroups")
    for kind in ("damageGroup", "hitTestGroup"):
        assert groups.find(kind, "Head").children[0].key == "head"
    assert groups.find("damageGroup", "torso").children[0].key == "Hips"
    assert root.find("props").find("prop").find("tag", "Head").find("parent").name == "head"
    anim = root.find("events").find("anim", "Head")
    assert anim.find("event", "ae_testBounds").find("string").name == "head"
    assert anim.find("event", "ae_sound").find("string").name == "Head"
    assert not bind_joint_references(root, {"head"})


def test_legacy_mesh_omitted_scale_is_a_ratio_on_all_axes():
    stage = parse('''{
        systemProperties = { staticData = "effect/strip.lwo"; }
        size = { size = {
            size[0] = { val1 = 0.3; }
            size[1] = { calcType = "PARTICLE_CALC_GENERIC"; }
            size[2] = { val0 = 0; val1 = 1.5; }
        } }
    }''')
    fxbuild._prep_legacy(stage)
    scales = stage.find("size", "size")
    assert [(float(c.scalar("val0")), float(c.scalar("val1"))) for c in scales.children] == [
        (0.1, 0.3), (0.1, 0.1), (0, 1.5)]


def test_sprite_missing_end_size_is_in_metres():
    stage = parse('{ size = { size = { size[0] = { val0 = 0.2; } } } }')
    fxbuild._prep_legacy(stage)
    size = stage.find("size", "size", "size[0]")
    assert float(size.scalar("val1")) == pytest.approx(0.1 * UNITS_PER_METRE)
    assert float(size.scalar("val0")) == pytest.approx(0.2 * UNITS_PER_METRE)


def test_static_frame_strip_is_lossless_in_row_major_order():
    im = B.Bimage(width=8, height=16, fmt_block=bytes([B.FMT_BC1]) + bytes(9))
    blocks = [bytes([i]) * 8 for i in range(8)]
    im.mips.append(B.BimageMip(0, 0, 8, 16, b"".join(blocks)))
    im.mips.append(B.BimageMip(1, 0, 4, 8, bytes(16)))
    strip, _ = fximages.horizontal_frames(B.serialize(im), 2, 2)
    result = B.parse(strip)
    assert (result.width, result.height, len(result.mips)) == (16, 8, 1)
    assert result.mips[0].data == b"".join(blocks[i] for i in (0, 1, 4, 5, 2, 3, 6, 7))


def test_cut_part_tag_keeps_joint_local_transform_and_leaves_source_unmodified():
    info = md.block("prop", '"_info"', children=[
        md.block("tag", '"sync_leftleg"', children=[md.leaf("parent", '"leg_lf"'), md.leaf("trans", "( 1 2 3 )")])])
    new = attachment("sync_leftleg", None, {"origin", "cut_leg_lf"}, info)
    assert new.find("parent").name == "cut_leg_lf"
    assert new.value("trans") == "( 1 2 3 )"
    assert info.children[0].find("parent").name == "leg_lf"
    assert attachment("sync_leftleg", None, {"origin"}, info) is None


def test_generic_attachments_use_existing_joint_only():
    assert attachment("fx_head", None, {"origin"}) is None
    chest = attachment("fx_chest", None, {"cutarm_spine_part04_md", "cuttorso_spine_part04_md"})
    assert chest.find("parent").name == "cuttorso_spine_part04_md"


def test_cross_mesh_sockets_survive_host_joint_renames_and_source_case():
    cut = md.parse_text('''{
        tag "punch" {
            parent "cshead_head_part01_md"
            trans ( 2 3 5 )
        }
    }''')
    live = md.parse_text('''{
        tag "MESH_WOUND_LEG_L_SOCK" { parent "leftupleg" }
        tag "muzzlereference" { parent "barrel" }
    }''')
    result = attachment("punch", live, {"origin", "Head"}, cuts=[cut])
    assert result.value("trans") == "( 2 3 5 )"
    assert result.find("parent").name == "Head"
    assert cut.find("tag").find("parent").name == "cshead_head_part01_md"
    wound = attachment("mesh_WOUND_LEG_L_sock", cut, {"cstorso_leg_upper_lf"}, live)
    assert wound.name == "mesh_WOUND_LEG_L_sock"
    assert wound.find("parent").name == "cstorso_leg_upper_lf"
    assert attachment("fx_muzzle1", live, {"barrel"}).find("parent").name == "barrel"
    assert attachment("fx_muzzle1", live, {"origin"}) is None


def test_editor_cues_must_belong_to_animation_and_bank():
    sounds = ["mods/s/play_unit_" + v + "_s" for v in ("taunt01", "vox_attack_short", "vox_roar_long")]
    text = "\n".join(f'sound "{s}"' for s in sounds)
    assert editor_events(text, set(sounds)) == dict(zip(("hoveredEvent", "selectedEvent", "placedEvent"), sounds))
    assert not editor_events(text, set(sounds[:2]))
    assert not editor_events("", set(sounds))


def test_editor_cues_from_one_bound_voice_table():
    model = 'aiVoiceOver "mods/s/actor"'
    decls = {
        ("aivoiceover", "mods/s/actor"): """
            { soundShader = "talk"; categoryType = "CHATTER"; }
            { soundShader = "hit"; categoryType = "MELEE"; }
            { soundShader = "call"; categoryType = "ROAR"; }
            { soundShader = "hurt"; categoryType = "PAIN"; }
        """,
        ("aivoiceover", "mods/s/other"): '{ soundShader = "unrelated"; categoryType = "SPAWN_IN"; }',
    }
    bank = {"talk", "hit", "call", "hurt", "unrelated"}
    cues = {"hoveredEvent": "talk", "selectedEvent": "hit", "placedEvent": "call"}
    assert editor_events(model, bank, decls) == cues
    assert editor_events(model, bank - {"talk"}, decls) == dict(cues, hoveredEvent="hit")
    assert not editor_events(model, bank - {"call"}, decls)
    assert not editor_events("", bank, decls)
    assert editor_events("", bank, decls, actor_voice="mods/s/actor") == cues
    assert not editor_events("", bank, decls, actor_voice="mods/s/other")
    assert not editor_events('aiVoiceOver "mods/s/other"', bank, decls, actor_voice="mods/s/actor")
    assert not editor_events(model + '\naiVoiceOver "mods/s/other"', bank - {"call"}, decls)
    direct = ["play_unit_" + v + "_s" for v in ("taunt01", "vox_attack_short", "vox_roar_long")]
    clips = "\n".join(f'sound "{s}"' for s in direct)
    assert editor_events(model + "\n" + clips, bank | set(direct), decls) == dict(zip(cues, direct))


def test_preview_fits_a_wide_body_with_a_low_head(monkeypatch):
    from types import SimpleNamespace

    import numpy as np
    from mounts.doom_eternal.eternal.rules.animation.preview import preview_bounds
    from tools.re import md6_viewer

    pose = np.eye(4)[None, :, :]
    pose[0, 2, 3] = 45
    rig = SimpleNamespace(names=["head_part01_md"], nj=1, inv_bind=np.eye(4)[None, :, :],
                          world_from_locals=lambda p: p)
    clip = SimpleNamespace(boundaries=[0], pose_at=lambda r, f: (pose,))
    mesh = SimpleNamespace(weights=lambda _: np.ones((2, 1)), color_idx=np.zeros((2, 1), dtype=int),
                           mesh_id=np.array([0, 0]), remap=[],
                           skin=lambda m, w: np.array([[47, 20, 45], [-10, -25, 80]]))
    monkeypatch.setattr(md6_viewer, "Skl", lambda _: rig)
    monkeypatch.setattr(md6_viewer, "Mesh", lambda _: mesh)
    monkeypatch.setattr(md6_viewer, "Anim", lambda _: clip)
    assert preview_bounds(b"", b"", b"", (40, 40, 60)) == (94, 50, 80)

def test_explicit_editor_cues_constrained_to_actor_and_bank():
    text = 'sound "talk"\naiVoiceOver "actor"'
    decls = {
        ("aivoiceover", "actor"): ('{ soundShader = "hit"; categoryType = "ATTACK"; }'
                                   '{ soundShader = "call"; categoryType = "ROAR"; }'),
        ("aivoiceover", "other"): '{ soundShader = "scream"; categoryType = "ROAR"; }',
    }
    bank = {"talk", "hit", "call", "scream"}
    cues = {"hoveredEvent": "talk", "selectedEvent": "hit", "placedEvent": "call"}
    assert editor_events(text, bank, decls, requested=cues) == cues
    with pytest.raises(ValueError, match="banked"):
        editor_events(text, bank - {"talk"}, decls, requested=cues)
    with pytest.raises(ValueError, match="banked"):
        editor_events(text, bank, decls, requested=dict(cues, placedEvent="scream"))
    for request in ({}, dict(cues, selectedEvent="talk")):
        with pytest.raises(ValueError, match="three distinct"):
            editor_events(text, bank, decls, requested=request)
