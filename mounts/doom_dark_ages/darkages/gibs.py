"""Translate the skinned gore entities a source wound actually spawns."""

from dataclasses import dataclass
import json
import math

import numpy as np

from mounts.sdk.core.decl.decltext import Node, parse, quote, unquote, write
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.doom_dark_ages.darkages.read.ragdoll import read_resource
from mounts.doom_dark_ages.darkages import ragdoll_body
from mounts.doom_dark_ages.darkages.rig import build_skinned_model, skeleton_crc
from mounts.doom_dark_ages.darkages.render_parts import material_groups
from mounts.sdk.doom2016.anim.anim_tracks import retarget
from mounts.sdk.doom2016.anim.editor import md6def_tail
from mounts.sdk.doom2016.units import UNITS_PER_METRE


@dataclass
class Ragdoll:
    resource: str
    bodies: list
    constraints: object
    gravity_factor: float = 1.0


@dataclass
class Gib:
    model: str
    draws: tuple
    skeleton: object
    ragdoll: Ragdoll


def read_ragdoll(catalog, model):
    rig = unquote(model.scalar("edit", "rigDecl", default='""'))
    if not rig:
        return None
    components = items(edit(catalog, "rigs", rig).get("components"))
    matches = [n for n in components if unquote(n.scalar("className")) == "idRigRagdollComponent"]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError(f"Ragdoll rig {rig} has {len(matches)} articulated figures")
    component = matches[0]
    resource = unquote(component.scalar("object", "ragdollResourceName"))
    asset = catalog.find("physicsRagdollResource", resource)
    if not asset or asset.entry.resource_version != 30:
        raise ValueError(f"Missing or unsupported articulated figure {resource} on {rig}")
    gravity = float(component.scalar("object", "gravityFactor", default="1"))
    if not math.isfinite(gravity) or gravity < 0:
        raise ValueError(f"Invalid ragdoll gravity factor on {rig}: {gravity}")
    return Ragdoll(resource, *read_resource(catalog.body(asset)), gravity)


def bind_gravity(folder, prefix, definitions, factor):
    if factor == 1:
        return
    path = folder / "scripts" / ("ragdoll_" + definitions[0].replace("/", "_") + ".lua")
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        "api = 1",
        'if not (type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true) then',
        "  local function configure(body)",
        f"    body:ragdoll_gravity({factor:.9g})",
        "  end",
    ]
    for definition in definitions:
        rows.append(f"  on.spawn({json.dumps(prefix + definition)}, configure)")
    rows.append("end")
    path.write_text("\n".join([*rows, ""]), encoding="utf-8")


def bind_actor_figure(folder, edit, definition, figure):
    properties = edit.ensure("afProperties")
    if figure:
        properties.set("articulatedFigure", quote(figure["target"]))
        bind_gravity(folder, "", [definition], figure["gravity_factor"])
    else:
        properties.set("articulatedFigure", "NULL")
        edit.ensure("aiEditable").ensure("death").set("enableRagdollOnDeath", "false")


def read_gibs(catalog, wounds):
    selected = set()
    for wound in wounds.values():
        if "requiredDamageDeclCollection" in wound.get("damageRequirements", {}):
            continue
        table = wound.get("spawning", {}).get("spawnEntities", {})
        selected.update(table[f"item[{i}]"]["entityDef"] for i in range(int(table.get("num", 0))))
    result = {}
    for name in sorted(selected):
        _, model, _, _ = actor_inheritance(catalog, name)
        definition, mesh = model_binding(catalog, model)
        tree = parse(definition.decode("utf-8-sig"))
        ragdoll = read_ragdoll(catalog, tree)
        if not ragdoll:
            continue
        skeleton, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        draws = default_surfaces(draws, definition.decode("utf-8-sig"))
        if not draws:
            continue
        result[name] = Gib(model, draws, skeleton, ragdoll)
    return result


