"""Rebind the three retail T4 player outfits to the two stock player skeletons."""
from dataclasses import dataclass

import numpy as np
from PIL import Image

from mounts.cod_waw.codwaw.hands import DIGITS, SIDES, arm_chains
from mounts.cod_waw.codwaw.material import material_images, _fallback
from mounts.cod_waw.codwaw.model import UNITS_PER_INCH, _normalize, _tangents
from mounts.cod_waw.codwaw.read.material import read_material
from mounts.cod_waw.codwaw.weapon_models import _source
from mounts.sdk.doom2016.model import skin
from mounts.sdk.doom2016.modfolder.authoring import engine_name
from mounts.sdk.doom2016.vt.material import standalone_weapon_material
from mounts.sdk.doom2016.weapon import decls, player_skin, view
from mounts.sdk.doom2016.weapon.retarget import PlayerRig, basis
from mounts.sdk.local_paths import resolve_local_path
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


@dataclass(frozen=True)
class Outfit:
    key: str
    title: str
    faction: str
    body: str
    headgear: str

    @property
    def arms(self):
        return f"viewmodel_{self.faction}_arms"

    def sources(self, roots):
        return (_source(roots, self.arms), _source(roots, f"char_{self.faction}_{self.body}"),
                _source(roots, f"char_{self.faction}_head1_1"), _source(roots, "char_" + self.headgear))


# Asylum pairs the Marine player body with the Raider gear set. helm2
# contains the steel shell, cover and straps. helm1 is the cloth cap.
OUTFITS = (
    Outfit("waw_us_marine", "US Marine", "usa_marine", "player_body1_1", "usa_raider_helm2"),
    Outfit("waw_red_army", "Red Army", "rus_guard", "body1_1", "rus_guard_helm1"),
    Outfit("waw_marine_raider", "Marine Raider", "usa_raider", "body1_1", "usa_raider_helm1"),
)


@dataclass
class Draw:
    name: str
    material: str
    positions: np.ndarray
    uvs: np.ndarray
    indices: np.ndarray
    normals: np.ndarray
    tangents: np.ndarray
    tangent_sign: np.ndarray
    joints: np.ndarray
    weights: np.ndarray


def _atlas(folder, path, draws, roots, iwd, *, first_person):
    """Keep each mesh's four lighting maps together without the gun VT family.

    Preserve source texel density and separate detail normals. Trim the
    unused UV area and wrap the source edge around each filtering border.
    """
    tiles = []
    for name in sorted({d.material for d in draws}):
        images = material_images(read_material(roots, name), iwd)
        size = np.array(images["diffusemap"].size)
        uv = np.concatenate([d.uvs for d in draws if d.material == name])
        start = np.floor(uv.min(0) * size).astype(int) - 8
        extent = np.ceil(uv.max(0) * size).astype(int) + 8 - start
        tiles.append((name, images, size, start, extent))
    tiles.sort(key=lambda t: -t[-1][1])
    width = max(2048, 1 << (int(max(t[-1][0] for t in tiles))-1).bit_length())
    x = y = height = 0
    regions = []
    for name, images, size, start, (w, h) in tiles:
        if x + w > width:
            y, x = height, 0
        regions.append((name, images, size, start, x, y, w, h))
        height = max(height, y + h)
        x += w
    height = 1 << (int(height)-1).bit_length()
    for name, _, size, start, x, y, _, _ in regions:
        for d in draws:
            if d.material == name:
                d.uvs = (d.uvs * size - start + (x, y)) / (width, height)
    maps = {}
    roles = dict(albedo="diffusemap", normal="bumpmap", specular="specularmap", smoothness="powermap")
    for key, role in roles.items():
        canvas = Image.new("L" if role == "powermap" else "RGB", (width, height))
        for _, images, size, start, x, y, w, h in regions:
            img = images[role].resize(tuple(size), Image.Resampling.BILINEAR)
            ix = (np.arange(w) + start[0]) % size[0]
            iy = (np.arange(h) + start[1]) % size[1]
            canvas.paste(Image.fromarray(np.asarray(img)[iy[:, None], ix]), (x, y))
        maps[key] = _fallback(folder, canvas, role, set(), directory=path)
    ref = "materials/" + path
    material = standalone_weapon_material(maps, surfacetype="surftype_flesh", pickup=not first_person)
    if not first_person:
        # Both depth passes must use the same atlas coverage as the skinned body.
        material = material.replace("zprepassprogram\tprezdraw", "zprepassprogram\tshadownonvmtr")
    view.write(folder, ref + ".decl", material)
    return ref


