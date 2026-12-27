"""Decode the actual two-tree weapon pack and both meshes of each retail outfit."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import numpy as np
import pytest

from mounts.cod_waw.codwaw import hands, skins
from mounts.cod_waw.codwaw.exports import zone_exports
from mounts.cod_waw.codwaw.source import SOURCE
from mounts.cod_waw.codwaw.weapon_models import _source
from mounts.sdk.core import paths
from mounts.sdk.core.package import load_mod
from mounts.sdk.doom2016.anim import decltree
from mounts.sdk.doom2016.anim.anim_tracks import sample
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model import rig2016, skeleton_edit
from mounts.sdk.doom2016.modfolder import modjson
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.weapon import player_skin, view
from mounts.sdk.doom2016.weapon.hands import read_host_subweb
from mounts.sdk.doom2016.weapon.retarget import PlayerRig
from mounts.sdk.local_paths import resolve_local_path
from mounts.sdk.doom2016.model.md6_codec import parse_mesh

pytestmark = [pytest.mark.mounted, pytest.mark.slow]
SALT = "q5sqh7e7"


def _digest(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file() and ".build" not in p.relative_to(folder).parts}


@pytest.fixture(scope="module")
def pack():
    spec = load_mod("cod-waw-weapons")
    # A bench may already have two independent full emits. Otherwise build
    # both under the short temporary root, without touching an installed mod.
    with paths.work_directory() as temp:
        folders = []
        for n in (1, 2):
            supplied = os.getenv(f"DOOMFORGE_WAW_EMIT_{n}")
            folder = Path(supplied) if supplied else temp / str(n)
            if not supplied:
                assert SOURCE.emit_pack(spec, folder) == SALT
            meta = modjson.read_existing(folder)
            assert meta["snapmap-plus"] == {"salt": SALT}
            assert set(meta) == {"name", "description", "snapmap-plus"}
            folders.append(folder)
        assert folders[0].resolve() != folders[1].resolve()
        mounts = dict.fromkeys(SOURCE.zones(pkg) for pkg in spec.packages)
        roots = list(dict.fromkeys(r for zones in mounts for r in zone_exports(SOURCE.locate(), zones)))
        yield *folders, spec, roots


def test_byte_identical_emits(pack):
    folder, other, _, _ = pack
    first, second = _digest(folder), _digest(other)
    assert first == second
    print(f"{len(first)} files, {hashlib.sha256(json.dumps(first, sort_keys=True).encode()).hexdigest()}")


def test_every_variant_publishes(pack):
    folder, _, spec, _ = pack
    if not paths.lua_host().is_file():
        pytest.skip("Build the Lua 5.4 test host")
    tiles = [v["tile"] for pkg in spec.packages for v in pkg.target["variants"].values()]
    subprocess.run([paths.lua_host(), Path(__file__).with_name("pack_hud.lua"), *tiles],
                   cwd=folder, check=True)


def test_weapon_surfaces_and_ownership(pack):
    folder, _, spec, roots = pack
    entities = folder / "entities"
    wanted = {p.relative_to(entities).with_suffix("").as_posix()
              for p in entities.rglob("*.decl") if "skins" not in p.relative_to(entities).parts}
    owned = set()
    for pkg in spec.packages:
        mounted = list(dict.fromkeys([*zone_exports(SOURCE.locate(), SOURCE.zones(pkg)), *roots]))
        for name, weapon in SOURCE.weapons(pkg).items():
            tile = pkg.target["variants"][name]["tile"]
            script = (folder / "scripts" / (tile + ".lua")).read_text()
            names = set(re.findall(r'^owns\("([^"]+)"\)', script, re.M))
            assert "snapmaps/pickups/weapons/" + tile in names
            assert all("skins/" not in path for path in names)
            owned.update(names)
            mesh = parse_mesh((folder / "meshes" / name / "view.bmd6model").read_bytes())
            expected = [(f"part{i}_{s.name}".encode(), s) for i, field in enumerate(("gunModel", "knifeModel"), 1)
                        if weapon.fields.get(field) for s in _source(mounted, weapon.fields[field]).surfaces]
            for draw, (label, surface) in zip(mesh.meshes, expected, strict=True):
                assert draw.name == label
                assert len(draw.verts) == 48 * len(surface.vertices)
                np.testing.assert_array_equal(np.frombuffer(draw.indices, ">u2"), surface.triangles.ravel())
    assert wanted <= owned


def _mesh_weights(draw, mesh):
    v = np.frombuffer(draw.verts, "u1").reshape(-1, 48)
    remap = np.frombuffer(mesh.joint_remap, "u1")
    assert v[:, 28:32].max() < draw.num_joints
    ids = remap[v[:, 28:32].astype(int) + draw.joint_offset]
    assert ids.max() < 91
    tail = np.stack(((v[:, 27] & 127) / 254, (v[:, 23] >> 4) / 45, (v[:, 23] & 15) / 60), axis=1)
    assert (tail.sum(1) <= 1).all()
    packed = np.rint(255 * tail).astype(int)
    packed = np.column_stack((255 - packed.sum(1), packed))
    assert packed.min() >= 0 and (packed.sum(1) == 255).all()
    return set(ids[packed > 0])


def test_player_skins(pack):
    folder, _, _, roots = pack
    stock, _, _ = view.stock_hands(resolve_local_path("DOOM_INSTALL"))
    rows = modjson.read_sources(folder)["player_skins"]
    assert {s["id"] for s in rows} == {o.key for o in skins.OUTFITS}
    for outfit in skins.OUTFITS:
        base = f"skins/{outfit.key}/"
        row = next(s for s in rows if s["id"] == outfit.key)
        assert row["first_person"] == "meshes/" + base + "fp_hands.md6"
        assert row["third_person"] == "entities/" + base + "tp_body"
        entity = (folder / (row["third_person"] + ".decl")).read_text()
        assert '"player_tp_body_mp"' in entity and f'"meshes/{base}tp_body.md6"' in entity
        arms, body, face, helmet = outfit.sources(roots)
        for stem, parent, parts, expected in (
            ("fp_hands", player_skin.FP, [arms], 68), ("tp_body", player_skin.TP, [body, face, helmet], 56)
        ):
            path = base + stem
            mesh = parse_mesh((folder / "meshes" / (path + ".bmd6model")).read_bytes())
            assert mesh.skeleton_name.endswith(b"/marine.md6skl" if expected == 68 else b"/mp.md6skl")
            player = PlayerRig(stock.read(mesh.skeleton_name.decode()))
            assert len(player.parents) == 91
            decl = decltree.parse_text((folder / "meshes" / (path + ".md6.decl")).read_text())
            assert decl.find("init").find("inherit").name == parent
            props = decl.find("props").all("prop")
            assert len(props) == expected and props == player_skin.props(stock, parent)
            src = [s for m in parts for s in m.surfaces]
            weighted, points, cap = set(), [], []
            for draw, surface in zip(mesh.meshes, src, strict=True):
                assert draw.material.decode() == f"mods/{SALT}/{path}"
                np.testing.assert_array_equal(np.frombuffer(draw.indices, ">u2"), surface.triangles.ravel())
                weighted.update(_mesh_weights(draw, mesh))
                xyz = np.frombuffer(draw.verts, ">f4").reshape(-1, 12)[:, :3]
                points.append(xyz)
                if draw.name.startswith(b"helmet_"):
                    cap.append(xyz)
            xyz = np.concatenate(points)
            assert np.isfinite(xyz).all()
            if expected == 68:
                for side, arm in player.arms.items():
                    assert set(arm.joints) <= weighted
                    assert player.index[side + "forearmroll3"] in weighted
            else:
                head = player.positions[player.index["head"]]
                assert player.index["head"] in weighted and abs(head[2]-90.38) < .01
                assert abs(xyz[:, 2].min()) < .01
                top = np.concatenate(cap)[:, 2].max()
                assert 5 < top-head[2] < 13 and top == xyz[:, 2].max()
            text = (folder / "materials" / (path + ".decl")).read_text()
            programs = dict(re.findall(r"^(\w+program)\s+(\w+)", text, re.M))
            if stem == "tp_body":
                assert programs["shadowprogram"] == programs["zprepassprogram"] == "shadownonvmtr"
            else:
                assert programs["zprepassprogram"] == "zprepassinvis"
                assert "shadowprogram" not in programs
            images = re.findall(r'spare\w+map\s+"([^"]+)"', text)
            assert len(images) == 4
            for image in images:
                assert image.startswith("images/" + path + "/")
                raw = bimage.parse((folder / image).with_suffix(".bimage").read_bytes())
                mip = next(m for m in raw.mips if m.width <= 128)
                assert np.asarray(bimage.decode_mip(mip.data, mip.width, mip.height, raw.fmt))[:, :3].any()


def _midpoint(frame, other, joints):
    r, t = frame
    q, p = other
    def blend(a, b):
        v = np.asarray(a) + np.asarray(b) * (1 if np.dot(a, b) >= 0 else -1)
        return v / np.linalg.norm(v)
    return ({j: blend(r[j], q[j]) for j in joints},
            {j: .5 * np.add(t[j], p[j]) for j in joints if j in t and j in p})


def _check_clip(frames, anchors, solver, tag, *, midpoint=False):
    player = solver.player
    attach = solver.carrier.joint
    worst = np.zeros(2)
    for i, (q, t) in enumerate(frames):
        rq, rt = anchors[i % len(anchors)]
        rot = quat_matrix(q[attach])
        axis, origin = rot @ tag[0], rot @ tag[1] + t[attach]
        for side, ids in player.rigs.items():
            src = solver.arms[side].wrist
            base = player.parents[ids["target"]]
            if not midpoint:
                assert set(player.arms[side].fingers.flat) <= q.keys()
            target = quat_matrix(q[base]) @ t[ids["target"]] + t[base]
            pole = q[ids["pole"]]
            solved = rig2016.evaluate(player.jobs[side], t[ids["root"]], q[0], target.tolist(),
                                      rig2016.qmul(q[base], q[ids["target"]]), pole[0], pole[3])
            expected = origin + axis @ rt[src]
            desired = axis @ quat_matrix(rq[src]) @ solver.alignment[side][0]
            angle = np.linalg.norm(quat_matrix(solved["foot_q"]) - desired)
            error = np.linalg.norm(solved["foot_t"] - expected)
            worst = np.maximum(worst, [error, np.degrees(2 * np.arcsin(angle / np.sqrt(8)))])
    assert worst[0] < .01 and worst[1] < .5, (midpoint, worst)
    return worst


def _check_variant(folder, name, solver):
    base = folder / "meshes" / name
    mesh = parse_mesh((base / "view.bmd6model").read_bytes())
    assert mesh.skeleton_name == f"md6/mods/{SALT}/{name}/view.md6skl".encode()
    assert mesh.meshes and all(d.name.startswith((b"part1_", b"part2_")) for d in mesh.meshes)
    assert all(b"/skins/" not in d.material and b"viewmodel_marine" not in d.material for d in mesh.meshes)
    table = dict(skeleton_edit.joint_table((base / "view.bmd6skl").read_bytes()))
    assert all(table[n] == 0 for n in ("tag_weapon", "j_wrist_ri", "j_wrist_le"))
    if any(d.name.startswith(b"part2_") for d in mesh.meshes):
        assert "melee_impact" in table
    props = decltree.parse_text((base / "hands.md6.decl").read_text()).find("props")
    mount = props.find("prop").find("tag", "right_hand")
    assert mount.find("parent").name == "righthandattach"
    def vec(key):
        return np.fromstring(mount.value(key).strip("() "), sep=" ")
    tag = quat_matrix(vec("rot")).T, vec("trans")
    web = read_host_subweb((folder / f"decls/hands_subweb/waw_{name}.decl").read_text(), "waw_" + name)
    pairs = {}
    for node in web.nodes:
        if node.name in ("custom", "dh_flag", "throw", "throw_into"):
            assert all(not a.clip.startswith("animations/") for t in node.trees for a in t.anims)
            continue
        hand, gun = node.trees
        assert hand.blend_eq == gun.blend_eq
        if node.name in ("idle", "shoot", "shoot_again", "shootstate", "shootstate_into"):
            assert "zoomPCT" in hand.blend_eq
        for a, b in zip(hand.anims, gun.anims, strict=True):
            assert pairs.setdefault(a.clip, b.clip) == b.clip
            if "/motion/" not in a.clip:
                assert a.rate == b.rate and a.wrap == b.wrap
    animations = folder / "animations" / name
    assert {p.relative_to(folder).with_suffix(".md6anim").as_posix()
            for p in animations.rglob("*_hands*.bmd6anim")} == set(pairs)
    def read(path):
        return sample((folder / path).with_suffix(".bmd6anim").read_bytes())
    joints = {0}
    for ids in solver.player.rigs.values():
        joints.update((ids["root"], ids["pole"], ids["target"], solver.player.parents[ids["target"]]))
    wrists = [arm.wrist for arm in solver.arms.values()]
    count = mid = 0
    errors = []
    for key, path in pairs.items():
        f, anchors = read(key), read(path)
        assert len(f) == len(anchors) or "idle" in key
        count += len(f)
        errors.append(_check_clip(f, anchors, solver, tag))
        if key.endswith("_hands_ads.md6anim"):
            other = key.replace("_hands_ads.", "_hands.")
            hip, rest = read(other), read(pairs[other])
            # Compare corresponding samples including different-length stock
            # idle motions. IK controls and weapon anchors blend independently.
            indices = range(min(len(f), len(hip)))
            blends = [_midpoint(f[i], hip[i], joints) for i in indices]
            refs = [_midpoint(anchors[i % len(anchors)], rest[i % len(rest)], wrists) for i in indices]
            mid += len(indices)
            errors.append(_check_clip(blends, refs, solver, tag, midpoint=True))
    return len(pairs), count, mid, *np.max(errors, axis=0)


def test_every_weapon_grip(pack):
    folder, _, spec, roots = pack
    stock, carrier, _ = view.stock_hands(resolve_local_path("DOOM_INSTALL"))
    solvers = {o.arms: hands.ViewHands(_source(roots, o.arms), stock.read(view.STOCK_HANDS), carrier).solver
               for o in skins.OUTFITS}
    results = {}
    for pkg in spec.packages:
        for name in pkg.target["variants"]:
            results[name] = _check_variant(folder, name, solvers[pkg.source["hands"]])
            print(name, results[name], flush=True)
    assert len(results) == len(list(folder.glob("meshes/*/view.bmd6model"))) == 61
    print("clips, frames, halfway frames", np.sum(list(results.values()), axis=0)[:3],
          "max units, degrees", np.max(list(results.values()), axis=0)[3:])
