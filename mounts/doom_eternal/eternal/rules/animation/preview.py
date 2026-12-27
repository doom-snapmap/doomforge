"""Resolve attachments and preview settings on the final, joint-renamed actor."""

from __future__ import annotations

import copy
import math
import re

from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.core.decl.decltext import parse, quote, unquote, write
from mounts.sdk.doom2016.anim import decltree as md
from mounts.sdk.doom2016.snapmap.contract import cap_toybox_size


# A cut mesh can retain the original joints even when the intact mesh uses
# the host rig's vocabulary. The prefix identifies a detached body part.
_EQUIVALENT = {"head": "head_part01_md", "hips": "hips_part01_md"}
for _side, _suffix in (("left", "lf"), ("right", "rt")):
    for _joint_name, _bone in (("upleg", "leg_upper"), ("leg", "leg_lower"), ("foot", "leg_foot"),
                               ("handmiddle1", "middle_part01"), ("forearm", "arm_lower")):
        _EQUIVALENT[_side + _joint_name] = _bone + "_" + _suffix
_EQUIVALENT.update({v: k for k, v in _EQUIVALENT.items()})


def _joint(names, target):
    # Cut models prefix a joint with the part that owns it. Prefer the head
    # or torso itself to a duplicate in a detached armour fragment.
    by_name = {n.lower(): n for n in names}
    target = target.lower()
    if target in by_name:
        return by_name[target]
    if target.startswith("cs") and "_" in target:
        target = target.split("_", 1)[1]
    other = _EQUIVALENT.get(target)
    for name in (target, other):
        if name in by_name:
            return by_name[name]
    target = other if other and "_" in other else target
    parts = [n for n in names if n.lower().endswith("_" + target)]
    region = "head" if target.startswith(("head_", "neck_")) else "torso"
    if target.startswith("middle_part"):
        region = "armhand"
    return min(parts, key=lambda n: (region not in n[:-len(target)], len(n), n), default=None)


def attachment(tag, info, joints, base=None, cuts=()):
    """Reuse the source transform only on its own joint or the cut part's equivalent."""
    sources = [(info, tag), (base, tag)]
    sources.extend((group, tag) for group in cuts)
    alias = {"fx_head": "aimassist_head", "fx_crotch": "fx_hips", "fx_muzzle1": "muzzlereference"}.get(tag)
    if alias:
        sources.append((info, alias))
    for group, alias in sources:
        if not group:
            continue
        source = group.find("tag", alias) or next(
            (t for t in group.all("tag") if t.name.lower() == alias.lower()), None)
        if source and (parent := source.find("parent")) and (joint := _joint(joints, parent.name)):
            if joint == "origin":
                continue
            result = copy.deepcopy(source)
            result.head[1] = md.q(tag)
            result.find("parent").head[1] = md.q(joint)
            return result
    # Borrowed burn sounds and lights use the generic actor sockets.
    target = {"fx_chest": "spine_part04_md", "fx_head": "head_part01_md",
              "fx_arm_left": "arm_clavicle_lf", "fx_arm_right": "arm_clavicle_rt",
              "fx_hand_left": "arm_hand_lf", "fx_hand_right": "arm_hand_rt",
              "gorespray_neck": "neck_part02_md",
              "mesh_wound_back_sock": "spine_part04_md"}.get(tag.lower())
    if target and (joint := _joint(joints, target)):
        return md.block("tag", md.q(tag), children=[
            md.leaf("trans", "( 0 0 0 )"), md.leaf("rot", "( 0 0 0 1 )"), md.leaf("parent", md.q(joint))])