def _axes(tag, obj, body, world):
    local = np.asarray(tag.read(obj, "12f", "atoms", "transforms", "transform"+body, "rotation"))
    basis = world[:3, :3] @ local.reshape(3, 4)[:, :3].T
    return basis / np.linalg.norm(basis, axis=0)


def _swing(tag, obj, child, parent, *, allow_fixed=True):
    cone_axis, plane_axis = [tag.read(obj, "B", "atoms", atom, "refAxisInB")[0]
                             for atom in ("coneLimit", "planesLimit")]
    shaft = child[:, tag.read(obj, "B", "atoms", "coneLimit", "twistAxisInA")[0]]
    forward, plane = parent[:, cone_axis], parent[:, plane_axis]
    cone = math.degrees(tag.read(obj, "f", "atoms", "coneLimit", "maxAngle")[0])
    twist = np.degrees(tag.read(obj, "2f", "atoms", "twistLimit", "minAngle"))
    polar = np.degrees(tag.read(obj, "2f", "atoms", "planesLimit", "minAngle"))
    details = {"cone_half_angle_degrees": cone, "source_plane_degrees": polar.tolist(),
               "source_twist_degrees": twist.tolist()}
    if cone < 1e-5 and np.allclose(twist, 0, atol=1e-5):
        if allow_fixed:
            return "fixed", [], details
        # idAFTree::Factor fails 6x6 matrix inversion on non-leaf fixed constraints; use a tight 3-DOF ball joint.
        vec = ragdoll_body.vec
        rows = [f"\tshafts {vec(shaft)}, {vec(-forward)}", "\tminTwist 0.1", "\tmaxTwist 0.1",
                f"\tconeLimit {vec(forward)}, 0.2, {vec(shaft)}"]
        details["native_swing"] = "locked_ball_and_socket"
        return "ballAndSocketJoint", rows, details
    vec = ragdoll_body.vec
    min_twist, max_twist = np.clip(abs(twist), .1, 90)
    rows = [f"\tshafts {vec(shaft)}, {vec(-forward)}", f"\tminTwist {min_twist:.8g}",
            f"\tmaxTwist {max_twist:.8g}"]
    bottom, top = max(-cone, 90 - polar[1]), min(cone, 90 - polar[0])
    if bottom > top + 1e-4:
        raise ValueError("Source swing-plane interval lies outside its cone")
    if bottom <= -cone + 1e-4 and top >= cone - 1e-4:
        rows.append(f"\tconeLimit {vec(forward)}, {2*cone:.8g}, {vec(shaft)}")
        details["native_swing"] = "cone"
    else:
        # The native pyramid carries the authored plane cut and the perpendicular cone span.
        mid = math.radians((bottom + top)/2)
        centre = forward*math.cos(mid) + plane*math.sin(mid)
        narrow = plane*math.cos(mid) - forward*math.sin(mid)
        yaw = math.atan2(centre[1], centre[0])
        left = np.array([-math.sin(yaw), math.cos(yaw), 0])
        up = np.cross(centre, left)
        roll = math.degrees(math.atan2(narrow @ up, narrow @ left))
        rows.append(f"\tpyramidLimit {vec(centre)}, {top-bottom:.8g}, {2*cone:.8g}, {roll:.8g}, {vec(shaft)}")
        details["native_swing"] = "pyramid"
        details["plane_elevation_degrees"] = [bottom, top]
    return "ballAndSocketJoint", rows, details


def _active_bodies(ragdoll, bones):
    kept = [i for i, (name, _, _) in enumerate(ragdoll.bodies) if name in bones]
    if not kept:
        raise ValueError(f"Ragdoll {ragdoll.resource} has no bodies matching skeleton joints.")
    remap = {old: new for new, old in enumerate(kept)}
    bodies = [(name, remap.get(parent, -1), tag) for old in kept for name, parent, tag in (ragdoll.bodies[old],)]
    return bodies, remap


