"""Partition a source skin at triangle boundaries without changing its bind pose or weights."""

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, replace
import json
from pathlib import Path

import numpy as np

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.read.mesh import MeshSurface
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.read.skeleton import Skeleton
from mounts.sdk.doom2016.anim.anim_r1 import MAX_PLAYBACK_JOINTS, require_playback_joints
from mounts.sdk.doom2016.anim.decltree import block, leaf, q, unq


ORIGIN_TAG = "doomforge_render_origin"


def _pack(batch):
    width = max(d.joints.shape[1] for d in batch)
    attrs = {}
    for k in ("positions", "normals", "uvs", "joints", "weights", "tangents", "tangent_sign"):
        rows = [getattr(d, k) for d in batch]
        if k in ("joints", "weights"):
            rows = [np.pad(row, ((0, 0), (0, width-row.shape[1]))) for row in rows]
        attrs[k] = np.concatenate(rows)
    indices, offset = [], 0
    for draw in batch:
        indices.append(draw.indices.astype(np.uint32) + offset)
        offset += len(draw.positions)
    return replace(batch[0], **attrs, indices=np.concatenate(indices))


def material_groups(draws, switched=()):
    if len(draws) <= 64:
        return [(draw, [draw.name]) for draw in draws]
    by_material = defaultdict(list)
    for draw in draws:
        by_material[draw.material, draw.name if draw.name in switched else None].append(draw)
    result = []
    for items in by_material.values():
        result.extend(packed_groups(items))
    return result


def packed_groups(draws):
    batch, size = [], 0
    for draw in draws:
        if batch and size + len(draw.positions) > 65535:
            yield _pack(batch), [d.name for d in batch]
            batch, size = [], 0
        batch.append(draw)
        size += len(draw.positions)
    if batch:
        yield _pack(batch), [d.name for d in batch]


def part_name(index, body="body"):
    return f"{body}_part{index}" if index else body


def origin_tag(part):
    return {ORIGIN_TAG: (part.skeleton.joint_names[0], (0., 0., 0.), (0., 0., 0., 1.))}


def visible_groups(part, groups):
    names = {draw.name for draw in part.surfaces}
    return {key: kept for key, values in groups.items() if (kept := [name for name in values if name in names])}