def editor_events(model, sounds, decls=None, *, actor_voice=None, requested=None):
    """Use a complete set of actor vocal/taunt cues already linked to the actor's own animation events."""
    events = sorted(set(re.findall(r'\bsound\s+"([^"]+)"', model)) & sounds)
    if requested is not None:
        from mounts.doom_eternal.eternal.rules.sync.sounds import voice_decls

        if (set(requested) != {"hoveredEvent", "selectedEvent", "placedEvent"}
                or len(set(requested.values())) != 3):
            raise ValueError("editor events require three distinct cues")
        tables = re.findall(r'\baiVoiceOver\s+"([^"]+)"', model) or [actor_voice]
        for name in tables:
            voice = voice_decls((decls or {}).get(("aivoiceover", name)))
            bound = set(events) | {ref for refs in voice.values() for ref in refs}
            if set(requested.values()) <= bound & sounds:
                return requested
        raise ValueError(f"editor events must be banked cues bound to this actor: {requested}")

    def cue(pattern):
        return next((ref for ref in events if re.search(pattern, ref.rsplit("_", 1)[0])), None)

    short = cue(r"_vox_(?:attack_short|grunt|alert)$")
    roar = cue(r"_vox_roar(?:_long)?$")
    taunt = cue(r"_taunt_?\d*$")
    if short and roar:
        return {"hoveredEvent": taunt or short, "selectedEvent": short, "placedEvent": roar}
    if not decls:
        return {}

    # The model may use ae_playAIVO instead of naming individual sound shaders.
    # Resolve only its own tables, without borrowing a helper's voice or mixing sets.
    from mounts.doom_eternal.eternal.rules.sync.sounds import voice_decls

    # An actor can name a voice table in its behavior without any voice
    # frame commands. The animation recipe owns the converted table name.
    tables = re.findall(r'\baiVoiceOver\s+"([^"]+)"', model)
    if not tables and actor_voice:
        tables.append(actor_voice)
    for name in dict.fromkeys(tables):
        voice = voice_decls(decls.get(("aivoiceover", name)))

        def first(*categories):
            return next((ref for cat in categories for ref in voice.get(cat, ()) if ref in sounds), None)

        selected = first("ATTACK", "MELEE")
        placed = first("SPAWN_IN", "ROAR", "ALERT", "CHARGE")
        if selected and placed:
            return {"hoveredEvent": first("CHATTER") or selected,
                    "selectedEvent": selected, "placedEvent": placed}
    return {}


def preview_bounds(mesh, skeleton, idle, size):
    """Fit the visible body through the idle loop in converted units.

    A low head can extend sideways past the combat hull. The actor's back
    or a mounted turret can also be its highest visible point.
    """
    import numpy as np
    from tools.re.md6_viewer import Anim, Mesh, Skl

    rig, clip = Skl(skeleton), Anim(idle)
    poses = [rig.world_from_locals(clip.pose_at(rig, f)[0]) for f in clip.boundaries]
    if not poses:
        return size
    model = Mesh(mesh)
    held = re.compile(r"^(?:weapon|gun|axe|shield|sword|blade|prop|attachment)")
    body = np.array([not held.match(n) for n in rig.names])
    # Exclude a whole weapon surface even if a few vertices also use a hand joint.
    weights = model.weights("stored")
    dominant = model.color_idx[np.arange(len(weights)), weights.argmax(axis=1)]
    remap = np.array(model.remap, dtype=int) if model.remap else np.arange(rig.nj)
    use = body[remap[dominant]]
    counts = np.bincount(model.mesh_id)
    keep = (np.bincount(model.mesh_id, weights=use) * 2 > counts)[model.mesh_id]
    if not np.any(keep):
        return size
    extents = []
    for pose in poses:
        matrices = (pose @ rig.inv_bind)[np.minimum(remap, rig.nj - 1)]
        xyz = model.skin(matrices, "stored")[keep]
        extents.append((2 * abs(xyz[:, 0]).max(), 2 * abs(xyz[:, 1]).max(), xyz[:, 2].max()))
    return cap_toybox_size(math.ceil(v) for v in np.max(extents, axis=0))


def weapon_muzzle(info, hand, joints, positions, rotations):
    """Compose the held barrel's bind transform with the actual hand attachment.

    Modular weapons can retain a primary muzzle on an absent mod joint.
    Require both barrel tags to identify the same real replacement joint.
    Work in the converted skeleton's units throughout.
    """
    from mounts.sdk.doom2016.anim.limbs import _rot
    from mounts.sdk.doom2016.model.rig2016 import qmul

    muzzle = info.find("tag", "muzzle")
    if not muzzle or not muzzle.find("parent") or not hand.find("parent"):
        return
    parent = muzzle.find("parent")
    if parent.name not in joints:
        sides = [info.find("tag", "muzzle_" + side) for side in ("left", "right")]
        if not all(tag and tag.find("parent") for tag in sides):
            return
        a, b = (tag.find("parent").name for tag in sides)
        if a != b or a not in joints or a == "origin":
            return
        parent.head[1] = md.q(a)
    j = joints.index(parent.name)

    def vec(tag, field):
        default = "( 0 0 0 1 )" if field == "rot" else "( 0 0 0 )"
        return tuple(map(float, tag.value(field, default).strip("() ").split()))

    def compose(offset, rotation, local):
        return tuple(a + b for a, b in zip(offset, _rot(rotation, local), strict=True))

    def fmt(v):
        return "( " + " ".join(f"{x:.8g}" for x in v) + " )"

    local = compose(positions[j], rotations[j], vec(muzzle, "trans"))
    hand_rot = vec(hand, "rot")
    t = compose(vec(hand, "trans"), hand_rot, local)
    q = qmul(hand_rot, qmul(rotations[j], vec(muzzle, "rot")))
    return md.block("tag", md.q(hand.name + "_muzzle"), children=[
        md.leaf("trans", fmt(t)), md.leaf("rot", fmt(q)), copy.deepcopy(hand.find("parent"))])


