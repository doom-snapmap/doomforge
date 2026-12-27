"""DOOM Eternal destructibles (``discreteanimation2``) read for the 2016 port.

An Eternal destructible decl (``destructible/<demon>/<x>``) names a
``discreteAnimation`` model, per-piece attributes (impact table, motion) and
activation presets (spherical / angel-wings impulses with force ranges and a
linear and angular push).  The gore wound that spawns it names an
``fxTagName``: an md6Def tag (``tag "<name>" { trans, rot, parent }``); the
pieces are authored in that tag's frame, in metres.

The discreteanimation2 body (little-endian; read from the 24 demon models,
every one parsed to its end)::

    u32 numPieces; per piece: idStr name; u32 1; i32 parent (-1); u32 kind;
        u32 collisionBlock; u32 0; u32 0; u32 numCollisionVerts; u32 numCollisionIndices
    numPieces x f32[4] bounding sphere (centre xyz, radius; metres)
    u32 numMaterials; idStr material ...
    u32 numBlocks (one or more render blocks per piece, then collision); per block:
        u32 0; u32 material; i32 -2; u32 numVerts; u32 numIndices; u32 format
        (0x2003c render: geometry in the streamed blob; 0x20020 collision:
        numVerts x 12 bytes (u16 x, y, z position, 6 bytes not used here) and
        numIndices x u16 inline);
        f32 bounds[6], posOffset[3], posScale, uvOffset[2], uvScale, f32 x3
    u32 numDraws; i32 -1; per draw (u32 material, u32 renderBlock, i32 -1)
    u32 numStreams; numStreams x 48 bytes stream data; numStreams x 16 layout

The streamed blob (Oodle, the model's stream id) holds the render blocks in
order: positions (u16 x4), packed normal and tangent (u8 x8), uv (u16 x2),
the piece index (u8 x4), then u16 indices; position = posOffset +
u16/65535 * posScale, uv = uvOffset + u16/65535 * uvScale (the md6 LOD
convention, ``tools/re/eternal_md6``).
"""

from __future__ import annotations

import dataclasses
import re
import struct

import numpy as np

from mounts.sdk.core.decl.decltext import Node, num, parse, unquote

from mounts.doom_eternal.eternal.read.gore import items
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model.fragments import Piece, quat_matrix


class DestructibleError(ValueError):
    pass




