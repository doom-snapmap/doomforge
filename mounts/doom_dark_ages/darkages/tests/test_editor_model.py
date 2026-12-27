from types import SimpleNamespace
import struct

import numpy as np
import pytest

from mounts.doom_dark_ages.darkages.model import build_editor_model, _chunks
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _face(material, x):
    return SimpleNamespace(material=material, positions=[(x, 0, 0), (x + 1, 0, 0), (x, 1, 0)],
                           indices=[0, 2, 1], normals=None, uvs=[(0, 0), (1, 0), (0, 1)])


def test_converts_metres_to_target_units_and_preserves_material_draws():
    surfaces = [_face("skin", 0), _face("horn", 2)]
    names = {"skin": "materials/skin", "horn": "materials/horn"}
    body = build_editor_model(surfaces, names)
    assert body == build_editor_model(surfaces, names)
    cooked = bmodel.parse_surfaces(body)
    assert cooked["ranges"] == [(b"materials/skin", 0, 0, 2), (b"materials/horn", 1, 0, 2)]
    draws = cooked["surfaces"]
    assert draws[0]["indices"] == draws[1]["indices"] == [0, 1, 2]
    assert draws[1]["bmin"] == pytest.approx((2 * UNITS_PER_METRE, 0, 0))
    assert draws[1]["bmax"] == pytest.approx((3 * UNITS_PER_METRE, UNITS_PER_METRE, 0))
    v = draws[0]["verts"][2]
    assert struct.unpack_from(">5f", v) == pytest.approx((UNITS_PER_METRE, 0, 0, 1, 0))
    assert v[20:28] == bytes((128,128,255,0,255,128,128,128))


def test_partition_respects_16_bit_limit_and_keeps_shared_vertices():
    indices = np.concatenate([np.arange(65535), [0, 1, 65535], [2, 65535, 65536]])
    chunks = list(_chunks(indices))
    assert [len(ids) for ids, draw in chunks] == [65535, 5]
    assert [ids[i] for ids, draw in chunks for i in draw] == list(indices)


def test_native_vertex_limit_is_a_count_and_cooked_draws_preserve_full_vertices():
    n = bmodel.MAX_SURFACE_VERTICES
    surface = SimpleNamespace(material="rock",
                              positions=np.column_stack((np.arange(n+2), np.zeros((n+2, 2)))),
                              uvs=np.column_stack((np.arange(n+2)/n, np.full(n+2, .5))),
                              normals=np.tile((0., 0., 1.), (n+2, 1)),
                              indices=np.r_[np.arange(n), 0, 1, n, 2, n, n+1])
    data = build_editor_model((surface,), {"rock": "stone"})
    result = bmodel.parse_surfaces(data)
    assert result["ranges"] == [(b"stone", 0, 0, n-1), (b"stone", 1, 0, 4)]
    draws = result["surfaces"]
    assert [s["nv"] for s in draws] == [n, 5]
    assert sum(s["ni"] for s in draws) == len(surface.indices)
    assert draws[0]["verts"][:3] == [draws[1]["verts"][i] for i in (0, 1, 3)]
    verts = draws[1]["verts"]
    decoded = [struct.unpack_from(">5f", verts[i]) for i in draws[1]["indices"]]
    assert [v[0]/UNITS_PER_METRE for v in decoded] == pytest.approx([0, 1, n, 2, n, n+1])
    assert [v[3] for v in decoded] == pytest.approx([0, 1/n, 1, 2/n, 1, (n+1)/n])
    with pytest.raises(ValueError, match="at most 65535"):
        bmodel.emit(bmodel.EDITOR_HEADER, b"stone", [bytes(48)]*(n+1), (0,1,2), (0,0,0), (1,1,1))


def test_invalid_mesh_or_unmapped_slot_cannot_silently_drop_a_triangle():
    surfaces = [_face("skin", 0)]
    with pytest.raises(ValueError, match="No target material"):
        build_editor_model(surfaces, {})
    surfaces[0].indices[1] = -1
    with pytest.raises(ValueError, match="outside the source"):
        build_editor_model(surfaces, {"skin":"skin"})
