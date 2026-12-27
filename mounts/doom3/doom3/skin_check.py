"""Read back both player meshes against the mounted source and the stock player."""
import re

import numpy as np

from mounts.sdk.core.decl import decltext
from mounts.doom3.doom3 import marine
from mounts.sdk.doom2016.anim import decltree
from mounts.sdk.doom2016.anim.player_clip import profile_from_bmd6skl
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.modfolder.authoring import engine_name
from mounts.sdk.doom2016.weapon import view
from mounts.sdk.doom2016.weapon.retarget import PlayerRig
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


def _palette(draw, remap, count):
    data = np.frombuffer(draw.verts, "u1").reshape(-1, 48)
    local = data[:, 28:32].astype(int)
    if (local >= draw.num_joints).any() or draw.joint_offset + draw.num_joints > len(remap):
        raise ValueError(f"Invalid draw palette in {draw.name}")
    ids = remap[local + draw.joint_offset]
    if (ids >= count).any():
        raise ValueError(f"Invalid player joint in {draw.name}")
    # MD6 stores three fractions alongside the tangent and normal.
    # The primary influence is the residual, including in byte units.
    tail = np.column_stack(((data[:, 27] & 127) / 254., (data[:, 23] >> 4) / 45., (data[:, 23] & 15) / 60.))
    weights = np.column_stack((1 - tail.sum(1), tail))
    packed = np.rint(255 * tail).astype(int)
    normalized = np.column_stack((255 - packed.sum(1), packed))
    if (weights < 0).any() or (normalized < 0).any() or (normalized.sum(1) != 255).any():
        raise ValueError(f"Invalid player weights in {draw.name}")
    return set(ids[weights > 0].tolist()), int((weights > 0).sum(1).max())


def _textures(folder, row):
    text = (folder / (row["material"] + ".decl")).read_text()
    if "family" in row:
        family = row["family"]
        if f'landpagefile\t"{family}"' not in text or not (folder / (family + "_sq1.mega2")).is_file():
            raise ValueError(f"Missing skin virtual-texture board {family} on {row['material']}")
        maps = dict(re.findall(r'^\s*(diffusemap|bumpmap|specularmap|powermap)\s+"([^"]+)"', text, re.M))
        roles = dict(diffusemap="diffusemap", bumpmap="bumpmap", specularmap="specularmap", powermap="powermap")
    else:
        maps = dict(re.findall(r'spare(\w+)map\s+"([^"]+)"', text))
        roles = dict(diffuse="albedo", bump="normal", specular="specular", power="smoothness")
    for slot, role in roles.items():
        path = row["textures"][role]
        if maps.get(slot) != path:
            raise ValueError(f"Missing {slot} on {row['material']}")
        image = bimage.parse((folder / path).with_suffix(".bimage").read_bytes())
        mip = image.mips[0]
        decoded = np.asarray(bimage.decode_mip(mip.data, mip.width, mip.height, image.fmt))
        channels = decoded if decoded.ndim == 2 else decoded[..., :3]
        if not channels.any():
            raise ValueError(f"Black player texture {path}")
    return set(maps.values())


def _xyz(draw):
    return np.frombuffer(draw.verts, ">f4").reshape(-1, 12)[:, :3]


def _bounds(xyz):
    return np.stack((xyz.min(axis=0), xyz.max(axis=0))).astype(float)


def _check_model(folder, stock, report, stem, model):
    fp = stem == "fp_hands"
    path = marine.BASE + stem
    parent = marine.FP if fp else marine.TP
    stock_mesh = parse_mesh(stock.read(marine.stock_def(stock, parent).find("init").find("mesh").name))
    skeleton = view.STOCK_HANDS.encode() if fp else stock_mesh.skeleton_name
    raw = stock.read(skeleton.decode())
    player = PlayerRig(raw)
    profile = profile_from_bmd6skl(raw, skeleton)
    mesh = parse_mesh((folder / (path + ".bmd6model")).read_bytes())
    decl = decltree.parse_text((folder / (path + ".md6.decl")).read_text())
    init = decl.find("init")
    if (mesh.skeleton_name != skeleton or len(player.parents) != 91 or profile.crc != 8090 or
            init.find("inherit").name != parent or init.find("mesh").name != path + ".md6mesh"):
        raise ValueError(f"Wrong player skeleton or model in {path}")
    props = decl.find("props").all("prop")
    if len(props) != (68 if fp else 56) or props != marine.props(stock, parent):
        raise ValueError(f"Missing or changed stock attachment in {path}")
    remap = np.frombuffer(mesh.joint_remap, "u1")
    weighted, textures = set(), set()
    influences = 0
    for surface, draw in zip(model.surfaces, mesh.meshes, strict=True):
        row = report["materials"][surface.material]
        name = "armsMesh" if fp else surface.material.split("/")[-1]
        if draw.name.decode() != name or draw.material.decode() != engine_name(report["salt"], row["material"]):
            raise ValueError(f"Unexpected player draw in {path}")
        textures.update(_textures(folder, row))
        ids, n = _palette(draw, remap, len(player.parents))
        weighted.update(ids)
        influences = max(influences, n)
        indices = np.frombuffer(draw.indices, ">u2")
        uv = np.frombuffer(draw.verts, ">f4").reshape(-1, 12)[:, 3:5]
        if indices.size != surface.indices.size or not np.allclose(uv[indices], surface.uvs[surface.indices.ravel()]):
            raise ValueError(f"Player triangle or UV mismatch in {path}")
    xyz = np.concatenate([_xyz(d) for d in mesh.meshes])
    bounds = _bounds(xyz)
    if not np.isfinite(bounds).all():
        raise ValueError(f"Non-finite player coordinates in {path}")
    if fp:
        arms = next(d for d in stock_mesh.meshes if d.name == b"armsMesh")
        if np.abs(bounds - _bounds(_xyz(arms))).max() > 8:
            raise ValueError("First-person arms exceed the stock bind tolerance")
        for arm in player.arms.values():
            if not set(arm.joints) <= weighted:
                raise ValueError("A first-person wrist or finger has no weights")
    else:
        helmet = next(d for d in mesh.meshes if d.name == b"helmet")
        head = player.positions[player.index["head"]]
        if (abs(bounds[0, 2]) > .01 or not 5 < bounds[1, 2] - head[2] < 12 or
                np.linalg.norm(_bounds(_xyz(helmet)).mean(0) - head) > 4 or player.index["head"] not in weighted):
            raise ValueError("Marine soles or helmet do not fit the MP skeleton")
    return dict(skeleton=skeleton.decode(), joints=len(player.parents), crc=profile.crc,
                weighted_joints=len(weighted), max_influences=influences, vertices=len(xyz),
                triangles=sum(len(d.indices) // 6 for d in mesh.meshes), draws=len(mesh.meshes),
                props=len(props), bounds=bounds.round(4).tolist(), images=len(textures))


def check(mount, folder, stock, report):
    entity = decltext.parse((folder / "entities/skins/doom3_marine/tp_body.decl").read_text())
    if (decltext.unquote(entity.scalar("inherit")) != "player_tp_body_mp" or
            decltext.unquote(entity.scalar("edit", "renderModelInfo", "model")) != marine.BASE + "tp_body.md6"):
        raise ValueError("Wrong Marine body entity")
    return {stem: _check_model(folder, stock, report, stem, model)
            for stem, model in marine.sources(mount).items()}
