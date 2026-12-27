"""The baked wound-mask cut (doomforge.eternal.rules.gore.masks): the 7.5 line, the cells, and the skin binding of the cut's new
vertices; synthetic surfaces only."""

from __future__ import annotations

import struct

import pytest

from mounts.doom_eternal.eternal.rules.gore import masks as M


def vert(pos, joints=b"\x00\x00\x00\x00", tw=0, nw=0, uv=(0.0, 0.0)):
    return (tuple(float(x) for x in pos), uv, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), tw, joints, nw)


def unpacked(v):
    js, ws = M.weights(v)
    out = {}
    for j, w in zip(js, ws):
        out[j] = out.get(j, 0.0) + w
    return {j: w for j, w in out.items() if w > 1e-9}


def test_weights_unpack_like_the_skinning_programs():
    # tangent.w bit 7 is the bitangent sign; its low 7 bits / 254 weigh the second joint, normal.w's nibbles / 45 and
    # / 60 the third and fourth, the first joint takes the rest
    js, ws = M.weights(vert((0, 0, 0), b"\x05\x06\x07\x08", tw=0x80 | 127, nw=(9 << 4) | 6))
    assert js == b"\x05\x06\x07\x08"
    assert ws[1] == pytest.approx(0.5) and ws[2] == pytest.approx(0.2) and ws[3] == pytest.approx(0.1)
    assert sum(ws) == pytest.approx(1.0)


def test_the_cut_runs_along_the_7_5_line_and_each_wound_hides_its_own_cell():
    mesh = {"name": "skin", "verts": [vert((0, 0, 0)), vert((10, 0, 0)), vert((0, 10, 0))], "idx": (0, 1, 2)}
    surfaces, cells = M.split_surface(mesh, {"w": [15.0, 0.0, 0.0]})
    names = [s["name"] for s in surfaces]
    assert names == ["skin", "skin@w"] and cells == {"skin@w": ["w"]}
    cell = surfaces[1]
    # the tip kept by the wound: the lone vertex and the two new ones at the edges' midpoints (15 -> 0 crosses 7.5 there)
    pts = sorted(v[0] for v in cell["verts"])
    assert pts == [(0.0, 0.0, 0.0), (0.0, 5.0, 0.0), (5.0, 0.0, 0.0)]
    assert cell["nf"] == 1 and surfaces[0]["nf"] == 2


def test_a_cut_vertex_is_bound_to_both_ends_of_its_edge():
    # Eternal cuts per pixel on the skinned triangle: the cut's point is the blend of the two skinned ends, so the new
    # vertex carries both ends' joints at (1 - t) and t (G7), not one end's binding
    a = vert((0, 0, 0), b"\x01\x01\x01\x01", tw=0x80)            # rigid on joint 1, bitangent sign set
    b = vert((10, 0, 0), b"\x02\x03\x02\x02", tw=0x80 | 127)     # half on joint 2, half on joint 3
    mesh = {"name": "skin", "verts": [a, b, vert((0, 10, 0), b"\x01\x01\x01\x01")], "idx": (0, 1, 2)}
    surfaces, _cells = M.split_surface(mesh, {"w": [15.0, 0.0, 15.0]})
    new = [v for s in surfaces for v in s["verts"] if v[0] == (5.0, 0.0, 0.0)]
    assert new and all(v == new[0] for v in new)                   # one vertex for both triangles: no seam
    got = unpacked(new[0])
    assert got[1] == pytest.approx(0.5, abs=0.01)
    assert got[2] == pytest.approx(0.25, abs=0.01) and got[3] == pytest.approx(0.25, abs=0.01)
    assert sum(got.values()) == pytest.approx(1.0)
    assert new[0][4] & 0x80 == 0x80                              # the ends' bitangent sign is kept


def test_a_blended_binding_keeps_the_four_largest_and_fits_the_packed_fields():
    a = vert((0, 0, 0), b"\x01\x02\x03\x04", tw=round(0.3 * 254), nw=(round(0.2 * 45) << 4) | round(0.1 * 60))
    b = vert((1, 0, 0), b"\x05\x06\x07\x08", tw=round(0.3 * 254), nw=(round(0.2 * 45) << 4) | round(0.1 * 60))
    tw, joints, nw = M._blend_binding(a, b, 0.25)
    js, ws = M.weights((None, None, None, None, tw, joints, nw))
    assert len(js) == 4 and sum(ws) == pytest.approx(1.0)
    assert ws == sorted(ws, reverse=True) or ws[0] >= max(ws[1:])
    assert (tw & 0x7F) <= 127 and (nw >> 4) <= 15 and (nw & 15) <= 15
    # the heaviest influences of the blend: a's first and second joints at 0.75 x (0.4, 0.3) and b's first at 0.25 x 0.4
    assert js[0] == 1 and set(js[1:3]) <= {2, 3, 5}


def test_parse_reads_a_container_to_its_last_byte():
    name = b"md6/x.md6mesh"
    body = struct.pack("<I", len(name)) + name + struct.pack("<II", 1, 1)
    body += struct.pack("<4f", 0.0, 0.0, 1.0, 0.5) + struct.pack("<I", 1) + struct.pack("<II", 3, 2)
    body += struct.pack("<2H", 0, 1) + bytes([15, 0x9F])
    got = M.parse(body)
    assert got["mesh"] == "md6/x.md6mesh" and got["lods"] == 1
    assert got["wounds"][0]["meshes"][0]["lods"][0] == ((0, 1), bytes([15, 0x9F]))
    with pytest.raises(M.MaskError):
        M.parse(body + b"\x00")


def test_cut_vertices_counts_only_skin_past_the_cut():
    # a default wound that removes no skin (the pre-cut model's bogus_wound) counts 0 (R-GK4, R48)
    bake = {"wounds": [{"meshes": [{"mesh": 0, "lods": [([0, 1, 2], [0x0F, 0x07, 0x18])]}]},
                       {"meshes": [{"mesh": 0, "lods": [([], [])]}]}]}
    assert M.cut_vertices(bake, 0) == 2
    assert M.cut_vertices(bake, 1) == 0
    assert M.cut_vertices(bake, 5) == 0
