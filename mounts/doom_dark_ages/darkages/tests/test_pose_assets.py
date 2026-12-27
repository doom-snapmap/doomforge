import struct
import subprocess
from types import SimpleNamespace

import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.core.package import load
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import animation, chassis, cloth_asset, effects, gibs, pose_assets, render_parts, rig
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.playable import inherited, joint_groups
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.source import SOURCE


@pytest.fixture(scope="module")
def elemental():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    if not paths.lua_host().is_file():
        pytest.skip("Lua host unavailable")
    pkg = load("cosmic-elemental")
    with SOURCE.open_package(pkg) as c:
        chain, name, _, _ = actor_inheritance(c, pkg.source["entity"])
        definition, mesh = model_binding(c, name)
        model = parse(definition.decode("utf-8-sig"))
        source, draws = load_rigged_lod0(c, c.find("baseModel", mesh))
        tags = effects.tags(model)
        anchors = animation.event_anchors(model, source, tags)
        damage = chassis.read_actor(c, chain).entity_damage
        groups = joint_groups(model, inherited(c, "entityDamage", damage))
        sk = rig.actor_skeleton(source, tags, anchors, groups.hit_anchors)
        required = render_parts.actor_joints(c, model, sk, tags, anchors, groups.hit_anchors)
        parts = render_parts.partition(sk, default_surfaces(draws, definition.decode("utf-8-sig")),
                                       actor_joints=required)
        _, cloth, state = pose_assets._model_cloth(c, model)
        yield c, model, source, sk, parts, cloth, state


def read_program(catalog, model, parts, folder):
    receipt = pose_assets.write_program(catalog, folder, "program", model, parts)
    lua = folder / "verify.lua"
    lua.write_text("""
anim = {}
function anim.pose_program(data, names, anchors, roles)
  local file = assert(io.open(arg[2], "wb"))
  assert(file:write(data))
  assert(file:close())
  print(table.concat(names, "\\t"))
  print(table.concat(anchors, ","))
  for _, role in ipairs(roles) do print(table.concat(role, ",")) end
end
dofile(arg[1])
""", encoding="utf-8")
    binary = folder / "coefficients.bin"
    run = subprocess.run([paths.lua_host(), lua, folder / "scripts/lib/program.lua", binary],
                         check=True, capture_output=True, text=True)
    names, anchors, *roles = run.stdout.splitlines()
    return (receipt, binary.read_bytes(), names.split("\t"), [int(i)-1 for i in anchors.split(",")],
            [[int(i)-1 for i in role.split(",")] for role in roles])


@pytest.mark.mounted
def test_elemental_preserves_all_generated_joints_and_source_coefficients(elemental):
    catalog, model, source, sk, parts, cloth, state = elemental
    with paths.work_directory() as folder:
        receipt, packet, names, physical, roles = read_program(catalog, model, parts, folder)
    assert len(source.joint_names) == 428 and len(names) == receipt["joints"] == 480
    assert names == list(sk.joint_names)
    expected = bytearray(cloth_asset.cook(cloth, state))
    struct.pack_into("<I", expected, 8, len(names))
    assert packet == expected
    assert [names[i].casefold() for i in physical] == [r[0] for r in gibs.read_ragdoll(catalog, model).bodies]
    assert len(physical) == 32 and set(physical) <= set(roles[0])
    assert roles == [sorted(p.joint_map, key=p.joint_map.get) for p in parts]


def test_smaller_cloth_rig_remaps_inputs_outputs_and_keeps_physics_outside_it(elemental, monkeypatch):
    catalog, model, source, sk, parts, cloth, state = elemental
    mapped = [0, *(i + 1 for i in range(1, len(sk.joint_names)))]
    names = [sk.joint_names[0], "new_root_child", *sk.joint_names[1:], "external_af"]
    binds = [sk.inverse_bind[0], sk.inverse_bind[0], *sk.inverse_bind[1:], sk.inverse_bind[0]]
    parents = [-1, 0, *(mapped[p] for p in sk.parents[1:]), 0]
    outside = len(names)-1
    expanded = []
    for role, part in enumerate(parts):
        indices = [mapped[i] for i in sorted(part.joint_map, key=part.joint_map.get)]
        if role == 0:
            indices += [1, outside]
        elif role == 1:
            indices.append(outside)
        skeleton = SimpleNamespace(joint_names=[names[i] for i in indices], inverse_bind=[binds[i] for i in indices],
                                   parents=[indices.index(parents[i]) if parents[i] >= 0 else -1 for i in indices])
        expanded.append(SimpleNamespace(joint_map={j:n for n,j in enumerate(indices)},skeleton=skeleton))
    old_af = gibs.read_ragdoll(catalog, model).bodies
    monkeypatch.setattr(gibs, "read_ragdoll", lambda *args: SimpleNamespace(bodies=[*old_af, ("external_af",None,None)]))
    with paths.work_directory() as folder:
        _, packet, actual_names, physical, roles = read_program(catalog, model, expanded, folder)
    assert actual_names == names and physical[-1] == outside
    assert len(physical) == 33 and outside in roles[0] and outside in roles[1]
    actor_rig = SimpleNamespace(joint_names=names, parents=parents, inverse_bind=binds)
    source_inputs = pose_assets.cloth_inputs(catalog, model, sk)
    assert pose_assets.cloth_inputs(catalog, model, actor_rig) == {mapped[i] for i in source_inputs}

    # Only the packet header and joint IDs may change. Walk the native record layout independently.
    original = bytearray(cloth_asset.cook(cloth, state))
    magic, version, local_count, networks = struct.unpack_from("<4s3I", original)
    assert (magic, version, local_count) == (b"DFCL", 2, len(source.joint_names))
    struct.pack_into("<I", original, 8, len(names))
    pos = 16
    for _ in range(networks):
        particles, vertices, outputs, pins, stages, _, triangles = struct.unpack_from("<7I", original, pos)
        pos += 48 + 28*particles + 12*triangles
        for _ in range(4*vertices):
            local, = struct.unpack_from("<I", original, pos)
            struct.pack_into("<I", original, pos, mapped[local])
            pos += 32
        pos += 8*pins
        for _ in range(outputs):
            local, = struct.unpack_from("<I", original, pos)
            struct.pack_into("<I", original, pos, mapped[local])
            pos += 68
        for _ in range(stages):
            kind, count, extra = struct.unpack_from("<3I", original, pos)
            pos += 12 + ({1:24, 2:24, 3:60, 4:20}[kind] * (count+extra if kind==4 else count))
    assert pos == len(packet) and original == packet


@pytest.mark.mounted
def test_matching_bind_indices_and_duplicate_names():
    names = ("root", "left", "tip", "right", "tip")
    frame = tuple(range(12))
    sk = SimpleNamespace(joint_names=names, parents=(-1,0,1,0,3), inverse_bind=(frame,)*5)
    assert list(pose_assets._match_cloth_joints(sk, names, sk.parents, sk.inverse_bind)) == list(range(5))
    assert pose_assets._match_cloth_joints(sk, ("root","right","tip","left","tip","body"),
                                           (-1,0,1,0,3,0), (frame,)*6) == [0,3,4,1,2]
    with pytest.raises(ValueError, match="Ambiguous cloth joint root/left/tip"):
        pose_assets._match_cloth_joints(sk, ("root","left","tip","tip","right","tip"),
                                        (-1,0,1,1,0,4), (frame,)*6)
