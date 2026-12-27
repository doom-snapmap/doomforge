import pytest

from mounts.doom_eternal.eternal.rules.gore.breakables import _piece_motions


def test_numbered_export_retains_each_explicit_impulse():
    notes = []
    assert _piece_motions({"geo_1", "geo_2", "geo_3"}, {"mesh_1": 4, "mesh_3": 9},
                          "decl", "model", notes) == {"geo_1": 4, "geo_3": 9}
    assert len(notes) == 2
    assert _piece_motions({"mesh_1", "mesh_2"}, {"mesh": 4, "mesh_2": 9},
                          "decl", "model", notes) == {"mesh_2": 9}


@pytest.mark.parametrize("names, motions", [
    ({"mesh_1", "mesh_2"}, {"mesh": 5}),
    ({"geo_1"}, {"mesh_2": 5}),
    ({"geo_1", "mesh_2"}, {"mesh_1": 5}),
    ({"geo_1"}, {"mesh_1": 5, "geo_1": 8}),
])
def test_unknown_and_ambiguous_pieces_still_fail(names, motions):
    with pytest.raises(ValueError, match="not in model"):
        _piece_motions(names, motions, "decl", "model", [])


def test_mixed_numbered_aliases_require_an_explicit_complete_map():
    names = {"geo_1", "geo_2"}
    motions = {"mesh_1": 5, "geo_1": 8, "mesh_2": 6}
    aliases = {"mesh_1": "geo_1", "mesh_2": "geo_2"}
    notes = []
    assert _piece_motions(names, motions, "decl", "model", notes, aliases=aliases) == {"geo_1": 8, "geo_2": 6}
    assert len(notes) == 2
    with pytest.raises(ValueError, match="incomplete"):
        _piece_motions(names, motions, "decl", "model", [], aliases={"mesh_1": "geo_1"})
    with pytest.raises(ValueError, match="cannot bind"):
        _piece_motions(names, motions, "decl", "model", [], aliases={"mesh_1": "geo_2", "mesh_2": "geo_1"})
