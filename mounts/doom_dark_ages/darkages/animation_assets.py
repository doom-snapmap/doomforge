"""Verify the animation web against each generated model's clip paths and cooked skeleton."""

from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
from pathlib import PurePosixPath
import struct

import numpy as np

from mounts.sdk.doom2016.anim.anim_r1 import parse_container, require_playback_joints
from mounts.sdk.doom2016.anim.decltree import parse_text, unq
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model.md6_codec import VERT_SIZE, parse_mesh


def _surface_fingerprints(draws):
    by_surface = defaultdict(list)
    for name, vertices, indices in draws:
        # Each corner holds its written position and UV. Preserve winding and duplicate faces.
        triangles = vertices[indices].reshape(-1, 60).view("V60").ravel()
        by_surface[name].append(triangles)
    return {name: sha256(np.sort(np.concatenate(parts)).tobytes()).hexdigest()
            for name, parts in by_surface.items()}


def source_geometry(surfaces, *, model_scale=1.0):
    unit_scale = UNITS_PER_METRE * model_scale
    return _surface_fingerprints(
        (draw.name, np.column_stack((draw.positions * unit_scale, draw.uvs)).astype(">f4").view(np.uint8),
         draw.indices.ravel()) for draw in surfaces)


def _cooked_surfaces(geometry):
    for draw in geometry.meshes:
        vertices = np.frombuffer(draw.verts, np.uint8).reshape(-1, VERT_SIZE)[:, :20]
        indices = np.frombuffer(draw.indices, ">u2")
        if len(indices) and indices.max() >= len(vertices):
            raise ValueError(f"Invalid vertex index in {draw.name.decode()}")
        yield draw.name.decode("utf-8"), vertices, indices


def _verify_geometry(expected, surfaces):
    actual = _surface_fingerprints(surfaces)
    changed = sorted(name for name in actual.keys() | expected.keys() if actual.get(name) != expected.get(name))
    if changed:
        raise ValueError("Cooked triangles differ from the source on: " + ", ".join(changed))


