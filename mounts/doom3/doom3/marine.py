"""Rebind retail player surfaces to stock player landmarks, without shipping a skeleton."""
from dataclasses import replace

import numpy as np

from mounts.doom3.doom3 import hands, md5, read
from mounts.sdk.doom2016.model import skin
from mounts.sdk.doom2016.modfolder.authoring import engine_name
from mounts.sdk.doom2016.weapon import decls, view
from mounts.sdk.doom2016.weapon.player_skin import FP, TP, definition, props, stock_def
from mounts.sdk.doom2016.weapon.retarget import PlayerRig, basis
from mounts.sdk.doom2016.model.md6_codec import parse_mesh

BODY = "models/md5/characters/npcs/playermoves/mpplayer.md5mesh"
BASE = "meshes/skins/doom3_marine/"


def sources(mount):
    # The machinegun carries the complete two-sided arm2 mesh and individual
    # finger chains. The fists and pump shotgun use grouped fingers.
    arms = md5.read_mesh(mount.text(read.weapon(mount, "weapon_machinegun").view.mesh))
    arms = replace(arms, surfaces=[s for s in arms.surfaces if s.material in hands.ARM_MATERIALS])
    body = md5.read_mesh(mount.text(BODY))
    skins = dict(read.blocks(read.uncomment(mount.text("skins/skins_characters_player.skin")), "skin"))
    words = skins["skins/characters/player/marine_mp"].split()
    remap = dict(zip(words[::2], words[1::2], strict=True))
    visible = [s for s in body.surfaces if remap.get(s.material) != "textures/common/nodraw"]
    if {s.material for s in visible} != {"models/characters/sarge2/helmet", "models/characters/male_npc/marine/marine"}:
        raise ValueError("Expected the base multiplayer Marine's armor and helmet")
    return {"fp_hands": arms, "tp_body": replace(body, surfaces=visible)}


