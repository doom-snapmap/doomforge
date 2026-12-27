"""Read a T4 XMODEL_EXPORT v6 LOD, including face-corner UVs and skin."""
from dataclasses import dataclass
import re

import numpy as np


@dataclass(frozen=True)
class Surface:
    name: str
    material: str
    vertices: tuple   # (source position index, normal xyz, UV, RGBA8)
    triangles: np.ndarray


@dataclass(frozen=True)
class XModel:
    names: tuple
    parents: tuple
    bind: np.ndarray  # model-space transforms, column vectors
    positions: np.ndarray
    weights: tuple
    surfaces: tuple


class _Lines:
    def __init__(self, text):
        self.rows = (line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("//"))

    def take(self, kind):
        row = next(self.rows, "")
        key, _, data = row.partition(" ")
        if key != kind:
            raise ValueError(f"expected {kind}, got {row[:90]!r}")
        return data

    def xyz(self, kind):
        values = tuple(map(float, self.take(kind).replace(",", " ").split()))
        if len(values) != 3 or not np.isfinite(values).all():
            raise ValueError(f"invalid XModel {kind}")
        return values


def _named(row):
    match = re.fullmatch(r'(-?\d+) "([^"]+)"', row)
    if not match:
        raise ValueError(f"invalid XModel name row {row!r}")
    return int(match[1]), match[2]


def read_xmodel(text: str) -> XModel:
    rows = _Lines(text)
    rows.take("MODEL")
    if rows.take("VERSION") != "6":
        raise ValueError("expected XMODEL_EXPORT version 6")
    count = int(rows.take("NUMBONES"))
    names, parents = [], []
    for i in range(count):
        index, label = rows.take("BONE").split(" ", 1)
        # Rigid world props can have one anonymous root in OAT's v6 export.
        parent, name = (-1, "") if count == 1 and label == '-1 ""' else _named(label)
        if int(index) != i or not -1 <= parent < i or name in names:
            raise ValueError("invalid XModel joint hierarchy")
        names.append(name)
        parents.append(parent)
    bind = np.tile(np.eye(4), (count, 1, 1))
    for i in range(count):
        if int(rows.take("BONE")) != i:
            raise ValueError("out-of-order XModel bind pose")
        bind[i, :3, 3] = rows.xyz("OFFSET")
        scale = rows.xyz("SCALE")
        bind[i, :3, :3] = np.array([rows.xyz(axis) for axis in "XYZ"]).T * scale

    positions, weights = [], []
    for i in range(int(rows.take("NUMVERTS"))):
        if int(rows.take("VERT")) != i:
            raise ValueError("out-of-order XModel vertex")
        positions.append(rows.xyz("OFFSET"))
        influences = []
        for _ in range(int(rows.take("BONES"))):
            joint, weight = rows.take("BONE").split()
            if not 0 <= int(joint) < count or not 0 <= float(weight) <= 1:
                raise ValueError("invalid XModel vertex influence")
            influences.append((int(joint), float(weight)))
        if not influences and count == 1:
            influences = [(0, 1.)]
        if abs(sum(weight for _, weight in influences) - 1) > 1e-4:
            raise ValueError("XModel skin weights do not sum to one")
        weights.append(tuple(influences))

    faces = {}
    for _ in range(int(rows.take("NUMFACES"))):
        obj, mat, _, _ = map(int, rows.take("TRI").split())
        corners, indices = faces.setdefault((obj, mat), ({}, []))
        for _ in range(3):
            v = int(rows.take("VERT"))
            if not 0 <= v < len(positions):
                raise ValueError("XModel face references missing vertex")
            normal = rows.xyz("NORMAL")
            rgba = tuple(map(float, rows.take("COLOR").split()))
            if len(rgba) != 4 or not all(0 <= c <= 1 for c in rgba):
                raise ValueError("invalid XModel vertex color")
            uv_count, u, w = rows.take("UV").split()
            uv = (float(u), float(w))
            if uv_count != "1" or not np.isfinite(uv).all():
                raise ValueError("expected a finite XModel UV pair")
            corner = (v, normal, uv, bytes(round(c * 255) for c in rgba))
            indices.append(corners.setdefault(corner, len(corners)))
    objects = dict(_named(rows.take("OBJECT")) for _ in range(int(rows.take("NUMOBJECTS"))))
    material_count = int(rows.take("NUMMATERIALS"))
    # The rest of the file is a list of materials with their Phong preview properties.
    materials = {}
    for row in rows.rows:
        if row.startswith("MATERIAL "):
            m = re.match(r'^MATERIAL (\d+) "([^"]+)" ', row)
            if not m:
                raise ValueError("invalid XModel material row")
            materials[int(m[1])] = m[2]
    if len(materials) != material_count:
        raise ValueError("missing XModel materials")
    surfaces = tuple(Surface(objects[obj], materials[mat], tuple(verts), np.array(indices).reshape(-1, 3))
                     for (obj, mat), (verts, indices) in faces.items())
    return XModel(tuple(names), tuple(parents), bind, np.asarray(positions), tuple(weights), surfaces)
