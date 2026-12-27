from types import SimpleNamespace
import math
import struct

import pytest

from mounts.doom_dark_ages.darkages.animation import cook_animation, motion_asset, source_node_clips, write_actor_animation
from mounts.doom_dark_ages.darkages.read.animation import _stream_sets, parse_animation, read_animation
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.core.sources import SourceError
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def fixture(joint=0):
    # A single translating root keys x=0 at frame zero and x=2 metres at frame two.
    name = b"test.md6skl"
    checks = 987
    directory = bytearray(17)
    for i in range(8):
        struct.pack_into("<H", directory, 1 + 2*i, len(directory))
        run = struct.pack("<HBH", 0x8001, 1, joint) if joint > 255 else struct.pack("<HBB", 1, 1, joint)
        directory.extend(run if i == 6 else bytes(2))
    const = (144 + len(directory) + 15) & ~15
    first = const + 32
    frame = bytearray(96)
    fields = [48, 48, 48, 64, 64, 64, 64, 80, 80, 80, 80, 88, 48, 48, 48, 64, 96, 0, 3]
    struct.pack_into("<19H", frame, 0, *fields)
    struct.pack_into("<f", frame, 64, 2)
    frame[80] = 0x20
    blob = bytearray(first) + frame
    struct.pack_into("<I4H2I9H", blob, 0, len(blob), first, 0x41e, 3, 30, checks, checks,
                     1, const, 0, const + 16, const, const, const, const, 64)
    struct.pack_into("<f", blob, 44, 1)
    delta = (0, 0, 0, 1, 1, 1, 1, 1, 0, 0, 0, 0)
    struct.pack_into("<24f", blob, 48, *delta, *delta)
    blob[144:144 + len(directory)] = directory
    struct.pack_into("<2I", blob, const + 16, first // 16, len(blob) // 16)
    source = struct.pack("<I", len(name)) + name + struct.pack("<I12fI", 0, *([0]*12), len(blob)) + blob + b"\0\0"
    skeleton = bytearray(52)
    struct.pack_into("<I", skeleton, 24, checks)
    struct.pack_into("<f", skeleton, 48, 1)
    bodies = {("anim", "motion"): source, ("skeleton", name.decode()): skeleton}
    return bodies, SimpleNamespace(find=lambda k, n: SimpleNamespace(entry=SimpleNamespace(resource_version=31),
                                                                     data=bodies[k, n]), body=lambda a: a.data)


def test_v31_source_keys_and_target_directory_share_the_pose():
    bodies, catalog = fixture()
    source = parse_animation(bodies["anim", "motion"])
    target = parse_container(cook_animation(catalog, "motion", "md6/mods/test/body.md6skl", 0x1234))
    assert target["skel"] == b"md6/mods/test/body.md6skl"
    assert target["blob"][0x90:0x94] == bytes.fromhex("00011234")
    assert (source.frames, source.rate, source.joint_maps[6]) == (3, 30, (0,))
    for frame in range(3):
        _, src = decode_frame(AnimBlob(source.r1_blob(0, "<"), "<"), frame, "msb_stored", "contiguous")
        _, dst = decode_frame(AnimBlob(target["blob"], ">"), frame, "msb_stored", "contiguous")
        assert src[0] == [frame, 0, 0]
        assert dst[0] == pytest.approx([frame * UNITS_PER_METRE, 0, 0])


def test_fails_before_rebinding_an_incompatible_source_or_truncated_motion():
    bodies, catalog = fixture()
    bodies["skeleton", "test.md6skl"][24] ^= 1
    with pytest.raises(ValueError, match="different skeleton"):
        cook_animation(catalog, "motion", "target", 0)
    with pytest.raises(ValueError, match="truncated"):
        parse_animation(bodies["anim", "motion"][:-3])


def test_wide_source_joint_projects_before_2016_key_encoding():
    _, catalog = fixture(joint=427)
    dst = cook_animation(catalog, "motion", "target", 0, inherited_rigs={"test.md6skl": ({427: 19}, {})})
    blob = AnimBlob(parse_container(dst)["blob"], ">")
    for i in range(3):
        _, positions = decode_frame(blob, i, "msb_stored", "contiguous")
        assert positions == {19: pytest.approx([i * UNITS_PER_METRE, 0, 0])}


def test_multi_bank_frame_offsets_and_ownership():
    banks = struct.pack("<IIIHHIIIHH", 48, 19, 0, 2, 4, 16, 12, 19, 1, 4)
    tail = struct.pack("<2H", 2, 3) + banks + struct.pack("<6H", 0, 16, 0, 0, 0, 1)
    fetch = lambda index, stored, size: bytes([index + 1]) * size
    assert _stream_sets(tail, 3, fetch) == [bytes([1])*16, bytes([1])*32, bytes([2])*16]
    with pytest.raises(ValueError, match="stream bank"):
        _stream_sets(tail[:-2] + bytes(2), 3, fetch)
    with pytest.raises(ValueError, match="Truncated animation stream bank"):
        _stream_sets(tail, 3, lambda *args: b"")


def test_mounted_streamed_cinematic_and_model_viewer_tracks(monkeypatch):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    cinematic = "md6/cinematics/sequences/m13_mchcthu/shots/m13_mchcthu_0060/ani/m13_mchcthu_0060_ani_master__baron.md6anim"
    viewer = "md6/characters/hellknight/base/motion/model_viewer/model_viewer_idle.md6anim"
    with SOURCE.open() as catalog:
        assert not catalog.find("anim", cinematic)
        extra = catalog.level_assets("anim", [cinematic, "missing/animation"])
        monkeypatch.setattr(type(catalog.mount), "supplemental_archives",
                            lambda *_: pytest.fail("Repeated clip lookup rescanned the level archives"))
        assert motion_asset(catalog, "missing/animation") is None
        assert motion_asset(catalog, cinematic) is extra[cinematic]
        for name, asset, crc, frames, sets in (
            (cinematic, motion_asset(catalog, cinematic), 0x18c4, 434, 7),
            (viewer, motion_asset(catalog, viewer), 0x9a10, 41, 1),
        ):
            clip = read_animation(catalog, asset)
            assert (clip.frames, clip.rate, len(clip.frame_sets)) == (frames, 30, sets)
            src = AnimBlob(clip.r1_blob(crc, "<"), "<")
            for fs in src.fs:
                width = (fs["frameRange"] + 7) // 8
                for name in "RSTU":
                    for i in range(len(src.maps["anim"+name])):
                        at = fs["base"]+fs[name+"Bits"]+i*width
                        mask = src.b[at:at+width]
                        assert mask[0]&128 == 0 and mask[-1]&((1<<(-fs["frameRange"]%8))-1) == 0
            body = cook_animation(catalog, name, "md6/mods/test/body.md6skl", crc, asset=asset)
            dst = AnimBlob(parse_container(body)["blob"], ">")
            for i in range(frames):
                rot, pos = decode_frame(src, i, "msb_stored", "contiguous")
                actual_rot, actual_pos = decode_frame(dst, i, "msb_stored", "contiguous")
                assert actual_rot.keys() == rot.keys() and pos.keys() == actual_pos.keys()
                for joint,q in rot.items():
                    assert abs(sum(a*b for a,b in zip(q,actual_rot[joint]))) >= math.cos(math.radians(.006)/2)
                for joint, vector in pos.items():
                    assert actual_pos[joint] == pytest.approx([x * UNITS_PER_METRE for x in vector], abs=.0002)


@pytest.mark.mounted
def test_original_split_body_and_independent_helpers_fit_native_pose_windows():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    from mounts.sdk.doom2016.anim.framesets import native_framesets
    from mounts.sdk.doom2016.anim.anim_tracks import WIDTH
    from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
    from bisect import bisect_left
    prefix = "md6/player/doomslayer_1p/base/motion/mechanics/sync/playervsai/sync_execute/baron/above_front_execute_01__"
    def scales(anim):
        result = {}
        for f in anim.fs:
            base = f["base"]
            cursor = base+f["rangeS"]
            rec = (f["frameRange"]+7)//8
            for i,j in enumerate(anim.maps["animS"]):
                track = result.setdefault(j,{})
                frame = f["frameStart"]
                track[frame] = struct.unpack_from(anim.e+"3f",anim.b,base+f["firstS"]+i*WIDTH["S"])
                bits = base+f["SBits"]+rec*i
                for n in range(1,f["frameRange"]):
                    if anim.b[bits+n//8] & (128 >> (n%8)):
                        track[frame+n] = struct.unpack_from(anim.e+"3f",anim.b,cursor)
                        cursor += WIDTH["S"]
        for j,row in result.items():
            frames = sorted(row)
            for t in range(anim.h["numFrames"]):
                if t in row:
                    continue
                n = bisect_left(frames,t)
                if n == len(frames):
                    row[t] = row[frames[-1]]
                else:
                    a,b = frames[n-1:n+1]
                    row[t] = [x+(y-x)*(t-a)/(b-a) for x,y in zip(row[a],row[b])]
        return result
    with SOURCE.open() as catalog:
        for role in ("baron1","gore_kit_1","spear_1p"):
            name = prefix+role+".md6anim"
            source = read_animation(catalog,catalog.find("anim",name))
            skeleton = parse_skeleton(catalog.body(catalog.find("skeleton",source.skeleton)))
            original = AnimBlob(source.r1_blob(0,"<"),"<")
            result = cook_animation(catalog,name,"md6/mods/test/helper.md6skl",0)
            assert native_framesets(result) == result
            cooked = AnimBlob(parse_container(result)["blob"],">")
            assert original.maps == cooked.maps and len(skeleton.joint_names) >= 55
            if role == "baron1":
                assert skeleton.joint_names[49].endswith("b_head_part01_md") and set(range(45,51)) <= set(original.maps["animT"])
                assert original.fs[0]["totalSize"] > 32768
            assert cooked.fs[-1]["frameRange"] == 1 and all(f["frameRange"]<=62 and
                f["totalSize"]+cooked.h["nextSize"]<=16384 for f in cooked.fs)
            a,b = scales(original),scales(cooked)
            for joint in a:
                for frame in a[joint]:
                    assert b[joint][frame] == pytest.approx(a[joint][frame],abs=.00001)
            for frame in range(source.frames):
                r,t = decode_frame(original,frame,"msb_stored","contiguous")
                rr,tt = decode_frame(cooked,frame,"msb_stored","contiguous")
                for j,q in r.items():
                    assert abs(sum(x*y for x,y in zip(q,rr[j]))) >= math.cos(math.radians(.006)/2)
                for j,v in t.items():
                    assert tt[j] == pytest.approx([x*UNITS_PER_METRE for x in v],abs=.0002)


@pytest.mark.mounted
def test_installed_combat_motion_events_and_source_web(tmp_path):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    web = "animweb/characters/baron"
    via, dest = "hands_melee/meleeforward_150_right", "hands_combat/idle"
    with SOURCE.open() as catalog:
        nodes = source_node_clips(catalog, web, [web + "/" + via, dest])
        result = write_actor_animation(catalog, "characters/baron/base/baron", nodes, tmp_path, "test", 0x18c4,
                                       source_web=web, movement_graph="baron", entrance_node=web + "/spawn/teleport_entrance")
        assert result["web"] == "decls/animweb/body"
        for node, expected in [(via, 42), (dest, 41)]:
            cooked = parse_container((tmp_path / "animations" / (nodes[node] + ".bmd6anim")).read_bytes())
            controls = AnimBlob(cooked["blob"], ">")
            assert (controls.h["numFrames"], controls.h["frameRate"]) == (expected, 30)
            assert all(decode_frame(controls, frame, "msb_stored", "contiguous")[0] for frame in range(expected))
        model = parse_text((tmp_path / "meshes/body.md6.decl").read_text())
        event_rows = model.find("events").find("anim", "animations/" + nodes[via] + ".md6anim").all("event")
        assert [(e.name, int(e.value("frame"))) for e in event_rows if "SphereModelTrace" in e.name] == [
            ("ae_startSphereModelTraceWithAutoStop", 11), ("ae_endSphereModelTrace", 17)]
        assert model.find("jointGroups").find("traceGroup", "right_arm")
        info = model.find("props").find("prop", "_info")
        assert info.find("tag", "eyereferenceleft").value("parent") == '"head_part01_md"'
        assert info.find("tag", "eyereferenceright").value("parent") == '"head_part01_md"'
        web_text = parse_text((tmp_path / "decls/animweb/body.decl").read_text())
        subs = web_text.find("subWebs")
        assert subs.find("subWeb", "code").find("node", "idle")
        assert subs.find("subWeb", "hands_relaxed").find("node", "idle")
        editor = subs.find("subWeb", "editor")
        assert {n.name for n in editor.all("node")} == {"idle", "placed", "selected", "hovered"}
        assert (tmp_path / editor.find("node", "idle").find("blendTrees").find("tree").find("anims").find("alias").find("name").name).with_suffix(".bmd6anim").exists()
        entrance = subs.find("subWeb", "spawn").find("node", "teleport_entrance")
        assert len(entrance.find("blendTrees").find("tree").find("anims").all("alias")) == 3
        assert entrance.find("edges").find("edge").value("toState") == '"idle"'
        group = subs.find("subWeb", "hands_melee")
        assert group.find("node", "meleeforward_150_right").find("edges").find("edge").value("toState") == '"to_idle"'
        assert group.find("node", "to_idle").find("edges").find("edge").value("toSubWeb") == '"hands_combat"'
        combat = subs.find("subWeb", "hands_combat")
        for gait in ("walk", "run", "sprint"):
            node = combat.find("node", gait)
            tree = node.find("blendTrees").find("tree")
            assert tree.value("blendEq") == '"blendy1( bodyMoveAngle, anim[0, 3] )"'
            poses = tree.find("anims").all("alias")
            assert [p.value("coordinate") for p in poses] == ["( 0 )", "( 90 )", "( -90 )", "( 180 )"]
            assert all((tmp_path / p.find("name").name).with_suffix(".bmd6anim").is_file() for p in poses)
