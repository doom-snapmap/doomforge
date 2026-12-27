"""RoE has the actor, skin and animation set but omits the exported body.

Fit the shipped Erebus growth to the declared animation parent. Preserve the
LWO's split UV corners. This decoder is deliberately limited to the single
triangulated, single-layer scenery asset used here.
"""
import struct

import numpy as np

from mounts.sdk.doom2016.model.fragments import quat_matrix
from .md5_read import Surface

GROWTH = "models/mapobjects/e6_hellgrowth/e6_hellgrowth4_lo.lwo"


def attach(mesh, data):
    if data[:4] != b"FORM" or data[8:12] != b"LWO2":
        raise ValueError("Expected LWO2 growth")
    chunks = {}
    i = 12
    while i < len(data):
        name, length = struct.unpack_from(">4sI", data, i)
        i += 8
        if i + length > len(data):
            raise ValueError("Truncated growth")
        chunks[name] = data[i:i+length]
        i += length + (length % 2)
    points = np.frombuffer(chunks[b"PNTS"], ">f4").reshape(-1, 3)
    faces = np.frombuffer(chunks[b"POLS"], ">u2", offset=4).reshape(-1, 4)
    if chunks[b"POLS"][:4] != b"FACE" or not np.all(faces[:, 0] == 3):
        raise ValueError("Expected triangulated growth")
    uv = dict()
    seams = dict()
    for name in (b"VMAP", b"VMAD"):
        block = chunks[name]
        if not block.startswith(b"TXUV\x00\x02goop\x00\x00"):
            raise ValueError("Expected goop UV set")
        if name == b"VMAP":
            uv = {v: (s, 1-t) for v, s, t in struct.iter_unpack(">Hff", block[12:])}
        else:
            seams = {(v, f): (s, 1-t) for v, f, s, t in struct.iter_unpack(">HHff", block[12:])}
    vertices, indices = {}, []
    for f, face in enumerate(faces):
        row = []
        for v in face[1:]:
            row.append(vertices.setdefault((v, seams.get((v, f), uv[v])), len(vertices)))
        indices.append(row)
    # Long axis up, raised surface facing out of the back of the chest.
    xyz = points[[v for v, _ in vertices]][:, [1, 0, 2]] * [-.058, .064, .068]
    joint = mesh.joints.index("Chest")
    offsets = (xyz + [-2, 0, 1]) @ quat_matrix(mesh.rotations[joint])
    shader = chunks[b"TAGS"].rstrip(b"\0").decode("ascii")
    mesh.surfaces = [s for s in mesh.surfaces if s.material.endswith("/bernie")]
    mesh.surfaces.append(Surface(shader, np.array([st for _, st in vertices]), np.array(indices),
                                 np.full((len(vertices), 1), joint), np.ones((len(vertices), 1)),
                                 offsets[:, None, :]))
    return mesh
