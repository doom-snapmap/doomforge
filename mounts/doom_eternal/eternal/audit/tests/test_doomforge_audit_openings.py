"""Eternal's drawing of a wounded model for the openings gate (doomforge.eternal.audit.openings, R-GV1), on a
synthetic box: the +x face a wound's mask cuts, a socket kit inside it, a plate kit another wound disables."""
import numpy as np

from mounts.sdk.doom2016.checks import openings as OP
from mounts.doom_eternal.eternal.audit import openings as OPN

S = 10.0


def quad(name, corners, normal):
    p = [tuple(map(float, c)) for c in corners]
    a, b = np.subtract(p[1], p[0]), np.subtract(p[2], p[0])
    idx = [0, 1, 2, 0, 2, 3] if np.dot(np.cross(a, b), normal) > 0 else [0, 2, 1, 0, 3, 2]
    return {"name": name, "verts": [(c, (0.0, 0.0), tuple(map(float, normal))) for c in p], "idx": idx}


def meshes():
    return [quad("px", [(S, 0, 0), (S, S, 0), (S, S, S), (S, 0, S)], (1, 0, 0)),
            quad("nx", [(0, 0, 0), (0, 0, S), (0, S, S), (0, S, 0)], (-1, 0, 0)),
            quad("socket", [(S - 0.5, 1, 1), (S - 0.5, S - 1, 1), (S - 0.5, S - 1, S - 1), (S - 0.5, 1, S - 1)], (1, 0, 0)),
            quad("plate", [(S + 1, 1, 1), (S + 1, S - 1, 1), (S + 1, S - 1, S - 1), (S + 1, 1, S - 1)], (1, 0, 0))]


BAKE = {"wounds": [{"meshes": [{"mesh": 0, "lods": [([0, 1, 2, 3], [15, 15, 15, 15])]}]},   # cut: +x face
                   {"meshes": []},                                                          # sock: no cut
                   {"meshes": []}]}                                                         # armour: no cut
KITS = {"sock": ["socket"], "plate": ["plate"]}


def drawing():
    return OPN.EternalDrawing(meshes(), BAKE, ["cut", "sock", "armour"], KITS,
                              {"cut": [], "sock": ["sock"], "armour": []},
                              {"cut": ["sock"]}, {"armour": ["plate"]})


def names(e, mask):
    return {e.s.names[i] for i in set(e.s.surface[mask])}


def test_kits_are_hidden_at_spawn_shown_by_their_wound_and_a_disabled_plate_is_shown_until_its_wound():
    e = drawing()
    assert names(e, e.drawn([])) == {"px", "nx", "plate"}
    assert "socket" in names(e, e.drawn(["sock"]))
    assert "plate" not in names(e, e.drawn(["armour"]))


def test_a_wound_closes_the_wounds_it_excludes():
    e = drawing()
    assert e.open_after(["sock", "cut"]) == ["cut"]
    assert e.open_after(["cut", "sock"]) == ["cut", "sock"]


def test_the_cut_wound_discards_its_skin_and_the_port_drawing_that_hides_the_same_cell_agrees():
    e = drawing()
    w = e.weights(["cut"])
    assert (w[e.s.surface == 0] == 15).all() and (w[e.s.surface == 1] == 0).all()
    rows = [(m["name"], np.array([v[0] for v in m["verts"]]), np.array([v[2] for v in m["verts"]]),
             np.array(m["idx"]).reshape(-1, 3)) for m in meshes()]
    rows[0] = ("px@cut",) + rows[0][1:]
    port = OP.Surfaces(rows)
    out = OPN.compare(port, {"sock": ["socket"]}, {"cut": [], "sock": ["sock"]},
                      {"cut": ["px@cut"]}, e, [("cut", ["cut"])], limit=2)
    assert out[0]["holes"] == 0 and not out[0]["fails"]
    # a port that also hid the far face would show the room where Eternal shows body
    out = OPN.compare(port, {"sock": ["socket"]}, {"cut": []}, {"cut": ["px@cut", "nx"]}, e,
                      [("cut", ["cut"])], limit=2)
    assert out[0]["holes"] > 0 and out[0]["fails"]


def test_a_pack_members_wound_kits_are_read_from_its_own_folder():
    from mounts.doom_eternal.eternal.audit import openings as OA
    decls = {("gorewounds", "wounds/soldier_blaster/head_severed"): 'meshKits = { num = 1; item[0] = "a"; }',
             ("gorewounds", "wounds/tyrant/head_severed"): 'meshKits = { num = 1; item[0] = "b"; }'}
    kits = OA.own_wound_kits(decls, "soldier_blaster")
    assert list(kits) == ["head_severed"]
    assert kits["head_severed"] != OA.own_wound_kits(decls, "tyrant")["head_severed"]
