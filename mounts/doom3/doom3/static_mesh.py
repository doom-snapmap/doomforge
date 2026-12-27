"""Read authored id Tech 4 static pickups, keeping independent UV corners.

ASE vertices are already in world space. Model_ase.cpp reverses the last
two corners and flips V. LWO2 exchanges Y and Z (Model.cpp), keeping face
order. Both feed the same tangent and bmodel writer as MD5 pickups.
"""
from dataclasses import dataclass
import re
import struct

import numpy as np

from . import md5
from .read import key


@dataclass
class Surface:
    material: str
    positions: np.ndarray
    uvs: np.ndarray
    indices: np.ndarray

    def draw(self):
        src, idx, n, t, sign = md5._basis(self.positions, self.uvs, self.indices)
        return md5._Draw("pickup", self.material, self.positions[src], self.uvs[src],
                         idx, n, t, sign, None, None)


def _surface(material, points, corners):
    # A discontinuous map can split one position into many texture vertices.
    unique = {}
    faces = []
    for tri in corners:
        faces.append([unique.setdefault((i, u, 1-v), len(unique)) for i, (u, v) in tri])
    if not faces:
        raise ValueError("Static mesh has no triangles")
    pos = np.array([points[i] for i, _, _ in unique], dtype=float)
    uv = np.array([(u, v) for _, u, v in unique], dtype=float)
    if not np.isfinite(pos).all() or not np.isfinite(uv).all():
        raise ValueError("Invalid static mesh coordinates")
    return Surface(material, pos, uv, np.array(faces))


def ase(text):
    """3ds Max single-material GEOMOBJECTs with separate texture faces."""
    materials = {}
    for part in re.split(r"\*MATERIAL\s+(?=\d+\s*\{)", text)[1:]:
        bitmap = re.search(r'\*BITMAP\s+"([^"]+)"', part)
        if bitmap:
            path = key(bitmap[1])
            path = re.sub(r"^.*?/(?=(?:models|textures)/)", "", path)
            materials[int(part.split()[0])] = path.removesuffix(".tga")
    result = []
    for obj in text.split("*GEOMOBJECT")[1:]:
        def integer(name):
            match = re.search(r"\*" + name + r"\s+(\d+)", obj)
            if not match:
                raise ValueError("ASE missing " + name)
            return int(match[1])

        def table(name, pattern, convert):
            rows = re.findall(r"\*MESH_" + name + r"\s+(\d+)" + pattern, obj)
            data = {int(i): tuple(map(convert, row)) for i, *row in rows}
            if len(rows) != len(data) or set(data) != set(range(len(rows))):
                raise ValueError("Invalid ASE " + name + " indices")
            return data

        triple = r"\s+(\S+)\s+(\S+)\s+(\S+)"
        points = table("VERTEX", triple, float)
        uv = table("TVERT", r"\s+(\S+)\s+(\S+)", float)
        faces = table("FACE", r":\s+A:\s*(\d+)\s+B:\s*(\d+)\s+C:\s*(\d+)", int)
        texture = table("TFACE", triple, int)
        if (len(points), len(uv), len(faces), len(texture)) != (
                integer("MESH_NUMVERTEX"), integer("MESH_NUMTVERTEX"),
                integer("MESH_NUMFACES"), integer("MESH_NUMTVFACES")) or faces.keys() != texture.keys():
            raise ValueError("ASE vertex or face count mismatch")
        try:
            result.append(_surface(materials[integer("MATERIAL_REF")], points,
                                   ([(face[i], uv[texture[j][i]]) for i in (0, 2, 1)]
                                    for j, face in faces.items())))
        except KeyError as exc:
            raise ValueError("Invalid ASE material or corner reference") from exc
    if not result:
        raise ValueError("ASE has no GEOMOBJECT")
    return result


def lwo(data):
    """Single-layer LWO2 polygon meshes with TXUV point and face maps."""
    if data[:4] != b"FORM" or data[8:12] != b"LWO2" or struct.unpack_from(">I", data, 4)[0]+8 != len(data):
        raise ValueError("Invalid LWO2 header")
    uv, seam, faces, labels = {}, {}, [], {}
    tags, points = [], None
    start = 12
    while start < len(data):
        kind, size = struct.unpack_from(">4sI", data, start)
        buf = data[start+8:start+8+size]
        if len(buf) != size:
            raise ValueError("Truncated LWO2 chunk")
        start += 8 + size + size % 2
        i = 0

        def take(fmt):
            nonlocal i
            values = struct.unpack_from(">" + fmt, buf, i)
            i += struct.calcsize(">" + fmt)
            return values

        def vx():
            return take("I")[0] & 0xffffff if buf[i] == 255 else take("H")[0]

        if kind == b"TAGS":
            while i < size:
                end = buf.index(0, i)
                tags.append(key(buf[i:end].decode("latin1")))
                i = (end+2) & ~1
        elif kind == b"PNTS":
            if points is not None:
                raise ValueError("Multiple LWO2 layers")
            points = np.frombuffer(buf, ">f4").reshape(-1, 3)[:, [0, 2, 1]]
        elif kind == b"POLS" and buf[:4] == b"FACE":
            i = 4
            while i < size:
                faces.append([vx() for _ in range(take("H")[0] & 1023)])
        elif kind == b"PTAG" and buf[:4] == b"SURF":
            i = 4
            while i < size:
                face = vx()
                labels[face] = take("H")[0]
        elif kind in (b"VMAP", b"VMAD") and buf[:6] == b"TXUV\x00\x02":
            i = (buf.index(0, 6)+2) & ~1
            while i < size:
                vertex = vx()
                if kind == b"VMAD":
                    face = vx()
                    seam[vertex, face] = take("ff")
                else:
                    uv[vertex] = take("ff")
    groups = {}
    for j, face in enumerate(faces):
        material = tags[labels[j]]
        if material.startswith("textures/common/"):
            continue
        for i in range(1, len(face)-1):
            groups.setdefault(material, []).append([
                # LWO permits unmapped corners on procedurally shaded faces.
                (v, seam.get((v, j), uv.get(v, (0., 0.)))) for v in (face[0], face[i], face[i+1])])
    if not groups:
        raise ValueError("No visible LWO2 faces")
    return [_surface(name, points, tris) for name, tris in groups.items()]


def pickup(mount, weapon):
    path = weapon.fields.get("model", "").lower()
    if "aim_track" in weapon.fields:
        if path.endswith(".ase"):
            return ase(mount.text(path))
        if path.endswith(".lwo"):
            return lwo(mount.read(path))
    return []