def describe(parts, kits):
    return [{"model": f"meshes/{part_name(i)}.md6", "joints": list(part.skeleton.joint_names),
             "source_joints": sorted(part.joint_map, key=part.joint_map.get),
             "surfaces": [draw.name for draw in part.surfaces], "kits": visible_groups(part, kits),
             "triangles": sum(len(draw.indices) // 3 for draw in part.surfaces)}
            for i, part in enumerate(parts)]


def phase_events(events, clips):
    """Keep the source clip's synchronization markers on a projected animation role."""
    result = block("events")
    for anim in events.all("anim"):
        if anim.name in clips:
            markers = [event for event in anim.all("event") if event.name == "ae_phaseMarker"]
            if markers:
                result.children.append(block("anim", q(clips[anim.name]), children=markers))
    return result


def write_roles(folder, parts, clip_maps, aliases, events, web, kits, *, body="body"):
    from mounts.sdk.core.decl.decltext import write as write_entity
    from mounts.doom_dark_ages.darkages.gore import md6_mesh_kits
    from mounts.doom_dark_ages.darkages.sync_assets import _model_decl
    from mounts.sdk.doom2016.decls.build import block as section, kv

    parent = f"meshes/{body}.md6"
    roles = []
    for i, (part, clips) in enumerate(zip(parts[1:], clip_maps, strict=True), 1):
        name = part_name(i, body)
        model = f"meshes/{name}.md6"
        roles.append((model, clips))
        child_aliases = block("aliases")
        for alias in aliases.children:
            path = unq(alias.value("anim"))
            if path in clips:
                row = deepcopy(alias)
                row.find("anim").head[1] = q(clips[path])
                child_aliases.children.append(row)
        child = _model_decl(f'mesh {q(model + "mesh")}', phase_events(events, clips), child_aliases,
                            kits=md6_mesh_kits(visible_groups(part, kits)))
        render = section("renderModelInfo", kv("model", q(model)))
        caps = sorted({draw for names in visible_groups(part, kits).values() for draw in names})
        if caps:
            hidden = render.ensure("showHideMeshInfo").ensure("meshesToHide")
            hidden.set("num", str(len(caps)))
            for j, draw in enumerate(caps):
                hidden.set(f"item[{j}]", q(draw))
        proxy = section("", kv("inherit", q("func/animated")),
                        section("edit", section("flags", kv("hide", "true")), render))
        for relative, content in ((model + ".decl", child), (f"entities/{name}.decl", write_entity(proxy))):
            path = folder / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    extend_web(web, parent, roles)
    return md6_mesh_kits(visible_groups(parts[0], kits))


def wound_masks(receipt, wounds):
    local_names = set(receipt["surfaces"])
    masks = {}
    for node, wound in wounds.items():
        if not wound.get("target"):
            continue
        hide = sorted(local_names.intersection(wound.get("skin_hides", ())))
        show = sorted({mesh for kit in wound.get("mesh_kits", ()) for mesh in receipt["kits"].get(kit, ())})
        if hide or show:
            target = wound["target"]
            if target.rsplit("/", 1)[-1] != node:
                raise ValueError(f"Wound node {node} does not match its emitted declaration {target}")
            masks[target] = {"hide": hide, "show": show}
    return masks


def bind_roles(folder, member, parts, *, actor="actor", body="body", actor_member=None, role_masks=None):
    from mounts.doom_dark_ages.darkages.brain import _lua

    if len(parts) < 2:
        return
    script = folder / "scripts" / ((actor + "_" + body).replace("/", "_") + "_render_parts.lua")
    script.parent.mkdir(parents=True, exist_ok=True)
    owner_def = _lua((actor_member or member).asset(actor))
    rows = [
        "api = 1",
        'if not (type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true) then',
        f"  on.spawn({owner_def}, function(owner)",
    ]
    for i in range(1, len(parts)):
        name = member.asset(part_name(i, body))
        rows.append(f'    owner:run_event("ae_spawnEntityAtTag", decl("entityDef", {json.dumps(name)}), "{ORIGIN_TAG}", true)')
    rows.extend(["  end)", "end"])
    lib = folder / "scripts/lib/render_companions.lua"
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_bytes(Path(__file__).with_name("lua").joinpath(lib.name).read_bytes())
    for i in range(1, len(parts)):
        masks = {member.author(target): mask for target, mask in role_masks[i].items()} if role_masks else {}
        rows.append(f'require("render_companions").bind({owner_def}, {_lua(member.asset(part_name(i, body)))}, {i}, {len(parts)-1}, {_lua(masks)})')
    script.write_text("\n".join([*rows, ""]), encoding="utf-8")


def extend_web(web, parent_model, roles):
    """Add one synchronized model tree per role wherever the parent model has a tree."""
    models = web.find("props").find("modelInfos")
    indices = [i for i, info in enumerate(models.children) if unq(info.key) == parent_model]
    if len(indices) != 1:
        raise ValueError(f"Expected one animation role for {parent_model}")
    parent_index = str(indices[0])
    for name, clips in roles:
        index = str(len(models.children))
        if any(unq(row.key) == name for row in models.children):
            raise ValueError(f"Duplicate animation role {name}")
        models.children.append(leaf(q(name), q("")))
        for subweb in web.find("subWebs").all("subWeb"):
            for node in subweb.all("node"):
                trees = node.find("blendTrees")
                for tree in trees.all("tree"):
                    if tree.value("modelIndex") != parent_index:
                        continue
                    target = deepcopy(tree)
                    target.find("modelIndex").head[1] = index
                    for alias in target.find("anims").all("alias"):
                        path = alias.find("name")
                        path.head[1] = q(clips[unq(path.head[1])])
                    trees.children.append(target)


@dataclass(frozen=True)
class RenderPart:
    skeleton: Skeleton
    joint_map: dict[int, int]
    surfaces: tuple[MeshSurface, ...]

    def project(self, clip):
        return clip.project(self.joint_map, {i: i for i in range(len(self.skeleton.channel_names))})


def actor_joints(catalog, model, skeleton, tags, event_anchors, hit_anchors=()):
    from mounts.doom_dark_ages.darkages import gibs, pose_assets
    names = {"head", *event_anchors.values(), *hit_anchors, *(parent for parent, _, _ in tags.values())}
    table = model.find("edit", "jointGroupCollection", "jointGroupsByType", "ptr")
    for column in table.children if table else ():
        for group in items(column):
            names.update(unquote(item.value) for item in items(group.get("joints")))
    ragdoll = gibs.read_ragdoll(catalog, model)
    if ragdoll:
        names.update(name for name, _, _ in ragdoll.bodies)
    wanted = {n.casefold() for n in names}
    return pose_assets.cloth_inputs(catalog, model, skeleton) | {
        i for i, name in enumerate(skeleton.joint_names) if name.casefold() in wanted}


def write_meshes(parts, directory, salt, materials, body="body", *, scale=1.0):
    from mounts.doom_dark_ages.darkages.rig import build_skinned_model

    directory.mkdir(parents=True, exist_ok=True)
    for i, part in enumerate(parts):
        name = part_name(i, body)
        if not part.surfaces:
            raise ValueError(f"Render part {name} has only sockets and needs a native attachment carrier")
        model, skeleton = build_skinned_model(part.surfaces, part.skeleton, materials, f"md6/mods/{salt}/{name}.md6skl", scale=scale)
        (directory / (name + ".bmd6model")).write_bytes(model)
        (directory / (name + ".bmd6skl")).write_bytes(skeleton)


def subset_skeleton(skeleton, source):
    target = {joint: i for i, joint in enumerate(source)}
    fields = {k: tuple(getattr(skeleton, k)[j] for j in source)
              for k in ("joint_names", "rotations", "scales", "translations", "inverse_bind")}
    parents = tuple(target[skeleton.parents[j]] if skeleton.parents[j] >= 0 else -1 for j in source)
    return replace(skeleton, **fields, parents=parents,
                   group_weights=tuple(bytes(row[j] for j in source) for row in skeleton.group_weights)), target


def partition(skeleton, surfaces, preferred_size=MAX_PLAYBACK_JOINTS, *, actor_joints=()):
    if not 1 <= preferred_size <= MAX_PLAYBACK_JOINTS or not surfaces:
        raise ValueError("A render partition requires geometry and a native skeleton size")
    ancestry = []
    for joint, parent in enumerate(skeleton.parents):
        if parent >= joint or (joint == 0) != (parent == -1) or parent < -1:
            raise ValueError("Invalid source joint hierarchy")
        ancestry.append((ancestry[parent] if parent != -1 else 0) | (1 << joint))

    palettes, batches = [], []
    def allocate(required, draw=None):
        size = required.bit_count()
        require_playback_joints(size, "A source joint chain or triangle")
        candidates = []
        for i, palette in enumerate(palettes):
            if draw is not None and draw not in batches[i] and len(batches[i]) >= 64:
                continue
            capacity = max(preferred_size, size, palette.bit_count())
            # An oversized physics rig still needs geometry on the actor itself.
            if not batches[i] and palette.bit_count() > preferred_size:
                capacity = MAX_PLAYBACK_JOINTS
            if (palette | required).bit_count() <= capacity:
                candidates.append(i)
        if candidates:
            i = min(candidates, key=lambda k: (required & ~palettes[k]).bit_count())
            palettes[i] |= required
            return i
        palettes.append(required)
        batches.append({})
        return len(palettes) - 1

    def joint_mask(joints):
        mask = 0
        for j in joints:
            if not 0 <= j < len(ancestry):
                raise ValueError("Joint outside the source skeleton")
            mask |= ancestry[j]
        return mask

    draw_masks = [joint_mask(np.unique(d.joints[d.weights > 0])) for d in surfaces]
    covered = 0
    for mask in draw_masks:
        covered |= mask
    primary = joint_mask(actor_joints)
    if primary:
        require_playback_joints(primary.bit_count(), "The gameplay model with its physics and attachments")
    # Reserve unweighted attachment and simulation joints before filling render palettes.
    reserved = primary | joint_mask(i for i in range(len(ancestry)) if not (covered >> i) & 1)
    if primary:
        allocate(reserved if reserved.bit_count() <= preferred_size else primary)

    for d, (draw, mask) in enumerate(zip(surfaces, draw_masks, strict=True)):
        faces = draw.indices.reshape(-1, 3)
        if mask.bit_count() <= preferred_size:
            batches[allocate(mask, d)][d] = None
            continue
        local_masks = [joint_mask(row[w > 0]) for row, w in zip(draw.joints, draw.weights, strict=True)]
        for index, (a, b, c) in enumerate(faces):
            i = allocate(local_masks[a] | local_masks[b] | local_masks[c], d)
            batches[i].setdefault(d, []).append(index)

    def give_face_to_role(role):
        # A socket-only role can use a triangle from the source mesh as its native model.
        for groups in batches:
            count = sum(len(surfaces[d].indices) // 3 if faces is None else len(faces)
                        for d, faces in groups.items())
            if count < 2:
                continue
            for d, selected in groups.items():
                draw = surfaces[d]
                triangles = draw.indices.reshape(-1, 3)
                faces = range(len(triangles)) if selected is None else selected
                for face in reversed(faces):
                    corners = triangles[face]
                    required = joint_mask(draw.joints[corners][draw.weights[corners] > 0])
                    palette = palettes[role] | required
                    if palette.bit_count() <= MAX_PLAYBACK_JOINTS:
                        donor_faces = [index for index in faces if index != face]
                        if donor_faces:
                            groups[d] = donor_faces
                        else:
                            del groups[d]
                        batches[role][d] = [face]
                        palettes[role] = palette
                        return

    if primary and not batches[0]:
        palettes[0] = primary
        give_face_to_role(0)
    represented = 0
    for p in palettes:
        represented |= p
    for joint in reversed(range(len(ancestry))):
        if not (represented >> joint) & 1:
            previous_roles = len(palettes)
            role = allocate(ancestry[joint])
            if role == previous_roles:
                give_face_to_role(role)
            represented |= ancestry[joint]

    parts = []
    for mask, groups in zip(palettes, batches, strict=True):
        source = [i for i in range(len(ancestry)) if (mask >> i) & 1]
        rig, target = subset_skeleton(skeleton, source)
        lookup = np.array([target.get(j, 0) for j in range(len(ancestry))], dtype=np.uint16)
        draws = []
        for i, selected_faces in groups.items():
            draw = surfaces[i]
            if selected_faces is not None:
                triangles = draw.indices.reshape(-1, 3)[selected_faces]
                vertices, indices = np.unique(triangles, return_inverse=True)
                attrs = {k: getattr(draw, k)[vertices] for k in ("positions", "normals", "uvs", "joints", "weights",
                                                                   "tangents", "tangent_sign")}
                draw = replace(draw, **attrs, indices=indices.ravel().astype(np.uint32))
            draws.append(replace(draw, joints=lookup[np.where(draw.weights > 0, draw.joints, 0)]))
        parts.append(RenderPart(rig, target, tuple(draws)))
    return tuple(parts)