def bind_figure_joints(cooked, figure):
    """Use the spelling that idDeclAF::ParseBody interns for each body joint.

    The case-sensitive joint manager's fallback can return a table slot
    instead of a handle. Only change the named joints, never user channels.
    """
    from mounts.sdk.doom2016.model import md6_codec

    required = {name.lower().encode() for name in re.findall(r'\bjoint\s+"([^"]+)"', figure)}
    model = md6_codec.parse_skl(cooked)
    joints = [n.lower() if n.lower() in required else n for n in model.names[:model.num_joints]]
    if joints == model.names[:model.num_joints]:
        return cooked
    if len(set(joints)) != len(joints):
        raise ValueError("ambiguous articulated figure joint names")
    model.names[:model.num_joints] = joints
    return md6_codec.serialize_skl(model)


def bind_joint_references(root, names):
    """Match only joint operands to the AF spelling. Preserve group, tag and event names."""
    changed = False

    def bind(node, index):
        nonlocal changed
        old = md.unq(node.head[index])
        new = old.lower()
        if new != old and new in names:
            node.head[index] = md.q(new) if node.head[index].startswith('"') else new
            changed = True

    for groups in root.all("jointGroups"):
        for group in groups.children:
            for joint in group.children:
                if joint.head:
                    bind(joint, 0)
    for props in root.all("props"):
        for prop in props.all("prop"):
            for tag in prop.all("tag"):
                parent = tag.find("parent")
                if parent and parent.name:
                    bind(parent, 1)
    for events in root.all("events"):
        for anim in events.all("anim"):
            for event in anim.all("event"):
                if event.name == "ae_testBounds":
                    for joint in event.all("string"):
                        if joint.name:
                            bind(joint, 1)
    return changed