def _physical_frames(ragdoll, skeleton, bones):
    bodies, remap = _active_bodies(ragdoll, bones)
    frames = []
    for name, _, _ in bodies:
        inverse = np.asarray(skeleton.inverse_bind[bones[name]]).reshape(3, 4)
        frames.append(np.linalg.inv(np.vstack([inverse, [0, 0, 0, 1]])))
    bind = [m.copy() for m in frames]
    tag = ragdoll.constraints
    children = [[] for _ in frames]
    for row in tag.objects("hknpConstraintCinfo"):
        a, = tag.read(row, "Q", "bodyA")
        b, = tag.read(row, "Q", "bodyB")
        if a not in remap or b not in remap:
            continue
        ref, = tag.read(row, "I", "constraintData")
        children[remap[b]].append((remap[a], tag.items[ref][:2]))
    # A child anchor locates the end of its parent's rigid body. A hinge also fixes its roll.
    for b in reversed(range(len(frames))):
        frame = frames[b]
        local, target = [], []
        for a, obj in children[b]:
            left, right = [tag.read(obj, "3f", "atoms", "transforms", "transform"+side, "translation")
                           for side in ("A", "B")]
            lever = np.asarray(right)
            destination = (frames[a] @ (*left, 1))[:3] - frame[:3, 3]
            if min(np.linalg.norm(lever), np.linalg.norm(destination)) < 1e-4:
                continue
            length = np.linalg.norm(lever)
            local.append(lever)
            target.append(destination)
            if tag.types[obj[0]].name == "hknpLimitedHingeConstraintData":
                axis, = tag.read(obj, "B", "atoms", "angLimit", "limitAxis")
                local.append(_axes(tag, obj, "B", np.eye(4))[:, axis]*length)
                target.append(_axes(tag, obj, "A", frames[a])[:, axis]*length)
        if len(local) < 2:
            continue
        source, dest = np.array(local), np.array(target)
        if np.linalg.matrix_rank(source, tol=1e-4) < 2:
            continue
        lhs, _, rhs = np.linalg.svd(dest.T @ source)
        correction = lhs @ np.diag([1., 1., np.linalg.det(lhs @ rhs)]) @ rhs
        scale = np.linalg.norm(frame[:3, 0])
        adjusted = correction*scale
        before = np.linalg.norm(source @ frame[:3,:3].T - dest)
        after = np.linalg.norm(source @ adjusted.T - dest)
        if after + 1e-5 < before:
            frame[:3, :3] = adjusted
    # These form a tree. Translating each child once makes both authored pivot points coincide.
    for b, links in enumerate(children):
        for a, obj in links:
            pa, pb = [tag.read(obj, "3f", "atoms", "transforms", "transform"+side, "translation")
                      for side in ("A", "B")]
            frames[a][:3, 3] += (frames[b] @ (*pb, 1) - frames[a] @ (*pa, 1))[:3]
    return frames, bind


