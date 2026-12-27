"""Convert a Dark Ages rig and its selected surfaces to the DOOM 2016 MD6 pair."""

from dataclasses import replace

import numpy as np

from mounts.sdk.doom2016.model import skeleton_edit, skin
from mounts.sdk.doom2016.model.skin import reduced_skin_vertices, skeleton_crc, target_influences
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def aim_joint(skeleton, model_tags, point):
    """Resolve an anatomical joint through the source model's aim and targeting tags."""
    names = {name.casefold(): name for name in skeleton.joint_names}
    if point == "head" and "head" in names:
        return names["head"]
    tags = {name.casefold(): tag for name, tag in model_tags.items()}
    for key in (f"aimassist_{point}", f"target_{point}"):
        if key in tags:
            joint = tags[key][0]
            if joint.casefold() not in names:
                raise ValueError(f"Source tag {key!r} references missing joint {joint!r}")
            return names[joint.casefold()]
    return None


def actor_skeleton(skeleton, model_tags, frame_anchors=None, hit_anchors=None):
    """Append static joints for the eye origin, frame commands and hit-volume routing."""
    joint = aim_joint(skeleton, model_tags, "head")
    anchors = {}
    if joint and joint.casefold() != "head":
        anchors["head"] = (joint, (0., 0., 0.), (0., 0., 0., 1.))
    for tag, name in (frame_anchors or {}).items():
        if name.casefold() != model_tags[tag][0].casefold():
            anchors[name] = model_tags[tag]
    indices = {joint.casefold(): i for i, joint in enumerate(skeleton.joint_names)}
    for name, parent in (hit_anchors or {}).items():
        if name.casefold() in indices or name in anchors:
            raise ValueError(f"Hit joint {name} already exists in the model")
        anchors[name] = (parent, (0., 0., 0.), (0., 0., 0., 1.))
    for name, (source_parent, trans, quat) in anchors.items():
        parent = indices[source_parent.casefold()]
        parent_inverse = np.eye(4)
        parent_inverse[:3] = np.asarray(skeleton.inverse_bind[parent]).reshape(3, 4)
        local = np.eye(4)
        local[:3, :3], local[:3, 3] = quat_matrix(quat), trans
        inverse = (np.linalg.inv(local) @ parent_inverse)[:3]
        skeleton = replace(skeleton, joint_names=(*skeleton.joint_names, name), parents=(*skeleton.parents, parent),
                rotations=(*skeleton.rotations, tuple(quat)), scales=(*skeleton.scales, (1., 1., 1.)),
                translations=(*skeleton.translations, tuple(trans)), inverse_bind=(*skeleton.inverse_bind, tuple(inverse.flat)),
                group_weights=tuple(row + row[parent:parent + 1] for row in skeleton.group_weights))
    return skeleton


def _skeleton_bytes(skeleton, *, scale=1.0):
    slots = ("all", "legs", "torso", "head", "face", "mouth", "eyelids", "user0")
    groups = {}
    for name, row in zip(skeleton.group_names, skeleton.group_weights, strict=True):
        name = name.casefold()
        slot = slots.index(name) if name in slots else slots.index("user0")
        if slot in groups:
            raise ValueError(f"multiple source joint groups need target slot {slot}")
        groups[slot] = row
    # DOOM 2016 idAI2::Spawn requires at least one joint with WEIGHTGROUP_TORSO (bit 2) set.
    torso = slots.index("torso")
    if torso not in groups or not any(groups[torso]):
        nj = len(skeleton.joint_names)
        groups[torso] = bytes([0] + [255] * (nj - 1)) if nj > 1 else bytes([255] * nj)
    unit_scale = UNITS_PER_METRE * scale
    inverse = np.array(skeleton.inverse_bind)
    inverse[:, (3, 7, 11)] *= unit_scale
    return skeleton_edit.build(
        skeleton.joint_names, skeleton.parents, skeleton.rotations, skeleton.scales,
        np.array(skeleton.translations) * unit_scale, inverse, skeleton_crc(skeleton),
        joint_groups=groups, channel_names=skeleton.channel_names,
        channel_defaults=skeleton.channel_defaults, channel_values=skeleton.channel_values,
    )


def _hierarchy(skeleton):
    return skin.hierarchy(skeleton.parents, skeleton.inverse_bind)


def build_skinned_model(surfaces, skeleton, materials, skeleton_name, *, scale=1.0):
    """Return (bmd6model, bmd6skl) with target material names and the engine skeleton path."""
    cooked = skin.build_mesh(surfaces, skeleton.parents, skeleton.inverse_bind, materials, skeleton_name,
                             unit_scale=UNITS_PER_METRE * scale)
    return cooked, _skeleton_bytes(skeleton, scale=scale)
