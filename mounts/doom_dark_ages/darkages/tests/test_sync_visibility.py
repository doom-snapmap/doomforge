from collections import defaultdict

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import Node, parse
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import animation, rig, sync_assets, sync_models, sync_visibility
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.interactions import player_interactions
from mounts.doom_dark_ages.darkages.read.animation import read_animation
from mounts.doom_dark_ages.darkages.read.mesh import load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.decltree import block, unq
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model.md6_codec import parse_mesh

pytestmark = pytest.mark.mounted


def test_weapon_events_select_source_draws_on_the_matching_cast_participant():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog, paths.work_directory() as folder:
        actor = actor_edit(catalog, actor_inheritance(catalog, "ai/superheavy/baron")[0])
        casts = player_interactions(catalog, actor, Node("", children=[]))["executions"]
        rows = {}
        for ex in casts:
            for c in ex["casts"]:
                t = next(t for t in c["tracks"] if t["role"] == "INSTIGATOR")
                text, _ = model_binding(catalog, t["model"])
                rows[t["model"], t["clip"]] = sync_assets._source_events(parse(text.decode()), t["clip"])
        selections = sync_visibility.cast_switches(catalog, casts, rows, lambda _: 30)
        model = "weapons/spear/base/spear_1p"
        assert set(selections) == {model}
        parts = sync_models.write_helper_models(catalog, folder, "casttest", {model}, switches=selections)
        result = parts[model]["mesh_visibility"]
        shown = "blade_base_stab"
        variants = {"blade_base_throw", "blade_empowered_slash"}
        assert set(result["initially_hidden"]) == variants
        _, path = model_binding(catalog, model)
        skeleton, original = load_rigged_lod0(catalog, catalog.find("baseModel", path))
        source = {d.name: d for d in original}
        mesh = parse_mesh((folder / ("meshes/" + sync_assets.helper_stem(model) + ".bmd6model")).read_bytes())
        assert mesh.skeleton_name.endswith(b".md6skl") and parts[model]["source_joints"] == len(skeleton.parents)
        native = {d.name.decode(): d for d in mesh.meshes}
        palette = np.argsort(np.frombuffer(mesh.joint_remap, np.uint8))
        for name in variants | {shown}:
            draw, src = native[name], source[name]
            np.testing.assert_array_equal(np.frombuffer(draw.indices, ">u2"), src.indices)
            assert draw.material.decode() == parts[model]["materials"][src.material]
            xyz = np.frombuffer(draw.verts, ">f4").reshape(-1, 12)[:, :3]
            np.testing.assert_allclose(xyz, src.positions * UNITS_PER_METRE, atol=0.0001)
            vert = np.frombuffer(draw.verts, np.uint8).reshape(-1, 48)
            ids, weight1, weights23 = rig.target_influences(src.joints, src.weights, src.positions, rig._hierarchy(skeleton))
            np.testing.assert_array_equal(palette[draw.joint_offset + vert[:, 28:32].astype(int)], ids)
            np.testing.assert_array_equal(vert[:, 27] & 127, weight1)
            np.testing.assert_array_equal(vert[:, 23], weights23)
        coverage = {}
        for clip, changes in result["clips"].items():
            asset = catalog.find("anim", clip)
            motion = read_animation(catalog, asset)
            crc = parts[model]["skeleton_crc"]
            little = AnimBlob(motion.r1_blob(crc, "<"), "<")
            body = animation.cook_animation(catalog, clip, mesh.skeleton_name.decode(), crc, asset=asset)
            big = AnimBlob(parse_container(body)["blob"], ">")
            assert little.maps == big.maps and little.constR == big.constR
            np.testing.assert_allclose(np.asarray(little.constT) * UNITS_PER_METRE, big.constT, atol=0.0001)
            for frame in {int(event["frame"]) for event in changes["events"]}:
                sr, st = decode_frame(little, frame, "msb_stored", "contiguous")
                tr, tt = decode_frame(big, frame, "msb_stored", "contiguous")
                assert sr.keys() == tr.keys() and st.keys() == tt.keys()
                for joint in sr:
                    np.testing.assert_allclose(sr[joint], tr[joint], atol=0.0001)
                for joint in st:
                    np.testing.assert_allclose(np.asarray(st[joint]) * UNITS_PER_METRE, tt[joint], atol=0.0001)
            table = block("anim")
            sync_visibility.add_events(table, clip, 999, result)
            frames = defaultdict(list)
            for e in table.all("event"):
                frames[int(e.value("frame"))].append((e.name, unq(e.value("string"))))
            visible = {shown}
            observations = []
            for frame, commands in sorted(frames.items()):
                for op, name in commands:
                    (visible.add if op == "ae_showMesh" else visible.discard)(name)
                assert len(visible) == 1
                observations.append((frame, next(iter(visible))))
            coverage[clip.split("/")[-1].split("__")[0]] = observations
        assert coverage == {"above_front_execute_01": [(68, "blade_base_throw")],
                            "above_back_execute_01": [(59, "blade_base_throw")],
                            "front_execute_03": [(0, "blade_empowered_slash"), (29, shown)]}