def _figure(ragdoll, skeleton, model, *, folder, body_details=None, model_scale=1.0):
    bones = {name.casefold(): i for i, name in enumerate(skeleton.joint_names)}
    bodies, remap = _active_bodies(ragdoll, bones)
    body_ids = {bones[name]: i for i, (name, _, _) in enumerate(bodies)}
    members = [[] for _ in bodies]
    for i, name in enumerate(skeleton.joint_names):
        j = i
        while j >= 0 and j not in body_ids:
            j = skeleton.parents[j]
        if j >= 0:
            members[body_ids[j]].append(name)
    matrices, bind = _physical_frames(ragdoll, skeleton, bones)
    names = []
    rows = ["{", "settings {", f'\tmodel "{model}"', '\tclipMaterial "textures/common/ai_hitbox"',
            "\tcontents corpse", "\tclipMask solid, monsterclip, moveableclip", "\tselfCollision 0", "}"]
    for i, (name, parent, tag) in enumerate(bodies):
        joint = skeleton.joint_names[bones[name]]
        world = matrices[i]
        names.append(joint)
        body = ragdoll_body.from_tag(tag, world, model_scale=model_scale)
        collision_path = "collision/" + model.removeprefix("meshes/").removesuffix(".md6") + "/" + joint
        if body.collision:
            output = folder / (collision_path + ".bcm")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(body.collision)
        if body_details is not None:
            delta = np.linalg.solve(bind[i][:3, :3], world[:3, :3])
            body_details.append({"joint": joint, **body.receipt(),
                                 "physical_to_skin_angle_degrees": math.degrees(math.acos(np.clip((np.trace(delta)-1)/2, -1, 1))),
                                 "physical_to_skin_offset_m": float(np.linalg.norm(world[:3, 3] - bind[i][:3, 3]))})
        rows += [f'body "body_{joint}" {{', f'\tjoint "{joint}"', "\tmod " + ("both" if parent == -1 else "orientation"),
                 *body.lines(collision_path), "\tcontents corpse", "\tselfCollision 0",
                 f'\tcontainedJoints "{" ".join(members[i])}"', "}"]
    tag = ragdoll.constraints
    constraint_rows = []
    for row in tag.objects("hknpConstraintCinfo"):
        a, = tag.read(row, "Q", "bodyA")
        b, = tag.read(row, "Q", "bodyB")
        if a in remap and b in remap:
            constraint_rows.append((remap[a], remap[b], row))
    has_children = {b for _, b, _ in constraint_rows}
    ledger = []
    for a, b, row in constraint_rows:
        ref, = tag.read(row, "I", "constraintData")
        kind, pos, _ = tag.items[ref]
        obj = kind, pos
        path = "atoms", "transforms"
        left = tag.read(obj, "3f", *path, "transformA", "translation")
        right = tag.read(obj, "3f", *path, "transformB", "translation")
        point = matrices[a] @ (*left, 1)
        error = np.linalg.norm(point - matrices[b] @ (*right, 1))
        shape = tag.types[kind].name
        child = _axes(tag, obj, "A", matrices[a])
        parent = _axes(tag, obj, "B", matrices[b])
        if shape == "hknpLimitedHingeConstraintData":
            column, = tag.read(obj, "B", "atoms", "angLimit", "limitAxis")
            lo, hi = np.degrees(tag.read(obj, "2f", "atoms", "angLimit", "minAngle"))
            label = "hinge"
            fields = [f"\taxis {ragdoll_body.vec(child[:, column])}", f"\tlimit {lo:.8g}, {hi:.8g}, 0, 0"]
            details = {"limits_degrees": [lo, hi]}
        elif shape == "hknpRagdollConstraintData":
            label, fields, details = _swing(tag, obj, child, parent, allow_fixed=a not in has_children)
        else:
            raise ValueError(f"Unsupported gib joint constraint {shape}")
        rows += [f'{label} "{names[a]}" {{', f'\tbody1 "body_{names[a]}"', f'\tbody2 "body_{names[b]}"']
        if label != "fixed":
            rows.append(f'\tanchor {ragdoll_body.vec(point[:3] * (UNITS_PER_METRE * model_scale))}')
        rows += [*fields, "}"]
        ledger.append({"joint": names[a], "parent": names[b], "type": label, **details,
                       "mesh_bind_anchor_difference_m": float(np.linalg.norm(bind[a] @ (*left,1) - bind[b] @ (*right,1))),
                       "bind_anchor_difference_m": float(error)})
    return "\n".join([*rows, "}", ""]), ledger