def bind_actor(emitter):
    """Bind both Play and Editor to the same converted tags before checking each reference."""
    from mounts.sdk.doom2016.anim.limbs import model_pose
    from mounts.sdk.doom2016.model.skeleton_edit import bind_pose, joint_table
    from mounts.doom_eternal.eternal.audit import fxtags
    from mounts.doom_eternal.eternal.audit.core import DictMod
    from mounts.sdk.doom2016.model import md6_codec

    names, files = emitter.names, emitter.files
    actor = emitter.recipe.get("entity", {})
    if not actor.get("model"):
        return
    primary = names.salted(actor["model"])
    refs = {}
    for item in files.values():
        match = re.fullmatch(r"generated/decls/([^/]+)/(.+)\.decl", item.path)
        if match:
            refs[match.groups()] = item
    if ("md6def", primary) not in refs:
        return
    decls = {k: v.body.decode("utf-8", "replace") for k, v in refs.items()}
    roots = {}
    def model(name):
        if name not in roots:
            roots[name] = md.parse_text(decls["md6def", name])
        return roots[name]

    def resources(root):
        mesh = files[names.mesh_path(root.find("init").find("mesh").name)].body
        skl = md6_codec.parse_mesh(mesh).skeleton_name.decode()
        return mesh, files[names.skeleton_path(skl)].body

    base = model(primary).find("props").find("prop", "_info")
    # Some finisher tracks play on the intact body, but their authored
    # sockets live on the companion cut mesh. Keep the local transform.
    family = primary.split("/base/")[0] + "/gore/"
    cuts = [model(name).find("props").find("prop", "_info")
            for kind, name in sorted(refs) if kind == "md6def" and name.startswith(family)]
    missing = fxtags.failures(DictMod(decls, emitter.salt), **fxtags.script_starts(emitter))
    bindings = {}
    for row in missing:
        for name in (row["md6"] if isinstance(row["md6"], list) else [row["md6"]]):
            if ("md6def", name) not in refs:
                continue
            props = model(name).find("props")
            info = props.find("prop", "_info")
            tag = row["tag"]
            if info and info.find("tag", tag):
                continue
            joints = {joint for joint, _ in joint_table(resources(model(name))[1])}
            new = attachment(tag, info, joints, base if row["kind"] == "gore" else None,
                             cuts if name == primary else ())
            if new:
                if not info:
                    info = md.block("prop", '"_info"')
                    props.children.append(info)
                info.children.append(new)
                bindings.setdefault(name, {})[tag] = new.find("parent").name
    # Project the weapon socket onto the owner so script fire does not
    # read a holstered weapon transform during an equip transition.
    props = model(primary).find("props")
    for hand in ("left_hand", "right_hand"):
        held = [p for p in props.all("prop") if ("md6def", p.name) in refs and p.find("tag", hand)]
        if len(held) != 1 or not base or base.find("tag", hand + "_muzzle"):
            continue
        prop = held[0]
        weapon = model(prop.name)
        info = weapon.find("props").find("prop", "_info")
        if not info or not info.find("tag", "muzzle"):
            continue
        skeleton = resources(weapon)[1]
        joints, parents = zip(*joint_table(skeleton))
        rotations, positions = zip(*bind_pose(skeleton))
        tag = weapon_muzzle(info, prop.find("tag", hand), joints, *model_pose(parents, rotations, positions))
        if tag:
            base.children.append(tag)
            bindings.setdefault(primary, {})[tag.name] = tag.find("parent").name
            bindings.setdefault(prop.name, {})["muzzle"] = info.find("tag", "muzzle").find("parent").name
    for name in bindings:
        refs["md6def", name].body = md.write(model(name)).encode()
    emitter.report["fx_bindings"] = bindings

    normalised = {}
    for (kind, ref), text in decls.items():
        if kind != "articulatedfigure":
            continue
        target = re.search(r'\bmodel\s+"([^"]+)"', text)
        if not target or ("md6def", target[1]) not in refs:
            continue
        mesh, _ = resources(model(target[1]))
        path = names.skeleton_path(md6_codec.parse_mesh(mesh).skeleton_name.decode())
        skeleton = files[path]
        bound = bind_figure_joints(skeleton.body, text)
        if bound != skeleton.body:
            before = joint_table(skeleton.body)
            after = joint_table(bound)
            normalised.setdefault(path, set()).update(
                name for (old, _), (name, _) in zip(before, after) if name != old)
            skeleton.body = bound
            emitter.report.setdefault("af_joint_case", []).append(ref)

    if normalised:
        for (kind, name), item in refs.items():
            if kind != "md6def":
                continue
            init = model(name).find("init")
            mesh = init and init.find("mesh")
            source = mesh and files.get(names.mesh_path(mesh.name))
            if not source:
                continue
            path = names.skeleton_path(md6_codec.parse_mesh(source.body).skeleton_name.decode())
            if path in normalised and bind_joint_references(model(name), normalised[path]):
                item.body = md.write(model(name)).encode()

    toybox = refs.get(("snapeditorentitydef", names.salted(actor.get("toybox", ""))))
    if not toybox:
        return
    row = parse(toybox.body.decode())
    render = row.find("edit", "renderInfo")
    # This preview supplies its own complete model. Do not inherit props
    # bound to tags that exist only on the stock donor's skeleton.
    if render.get("renderModelAttachments") is None:
        render.ensure("renderModelAttachments").set("num", "0")
    preview = unquote(render.scalar("renderModelName"))
    if ("md6def", preview) not in refs:
        return
    editor = model(preview)
    info = model(primary).find("props").find("prop", "_info")
    if info:
        props = editor.find("props")
        props.children = [p for p in props.children if p.name != "_info"] + [copy.deepcopy(info)]
        refs["md6def", preview].body = md.write(editor).encode()

    table = emitter._animlayer_table() if emitter.recipe.get("animlayer_table") else {}
    voice = names.salted(table.get("voiceover_stem", table["decl_stem"])) if table.get("voiceover") else None
    requested = table.get("editor", {}).get("events")
    if requested is not None:
        from mounts.doom_eternal.eternal.rules.sound import decl_name

        requested = {k: decl_name(v, emitter.salt) for k, v in requested.items()}
    events = editor_events(decls["md6def", primary], {r for t, r in refs if t == "sound"}, decls,
                           actor_voice=voice, requested=requested)
    event_info = row.find("edit", "eventInfo")
    for event, ref in events.items():
        event_info.children.append(block(event, kv("sound", quote(ref))))
    size = render.get("size")
    old = tuple(int(size.scalar(k)) for k in "xyz")
    idle = editor.find("aliases").find("alias").find("anim").name
    fitted = preview_bounds(*resources(editor), files[names.anim_path(idle)].body, old)
    for k, v in zip("xyz", fitted):
        size.get(k).value = str(v)
    toybox.body = write(row).encode()
    emitter.report["editor_pose"] = {"tags": len(info.all("tag")) if info else 0, "events": events,
                                     "clip": old, "bounds": fitted}