def verify_preview(catalog, source_model, folder, receipt):
    from mounts.sdk.core.decl.decltext import parse, unquote, write
    from mounts.doom_dark_ages.darkages import animation, render_preview
    from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
    from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
    from mounts.sdk.doom2016.anim.editor import STATES

    alias, source = render_preview.preferred_idle(source_model, catalog=catalog)
    if receipt.get("alias") != alias or receipt.get("source") != source:
        raise ValueError(f"The source selects {alias} ({source}) for the Toybox")
    motion, _ = animation._source_motion(catalog, source, None, None, None)
    source_rig = parse_skeleton(catalog.body(animation._asset(catalog, "skeleton", motion.skeleton)))
    tile = parse((folder / "editor/templates/encounter.decl").read_text(encoding="utf-8"))
    model = unquote(tile.scalar("edit", "renderInfo", "renderModelName"))
    web = unquote(tile.scalar("edit", "eventInfo", "animWebDecl"))
    definition = parse_text((folder / (model + ".decl")).read_text(encoding="utf-8"))
    mesh = PurePosixPath(definition.find("init").find("mesh").name)
    geometry = parse_mesh((folder / mesh.with_suffix(".bmd6model")).read_bytes())
    rig = skeleton_edit._parse((folder / mesh.with_suffix(".bmd6skl")).read_bytes())
    require_playback_joints(rig["nj"], model)
    if receipt.get("model") != model or receipt.get("frames") != motion.frames or receipt.get("joints") != rig["nj"]:
        raise ValueError(f"The Toybox model, frame count or skeleton differs from the preview record for {source}")
    names = {name.decode("utf-8"): i for i, name in enumerate(rig["names"][:rig["nj"]])}
    base = unquote(source_model.scalar("edit", "model"))
    mesh_rig, draws = load_rigged_lod0(catalog, animation._asset(catalog, "baseModel", base))
    visible = default_surfaces(draws, write(source_model))
    triangles = sum(len(d.indices) // 3 for d in visible)
    if triangles != sum(d.num_tris for d in geometry.meshes) or triangles != receipt.get("triangles"):
        raise ValueError(f"The Toybox mesh does not retain the source's {triangles} visible triangles")
    if mesh_rig.joint_names != source_rig.joint_names or mesh_rig.parents != source_rig.parents:
        motion = render_preview._remap_source_motion(catalog, mesh_rig, motion, source)
        source_rig = mesh_rig
    projection = {i: names[joint] for i, joint in enumerate(source_rig.joint_names) if joint in names}
    moving = set().union(*motion.joint_maps[4:7])
    skin = render_preview.first_skin(source_rig, motion)
    tol = float(receipt.get("compaction_tol", 1e-6))
    for joint in {int(j) for d in visible for j in np.unique(d.joints[d.weights > 0])} - projection.keys():
        ancestor = joint
        while ancestor >= 0 and ancestor not in projection and (tol > 1e-6 or ancestor not in moving):
            ancestor = source_rig.parents[ancestor]
        if ancestor not in projection or not np.allclose(skin[joint], skin[ancestor], rtol=0, atol=tol):
            raise ValueError(f"The Toybox mesh lost the motion of source joint {source_rig.joint_names[joint]} in {source}")
    channels = {i: i for i in range(rig["nc"])}
    expected = None if receipt.get("cloth_baked") else animation._cook_motion(
        motion, geometry.skeleton_name.decode("utf-8"), rig["crc"], joint_projection=(projection, channels))
    tree = parse_text((folder / (web + ".decl")).read_text(encoding="utf-8"))
    nodes = tree.find("subWebs").find("subWeb", "editor").all("node")
    if [unq(m.key) for m in tree.find("props").find("modelInfos").children] != [model] or {n.name for n in nodes} != set(STATES):
        raise ValueError(f"The Toybox animation web does not bind the expected model and editor states for {source}")
    clips = {n.find("blendTrees").find("tree").find("anims").find("alias").find("name").name for n in nodes}
    for path in clips:
        raw = (folder / PurePosixPath(path).with_suffix(".bmd6anim")).read_bytes()
        if expected is not None:
            if raw != expected:
                raise ValueError(f"The cooked Toybox animation {path} differs from {source}")
        else:
            from mounts.sdk.doom2016.anim import anim_r1, anim_tracks
            try:
                container = anim_r1.parse_container(raw)
                if (len(container["blob"]) != container["total"]
                        or len(container["trailing"]) != 2
                        or container["skel"] != geometry.skeleton_name
                        or len(anim_tracks.sample(raw)) != motion.frames):
                    raise ValueError(f"The cooked Toybox animation {path} is truncated or mismatches {source}")
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError(f"The cooked Toybox animation {path} is invalid: {exc}") from exc
    return {"source": source, "joints": rig["nj"], "frames": motion.frames}


def _source_joints(skeleton, role, source_rig, multipart):
    count = skeleton["nj"]
    indices = role.get("source_joints") if multipart else range(count)
    if (indices is None or len(indices) != count or any(type(i) is not int or i < 0 for i in indices)
            or len(set(indices)) != count):
        raise ValueError(f"{role['model']} has an invalid source joint mapping")
    retained = set()
    for i, source in enumerate(indices):
        if source >= len(source_rig.joint_names):
            continue
        name = source_rig.joint_names[source]
        if skeleton["names"][i].decode("utf-8") != name:
            raise ValueError(f"{role['model']} changes source joint {source} ({name})")
        parent, = struct.unpack(">h", skeleton["parent"][i])
        if parent < -1 or parent >= i or (indices[parent] if parent >= 0 else -1) != source_rig.parents[source]:
            raise ValueError(f"{role['model']} changes the source parent of joint {name}")
        retained.add(source)
    return retained


def verify_roles(folder, motion, source_rig=None, source_surfaces=None, *, model_scale=1.0):
    web = parse_text((folder / (motion["web"] + ".decl")).read_text(encoding="utf-8"))
    models = [unq(row.key) for row in web.find("props").find("modelInfos").children]
    roles = motion.get("render_parts") or [{"model": motion["model"], "clips": motion["clips"]}]
    nodes = {f"{sub.name}/{node.name}": node for sub in web.find("subWebs").all("subWeb") for node in sub.all("node")}
    source_nodes = motion["web_clip_slots"]
    missing = motion["web_conversion"]["missing_nodes"]
    for name in source_nodes.keys() - missing.keys() - nodes.keys():
        raise ValueError(f"Source animation node {name} is absent from {motion['web']}")

    result, source_clock = {}, {}
    retained = set()
    surface_rows = []
    for role in roles:
        model = role["model"]
        if models.count(model) != 1:
            raise ValueError(f"Expected one animation web role for {model}")
        index = str(models.index(model))
        definition = parse_text((folder / (model + ".decl")).read_text(encoding="utf-8"))
        mesh = PurePosixPath(definition.find("init").find("mesh").name)
        geometry = parse_mesh((folder / mesh.with_suffix(".bmd6model")).read_bytes())
        skel = geometry.skeleton_name
        if source_surfaces is not None:
            surface_rows.extend(_cooked_surfaces(geometry))
        skeleton = skeleton_edit._parse((folder / mesh.with_suffix(".bmd6skl")).read_bytes())
        crc = skeleton["crc"]
        require_playback_joints(skeleton["nj"], model)
        if source_rig is not None:
            retained.update(_source_joints(skeleton, role, source_rig, bool(motion.get("render_parts"))))
        aliases = defaultdict(set)
        for row in definition.find("aliases").all("alias"):
            aliases[row.find("name").name].add(row.find("anim").name)
        files = set(role["clips"].values())
        for values in aliases.values():
            files.update(values)
        for name, node in nodes.items():
            operands = [row.find("name").name for tree in node.find("blendTrees").all("tree")
                        if tree.value("modelIndex") == index for row in tree.find("anims").all("alias")]
            if name in source_nodes and name not in missing:
                expected = [role["clips"][source] for source in source_nodes[name]]
                if operands != expected:
                    raise ValueError(f"Animation node {name} selects different clips for {model}")
            for operand in operands:
                if operand == "_default.md6anim":
                    continue
                if operand.endswith(".md6anim"):
                    files.add(operand)
                elif operand not in aliases:
                    raise ValueError(f"Animation node {name} has no alias {operand} on {model}")
        clock = {}
        for path in sorted(f for f in files if f.startswith("animations/")):
            clip = parse_container((folder / PurePosixPath(path).with_suffix(".bmd6anim")).read_bytes())
            count, = struct.unpack_from(">H", clip["blob"], 0x90)
            compatible = struct.unpack_from(f">{count}H", clip["blob"], 0x92)
            if clip["skel"] != skel or crc not in compatible:
                raise ValueError(f"Animation {path} and model {model} refer to different skeletons")
            clock[path] = struct.unpack_from(">2H", clip["blob"], 0x10)
        for source, path in role["clips"].items():
            if source_clock.setdefault(source, clock[path]) != clock[path]:
                raise ValueError(f"Animation roles disagree on the length or frame rate of {source}")
        result[model] = len(files)
    if source_surfaces is not None:
        _verify_geometry(source_geometry(source_surfaces, model_scale=model_scale), surface_rows)
    if source_rig is not None and len(retained) != len(source_rig.joint_names):
        missing = [name for i, name in enumerate(source_rig.joint_names) if i not in retained]
        raise ValueError("Missing source joints across the cooked animation roles: " + ", ".join(missing))
    return result


def verify_phase_roles(folder, motion):
    roles = motion.get("render_parts", [])
    if len(roles) < 2:
        return {}
    web = parse_text((folder / (motion["web"] + ".decl")).read_text(encoding="utf-8"))
    models = [unq(row.key) for row in web.find("props").find("modelInfos").children]
    markers = {}
    for role in roles:
        name = role["model"]
        definition = parse_text((folder / (name + ".decl")).read_text(encoding="utf-8"))
        clips = defaultdict(list)
        for anim in definition.find("events").all("anim"):
            clips[anim.name].extend(row for row in anim.all("event") if row.name == "ae_phaseMarker")
        markers[name] = clips

    result = {}
    for sub in web.find("subWebs").all("subWeb"):
        for node in sub.all("node"):
            flags = node.find("props").find("customFlags")
            if not flags or "AW_CF_SYNCGROUP_LOCO" not in flags.head:
                continue
            name = f"{sub.name}/{node.name}"
            baseline, counts, part_models = None, [], []
            for tree in node.find("blendTrees").all("tree"):
                model = models[int(tree.value("modelIndex"))]
                if model not in markers:
                    continue
                comparable = deepcopy(tree)
                comparable.find("modelIndex").head[1] = "0"
                slot_markers = []
                for row in comparable.find("anims").all("alias"):
                    clip = row.find("name")
                    slot_markers.append(markers[model][clip.name])
                    clip.head[1] = '""'
                if baseline is None:
                    baseline = comparable, slot_markers
                    counts = [len(events) for events in slot_markers]
                elif baseline != (comparable, slot_markers):
                    raise ValueError(f"Animation node {name} has different blend or phase data on {model}")
                part_models.append(model)
            if len(part_models) > 1:
                result[name] = {"models": part_models, "phase_markers_per_slot": counts}
    return result
