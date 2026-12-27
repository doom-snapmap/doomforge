import numpy as np
import pytest
from pathlib import Path
import subprocess

from mounts.sdk.core.package import load
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import render_parts, rig
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.source import SOURCE


def test_unweighted_sockets_share_real_triangles_without_losing_geometry(tmp_path):
    from mounts.doom_dark_ages.darkages import animation_assets
    from mounts.doom_dark_ages.darkages.read.mesh import MeshSurface
    from mounts.doom_dark_ages.darkages.read.skeleton import Skeleton
    from mounts.sdk.doom2016.model.md6_codec import parse_mesh

    count = 600
    skeleton = Skeleton(tuple(f"j{i}" for i in range(count)), (-1,) + (0,) * (count - 1),
                        ((0, 0, 0, 1),) * count, ((1, 1, 1),) * count, ((0, 0, 0),) * count,
                        (tuple(np.eye(4)[:3].ravel()),) * count, (), (), (), (), (), ())
    points = np.array([(x + dx, y, 0) for x in range(0, 12, 3) for dx, y in ((0, 0), (1, 0), (0, 1))], dtype=float)
    draw = MeshSurface("body", "skin", points, np.tile((0, 0, 1), (12, 1)), points[:, :2], np.arange(12),
                       np.zeros((12, 1), np.uint16), np.ones((12, 1)), np.tile((1, 0, 0), (12, 1)),
                       np.zeros(12, dtype=np.uint8))
    parts = render_parts.partition(skeleton, [draw])
    assert len(parts) == 3 and all(len(part.skeleton.parents) <= 248 for part in parts)
    assert set.union(*(set(part.joint_map) for part in parts)) == set(range(count))
    triangles = []
    for part in parts:
        surface, = part.surfaces
        triangles.extend(surface.positions[surface.indices, 0].reshape(-1, 3).tolist())
    assert sorted(triangles) == points[:, 0].reshape(-1, 3).tolist()
    render_parts.write_meshes(parts, tmp_path, "test", {"skin": "skin"})
    models = [parse_mesh(path.read_bytes()) for path in tmp_path.glob("*.bmd6model")]
    assert len(models) == len(parts)
    assert len(list(tmp_path.glob("*.bmd6skl"))) == len(parts)
    source = animation_assets.source_geometry([draw])
    def cooked():
        return [surface for model in models for surface in animation_assets._cooked_surfaces(model)]
    animation_assets._verify_geometry(source, cooked())
    first = models[0].meshes[0]
    first.indices = first.indices[2:4] + first.indices[:2] + first.indices[4:]
    with pytest.raises(ValueError, match="differ from the source on: body"):
        animation_assets._verify_geometry(source, cooked())


