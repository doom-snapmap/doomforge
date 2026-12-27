"""mounts.doom_eternal.eternal.rules.sync.blade: the body part the host player lacks, on synthetic data shaped like Eternal's
(a forearm chain the host shares, a blade chain under its roll joint, a surface skinned only to the blade)."""
from __future__ import annotations

from mounts.doom_eternal.eternal.rules.sync import blade as B
from mounts.doom_eternal.eternal.rules.sync import web as SW

NAMES = ["origin", "arm", "forearm", "forearmroll1", "ext01", "ext02", "ext03", "extback01", "camera_extra"]
PARENT = {"origin": None, "arm": "origin", "forearm": "arm", "forearmroll1": "forearm", "ext01": "forearmroll1",
          "ext02": "ext01", "ext03": "ext01", "extback01": "ext01", "camera_extra": "origin"}
HOST = ["Origin", "Arm", "ForeArm", "ForeArmRoll1"]          # case differs, as Eternal's and 2016's names do


def _vert(idx, tw=0, nw=0):
    return ((0, 0, 0), (0, 0), (0, 0, 1), (1, 0, 0), tw, bytes(idx), nw)


def test_vertex_weights_unpack_as_the_2016_codec_packs_them():
    assert B.vertex_weights(0, 0) == (1.0, 0.0, 0.0, 0.0)
    w = B.vertex_weights(0x80 | 127, 0)
    assert abs(w[1] - 0.5) < 1e-9 and abs(w[0] - 0.5) < 1e-9          # the handedness bit is not a weight


def test_the_helper_is_the_surface_skinned_only_to_joints_the_host_lacks():
    meshes = [{"name": "arm_skin", "verts": [_vert([2, 3, 2, 2], tw=127)]},
              # a rigid blade vertex names its joint four times; a zero-weight slot naming a host joint is not skin
              {"name": "blade", "verts": [_vert([5, 5, 5, 5]), _vert([6, 2, 2, 2]), _vert([7, 4, 4, 4], tw=60)]},
              {"name": "mixed", "verts": [_vert([4, 3, 3, 3], tw=100)]}]
    used = B.surface_joints(meshes, NAMES)
    assert used["blade"] == {"ext02", "ext03", "extback01", "ext01"}
    assert B.helper_surfaces(used, HOST) == ["blade"]
    attach, chain = B.helper_chain(sorted(used["blade"]), PARENT, HOST)
    assert attach == "forearmroll1" and chain[0] == "ext01" and set(chain) == used["blade"]
    # the mount (child of the attach joint) moves the whole part; the travel is the joints below it
    assert B.travel_joints(chain, PARENT, attach) == [j for j in chain if j != "ext01"]


def test_a_chain_that_reaches_the_root_without_a_host_joint_has_no_attach_joint():
    attach, chain = B.helper_chain(["ext02"], {"ext02": "ext01", "ext01": None}, HOST)
    assert attach is None and chain == ["ext01", "ext02"]


def test_the_windows_are_where_the_joints_travel_a_tenth_of_the_full_extension():
    bind = {4: (0.0, 0.0, 0.0), 5: (0.0, 1.0, 0.0)}
    frames = [{5: (0.0, 1.0, 0.0)}, {5: (0.0, 3.0, 0.0)}, {5: (0.0, 41.0, 0.0)}, {5: (0.0, 50.0, 0.0)},
              {5: (0.0, 3.0, 0.0)}]
    kill = B.displacement(frames, bind)
    assert [round(x) for x in kill] == [0, 2, 40, 49, 2]
    nudge = [0.0, 1.6, 1.6, 0.0]                              # a clip that only nudges the joints
    out = B.windows({"kill": kill, "nudge": nudge})
    assert out == {"kill": [(2, 3)], "nudge": []}
    assert B.windows({"a": [0.0, 0.0]}) == {"a": []}
    assert B.windows({"a": [0.0, 9.0, 9.0]}) == {"a": [(1, 2)]}      # open to the clip's last frame


