"""mounts.sdk.doom2016.model.dmodel: DOOM 2016 discreteAnimation (.dmodel) codec (lane TY13).

The proof of the decode: every installed .dmodel parses into typed fields
(no unread bytes: unused hull slots are zero and polygon rows repeat
cyclically) and re-encodes byte for byte; the derived hull fields agree with
the engine's own arithmetic (bounds, maximum polygon edges, header radius,
edge normals bit for bit except the sharp-edge branch).
"""

from __future__ import annotations

import math
import zlib
from pathlib import Path

import numpy as np
import pytest

from mounts.sdk.doom2016.model import dmodel as D

pytestmark = pytest.mark.mounted

NAMED = ("models/characters/gibs/baron/left_arm.lwo",
         "models/weapons/shotgun_pump/shotshell_breakable.lwo",
         "models/characters/gibs/full_body_gibs_mancubus.lwo")


def _doom():
    try:
        from mounts.sdk.local_paths import resolve_local_path

        p = Path(resolve_local_path("DOOM_INSTALL"))
    except Exception:
        return None
    return p if (p / "base" / "gameresources.pindex").is_file() else None


@pytest.fixture(scope="module")
def stock():
    doom = _doom()
    if doom is None:
        pytest.skip("needs the DOOM 2016 install")
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

    idx = StockIndex(doom)
    rows = {}
    for r in idx.rows:
        if r.type == "discreteAnimation" and r.name.lower() not in rows:
            rows[r.name.lower()] = r

    def read(row):
        f = idx.base / f"{row.container}.{'patch' if row.selector else 'resources'}"
        with open(f, "rb") as h:
            h.seek(row.offset)
            raw = h.read(row.zsize)
        return raw if row.zsize == row.size else zlib.decompressobj(-15).decompress(raw, row.size)

    return {name: read(row) for name, row in rows.items()}


def test_three_named_stock_models_reencode_byte_for_byte(stock):
    for name in NAMED:
        body = stock[name]
        m = D.parse(body)
        assert D.emit(m) == body, name
        assert len(m.hulls) == len(m.transforms) == len(m.hull_materials) == len(m.remaps)


def test_every_installed_dmodel_reencodes_and_its_derived_fields_are_the_engines(stock):
    assert len(stock) >= 100
    exact = close = 0
    for name, body in stock.items():
        m = D.parse(body)
        assert D.emit(m) == body, name
        assert abs(max(D.bounds_radius(h.bounds) for h in m.hulls) - m.radius) < 1e-4 * max(1.0, m.radius)
        for h in m.hulls:
            assert h.type == D.TRM_CUSTOM and h.is_convex in (0, 1)
            assert len(h.verts) <= D.MAX_VERTS and len(h.edges) <= D.MAX_EDGES and len(h.planes) <= D.MAX_POLYS
            assert h.max_poly_edges == max(len(p) for p in h.polys)
            mn = tuple(min(v[k] for v in h.verts) for k in range(3))
            mx = tuple(max(v[k] for v in h.verts) for k in range(3))
            assert h.bounds == mn + mx
            for a, b in zip(D.engine_edge_normals(h), h.edge_normals):
                if a == b:
                    exact += 1
                else:
                    assert max(abs(x - y) for x, y in zip(a, b)) < 1e-5 * max(1.0, max(map(abs, b)))
                    close += 1
        for s in m.surfaces:
            for v in s.verts:
                assert v.vt == (0, 0) and v.weights == D.VERTEX_TAIL_WEIGHTS and len(set(v.color)) == 1
    assert exact > 0.99 * (exact + close)


def test_a_generated_piece_round_trips_and_meets_the_engine_limits():
    rng = np.random.default_rng(7)
    pts = rng.normal(size=(400, 3)) * np.array([10.0, 4.0, 6.0]) + np.array([3.0, -2.0, 50.0])
    tm, com, rep = D.piece_hull(pts, scale=20.0)
    assert len(tm.verts) <= D.MAX_VERTS and len(tm.edges) <= D.MAX_EDGES and len(tm.planes) <= D.MAX_POLYS
    assert all(len(p) <= D.MAX_POLY_EDGES for p in tm.polys)
    assert tm.is_convex == 1 and rep["max_outside"] < 1e-6
    # closed: every edge in exactly two polygons, once each way
    uses = {}
    for row in tm.polys:
        for b in row:
            uses.setdefault(b & 0x7F, []).append(b >> 7)
    assert all(sorted(v) == [0, 1] for v in uses.values()) and len(uses) == len(tm.edges)
    # every input point inside, after the centre-of-mass shift
    for (nx, ny, nz, d) in tm.planes:
        assert max((p[0] - com[0]) * nx + (p[1] - com[1]) * ny + (p[2] - com[2]) * nz + d for p in pts) < 1e-3
    assert tm.edge_normals == D.engine_edge_normals(tm)
    hull = tm.to_bytes()
    assert len(hull) == 0x600 and D.TraceModel.from_bytes(hull).to_bytes() == hull
    verts = [D.Vertex((1.0, 2.0, 3.0), (0.5, 0.25), b"\x80\x80\xff\x00", b"\xff\x80\x80\x80", b"\0\0\0\0")] * 3
    m = D.DModel(1, D.bounds_radius(tm.bounds), (0, 0, 0, 1, 1, 1), [tm], [
        "textures/common/collision/collision_metal"], [(1.0, 0.0, 0.0, com[0], 0.0, 1.0, 0.0, com[1], 0.0, 0.0, 1.0,
                                                        com[2])],
        [D.Surface("mods/x/m", 0, 1, verts, [0, 1, 2])], [D.Remap("mods/x/m", D.remap_hash("mods/x/m"), 0, 0, 2)])
    body = D.emit(m)
    assert D.emit(D.parse(body)) == body


def test_a_box_is_the_engines_box():
    pts = np.array([[x, y, z] for x in (-1, 1) for y in (-2, 2) for z in (-3, 3)], dtype=float)
    tm, com, _ = D.piece_hull(pts)
    assert (len(tm.verts), len(tm.edges), len(tm.planes), tm.max_poly_edges) == (8, 12, 6, 4)
    assert all(abs(c) < 1e-6 for c in com)
    assert tm.min_abs_bound == 1.0 and math.isclose(D.bounds_radius(tm.bounds), math.sqrt(14), rel_tol=1e-6)


def test_truncation_and_trailing_bytes_fail_closed(stock):
    body = stock[NAMED[1]]
    for cut in (10, 40, 1000, len(body) - 1):
        with pytest.raises((D.DModelError, Exception)):
            D.parse(body[:cut])
    with pytest.raises(D.DModelError):
        D.parse(body + b"\0")
