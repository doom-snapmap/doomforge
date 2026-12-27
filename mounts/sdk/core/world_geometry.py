"""Convex box clipping. Interpolate each surface corner exactly once at each cut."""

import numpy as np

from .world import Surface


def clip(tris, bounds, *, discrete=None):
    """Clip an array (triangles, 3, XYZ plus attributes), preserving winding."""
    for j, d in enumerate(bounds):
        axis = j % 3
        side = (tris[:, :, axis] - d) * (1 if j < 3 else -1)
        inside = side >= 0
        count = inside.sum(axis=1)
        parts = [tris[count == 3]]
        for n in (1, 2):
            rows, = np.where(count == n)
            if not len(rows):
                continue
            start = (inside[rows] == (n == 1)).argmax(axis=1)
            tri = tris[rows[:, None], (start[:, None]+np.arange(3))%3]
            a, b, c = tri.transpose(1, 0, 2)
            def crossing(v):
                t = (d-a[:, axis]) / (v[:, axis]-a[:, axis])
                x = a + t[:, None]*(v-a)
                if discrete is not None:
                    x[:,discrete] = np.where(t[:,None]<.5,a[:,discrete],v[:,discrete])
                x[:, axis] = d
                return x
            ab, ac = crossing(b), crossing(c)
            if n == 1:
                parts.append(np.stack((a, ab, ac), axis=1))
            else:
                parts.extend((np.stack((ab, b, c), axis=1), np.stack((ab, c, ac), axis=1)))
        tris = np.concatenate(parts)
    p = tris[:, :, :3]
    return tris[np.linalg.norm(np.cross(p[:, 1]-p[:, 0], p[:, 2]-p[:, 0]), axis=1) > 1e-5]


def quad(name, points, inward, repeat=128):
    p = np.asarray(points, float)
    uv = np.array([[0,0],[1,0],[1,1],[0,1]], float) * np.linalg.norm(p[[1,3]]-p[0], axis=1)/repeat
    faces = np.array([[0,1,2],[0,2,3]])
    if np.dot(np.cross(p[2]-p[0], p[1]-p[0]), inward) < 0:
        faces = faces[:, ::-1]
    return Surface(name, p, uv, faces, np.tile(inward, (4,1)))


def box_surfaces(material, bounds, *, inside=False):
    for axis in range(3):
        for side in range(2):
            point = np.array(bounds[:3], float)
            point[axis] = bounds[3*side+axis]
            normal = np.eye(3)[axis] * (1-2*side) * (1 if inside else -1)
            offset = np.diag(np.subtract(bounds[3:], bounds[:3]))
            a, b = offset[(axis+1)%3], offset[(axis+2)%3]
            yield quad(material, [point, point+a, point+a+b, point+b], normal)


def traces(surfaces):
    return np.concatenate([s.positions[s.faces[:, ::-1]] for s in surfaces])
