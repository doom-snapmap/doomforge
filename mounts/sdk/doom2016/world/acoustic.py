"""R2 SND v11. The disk portal has its plane first, unlike the runtime record.

Read on 13954591. External entrances belong to the module declaration. Only
local acoustic cells share portal faces here. A zero-exit room still has air.
"""
from __future__ import annotations

import math
import struct

import numpy as np


def _shell(bounds):
    low, high = np.asarray(bounds, dtype=float).reshape(2, 3)
    if not np.isfinite(bounds).all() or (low >= high).any():
        raise ValueError("A sound shell needs nonempty finite bounds")
    for axis, unit in enumerate(np.eye(3)):
        yield (*unit, -low[axis]), 2 * axis + 2, 0
        yield (*-unit, high[axis]), 2 * axis + 3 if axis < 2 else -1, 0


def _unit(plane):
    length = math.hypot(*plane[:3])
    if length == 0 or len(plane) != 4 or not all(map(math.isfinite, plane)):
        raise ValueError(f"Invalid acoustic plane {plane}")
    return tuple(x / length for x in plane)


def encode(bounds, nodes, portals, slots) -> bytes:
    """Use node 1 as root, negative area leaves, zero void. No dummy inputs.

    Each (front, back, xyz ring) uses positive area IDs. The BSP witnesses
    determine the plane direction and the clockwise ordering of the ring.
    """
    if not 1 <= len(slots) <= 4095 or not 0 <= min(slots) <= max(slots) < 65535:
        raise ValueError("Invalid acoustic area or environment count")
    if not nodes:
        if len(slots) != 1:
            raise ValueError("A multi-area sound field requires a partition tree")
        nodes = tuple(_shell(bounds))
    if len(nodes) > 32767:
        raise ValueError("Too many signed SND nodes")
    planes, vertices, indices = [], [(0, 0, 0)], []
    faces, incidence = [(0,) * 8], [[] for _ in slots]
    area_faces, areas, tree = [], [(0,) * 4], [(0,) * 3]
    for plane, front, back in nodes:
        if not -len(slots) <= min(front, back) <= max(front, back) <= len(nodes):
            raise ValueError(f"Invalid child in SND node {len(tree)}")
        tree.append((len(planes), front, back))
        # Classify against the actual float32 split, before writing the face.
        planes.append(tuple(np.asarray(_unit(plane), np.float32)))

    visited = set()
    leaves = set()
    stack = [1]
    while stack:
        i = stack.pop()
        if i <= 0:
            leaves.add(-i)
        elif i in visited:
            raise ValueError(f"Repeated SND node {i}")
        else:
            visited.add(i)
            stack.extend(tree[i][1:])
    if len(visited) != len(nodes) or leaves - {0} != set(range(1, len(slots) + 1)):
        raise ValueError("Unreachable sound node or area")

    def classify(point):
        index = 1
        while index > 0:
            p, front, back = tree[index]
            x, y, z, d = planes[p]
            index = front if point @ (x, y, z) + d >= 0 else back
        return -index

    for front, back, points in portals:
        ring = np.asarray(points, np.float32).astype(np.float64)
        if ring.ndim != 2 or not 3 <= len(ring) <= 32 or ring.shape[1] != 3 or not np.isfinite(ring).all():
            raise ValueError(f"Invalid acoustic portal {len(faces)} ring")
        center = ring.mean(axis=0)
        normal = np.cross(ring[2] - ring[0], ring[1] - ring[0])
        if not np.linalg.norm(normal):
            raise ValueError(f"Degenerate acoustic portal {len(faces)}")
        normal /= np.linalg.norm(normal)
        sides = classify(center + normal * .1), classify(center - normal * .1)
        if sides == (back, front):
            normal, ring = -normal, ring[::-1]
        elif sides != (front, back):
            raise ValueError(f"Acoustic portal {len(faces)} expects {front}/{back}, observed {sides}")
        if front == back or min(front, back) <= 0:
            raise ValueError("An acoustic portal must join two distinct air cells")
        if len(vertices) + len(ring) > 65536 or len(faces) > 32768:
            raise ValueError("Acoustic portal data exceeds SND index ranges")
        incidence[front - 1].append(len(faces))
        incidence[back - 1].append(-len(faces))
        faces.append((len(planes), len(ring), len(indices), front, back, *center.clip(-32768, 32767).astype(int)))
        planes.append((*normal, -normal @ center))
        indices.extend((len(vertices) + i,) for i in range(len(ring)))
        vertices.extend(ring)
    for neighbors, slot in zip(incidence, slots, strict=True):
        if len(neighbors) > 128:
            raise ValueError("Acoustic area exceeds sound route degree")
        areas.append((len(neighbors), len(area_faces), 0, slot))
        area_faces.extend((face,) for face in neighbors)

    data = bytearray(b"SND\x0b")
    for fmt, rows in (("4f", planes), ("3f", vertices), ("i", indices),
                      ("HHHhh3h", faces), ("i", area_faces), ("4H", areas), ("Ihh", tree)):
        record = struct.Struct(">" + fmt)
        data.extend(struct.pack(">I", len(rows)))
        data.extend(b"".join(record.pack(*row) for row in rows))
    data.extend(struct.pack(">II4s", max(slots) + 1, 0, data[:4]))
    return bytes(data)
