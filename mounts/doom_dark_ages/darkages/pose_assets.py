"""Cook one shared simulation for an actor and all of its native render models."""

from collections import Counter, defaultdict
from math import isclose
from pathlib import Path

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages import cloth_asset, gibs
from mounts.doom_dark_ages.darkages.brain import _lua
from mounts.doom_dark_ages.darkages.cloth_pose import compile_networks
from mounts.doom_dark_ages.darkages.read.cloth import read_resource
from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton


def _model_cloth(catalog, model):
    source = unquote(model.scalar("edit", "havokClothResource") or "")
    if not source:
        return None, None, None
    asset = catalog.find("havokcloth", source)
    if asset is None:
        raise ValueError(f"Missing source cloth {source}")
    cloth, = read_resource(catalog.body(asset))["clothDatas"]
    state, = cloth["clothStateDatas"]
    return source, cloth, state["name"]


def _joint_paths(names, parents):
    paths = []
    for i, (name, parent) in enumerate(zip(names, parents, strict=True)):
        if not -1 <= parent < i:
            raise ValueError(f"Invalid actor parent index at joint {i}")
        paths.append((paths[parent] if parent >= 0 else ()) + (name.casefold(),))
    return paths


def _match_cloth_joints(rig, names, parents, frames):
    size = len(rig.joint_names)
    if (tuple(names[:size]) == rig.joint_names and tuple(parents[:size]) == rig.parents
            and tuple(frames[:size]) == rig.inverse_bind):
        return range(size)
    targets = defaultdict(list)
    paths = _joint_paths(names, parents)
    for i, path in enumerate(paths):
        targets[path[-1]].append(i)
    occurrences = Counter(n.casefold() for n in rig.joint_names)
    result = []
    for path, bind in zip(_joint_paths(rig.joint_names, rig.parents), rig.inverse_bind, strict=True):
        candidates = targets[path[-1]]
        if len(candidates) > 1 or occurrences[path[-1]] > 1:
            candidates = [i for i in candidates if path == paths[i]]
        matches = [i for i in candidates if bind == frames[i] or
                   all(isclose(x, y, rel_tol=1e-6, abs_tol=1e-6) for x, y in zip(bind, frames[i], strict=True))]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous cloth joint {'/'.join(path)} in actor skeleton")
        result.append(matches[0] if matches else None)
    return result


def _cloth_joint_map(catalog, cloth, names, parents, frames):
    sets = cloth["transformSetDefinitions"]
    if len(sets) != 1 or sets[0]["type"] != 1:
        raise ValueError("Cloth needs one named skeleton transform set")
    definition = sets[0]
    name = definition["name"]
    asset = catalog.find("skeleton", name)
    if not asset or asset.entry.resource_version != 29:
        raise ValueError(f"Missing or unsupported cloth skeleton {name}")
    rig = parse_skeleton(catalog.body(asset))
    if definition["numTransforms"] != len(rig.joint_names):
        raise ValueError(f"Cloth transform count does not match its named skeleton {name}")
    return _match_cloth_joints(rig, names, parents, frames)


def cloth_inputs(catalog, model, skeleton):
    _, cloth, state = _model_cloth(catalog, model)
    joints = set()
    if cloth:
        indices = _cloth_joint_map(catalog, cloth, skeleton.joint_names, skeleton.parents, skeleton.inverse_bind)
        for net in compile_networks(cloth, state):
            ref = net.reference
            for i in ref.joints[ref.indices[ref.weights != 0]]:
                if indices[i] is None:
                    raise ValueError(f"Cloth input transform {i} has no matching actor bind frame")
                joints.add(indices[i])
    return joints


def write_program(catalog, folder, module, model, parts):
    source, cloth, state = _model_cloth(catalog, model)
    figure = gibs.read_ragdoll(catalog, model)
    if not source and not figure:
        return None
    bones, roles = {}, []
    for part in parts:
        by_local = sorted(part.joint_map, key=part.joint_map.get)
        roles.append([j + 1 for j in by_local])
        sk = part.skeleton
        for index, name, parent, frame in zip(by_local, sk.joint_names, sk.parents, sk.inverse_bind, strict=True):
            identity = (name, by_local[parent] if parent >= 0 else -1, frame)
            if bones.setdefault(index, identity) != identity:
                raise ValueError(f"Inconsistent render skeleton at joint {index}")
    if not bones or set(bones) != set(range(len(bones))):
        raise ValueError("Render roles do not cover a complete actor skeleton")
    joints, parents, frames = zip(*(bones[i] for i in range(len(bones))), strict=True)
    by_name = defaultdict(list)
    for i, joint in enumerate(joints):
        by_name[joint.casefold()].append(i + 1)
    physical = []
    for name, _, _ in figure.bodies if figure else ():
        matches = by_name[name.casefold()]
        if len(matches) != 1:
            raise ValueError(f"Ragdoll joint {name} needs exactly one matching actor joint")
        physical.append(matches[0])
    program, packet = "nil", b""
    if source:
        indices = _cloth_joint_map(catalog, cloth, joints, parents, frames)
        packet = cloth_asset.cook(cloth, state, actor_palette=(len(joints), indices))
        program = '"' + "\\z\n".join("".join(f"\\x{b:02x}" for b in packet[i:i + 64])
                                      for i in range(0, len(packet), 64)) + '"'
    lib = folder / "scripts/lib" / (module + ".lua")
    lib.parent.mkdir(parents=True, exist_ok=True)
    lib.write_text(f"return anim.pose_program({program}, {_lua(list(joints))}, {_lua(physical)}, {_lua(roles)})\n",
                   encoding="utf-8", newline="\n")
    return {"module":module, "source_cloth":source or None, "bytes":len(packet),
            "joints":len(joints), "ragdoll_joints":len(physical), "models":len(roles)}


def write_actor_binding(folder, member, program, *, actor="actor"):
    module = _lua(program["module"])
    text = ("api = 1\n"
            f"owns({_lua(member.asset(actor))})\n"
            f"local program = require({module})\n"
            f'require("render_companions").observe({_lua(member.asset(actor))}, {{\n'
            "  on_ready = function(owner, parts)\n"
            "    local ok, why = owner:bind_pose(program, parts)\n"
            "    if not ok then warn(why) end\n"
            "  end,\n"
            "  on_unbind = function(owner) owner:unbind_pose() end,\n"
            "})\n")
    (folder / "scripts" / (actor + "_pose.lua")).write_text(text, encoding="utf-8", newline="\n")


def write_cast_binding(folder, program, stem, definitions):
    name = stem.rsplit("/", 1)[-1] + "_cast_pose"
    source = Path(__file__).with_name("lua") / "sync_pose.lua"
    (folder / "scripts/lib/sync_pose.lua").write_bytes(source.read_bytes())
    owners = [f"owns({_lua(name)})" for variants in definitions for name in variants]
    text = "\n".join(["api = 1", *owners,
                      f'require("sync_pose").bind(require({_lua(program["module"])}), {_lua(definitions)})', ""])
    (folder / "scripts" / (name + ".lua")).write_text(text, encoding="utf-8", newline="\n")