def test_the_rows_attach_show_and_play_at_a_window_and_hide_past_it_in_the_carriers_form():
    rows = B.attachment_rows([(5, 13), (69, 162)], "mods/{{salt}}/x/blade.md6", "forearmroll1", "kill_a", 163)
    assert [(r["command"][len("ae_animatedAttachment_"):], r["frame_eternal"]) for r in rows] == [
        ("Attach", 5.0), ("Show", 5.0), ("PlayAnim", 5.0), ("Hide", 14.0), ("Detach", 14.0),
        ("Attach", 69.0), ("Show", 69.0), ("PlayAnim", 69.0), ("Hide", 162.0), ("Detach", 162.0)]
    play = rows[2]
    assert play["args"] == ['md6Def "mods/{{salt}}/x/blade.md6"', 'string "forearmroll1"', 'string "kill_a_blade0"',
                            "int 0"]
    # the rows go into an md6Def's clip block as every carried row does (frame order, 2016 frames)
    text = SW.add_events("{\n\tevents {\n\t}\n}\n", {"md6/k/kill_a_player.md6anim": rows[:5]},
                         {"md6/k/kill_a_player.md6anim": 163}, in_order=True)
    assert text.count("ae_animatedAttachment_") == 5 and 'md6Def "mods/{{salt}}/x/blade.md6"' in text


# ------------------------------------------------------------------ stage 2: the attachment's model and rows
def test_relative_and_the_inverse_rows_agree_with_the_compose():
    import math
    q = (0.0, 0.0, math.sin(math.pi / 8), math.cos(math.pi / 8))          # 45 deg about z
    t, r = B.relative((1.0, 2.0, 3.0), q, (1.0, 2.0, 3.0), q)
    assert max(abs(c) for c in t) < 1e-9 and abs(abs(r[3]) - 1.0) < 1e-9
    rows = B.inverse_rows((1.0, 0.0, 0.0), q)
    # the inverse takes the joint's own origin to zero
    x = [rows[i * 4] * 1.0 + rows[i * 4 + 3] for i in range(3)]
    assert max(abs(c) for c in x) < 1e-9


def test_the_hierarchy_path_runs_either_way_and_is_empty_between_branches():
    parents = [-1, 0, 1, 2, 1]
    assert B._path(parents, 3, 1) == [3, 2, 1] and B._path(parents, 1, 3) == [3, 2, 1]
    assert B._path(parents, 3, 4) == []


def test_mesh_vertices_move_into_the_anchors_frame_and_take_the_subset_indices():
    import math
    q = (0.0, 0.0, math.sin(math.pi / 4), math.cos(math.pi / 4))          # 90 deg about z
    meshes = [{"name": "blade", "verts": [((1.0, 1.0, 0.0), (0, 0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), 0,
                                            bytes([5, 5, 9, 5]), 0)], "idx": (0, 0, 0), "nf": 1},
              {"name": "skin", "verts": [], "idx": (), "nf": 0}]
    out = B.anchor_space_meshes(meshes, ["blade"], (1.0, 0.0, 0.0), q, {3: 0, 5: 1})
    assert [m["name"] for m in out] == ["blade"]
    pos, _uv, nrm, _tan, _tw, idx, _nw = out[0]["verts"][0]
    assert all(abs(a - b) < 1e-9 for a, b in zip(pos, (1.0, 0.0, 0.0)))       # (0, 1, 0) turned back by 90 deg
    assert all(abs(a - b) < 1e-9 for a, b in zip(nrm, (0.0, -1.0, 0.0)))
    assert idx == bytes([1, 1, 0, 1])                                     # a slot outside the subset: the anchor


