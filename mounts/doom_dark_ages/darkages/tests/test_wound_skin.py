from dataclasses import replace

import numpy as np

from mounts.doom_dark_ages.darkages.read.mesh import MeshSurface
from mounts.doom_dark_ages.darkages.wound_skin import CopiedSkin, cut


def draw(name, xyz, faces):
    p = np.asarray(xyz, dtype=float)
    return MeshSurface(name, "skin", p, np.zeros_like(p), np.zeros((len(p), 2)), np.asarray(faces, dtype=np.uint16),
                       np.zeros((len(p), 1), np.uint16), np.ones((len(p), 1)), np.zeros_like(p), np.zeros(len(p), "u1"))


def test_winding_selects_the_replaced_skin_and_preserves_nearby_layers():
    shell = draw("outer", [(0,0,0),(1,0,0),(0,1,0),(0,0,-1)], [0,1,2, 0,3,1, 1,3,2, 2,3,0])
    inside = draw("inside", [(0,0,0),(1,0,0),(0,1,0),(.2,.2,-.1)], [0,1,3, 1,2,3, 2,0,3])
    nearby = replace(shell, name="underneath", positions=shell.positions - [.01,.01,.01])
    pieces, hides, proof, sources = cut([shell, nearby], {"cut": [inside]})
    assert sources["underneath"] == ["underneath"]
    assert proof == {"cut": {"rim_edges": 3, "skin_triangles": 1}}
    removed = [d for d in pieces if d.name in hides["cut"]]
    assert len(removed) == 1
    np.testing.assert_array_equal(removed[0].positions[removed[0].indices], shell.positions[[0,1,2]])
    assert sum(d.indices.size for d in pieces) == 24

    # A separate, pre-cut cast model can reorder its triangle and split it onto an independent joint.
    copy = CopiedSkin(pieces, hides)
    cast = replace(shell, indices=np.array([2,0,1, 3,0,2]), joints=np.ones((4,1), dtype=np.uint16))
    cast_pieces = copy.select(cast, {"cut"})
    assert [signature for _, signature in cast_pieces] == [{"cut"}, set()]
    assert (cast_pieces[0][0].joints == 1).all()
    assert not copy.select(replace(cast, material="different"), {"cut"})[0][1]


def test_head_shard_fit_only_uses_vertices_referenced_by_the_detached_part(monkeypatch):
    from mounts.doom_dark_ages.darkages import host_sync_mesh
    left = np.array([(0, 0, 0), (.1, .2, .1), (.05, 0, .15)])
    right = left + [1.2, 1.6, .8]
    points = np.vstack([left, right])
    triangles = np.arange(6).reshape(2, 3)
    donor = np.vstack([left, left.mean(0), right, right.mean(0)])
    monkeypatch.setattr(host_sync_mesh, "_donor_chunks", lambda _: (donor, np.repeat([1, 2], 4)))
    original, metrics = host_sync_mesh._shards([(points, triangles)], None)
    mixed, mixed_metrics = host_sync_mesh._shards([(np.vstack([points, [-100, 200, -300]]), triangles)], None)
    np.testing.assert_array_equal(original[0], [1, 2])
    np.testing.assert_array_equal(mixed[0], original[0])
    assert mixed_metrics == metrics