class _Fit:
    """Map local MD5 weight points to the target bind pose before reducing influences."""

    def __init__(self, model, player):
        self.model = model
        self.player = player
        self.src = {n.lower(): i for i, n in enumerate(model.joints)}
        self.p = model.positions * md5.SCALE
        self.t = player.positions
        self.joints = np.full(len(self.p), -1, dtype=int)
        self.linear = np.zeros((len(self.p), 3, 3))
        self.source_r = np.array([md5.quat_matrix(q) for q in model.rotations])

    def bind(self, source, target, alignment, *, pivot=None):
        i = self.src[source] if isinstance(source, str) else source
        j = self.player.index[target] if isinstance(target, str) else target
        self.joints[i] = j
        self.linear[i] = alignment @ self.source_r[i]
        if pivot is not None:
            self.offsets[i] = pivot - self.t[j]

    def segment(self, a, b, c, d, source_plane, target_plane):
        x = self.p[b] - self.p[a]
        y = self.t[d] - self.t[c]
        scale = np.linalg.norm(y) / np.linalg.norm(x)
        # Match both ends exactly, retaining the thickness of the source limb.
        return basis(y, target_plane) @ np.diag((scale, 1, 1)) @ basis(x, source_plane).T

    def arm(self, side, upper, elbow, wrist):
        target = self.player.arms[side]
        a, b, c = target.upper, target.elbow, target.wrist
        planes = [np.cross(points[j] - points[i], points[k] - points[j])
                  for points, i, j, k in ((self.p, upper, elbow, wrist), (self.t, a, b, c))]
        self.bind(upper, a, self.segment(upper, elbow, a, b, *planes))
        self.bind(elbow, b, self.segment(elbow, wrist, b, c, *planes))
        return target

    def first_person(self):
        for side, arm in hands.arm_chains(self.model).items():
            dst = self.arm(side, arm.upper, arm.elbow, arm.wrist)
            src_basis = arm.frames(self.model.positions)
            dst_basis = dst.frames(self.t)
            for i, j, frame in zip(arm.joints, dst.joints, dst_basis @ src_basis.transpose(0, 2, 1), strict=True):
                self.bind(i, j, frame)
            # The MD5 wrist is a forearm twist joint about halfway down the
            # shaft. The actual palm pivots on hand. Fit to a native roll.
            roll = self.src[side[0] + "wrist"]
            target = self.player.index[side + "forearmroll2"]
            self.bind(roll, target, self.segment(roll, arm.wrist, target, dst.wrist,
                                                 src_basis[0, :, 1], dst_basis[0, :, 1]))

    def third_person(self):
        # MP player mesh coordinates face across the shoulder line. Infer
        # forward from the ankles and toes, and up from the hips and neck.
        def vec(a, b):
            return self.p[self.src[b]] - self.p[self.src[a]]
        up = vec("hips", "loneck")
        left = vec("rupleg", "lupleg")
        forward = np.cross(left, up)
        if forward @ vec("lankle_r", "ltoe_r") <= 0:
            raise ValueError("Marine toes disagree with the measured body axes")
        body = basis(forward, left).T
        idx = self.player.index
        for source, target in (("body", "hips"), ("hips", "hips"), ("waist", "spine"),
                               ("chest", "spine2"), ("loneck", "neck"), ("head", "head")):
            self.bind(source, target, body)
        shoulder_center = (self.t[idx["leftshoulder_body"]] + self.t[idx["rightshoulder_body"]]) / 2
        delta = (vec("lshldr", "shoulders") + vec("rshldr", "shoulders")) / 2
        self.bind("shoulders", "spine2", body, pivot=shoulder_center + body @ delta)
        # Secondary muscle pivots should move with their trunk segment
        # without collapsing the rib cage onto the spine.
        for driver, child in (("waist", "belly"), ("chest", "lrib"), ("chest", "rrib")):
            j = self.joints[self.src[driver]]
            self.bind(child, j, body, pivot=self.t[j] + body @ vec(driver, child))
        for side in ("left", "right"):
            prefix = side[0]
            def source(n):
                return self.src[prefix + n]
            def target(n):
                return idx[side + n]
            leg = [source(n) for n in ("upleg", "loleg", "ankle_r")]
            dst = [target(n) for n in ("upleg", "leg", "foot")]
            for i in (0, 1):
                self.bind(leg[i], dst[i], self.segment(*leg[i:i+2], *dst[i:i+2], left, (0, 1, 0)))
            self.bind(leg[2], dst[2], body)
            self.bind(source("ball_r"), target("toebase"), body)
            self.bind(source("toe_r"), target("toebase"), body,
                      pivot=self.t[target("toebase")] + body @ vec(prefix + "ball_r", prefix + "toe_r"))
            self.bind(source("shldr"), target("shoulder_body"), body)
            self.bind(source("uparm_orbit"), target("arm_body"), body)
            arm = self.arm(side, source("uparm"), source("loarm"), source("hand"))
            # The MP glove has a separate index and thumb. The remaining
            # three move as one, centered on the ring finger.
            f = self.p[source("fings1")]
            x = self.p[source("index1")]
            frame = basis(.5 * (x + f) - self.p[source("hand")], x - f)
            palm = arm.frames(self.t)[0] @ frame.T
            for name in ("hand", "hand1"):
                self.bind(source(name), arm.wrist, palm)
            for digit, k in (("thumb", 0), ("index", 1), ("fings", 3)):
                chain = [source(digit + str(n)) for n in (1, 2, 3)]
                other = arm.fingers[k]
                for i in (0, 1):
                    align = self.segment(*chain[i:i+2], *other[i:i+2], frame[:, 1], palm @ frame[:, 1])
                    self.bind(chain[i], other[i], align)
                self.bind(chain[2], other[2], align)

    def draws(self, first):
        self.offsets = np.zeros_like(self.p)
        if first:
            self.first_person()
        else:
            self.third_person()
        draws = []
        for surface in self.model.surfaces:
            ids = surface.joints
            targets = self.joints[ids]
            if np.any(targets < 0):
                raise ValueError(f"Unmapped joint in {surface.material}")
            points = ((self.linear[ids] @ surface.offsets[..., None])[..., 0] * md5.SCALE
                      + self.t[targets] + self.offsets[ids])
            xyz = (points * surface.weights[..., None]).sum(axis=1)
            if not first and surface.material.endswith("/marine"):
                # Sit the soles on the ground. Taper the small correction
                # out by ankle height so it cannot move the torso or hands.
                ankle = self.t[self.player.index["leftfoot"], 2]
                z = xyz[:, 2]
                z -= z.min() * np.clip((ankle - z) / (ankle - z.min()), 0, 1)
            src, indices, n, tangent, sign = md5._basis(xyz, surface.uvs, surface.indices)
            name = "armsMesh" if first else surface.material.rsplit("/", 1)[-1]
            draws.append(md5._Draw(name, surface.material, xyz[src], surface.uvs[src], indices, n, tangent,
                                   sign, targets[src], surface.weights[src]))
        return draws


def write(stock, folder, salt, models, refs):
    report = {}
    for stem, model in models.items():
        first = stem == "fp_hands"
        parent = FP if first else TP
        mesh = stock_def(stock, parent).find("init").find("mesh").name
        skeleton = view.STOCK_HANDS if first else parse_mesh(stock.read(mesh)).skeleton_name.decode()
        player = PlayerRig(stock.read(skeleton))
        draws = _Fit(model, player).draws(first)
        bindings = {s: engine_name(salt, refs[s]) for s in model.materials}
        raw = skin.build_mesh(draws, player.parents, player.inverse, bindings, skeleton, unit_scale=1)
        path = BASE + stem
        view.write(folder, path + ".bmd6model", raw)
        view.write(folder, path + ".md6.decl", definition(stock, parent, path + ".md6"))
        report[stem] = dict(skeleton=skeleton, materials=model.materials,
                            reductions=skin.reduced_skin_vertices(draws))
    decls.write(folder, "entities/skins/doom3_marine/tp_body",
                decls.decl("player_tp_body_mp", {"renderModelInfo": {"model": BASE + "tp_body.md6"}}))
    return report