def write_figures(catalog, p, folder, salt, materials, model, skeleton, *, model_scale=1.0):
    from mounts.doom_dark_ages.darkages.animation import cook_animation

    body = read_ragdoll(catalog, model)
    if not p.gibs and body is None:
        return {}, None
    # A trackless reference plays the local rest pose of the skeleton it names.
    aliases = model.find("edit", "aliasMap")
    candidates = sorted(aliases.children, key=lambda a: (a.key != '"combat/idle"', a.key))
    source = next(unquote(a.value) for a in candidates if catalog.find("anim", unquote(a.value)))
    base = cook_animation(catalog, source, "md6/body.md6skl", 0, joint_projection=({}, {}))
    base_actor = cook_animation(catalog, source, "md6/body.md6skl", 0, joint_projection=({}, {}), model_scale=model_scale) if model_scale != 1.0 else base
    receipts = {}
    def store(path, data):
        path = folder / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))

    body_receipt = None
    if body:
        target = f"md6/mods/{salt}/body.md6skl"
        path = "decls/articulatedfigure/body"
        shapes = []
        figure, constraints = _figure(body, skeleton, "meshes/body.md6", folder=folder, body_details=shapes, model_scale=model_scale)
        store(path + ".decl", figure)
        pose = "animations/body_bind"
        store(pose + ".bmd6anim", retarget(base_actor, {}, target.encode(), skeleton_crc(skeleton)))
        body_receipt = {"target": path, "pose": pose + ".md6anim", "source_ragdoll": body.resource,
                        "gravity_factor": body.gravity_factor,
                        "bodies": len(shapes), "shapes": shapes, "constraints": constraints}

    for source, gib in p.gibs.items():
        path = "gibs/" + source
        target = "md6/mods/" + salt + "/" + path + ".md6skl"
        ref = "meshes/" + path
        draws = [draw for draw, _ in material_groups(gib.draws)]
        if len(draws) > 64:
            raise ValueError(f"Ragdoll {source} still needs {len(draws)} material draws on a single body after packing")
        mesh, bones = build_skinned_model(draws, gib.skeleton, materials, target)
        store(ref + ".bmd6model", mesh)
        store(ref + ".bmd6skl", bones)
        pose = "animations/" + path
        store(pose + ".bmd6anim", retarget(base, {}, target.encode(), skeleton_crc(gib.skeleton)))
        aliases = "\n".join(f'\t\talias {{\n\t\t\tname "{n}"\n\t\t\tanim "{pose}.md6anim"\n\t\t}}'
                            for n in ("misc/af_pose", "ragdoll"))
        store(ref + ".md6.decl", "{\n\tinit {\n" + f'\t\tmesh "{ref}.md6mesh"\n' +
              "\t\toffset ( 0 0 0 )\n\t\tcalcRefBoundsFromJoints 0\n\t}\n\tuserProps {\n\t}\n\tjointGroups {\n\t}\n\tevents {\n" +
              f'\t\tanim "{pose}.md6anim" {{\n\t\t\tevent "ae_aFStart" {{\n\t\t\t\tframe 0\n\t\t\t\trow 0\n' +
              "\t\t\t\tlocked 0\n\t\t\t}\n\t\t}\n\t}\n\taliases {\n" + aliases + "\n\t}\n" + md6def_tail() + "}\n")
        figure = "decls/articulatedfigure/" + path
        shapes = []
        text, constraints = _figure(gib.ragdoll, gib.skeleton, ref + ".md6", folder=folder, body_details=shapes)
        store(figure + ".decl", text)
        ent = Node("", children=[])
        ent.set("class", '"idGoreEntity"')
        target_edit = ent.ensure("edit")
        target_edit.ensure("renderModelInfo").set("model", quote(ref + ".md6"))
        target_edit.ensure("afProperties").set("articulatedFigure", quote(figure))
        fade = target_edit.ensure("fadeAndRemoval")
        fade.set("fadeAfterMS", "4000")
        fade.set("removeAfterMS", "1000")
        fade.set("fxCondition", '"FX_START_DEATH_2"')
        path = "entities/" + path
        store(path + ".decl", write(ent))
        scope = salt.partition("/")[2]
        bind_gravity(folder, scope + "/" if scope else "", [path.removeprefix("entities/")], gib.ragdoll.gravity_factor)
        receipts[source] = {"target": path, "source_model": gib.model, "source_ragdoll": gib.ragdoll.resource,
                            "gravity_factor": gib.ragdoll.gravity_factor,
                            "draws": len(gib.draws), "bodies": len(shapes), "shapes": shapes,
                            "constraints": constraints}
    return receipts, body_receipt
