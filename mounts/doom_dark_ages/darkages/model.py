"""Convert a source bind pose in Z-up metres to DOOM 2016 static draw surfaces."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np

from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _vectors(values, width, field):
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 2 or array.shape[1] != width or not np.isfinite(array).all():
        raise ValueError(f"{field} must contain finite {width}-component vectors")
    return array


def _unit(vectors):
    length = np.linalg.norm(vectors, axis=1, keepdims=True)
    return np.divide(vectors, length, out=np.zeros_like(vectors), where=length > 0)


def _basis(positions, uv, faces, source_normals):
    a, b, c = faces.T
    edge1 = positions[b] - positions[a]
    edge2 = positions[c] - positions[a]
    normal = np.zeros_like(positions)
    if source_normals is None:
        # Stock 2016 BMODEL and Dark Ages faces both wind clockwise from the outside.
        face_normal = np.cross(edge2, edge1)
        for corners in faces.T:
            np.add.at(normal, corners, face_normal)
    else:
        normal[:] = source_normals
    normal = _unit(normal)

    uv1 = uv[b] - uv[a]
    uv2 = uv[c] - uv[a]
    determinant = uv1[:, 0] * uv2[:, 1] - uv1[:, 1] * uv2[:, 0]
    nonzero = determinant != 0
    inv = np.divide(1.0, determinant, out=np.zeros_like(determinant), where=nonzero)[:, None]
    sdir = (edge1 * uv2[:, 1, None] - edge2 * uv1[:, 1, None]) * inv
    tdir = (edge2 * uv1[:, 0, None] - edge1 * uv2[:, 0, None]) * inv
    tangent = np.zeros_like(normal)
    bitangent = np.zeros_like(normal)
    for corners in faces.T:
        np.add.at(tangent, corners, sdir)
        np.add.at(bitangent, corners, tdir)
    tangent -= normal * np.sum(normal * tangent, axis=1, keepdims=True)
    missing = np.linalg.norm(tangent, axis=1) < 1e-12
    if missing.any():
        ns = normal[missing]
        axis = np.eye(3)[np.argmin(abs(ns), axis=1)]
        tangent[missing] = np.cross(axis, ns)
    tangent = _unit(tangent)
    sign = np.sum(np.cross(normal, tangent) * bitangent, axis=1) >= 0
    return normal, tangent, sign


def _chunks(indices):
    """Keep triangles intact while fitting the native per-surface vertex count."""
    local = {}
    draw = []
    for triangle in indices.reshape(-1, 3).tolist():
        if (len(local) + 3 > bmodel.MAX_SURFACE_VERTICES and
                len(local) + len(set(triangle).difference(local)) > bmodel.MAX_SURFACE_VERTICES):
            yield list(local), draw
            local, draw = {}, []
        for i in triangle:
            if i not in local:
                local[i] = len(local)
            draw.append(local[i])
    if draw:
        yield list(local), draw


def _draw_surfaces(surface, material):
    pos = _vectors(surface.positions, 3, "positions") * UNITS_PER_METRE
    indices = np.asarray(surface.indices)
    if indices.ndim != 1 or indices.size == 0 or indices.size % 3 or indices.dtype.kind not in "iu":
        raise ValueError("each draw needs whole, indexed triangles")
    if indices.min() < 0 or indices.max() >= len(pos):
        raise ValueError("triangle index is outside the source vertex table")
    uv = np.zeros((len(pos), 2)) if surface.uvs is None else _vectors(surface.uvs, 2, "uvs")
    normals = None if surface.normals is None else _vectors(surface.normals, 3, "normals")
    if len(uv) != len(pos) or (normals is not None and len(normals) != len(pos)):
        raise ValueError("UVs and normals must match the source vertex count")
    normal, tangent, sign = _basis(pos, uv, indices.reshape(-1, 3), normals)
    normal = np.rint(np.clip((normal + 1) * 127.5, 0, 255)).astype(np.uint8)
    tangent = np.rint(np.clip((tangent + 1) * 127.5, 0, 255)).astype(np.uint8)
    for source_ids, draw in _chunks(indices):
        positions = pos[source_ids]
        vertices = [bmodel.make_vertex(pos[i], uv[i], normal[i].tobytes() + b"\0",
                                      tangent[i].tobytes() + bytes([128 if sign[i] else 0]))
                    for i in source_ids]
        yield bmodel.DrawSurface(material, vertices, draw, positions.min(axis=0), positions.max(axis=0))


def build_editor_model(surfaces: Sequence, materials: Mapping[str, str]) -> bytes:
    """Cook one model from source surfaces and their resolved target material names."""
    draws = []
    for surface in surfaces:
        if not materials.get(surface.material):
            raise ValueError(f"No target material for {surface.material!r}")
        draws.extend(_draw_surfaces(surface, materials[surface.material].encode("utf-8")))
    return bmodel.emit_surfaces(bmodel.EDITOR_HEADER, draws)