def test_the_kill_rows_attach_at_zero_show_from_the_lead_hide_past_and_detach_at_release():
    series = [0.0] * 4 + [1.0, 7.0, 30.0, 55.0, 20.0, 2.0] + [0.0] * 10 + [3.0, 40.0, 42.0, 2.0] + [0.0] * 6
    spans = B.windows({"k": series})["k"]
    assert spans == [(5, 8), (21, 22)]
    assert B.lead_start(series, 5) == 3
    rows = B.kill_rows(series, spans, "mods/{{salt}}/p/blade.md6", "Roll1", "kill_k_player", release=28)
    got = [(r["command"][len("ae_animatedAttachment_"):], int(r["frame_eternal"])) for r in rows]
    assert got == [("Attach", 0), ("PlayAnim", 0), ("Show", 3), ("Hide", 9), ("Show", 19), ("Hide", 23),
                   ("Detach", 28)]
    assert rows[1]["args"] == ['md6Def "mods/{{salt}}/p/blade.md6"', 'string "Roll1"', 'string "kill_k_player"',
                               "int 0"]
    # no release row: detach where the last window closes; out at frame 0: attach at the window's own lead
    assert B.kill_rows(series, spans, "m", "t", "a", None)[-1]["frame_eternal"] == 23.0
    assert B.kill_rows([9.0, 9.0, 0.0], [(0, 1)], "m", "t", "a", None)[0]["frame_eternal"] == 0.0
    assert B.kill_rows(series, [], "m", "t", "a", 28) == []


def test_the_md6def_and_the_tag_info_are_in_2016s_grammar_and_the_props_close_the_carrier():
    from mounts.sdk.core.decl.decltext import parse

    text = B.md6def_text("md6/mods/s/blade.md6mesh", {"kill_a": "md6/mods/s/kill_a_blade.md6anim"})
    assert 'mesh "md6/mods/s/blade.md6mesh"' in text and 'name "kill_a"' in text
    carrier = "{\n\tinit {\n\t\tinherit \"player/mp/tp_body_mp.md6\"\n\t}\n\tevents {\n\t}\n}\n"
    out = B.add_props(carrier, B.props_block("mods/{{salt}}/p/blade.md6", "Roll1", "Roll1"))
    assert out.index("props {") > out.index("events {") and out.rstrip().endswith("}")
    assert 'prop "mods/{{salt}}/p/blade.md6"' in out and 'parent "Roll1"' in out
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text
    assert parse_text(out).children


def test_the_attachment_skeleton_and_clip_on_the_real_player_body():
    """Needs a demon's extracted sources and the installed DOOM 2016 (skips plainly without them)."""
    from mounts.doom_eternal.eternal.rules.sync.tests.test_doomforge_sync_rules import _inputs
    by, stock = _inputs()
    import math
    import struct
    from mounts.sdk.core import paths as P
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.sdk.doom2016.model import skeleton_edit as SE
    from mounts.doom_eternal.eternal.rules.animation.legrig import model_pose
    from mounts.doom_eternal.eternal.rules.model import retarget as RT
    from mounts.doom_eternal.eternal.rules.model.animation import convert_clip_bytes
    from mounts.doom_eternal.eternal.rules.model.convert import convert_skeleton

    skeleton = "md6/player/human/base/assets/mesh/marine.md6skl"
    clips = sorted(n for n in by if n.endswith("_player.md6anim") and "/syncmelee/kill/" in n)
    if skeleton not in by or not clips or not stock.has_name(skeleton, "skeleton"):
        import pytest
        pytest.skip("the sources hold no player kill clips")
    e = convert_skeleton(P.object_file(by[skeleton]["body"]["object"]).read_bytes())[0]
    g = stock.read(skeleton)
    table = SE.joint_table(e)
    names = [n for n, _p in table]
    bind = SE.bind_pose(e)
    mt, mq = model_pose([p for _n, p in table], [q for q, _t in bind], [t for _q, t in bind])
    stored = SE._parse(e)["inverse"]
    # the stored inverse base pose is inverse_rows of the model bind, joint for joint
    assert max(abs(a - b) for i in range(len(names))
               for a, b in zip(struct.unpack(">12f", stored[i]), B.inverse_rows(mt[i], mq[i]))) < 1e-3
    lacks = [n for n in names if n.lower() not in {h.lower() for h, _p in SE.joint_table(g)}]
    parent_of = {n: (names[p] if p >= 0 else None) for n, p in table}
    # the lacking joints that form a chain (a joint with children, or the child of one): the blade's, not the
    # lone ones under the root
    attach, chain = B.helper_chain([n for n in lacks if any(parent_of.get(m) == n for m in names) or
                                    parent_of[n] in lacks], parent_of, [h for h, _p in SE.joint_table(g)])
    if attach is None:
        import pytest
        pytest.skip("the player skeleton has no joint chain the host lacks under one host joint")
    keep = [names.index(attach)] + [names.index(j) for j in chain]
    sub = B.subset_skeleton(e, keep)
    assert [n for n, _p in SE.joint_table(sub)] == [attach] + chain
    assert SE.joint_table(sub)[0][1] == -1 and all(p < i for i, (_n, p) in enumerate(SE.joint_table(sub)) if i)
    clip = convert_clip_bytes(P.object_file(by[clips[0]]["body"]["object"]).read_bytes(), skeleton.encode())
    carried, _rep = RT.carry(clip, e, g, skeleton)
    host_name = next(h for h, _p in SE.joint_table(g) if h.lower() == attach.lower())
    host, how = B.host_anchor_poses(carried, g, host_name)
    src = B.source_anchor_poses(clip, e, keep[0])
    corr = [B.relative(h[0], h[1], s[0], s[1]) for h, s in zip(host, src)]
    # the host's anchor sits where Eternal's does (the arm rig reproduces the limb): the correction is a turn
    assert max(math.sqrt(sum(c * c for c in t)) for t, _q in corr) < 0.5
    body = B.attachment_clip(clip, e, keep, corr, b"md6/x/sub.md6skl", SE._parse(e)["crc"])
    frames = AT.sample(body)
    assert len(frames) == len(corr) and sorted(frames[0][0]) == list(range(len(keep)))