def test_companions_follow_their_animation_owner_and_rebind_in_role_order():
    from mounts.sdk.core.paths import lua_host
    path = Path(__file__).parent
    proc = subprocess.run([lua_host(), path / "render_companions.lua", path.parent / "lua"], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_render_role_uses_its_members_wound_declaration(tmp_path):
    from mounts.doom_dark_ages.darkages.member import Member

    wound = "gore_rt_arm_lower_chunk_base"
    target = "decls/gorewounds/" + wound
    masks = render_parts.wound_masks({"surfaces": ["arm"], "kits": {}},
                                     {wound: {"target": target, "skin_hides": ["arm"]}})
    member = Member("second")
    render_parts.bind_roles(tmp_path, member, [None, None], role_masks=[{}, masks])
    script = (tmp_path / "scripts/actor_body_render_parts.lua").read_text()
    assert f'["{member.author(target)}"]' in script
    assert f'["{wound}"]' not in script


def test_pose_entries_travel_with_their_actors(tmp_path):
    from mounts.doom_dark_ages.darkages.member import Member
    from mounts.doom_dark_ages.darkages.pose_assets import write_actor_binding, write_cast_binding

    scripts = tmp_path / "scripts"
    (scripts / "lib").mkdir(parents=True)
    program = {"module": "rig"}
    write_actor_binding(tmp_path, Member("other"), program)
    assert 'owns("other/actor")' in (scripts / "actor_pose.lua").read_text()
    write_cast_binding(tmp_path, program, "cast", [["cast/body", "cast/copy"], ["cast/arm"]])
    text = (scripts / "cast_cast_pose.lua").read_text()
    for definition in ("cast/body", "cast/copy", "cast/arm"):
        assert f'owns("{definition}")' in text


def test_role_keeps_source_joint_identity_with_duplicate_names():
    import struct
    from types import SimpleNamespace
    from mounts.doom_dark_ages.darkages.animation_assets import _source_joints

    source = SimpleNamespace(joint_names=("root", "tip", "tip", "end"), parents=(-1, 0, 0, 2))
    target = {"nj": 3, "names": [b"root", b"tip", b"end"],
              "parent": [struct.pack(">h", parent) for parent in (-1, 0, 1)]}
    role = {"model": "meshes/role", "source_joints": [0, 2, 3]}
    assert _source_joints(target, role, source, True) == {0, 2, 3}
    role["source_joints"] = [0, 1, 3]
    with pytest.raises(ValueError, match="source parent of joint end"):
        _source_joints(target, role, source, True)


@pytest.mark.mounted
def test_elemental_editor_idle_keeps_each_vertex_on_its_source_motion(tmp_path):
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_dark_ages.darkages import animation, effects, render_preview
    from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
    from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame, frame_scales
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container
    from mounts.sdk.doom2016.anim.decltree import parse_text
    from mounts.sdk.doom2016.snapmap.selection import box_extent
    from mounts.sdk.doom2016.units import UNITS_PER_METRE

    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    with mount as catalog:
        chain, model, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        decl, name = model_binding(catalog, model)
        skeleton, surfaces = load_rigged_lod0(catalog, catalog.find("baseModel", name))
        visible = default_surfaces(surfaces, decl.decode("utf-8-sig"))
        _, path, part, projected, mode, cloth_result, compaction_tol = render_preview._idle(
            catalog, parse(decl.decode("utf-8-sig")), skeleton, visible
        )
        source, _ = animation._source_motion(catalog, path, None, None, None)
        for directory in ("meshes", "animations", "decls/animweb"):
            (tmp_path / directory).mkdir(parents=True)
        tile = parse('{ edit = { renderInfo = { size = { x = 126; y = 126; z = 177; } offset = { z = -64; } } eventInfo = { } } }')
        model = parse(decl.decode("utf-8-sig"))
        preview = render_preview.write(catalog, tmp_path, "test", model, skeleton,
                                       visible, {d.material: d.material for d in visible}, tile, flying_actor=actor_edit(catalog, chain))
    placement = preview["placement"]
    assert placement["basis"] == "first pose ragdoll mass centre"
    assert placement["bodies"] == 32 and placement["mass_kg"] == 2692
    np.testing.assert_allclose(placement["pivot"], [23.921625, .311389, -1.160625], atol=.00001, rtol=0)
    md6 = parse_text((tmp_path / "meshes/editor_preview.md6.decl").read_text())
    shift = np.fromstring(md6.find("init").value("offset").strip("()"), sep=" ")
    np.testing.assert_allclose(placement["pivot"] + shift, [0, 0, 0], atol=.000001)
    render = tile.find("edit", "renderInfo")
    size, offset = ([float(render.scalar(field, axis)) for axis in "xyz"] for field in ("size", "offset"))
    low, high = box_extent(size, offset)
    assert low == (-87, -64, -73) and high == (100, 63, 105)
    assert render.find("modelWorldOffset") is None
    assert preview["alias"] == "model_viewer/idle" and path.endswith("/model_viewer/idle.md6anim")
    assert mode == "animated source idle" and projected.frames == source.frames == 60
    assert preview.get("cloth_baked") is True and cloth_result is not None
    assert len(part.skeleton.parents) <= 248
    original = np.array(sorted(part.joint_map, key=part.joint_map.get))
    matrices = render_preview.first_skin(skeleton, source)
    moving = set().union(*source.joint_maps[4:7])
    for before, after in zip(visible, part.surfaces, strict=True):
        assert before.indices is after.indices and before.positions is after.positions and before.weights is after.weights
        used = before.weights > 0
        pairs = np.unique(np.column_stack((before.joints[used], original[after.joints[used]])), axis=0)
        for source_joint, receiver in pairs:
            np.testing.assert_allclose(matrices[source_joint], matrices[receiver], atol=max(1e-6, compaction_tol + 1e-6), rtol=0)
            while source_joint != receiver:
                assert (compaction_tol > 1e-6 or source_joint not in moving) and skeleton.parents[source_joint] >= 0
                source_joint = skeleton.parents[source_joint]
    data = (tmp_path / "animations/editor_preview.bmd6anim").read_bytes()
    cooked = AnimBlob(parse_container(data)["blob"], ">")
    assert cooked.h["numFrames"] == source.frames and cooked.maps["animR"]
    from mounts.doom_dark_ages.darkages.animation import _cook_motion
    test_joint = source.joint_maps[4][-1]
    last_slot = _cook_motion(source, "preview.md6skl", 0, joint_projection=({test_joint: 255}, {}))
    assert AnimBlob(parse_container(last_slot)["blob"], ">").maps["animR"] == [255]
    with pytest.raises(ValueError, match="unsigned byte range"):
        source.project({test_joint: 256}, {})

    # Compare both the floating root and body against the chosen source clip.
    source_body = skeleton.joint_names.index("body_part01_md")
    source_track = AnimBlob(source.project({0: 0, source_body: 1}, {}).r1_blob(0, "<"), "<")
    target_body = part.joint_map[source_body]
    assert part.skeleton.joint_names[0] == "origin" and part.skeleton.translations[0] == (0., 0., 0.)
    assert 0 in cooked.maps["animT"]
    # Check the actual emitted animation places both eyes and the body inside the native box at every frame.
    eyes = [effects.tags(model)[eye] for eye in ("eyereferenceleft", "eyereferenceright")]
    points = [(part.skeleton.joint_names.index(joint), (*np.array(offset) * UNITS_PER_METRE, 1)) for joint, offset, _ in eyes]
    points.append((target_body, (0, 0, 0, 1)))
    rotation, scale, translation = render_preview._first_controls(part.skeleton, projected)
    translation *= UNITS_PER_METRE
    for frame in range(source.frames):
        before = decode_frame(source_track, frame, "msb_stored", "contiguous")[1]
        rot, trans = decode_frame(cooked, frame, "msb_stored", "contiguous")
        for joint, value in rot.items():
            rotation[joint] = value
        for joint, value in trans.items():
            translation[joint] = value
        for joint, value in frame_scales(cooked, frame).items():
            scale[joint] = value
        drawn = render_preview._pose(part.skeleton, rotation, scale, translation)
        for joint, local in points:
            position = drawn[joint, :3] @ local + shift
            assert np.all(low <= position) and np.all(position <= high), (frame, position)
        for native, original in ((0, 0), (target_body, 1)):
            np.testing.assert_allclose(trans[native], np.asarray(before[original]) * UNITS_PER_METRE, atol=.0003, rtol=0)


def test_flying_preview_without_a_ragdoll_keeps_its_first_pose_centre(monkeypatch):
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_dark_ages.darkages import animation, gibs, render_preview
    from mounts.sdk.doom2016.units import UNITS_PER_METRE

    model = parse("{}")
    actor = parse("{ clipModelInfo = { size = { x = 2; y = 4; z = 3; } offset = { z = -1; } } }")
    monkeypatch.setattr(gibs, "read_ragdoll", lambda *args: None)
    monkeypatch.setattr(animation, "_source_motion", lambda *args: (None, None))
    monkeypatch.setattr(render_preview, "_first_visible_bounds", lambda *_: (np.array([0, 1, -5]), np.array([10, 11, 15])))
    placement = render_preview.flying_placement(None, model, None, None, None, None, actor)
    assert placement["basis"] == "first pose geometry centre" and placement["pivot"] == [5, 6, 5]
    assert placement["aim_points"] == []
    assert placement["offset"][2] == np.floor(-UNITS_PER_METRE - 5)
    assert placement["size"][2] == np.ceil(2 * UNITS_PER_METRE - 5) - placement["offset"][2]


@pytest.mark.mounted
def test_mounted_elemental_companions_keep_only_authored_phase_markers(tmp_path):
    from types import SimpleNamespace
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_dark_ages.darkages.animation import _commands
    from mounts.sdk.doom2016.anim.decltree import block, parse_text, unq
    from mounts.sdk.doom2016.anim.editor import editor_animweb

    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    events = block("events")
    expected = {}
    with mount as catalog:
        _, name, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        model = parse(model_binding(catalog, name)[0].decode("utf-8-sig"))
        for alias in model.find("edit", "aliasMap").children:
            alias_name, source = unq(alias.key), unq(alias.value)
            if not alias_name.startswith(("combat/bank_", "combat/fly_forward")):
                continue
            path = f"animations/{alias_name}.md6anim"
            clip, _, _ = _commands(model, source, path, {}, {"ae_startFX": "test-fx", "ae_sound": "test-sound"}, True, {})
            events.children.append(clip)
            expected[path] = [row for row in clip.all("event") if row.name == "ae_phaseMarker"]

    assert sorted(len(markers) for markers in expected.values() if markers) == [8] * 6
    assert expected["animations/combat/fly_forward_01.md6anim"] == []
    assert any(clip.find("event", "ae_notify") for clip in events.children)
    web = parse_text(editor_animweb("animations/combat/fly_forward.md6anim", "meshes/body.md6", resource_prefix=""))
    roles = [{path: path.replace("animations/", f"animations/body_part{i}/") for path in expected} for i in (1, 2)]
    parts = [SimpleNamespace(surfaces=()) for _ in range(3)]
    render_parts.write_roles(tmp_path, parts, roles, block("aliases"), events, web, {})
    for i, paths in enumerate(roles, 1):
        entity = parse((tmp_path / f"entities/body_part{i}.decl").read_text())
        assert entity.scalar("edit", "flags", "hide") == "true"
        model = parse_text((tmp_path / f"meshes/body_part{i}.md6.decl").read_text())
        actual = {clip.name: clip.children for clip in model.find("events").all("anim")}
        assert actual == {paths[path]: marks for path, marks in expected.items() if marks}


def test_cross_scale_motion_requires_independent_bind_offsets():
    from types import SimpleNamespace
    from mounts.doom_dark_ages.darkages.animation import _same_bind_units
    values = np.array([[1, 0, 0], [1, 1, 0], [0, 0, 2]], dtype="<f4")
    def matches(offsets):
        skeleton = SimpleNamespace(parents=(-1, 0, 0), translations=values)
        clip = SimpleNamespace(joint_maps=((), (), (0, 1, 2)), constant_offsets=(0, 0, 0), constants=offsets.tobytes())
        return _same_bind_units(clip, skeleton)
    assert matches(values)
    assert not matches(values * .8)
    scaled = values.copy()
    scaled[2] *= .8
    assert not matches(scaled)


def test_preview_samples_animated_scale_between_sparse_keys():
    from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, frame_scales
    blob = AnimBlob.__new__(AnimBlob)
    blob.h, blob.maps, blob.boundaries = {"numFrames": 4}, {"animS": [3]}, [0]
    blob.fs = [{"frameStart": 0, "frameRange": 4, "firstSv": (1., 1., 1.),
                "rangeSv": (2., 3., 4.), "SBytes": bytes([0x20])}]
    assert frame_scales(blob, 0)[3] == [1., 1., 1.]
    assert frame_scales(blob, 1)[3] == [1.5, 2., 2.5]
    assert frame_scales(blob, 2)[3] == [2., 3., 4.]


@pytest.mark.mounted
def test_mounted_elemental_preserves_main_skin_and_socket_hierarchy():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    with mount as catalog:
        _, model, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        decl, asset = model_binding(catalog, model)
        skeleton, draws = load_rigged_lod0(catalog, catalog.find("baseModel", asset))
        visible = default_surfaces(draws, decl.decode("utf-8-sig"))
        parts = render_parts.partition(skeleton, visible)
        required = set(range(240))
        extended = render_parts.partition(skeleton, visible, preferred_size=226, actor_joints=required)
        assert required <= extended[0].joint_map.keys()
        assert all(p.surfaces for p in extended)
        assert max(len(p.skeleton.parents) for p in extended) <= render_parts.MAX_PLAYBACK_JOINTS
        assert render_parts.MAX_PLAYBACK_JOINTS == 248
        with pytest.raises(ValueError, match=r"physics and attachments needs 249 joints"):
            render_parts.partition(skeleton, visible, actor_joints=range(249))
        assert sum(len(draw.indices) for p in extended for draw in p.surfaces) == sum(len(draw.indices) for draw in visible)
    assert len(parts) == 2
    assert set.union(*(set(p.joint_map) for p in parts)) == set(range(len(skeleton.parents)))
    assert sum(len(s.indices) for p in parts for s in p.surfaces) == sum(len(s.indices) for s in visible)
    originals = {d.name: d for d in visible}
    for part in parts:
        assert len(part.skeleton.parents) <= render_parts.MAX_PLAYBACK_JOINTS
        for j, target in part.joint_map.items():
            assert part.skeleton.parents[target] == part.joint_map.get(skeleton.parents[j], -1)
            assert part.skeleton.inverse_bind[target] == skeleton.inverse_bind[j]
        back = np.array(sorted(part.joint_map, key=part.joint_map.get))
        for surface in part.surfaces:
            source = originals[surface.name]
            assert np.array_equal(surface.indices, source.indices)
            active = surface.weights > 0
            assert np.array_equal(back[surface.joints[active]], source.joints[active])
        materials = {d.material: d.material for d in part.surfaces}
        model, skl = rig.build_skinned_model(part.surfaces, part.skeleton, materials, "part.md6skl")
        assert model and skl


@pytest.mark.mounted
def test_mounted_wound_geometry_and_weights_survive_triangle_partitions():
    from collections import defaultdict
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_dark_ages.darkages import animation, effects
    from mounts.doom_dark_ages.darkages.pose_assets import cloth_inputs
    from mounts.doom_dark_ages.darkages.interactions import read_executions
    from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
    from mounts.doom_dark_ages.darkages.sync_wounds import transfer_caps
    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    with mount as catalog:
        chain, model, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        decl, name = model_binding(catalog, model)
        text = decl.decode("utf-8-sig")
        model = parse(text)
        skeleton, draws = load_rigged_lod0(catalog, catalog.find("baseModel", name))
        presentation = effects.read_presentation(catalog, chain[0])
        executions = read_executions(catalog, actor_edit(catalog, chain))
        surfaces = effects.gore_surfaces(presentation, draws, default_surfaces(draws, text), catalog=catalog,
                                         extra_caps=transfer_caps(catalog, executions, presentation.wounds))
        tags = effects.tags(model)
        anchors = animation.event_anchors(model, skeleton, tags)
        skeleton = rig.actor_skeleton(skeleton, tags, anchors)
        inputs = cloth_inputs(catalog, model, skeleton)
        assert len(inputs) == 19 and skeleton.joint_names.index("cheek_part02_lf1") in inputs
        required = render_parts.actor_joints(catalog, model, skeleton, tags, anchors)
        parts = render_parts.partition(skeleton, surfaces, render_parts.MAX_PLAYBACK_JOINTS, actor_joints=required)
        assert inputs <= parts[0].joint_map.keys()
    assert sum(len(d.indices) for d in surfaces) // 3 == 166827
    assert required <= parts[0].joint_map.keys()
    assert set.union(*(set(p.joint_map) for p in parts)) == set(range(len(skeleton.parents)))
    by_name = defaultdict(list)
    for part in parts:
        original = np.array(sorted(part.joint_map, key=part.joint_map.get))
        assert np.array_equal(np.asarray(part.skeleton.inverse_bind), np.asarray(skeleton.inverse_bind)[original])
        for draw in part.surfaces:
            by_name[draw.name].append((draw, original[draw.joints]))
    assert set(by_name) == {draw.name for draw in surfaces}
    assert any(len(pieces) > 1 for pieces in by_name.values())
    for draw in surfaces:
        pieces = [(draw, draw.joints), *by_name[draw.name]]
        signatures = []
        for piece, joints in pieces:
            assert piece.material == draw.material
            attrs = [piece.positions, piece.normals, piece.uvs, piece.tangents, piece.tangent_sign, piece.weights,
                     np.where(piece.weights > 0, joints, 0)]
            signatures.append(np.column_stack(attrs))
        rows = np.ascontiguousarray(np.concatenate(signatures))
        packed = rows.view(np.dtype((np.void, rows.strides[0]))).ravel()
        _, indices = np.unique(packed, return_inverse=True)
        vertices = np.split(indices, np.cumsum([len(s) for s in signatures])[:-1])
        triangles = [v[p.indices].reshape(-1, 3) for v, (p, _) in zip(vertices, pieces, strict=True)]
        def ordered(rows):
            return rows[np.lexsort(rows.T)]
        assert np.array_equal(ordered(triangles[0]), ordered(np.concatenate(triangles[1:])))