class Fit:
    def __init__(self, model, player, first):
        self.model = model
        self.player = player
        self.src = dict(zip(model.names, model.bind[:, :3, 3] * UNITS_PER_INCH))
        self.transforms = {}
        self._arms(first)
        if not first:
            self._body()

    def _bind(self, name, target, rotation=np.eye(3), *, pivot=None):
        j = self.player.index[target] if isinstance(target, str) else target
        offset = self.player.positions[j] - rotation @ self.src[pivot or name]
        self.transforms[name] = (j, rotation, offset)

    def _follow(self, name, driver, target=None):
        j, rot, offset = self.transforms[driver]
        self.transforms[name] = (self.player.index[target] if isinstance(target, str) else j if target is None else target, rot, offset)

    def _segment(self, a, b, c, d, planes):
        src, dst = self.src[b] - self.src[a], self.player.positions[d] - self.player.positions[c]
        scale = np.linalg.norm(dst) / np.linalg.norm(src)
        linear = basis(dst, planes[1]) @ np.diag([scale, 1, 1]) @ basis(src, planes[0]).T
        self._bind(a, c, linear)

    def _arms(self, first):
        chains = arm_chains(self.model) if first else {}
        for side, end in SIDES.items():
            upper, elbow, wrist = ("j_" + n + "_" + end for n in ("shoulder", "elbow", "wrist"))
            arm = self.player.arms[side]
            a, b, c = arm.upper, arm.elbow, arm.wrist
            planes = [np.cross(p[j] - p[i], p[k] - p[j])
                      for p, i, j, k in ((self.src, upper, elbow, wrist), (self.player.positions, a, b, c))]
            self._segment(upper, elbow, a, b, planes)
            self._segment(elbow, wrist, b, c, planes)
            self._follow("j_wristtwist_" + end, elbow, side + "forearmroll3")
            if first:
                src = chains[side]
                align = arm.frames(self.player.positions) @ src.frames(self.model.bind[:, :3, 3]).transpose(0, 2, 1)
                for i, j, r in zip(src.joints, arm.joints, align, strict=True):
                    self._bind(self.model.names[i], j, r)
                for name in self.model.names:
                    if "_"+end+"_" in name and name.startswith("j_sleave_"):
                        self._follow(name, elbow, side + "forearmroll3")
                for n in ("webbing", "pinkypalm", "ringpalm"):
                    self._follow("j_" + n + "_" + end, wrist)
            else:
                fingers = [[f"j_{digit}_{end}_{i}" for i in (1, 2, 3)] for digit in DIGITS]
                knuckles = np.array([self.src[chain[0]] for chain in fingers[1:]])
                frame = basis(knuckles.mean(0) - self.src[wrist], knuckles[0] - knuckles[-1])
                dst = arm.frames(self.player.positions)[0]
                self._bind(wrist, c, dst @ frame.T)
                for chain, target in zip(fingers, arm.fingers, strict=True):
                    for k in (0, 1):
                        self._segment(*chain[k:k+2], *target[k:k+2], (frame[:, 1], dst[:, 1]))
                    self._follow(chain[2], chain[1], target[2])
                self._follow("j_shouldertwist_" + end, upper)
                self._follow("j_elbow_bulge_" + end, elbow)

    def _body(self):
        idx = self.player.index
        for key, target in (("j_mainroot", "hips"), ("j_spinelower", "spine"), ("j_spineupper", "spine1"),
                            ("j_spine4", "spine2"), ("j_neck", "neck"), ("j_head", "head")):
            self._bind(key, target)
        for n, driver in (("pelvis", "j_mainroot"), ("back_low", "j_spinelower"), ("back_mid", "j_spineupper")):
            self._follow(n, driver)
        for side, end in SIDES.items():
            hip, knee, ankle, toe = (f"j_{n}_{end}" for n in ("hip", "knee", "ankle", "ball"))
            a, b, c = (idx[side + n] for n in ("upleg", "leg", "foot"))
            self._segment(hip, knee, a, b, [(0, 1, 0)] * 2)
            self._segment(knee, ankle, b, c, [(0, 1, 0)] * 2)
            self._follow("j_knee_bulge_" + end, knee)
            self._follow("j_hiptwist_" + end, hip)
            self._bind(ankle, c)
            self._bind(toe, side + "toebase")
            self._bind("j_clavicle_" + end, side + "shoulder_body")
            self._follow("j_shoulderraise_" + end, "j_clavicle_" + end)

    def draws(self, model, part):
        # Detached faces are relative to spine4, headgear to head. Retain
        # neck weights and collapse the face controls onto the MP head.
        mount = np.eye(4) if model is self.model else self.model.bind[self.model.names.index(model.names[0])]
        rows = [self.transforms[n if model is self.model or n in ("j_neck", "j_spine4") else "j_head"]
                if n in self.transforms or model is not self.model else (-1, np.eye(3), np.zeros(3))
                for n in model.names]
        target, linear, offset = map(np.asarray, zip(*rows))
        ids = np.zeros((len(model.weights), 4), dtype=int)
        weights = np.zeros_like(ids, dtype=float)
        for i, influences in enumerate(model.weights):
            ids[i] = influences[0][0]
            for k, (j, w) in enumerate(influences):
                ids[i, k], weights[i, k] = j, w
        if np.any(target[ids] < 0):
            raise ValueError(f"Unmapped {part} joints: {[model.names[i] for i in np.unique(ids) if target[i] < 0]}")
        weights /= weights.sum(1, keepdims=True)
        xyz = (model.positions @ mount[:3, :3].T + mount[:3, 3]) * UNITS_PER_INCH
        fitted = ((linear[ids] @ xyz[:, None, :, None])[..., 0] + offset[ids])
        xyz = (fitted * weights[:, :, None]).sum(1)
        if part == "body":
            ankle = self.player.positions[self.player.index["leftfoot"], 2]
            z = xyz[:, 2]
            z -= z.min() * np.clip((ankle-z) / (ankle-z.min()), 0, 1)
        normals = np.linalg.inv(linear).transpose(0, 2, 1) @ mount[:3, :3]
        for i, surface in enumerate(model.surfaces):
            v, normal, uv, _ = map(np.asarray, zip(*surface.vertices))
            n = _normalize(((normals[ids[v]] @ normal[:, None, :, None])[..., 0] * weights[v, :, None]).sum(1))
            tangents, signs = _tangents(xyz[v], uv, n, surface.triangles)
            yield Draw(f"{part}_{i}", surface.material, xyz[v], uv, surface.triangles.ravel(), n,
                       tangents, signs, target[ids[v]], weights[v])