def test_resample_keeps_step_with_a_host_clip_that_plays_faster_than_its_own_clock():
    from mounts.sdk.doom2016.anim.rates import PLAYER_SYNC_CLIP_RATE
    src = [(float(f), 0.0, 0.0) for f in range(11)]
    out = B.resample(src, 0.5, "t")
    assert [x for x, _y, _z in out] == [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0]
    assert B.resample(src, 1.0, "t") == src
    # frame k of the attachment holds the host clip's frame k / rate: the host's frame 69 at the attachment's 63
    long = [(float(f), 0.0, 0.0) for f in range(163)]
    assert abs(B.resample(long, PLAYER_SYNC_CLIP_RATE, "t")[63][0] - 63 / PLAYER_SYNC_CLIP_RATE) < 1e-9
    q = B.resample([(0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 1.0, 0.0)], 0.5, "q")
    assert abs(sum(c * c for c in q[1]) - 1.0) < 1e-9


def _top_blocks(text):
    import re
    return re.findall(r"^\t([A-Za-z]+)[^\n]*\{", text, re.M)


def test_the_attachment_and_its_carrier_end_with_every_section_the_2016_parser_requires():
    """R-GK5 live: the engine refused the attachment's md6Def ("expected 'props' but found '}'") and withdrew it, so
    the blade was attached with no model; the carrier failed with it. Stock order: player/mp/tp_body_mp.md6."""
    from mounts.doom_eternal.eternal.rules.sync import web as SW

    tail = ["aliases", "props", "eyeInfoCollection", "userChannelWeightGroupOverride"]
    text = B.md6def_text("md6/mods/s/blade.md6mesh", {"kill_a": "md6/mods/s/kill_a_blade.md6anim"})
    assert _top_blocks(text)[-4:] == tail
    # the clip force-loaded (R-GK5 live: without it PlayAnim failed silently and the blade never animated)
    alias = text[text.index('name "kill_a"'):text.index('anim "md6/mods/s/kill_a_blade.md6anim"')]
    assert "flags {" in alias and "forceLoad" in alias
    body = "{\n\tinit {\n\t}\n\tevents {\n\t}\n}\n"
    carrier, _rows, _rep = SW.carrier(body, set(), {}, lambda n: n)
    assert _top_blocks(carrier)[-4:] == tail
    out = B.add_props(carrier, B.props_block("mods/{{salt}}/p/blade.md6", "Roll1", "Roll1"))
    assert _top_blocks(out)[-4:] == tail and out.count("\tprops {") == 1
    assert out.index('prop "mods/{{salt}}/p/blade.md6"') > out.index("\tprops {") and \
        out.index('prop "mods/{{salt}}/p/blade.md6"') < out.index("eyeInfoCollection")
