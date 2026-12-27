"""Partition intact triangles at the matching, oriented rim of the source wound meshes."""
from collections import defaultdict
from dataclasses import replace
from itertools import product

import numpy as np


_NEIGHBOURS = tuple(product((-1, 0, 1), repeat=3))


class _Points:
    def __init__(self, precision):
        self.precision = precision
        self.positions = []
        self.cells = defaultdict(list)

    def index(self, point, add):
        x, y, z = (int(v) for v in np.floor(point / self.precision))
        nearest, limit = -1, self.precision ** 2
        for dx, dy, dz in _NEIGHBOURS:
            for index in self.cells.get((x+dx, y+dy, z+dz), ()):
                delta = point - self.positions[index]
                distance = delta @ delta
                if distance <= limit:
                    nearest, limit = index, distance
        if nearest < 0 and add:
            nearest = len(self.positions)
            self.cells[x, y, z].append(nearest)
            self.positions.append(point)
        return nearest

    def faces(self, draw, add=False):
        indices = np.array([self.index(p, add) for p in draw.positions])
        return indices[draw.indices.reshape(-1, 3)]


def _edges(face):
    a, b, c = face
    return ((a, b), (b, c), (c, a))


class _Shell:
    def __init__(self, draws):
        # Each source draw quantizes XYZ independently into 16 bits.
        span = max(np.ptp(d.positions, axis=0).max() for d in draws)
        self.points = _Points(max(4 * span / 65535, 1e-9))
        self.edges = defaultdict(list)
        self.count = 0
        vertex_base = 0
        for draw in draws:
            faces = self.points.faces(draw, add=True)
            for triangle, originals in zip(faces, draw.indices.reshape(-1,3).astype(np.int64) + vertex_base, strict=True):
                for (a,b), (u,v) in zip(_edges(triangle), _edges(originals), strict=True):
                    if a != b:
                        self.edges[min(a,b), max(a,b)].append((self.count, a < b, (min(u,v),max(u,v))))
                self.count += 1
            vertex_base += len(draw.positions)

    def replacement(self, cap_faces):
        directions = defaultdict(set)
        for faces in cap_faces:
            for triangle in faces:
                for a, b in _edges(triangle):
                    edge = min(a,b), max(a,b)
                    if a != b and edge in self.edges:
                        directions[edge].add(a < b)
        rim = {edge: next(iter(matches)) for edge, matches in directions.items() if len(matches) == 1}
        visited = np.zeros(self.count, dtype=bool)
        selected = np.zeros(self.count, dtype=bool)
        adjacent = defaultdict(list)
        sides = defaultdict(set)
        for edge, neighbours in self.edges.items():
            if edge in rim:
                for index, direction, _ in neighbours:
                    sides[index].add(rim[edge] == direction)
            elif len(neighbours) >= 2:
                # Different skinned sheets can touch at one edge. Keep the original indexed neighbours there.
                by_edge = defaultdict(list)
                for index, direction, original in neighbours:
                    by_edge[original if len(neighbours) > 2 else None].append((index, direction))
                for peers in by_edge.values():
                    if len(peers) == 2 and peers[0][1] != peers[1][1]:
                        first, second = peers[0][0], peers[1][0]
                        adjacent[first].append(second)
                        adjacent[second].append(first)
        # The cap replaces the skin with the same winding. The kept shell traverses the join in reverse.
        for start in sides:
            if visited[start]:
                continue
            pending, component, signs = [start], [], set()
            visited[start] = True
            while pending:
                index = pending.pop()
                component.append(index)
                signs.update(sides.get(index, ()))
                for other in adjacent[index]:
                    if not visited[other]:
                        visited[other] = True
                        pending.append(other)
            if signs == {True}:
                selected[component] = True
        return selected, len(rim)


def _piece(draw, name, triangles):
    original, indices = np.unique(triangles, return_inverse=True)
    attrs = {key: getattr(draw, key)[original] for key in ('positions', 'normals', 'uvs', 'joints', 'weights',
                                                           'tangents', 'tangent_sign')}
    return replace(draw, name=name, indices=indices.ravel().astype(np.uint32), **attrs)


def _triangle_key(face):
    a, b, c = face
    return min((a,b,c), (b,c,a), (c,a,b))


class CopiedSkin:
    """Match a cast body's remaining outer triangles to the original actor in the common bind pose."""

    def __init__(self, draws, hidden):
        self.points = _Points(max(np.ptp(d.positions, axis=0).max() for d in draws) * 4 / 65535)
        self.faces = defaultdict(dict)
        for draw in draws:
            signature = frozenset(kit for kit, names in hidden.items() if draw.name in names)
            triangles = self.faces[draw.material]
            for face in self.points.faces(draw, add=True):
                key = _triangle_key(face)
                if key in triangles:
                    # Coincident layers may have separate wound membership. Keep only their common cut.
                    triangles[key] &= signature
                else:
                    triangles[key] = signature

    def select(self, draw, allowed):
        source = self.faces.get(draw.material)
        if not source:
            return [(draw, frozenset())]
        cells = defaultdict(list)
        for index, face in enumerate(self.points.faces(draw)):
            cells[source.get(_triangle_key(face), frozenset()) & allowed].append(index)
        if len(cells) == 1:
            return [(draw, next(iter(cells)))]
        triangles = draw.indices.reshape(-1, 3)
        return [(_piece(draw, f"{draw.name}_skin_{i}", triangles[indices]), names)
                for i, (names, indices) in enumerate(cells.items())]


def cut(intact, kit_draws, *, source_faces=None):
    """Return lossless source triangles grouped by which wound kits replace them."""
    if not intact or not kit_draws:
        if source_faces is not None:
            source_faces.update((d.name, (d.name, range(len(d.indices) // 3))) for d in intact)
        return list(intact), {}, {}, {d.name: [d.name] for d in intact}
    shell = _Shell(intact)
    kit_names = sorted(kit_draws)
    faces, selections, proof = {}, [], {}
    for name in kit_names:
        for draw in kit_draws[name]:
            if draw.name not in faces:
                faces[draw.name] = shell.points.faces(draw)
        mask, edges = shell.replacement(faces[d.name] for d in kit_draws[name])
        selections.append(mask)
        proof[name] = {"rim_edges": edges, "skin_triangles": int(mask.sum())}
    signatures = np.packbits(np.asarray(selections).T, axis=1)
    start = 0
    pieces, hidden, originals = [], defaultdict(list), defaultdict(list)
    for draw in intact:
        triangles = draw.indices.reshape(-1, 3)
        stop = start + len(triangles)
        keys, group = np.unique(signatures[start:stop], axis=0, return_inverse=True)
        for index, key in enumerate(keys):
            name = draw.name if len(keys) == 1 else f"{draw.name}_skin_{index}"
            for i in np.flatnonzero(np.unpackbits(key)):
                hidden[kit_names[i]].append(name)
            pieces.append(draw if len(keys) == 1 else _piece(draw, name, triangles[group == index]))
            if source_faces is not None:
                source_faces[name] = draw.name, range(len(triangles)) if len(keys) == 1 else np.flatnonzero(group == index)
            originals[draw.name].append(name)
        start = stop
    return pieces, dict(hidden), proof, dict(originals)