def _s(d: bytes, o: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<I", d, o)
    return d[o + 4:o + 4 + n].decode("latin-1"), o + 4 + n


def parse_da2(body: bytes, blob: bytes) -> list[Piece]:
    """Read v9 draw rows by their vertex joint.

    A severed body can split a single joint's mesh across two draws with
    independent quantization and local indices. Keep one hull and impulse.
    """
    o = 0
    (np_,) = struct.unpack_from("<I", body, o)
    o += 4
    heads = []
    for _ in range(np_):
        name, o = _s(body, o)
        f = struct.unpack_from("<IiIIIIII", body, o)
        o += 32
        heads.append((name, f))
    spheres = []
    for _ in range(np_):
        spheres.append(struct.unpack_from("<4f", body, o))
        o += 16
    (nm,) = struct.unpack_from("<I", body, o)
    o += 4
    mats = []
    for _ in range(nm):
        m, o = _s(body, o)
        mats.append(m)
    (nb,) = struct.unpack_from("<I", body, o)
    o += 4
    blocks = []
    for i in range(nb):
        zero, mat, m2, nv, ni, fmt_ = struct.unpack_from("<IIiIII", body, o)
        if m2 != -2 or zero != 0:
            raise DestructibleError(f"block {i} header at {o}")
        o += 24
        payload = None
        if fmt_ == 0x20020:
            payload = (o, nv, ni)
            o += nv * 12 + ni * 2
        elif fmt_ != 0x2003C:
            raise DestructibleError(f"block {i} format {fmt_:#x}")
        meta = struct.unpack_from("<16f", body, o)
        o += 64
        blocks.append({"mat": mat, "nv": nv, "ni": ni, "fmt": fmt_, "payload": payload, "meta": meta})
    (n2,) = struct.unpack_from("<I", body, o)
    o += 4
    if struct.unpack_from("<i", body, o)[0] != -1:
        raise DestructibleError("piece table lead")
    o += 4
    table = []
    for _ in range(n2):
        mat, blk, end = struct.unpack_from("<IIi", body, o)
        if end != -1:
            raise DestructibleError("piece table row")
        table.append((mat, blk))
        o += 12
    (ns,) = struct.unpack_from("<I", body, o)
    if o + 4 + ns * 64 != len(body):
        raise DestructibleError(f"{len(body) - o} tail bytes for {ns} streams")
    sd = struct.unpack_from("<HHII9I", body, o + 4)
    noff, uvoff, coff, foff = sd[9], sd[10], sd[11], sd[12]
    render = [i for i, b in enumerate(blocks) if b["fmt"] == 0x2003C]
    # Draws can be batched by material. The stream still packs the vertices
    # and local indices in block order (verified against vertex joint runs).
    # Keep the material from the draw, since the block header can carry 0.
    table.sort(key=lambda row: row[1])
    if [blk for _, blk in table] != render:
        raise DestructibleError("draw table must name each render block exactly once")
    pieces = {}
    vb = fb = 0
    for mat, blk in table:
        b = blocks[blk]
        if not b["nv"] or mat >= len(mats) or coff + 4 * (vb + b["nv"]) > len(blob):
            raise DestructibleError(f"invalid render block {blk}")
        k = blob[coff + 4 * vb]
        if k >= np_:
            raise DestructibleError(f"block {blk} joint {k} out of range")
        name, f = heads[k]
        m = b["meta"]
        voff, vs, uvo, uvs = m[6:9], m[9], m[10:12], m[12]
        verts = []
        for i in range(b["nv"]):
            x, y, z, _w = struct.unpack_from("<4H", blob, 8 * (vb + i))
            pos = (voff[0] + x / 65535.0 * vs, voff[1] + y / 65535.0 * vs, voff[2] + z / 65535.0 * vs)
            pk = blob[noff + 8 * (vb + i):noff + 8 * (vb + i) + 8]
            u, v = struct.unpack_from("<2H", blob, uvoff + 4 * (vb + i))
            uv = (uvo[0] + u / 65535.0 * uvs, uvo[1] + v / 65535.0 * uvs)
            joint = blob[coff + 4 * (vb + i)]
            if joint != k:
                raise DestructibleError(f"piece {name} vertex joint {joint}")
            verts.append((pos, uv, tuple(c / 127.5 - 1.0 for c in pk[0:3]),
                           tuple(c / 127.5 - 1.0 for c in pk[4:7]), pk[7] & 0x80))
        idx = list(struct.unpack_from("<%dH" % b["ni"], blob, foff + 2 * fb))
        if idx and max(idx) >= b["nv"]:
            raise DestructibleError(f"piece {name} index out of range")
        vb += b["nv"]
        fb += b["ni"]
        if k in pieces:
            piece = pieces[k]
            if piece.material != mats[mat]:
                raise DestructibleError(f"piece {name} has multiple render materials")
            base = len(piece.verts)
            piece.indices.extend(base + i for i in idx)
            piece.verts.extend(verts)
            continue
        coll = np.zeros((0, 3))
        cb = blocks[f[3]] if f[3] < len(blocks) else None
        if cb is not None and cb["payload"] is not None:
            po, cnv, _cni = cb["payload"]
            cm = cb["meta"]
            cvo, cvs = cm[6:9], cm[9]
            coll = np.array([[cvo[a] + struct.unpack_from("<3H", body, po + 12 * i)[a] / 65535.0 * cvs
                              for a in range(3)] for i in range(cnv)])
        pieces[k] = Piece(name, k, mats[mat], spheres[k], verts, idx, coll)
    if len(pieces) != np_:
        raise DestructibleError(f"rendered {len(pieces)} of {np_} pieces")
    return [pieces[k] for k in range(np_)]


# ------------------------------------------------------------------ frames


def skeleton_bind(body: bytes) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """joint -> (R, t) of the Eternal md6skl inverse bind (x_joint = R x_model + t, metres)."""
    (size,) = struct.unpack_from("<I", body, 0)
    blob, tail = body[4:4 + size], body[4 + size:]
    fields = struct.unpack_from("<10H", blob, 0)
    nj, nc, inverse_base = fields[1], fields[2], fields[5]
    pj, pc = (nj + 7) & ~7, (nc + 7) & ~7
    names, off = [], 0
    for _ in range(pj + pc):
        (n,) = struct.unpack_from("<I", tail, off)
        names.append(tail[off + 4:off + 4 + n].decode("ascii"))
        off += 4 + n
    out = {}
    for j in range(nj):
        m = np.array(struct.unpack_from("<12f", blob, inverse_base + j * 48)).reshape(3, 4)
        out[names[j].lower()] = (m[:, :3], m[:, 3])
    return out


def md6def_tags(text: str) -> dict[str, dict]:
    tags = {}
    for m in re.finditer(r'tag\s+"([^"]+)"\s*\{\s*trans\s*\(([^)]*)\)\s*rot\s*\(([^)]*)\)\s*parent\s+"([^"]+)"', text):
        tags[m.group(1).lower()] = {"name": m.group(1), "trans": tuple(map(float, m.group(2).split())),
                                    "rot": tuple(map(float, m.group(3).split())), "parent": m.group(4)}
    return tags


def tag_frame(tag: dict, bind: dict) -> tuple[np.ndarray, np.ndarray]:
    """Model-space bind frame of a tag: (A, o) with x_model = A p_tag + o (metres)."""
    R, t = bind[tag["parent"].lower()]
    Rm = R.T                       # joint axes in model space
    jo = -R.T @ t                  # joint origin in model space
    q = quat_matrix(tag["rot"])
    return Rm @ q, jo + Rm @ np.array(tag["trans"])


# ------------------------------------------------------------------ the decl
@dataclasses.dataclass
class PieceMotion:
    preset: str
    min_force: float
    max_force: float
    linear_dir: tuple
    linear_speed: float
    angular_speed: float
    impact_table: str | None
    # the preset's own data (idDestructiblePresetData_t): angelWingsData.limitAngles, changeDirRandomly,
    # inheritParentTransform; sphereData.restrictBottomAngle; coneData's two angles
    wings_pitch: float = 0.0
    wings_yaw: float = 0.0
    random_dir: bool = False
    owner_frame: bool = False
    bottom: float = 0.0
    cone: tuple = (0.0, 0.0)


def decl_motion(decl: Node, base: list[Node]) -> tuple[str, dict[str, PieceMotion], dict]:
    """(discreteAnimation, piece name -> motion, globals) with inheritance
    (``base`` = the parents, nearest first)."""
    chain = [decl] + base

    def get(*path):
        for n in chain:
            v = n.scalar("edit", *path) if n.find("edit") is not None else None
            if v is not None:
                return v
        return None

    def truth(v) -> bool:
        return str(unquote(v) if v is not None else "").strip().lower() in ("true", "1")

    model = unquote(get("discreteAnimation"))
    g = {"preset": unquote(get("globalPresetData", "preset")) or "IMPULSE_ANGEL_WINGS",
         "min": num(get("globalPresetData", "minForce")) or 0.0, "max": num(get("globalPresetData", "maxForce")) or 0.0,
         "lx": num(get("globalForce", "linearDirection", "x")) or 0.0,
         "ly": num(get("globalForce", "linearDirection", "y")) or 0.0,
         "lz": num(get("globalForce", "linearDirection", "z")) or 0.0, "lspeed": num(get("globalForce", "linearSpeed")) or 0.0,
         "aspeed": num(get("globalForce", "angularSpeed")) or 0.0,
         "wpitch": num(get("globalPresetData", "angelWingsData", "limitAngles", "pitch")) or 0.0,
         "wyaw": num(get("globalPresetData", "angelWingsData", "limitAngles", "yaw")) or 0.0,
         "random": truth(get("globalPresetData", "angelWingsData", "changeDirRandomly")),
         "owner": truth(get("globalPresetData", "angelWingsData", "inheritParentTransform")),
         "bottom": num(get("globalPresetData", "sphereData", "restrictBottomAngle")) or 0.0,
         "cone": (num(get("globalPresetData", "coneData", "limitAngles", "pitch")) or 0.0,
                  num(get("globalPresetData", "coneData", "limitAngles", "yaw")) or 0.0),
         "impact": unquote(get("globalAttribs", "impactTable")), "fx": unquote(get("fxDecl")),
         "removal_ms": num(get("removalTime")) or 2000.0, "flags": unquote(get("flags")) or ""}
    out = {}
    e = decl.find("edit")
    for it in items(e.find("pieces")) if e is not None else []:
        name = unquote(it.scalar("name"))
        ai = it.find("activateInfo")
        pd = ai.find("presetData") if ai is not None else None
        fo = ai.find("force") if ai is not None else None
        sv = lambda n, *p: num(n.scalar(*p)) if n is not None and n.scalar(*p) is not None else None
        # A piece the decl lists is activated by ITS OWN presetData and force (FUN_140AEEB50 takes them from the
        # piece's entry, FUN_140AF00D0), never the global ones: a value the entry leaves out keeps the struct's
        # default, read here as zero / false (the constructor's defaults were not read).
        own = lambda n, path: sv(n, *path) if sv(n, *path) is not None else 0.0
        out[name] = PieceMotion(
            unquote(pd.scalar("preset")) if pd is not None and pd.scalar("preset") else "IMPULSE_CUSTOM",
            own(pd, ("minForce",)),
            own(pd, ("maxForce",)),
            (own(fo, ("linearDirection", "x")), own(fo, ("linearDirection", "y")), own(fo, ("linearDirection", "z"))),
            own(fo, ("linearSpeed",)),
            own(fo, ("angularSpeed",)),
            unquote(it.scalar("attributes", "impactTable")) or g["impact"],
            wings_pitch=own(pd, ("angelWingsData", "limitAngles", "pitch")),
            wings_yaw=own(pd, ("angelWingsData", "limitAngles", "yaw")),
            random_dir=pd is not None and truth(pd.scalar("angelWingsData", "changeDirRandomly")),
            owner_frame=pd is not None and truth(pd.scalar("angelWingsData", "inheritParentTransform")),
            bottom=own(pd, ("sphereData", "restrictBottomAngle")),
            cone=(own(pd, ("coneData", "limitAngles", "pitch")), own(pd, ("coneData", "limitAngles", "yaw"))))
    return model, out, g


#: DOOM Eternal's impulsePreset_t, in the order the executable's enum strings list it (IMPULSE_CUSTOM .. THRU_SQUARE)
#: and its activation switches on (FUN_140AEF540: 1 random, 2 cone, 3 spherical, 4 angel wings, 5 thru square)
PRESETS = {"IMPULSE_CUSTOM": 0, "IMPULSE_RANDOM": 1, "IMPULSE_CONE": 2, "IMPULSE_SPHERICAL": 3,
           "IMPULSE_ANGEL_WINGS": 4, "IMPULSE_THRU_SQUARE": 5}
#: DOOM Eternal cvar defaults the activation reads (their registration strings in DOOMEternalx64vk.25216728):
#: Destructible_MaxLinearVelocity "30.0f" ("units of m/s"), Destructible_MaxAngularVelocity "31.42f" (radians/s),
#: g_gravity "20.3073" ("control the force of gravity on physics objects", m/s/s)
ETERNAL_MAX_LINEAR_MPS = 30.0
ETERNAL_MAX_ANGULAR = 31.42
ETERNAL_GRAVITY_MPS2 = 20.3073


def destructible_spec(pieces_order: list[str], motions: dict, glob: dict) -> dict:
    """What the product's destructible(def, spec) takes for one 2016 breakable (its pieces in the breakable's order),
    from the Eternal decl read by :func:`decl_motion`: the preset at a speed drawn from [minForce, maxForce] (m/s ->
    units/s, the same pair as rad/s for the spin), the force (linearDirection in the owner's axes, linearSpeed ->
    units/s, angularSpeed rad/s), and DESTRUCT_FLAG_IGNORE_EXTERNAL_FORCE. A piece the decl's pieces list does not
    name takes the global preset and force (FUN_140AEEB50)."""
    def row(m: PieceMotion | None) -> dict:
        if m is None:
            m = PieceMotion(glob["preset"], glob["min"], glob["max"], (glob["lx"], glob["ly"], glob["lz"]),
                            glob["lspeed"], glob["aspeed"], glob["impact"], wings_pitch=glob["wpitch"],
                            wings_yaw=glob["wyaw"], random_dir=glob["random"], owner_frame=glob["owner"],
                            bottom=glob["bottom"], cone=glob["cone"])
        preset = PRESETS.get(m.preset, 0)
        out = {"preset": preset, "min": round(m.min_force * UNITS_PER_METRE, 3),
               "max": round(m.max_force * UNITS_PER_METRE, 3), "spin_min": m.min_force, "spin_max": m.max_force,
               "dir": [m.linear_dir[0], m.linear_dir[1], m.linear_dir[2]],
               "speed": round(m.linear_speed * UNITS_PER_METRE, 3), "spin": m.angular_speed}
        if preset == PRESETS["IMPULSE_ANGEL_WINGS"]:
            out.update(pitch=m.wings_pitch, yaw=m.wings_yaw, random=m.random_dir, owner=m.owner_frame)
        elif preset == PRESETS["IMPULSE_CONE"]:
            out.update(pitch=m.cone[0], yaw=m.cone[1])
        elif preset == PRESETS["IMPULSE_SPHERICAL"]:
            out["bottom"] = m.bottom
        return out

    return {"ignore_external": "DESTRUCT_FLAG_IGNORE_EXTERNAL_FORCE" in (glob.get("flags") or ""),
            "max_speed": round(ETERNAL_MAX_LINEAR_MPS * UNITS_PER_METRE, 3), "max_spin": ETERNAL_MAX_ANGULAR,
            "pieces": [row(motions.get(n)) for n in pieces_order]}


__all__ = ["Piece", "PieceMotion", "parse_da2", "skeleton_bind", "md6def_tags", "tag_frame", "quat_matrix",
           "decl_motion", "destructible_spec", "PRESETS", "DestructibleError"]