def write_skins(folder, salt, roots, iwd, models):
    stock, _, _ = view.stock_hands(resolve_local_path("DOOM_INSTALL"))
    entries = []
    for outfit in OUTFITS:
        if outfit.arms not in models:
            continue
        arms, body, face, helmet = outfit.sources(roots)
        base = f"skins/{outfit.key}/"
        for stem, parent, parts in (
            ("fp_hands", player_skin.FP, [(arms, "arms")]),
            ("tp_body", player_skin.TP, [(body, "body"), (face, "face"), (helmet, "helmet")]),
        ):
            first = stem == "fp_hands"
            mesh = player_skin.stock_def(stock, parent).find("init").find("mesh").name
            skeleton = view.STOCK_HANDS if first else parse_mesh(stock.read(mesh)).skeleton_name.decode()
            player = PlayerRig(stock.read(skeleton))
            fit = Fit(parts[0][0], player, first)
            draws = [d for model, part in parts for d in fit.draws(model, part)]
            ref = _atlas(folder, base + stem, draws, roots, iwd, first_person=first)
            materials = {d.material: engine_name(salt, ref) for d in draws}
            raw = skin.build_mesh(draws, player.parents, player.inverse, materials, skeleton, unit_scale=1)
            path = "meshes/" + base + stem
            view.write(folder, path + ".bmd6model", raw)
            view.write(folder, path + ".md6.decl", player_skin.definition(stock, parent, path + ".md6"))
        entity = "entities/" + base + "tp_body"
        decls.write(folder, entity, decls.decl("player_tp_body_mp", {"renderModelInfo": {"model": path + ".md6"}}))
        entries.append(dict(id=outfit.key, name="World at War " + outfit.title,
                            first_person="meshes/" + base + "fp_hands.md6", third_person=entity, fallback="default"))
    return entries
