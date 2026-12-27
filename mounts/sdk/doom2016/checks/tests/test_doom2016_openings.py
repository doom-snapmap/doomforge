"""DOOM 2016's drawing of a wounded model and the sight lines the openings gate casts (R-GV1), on a synthetic box:
six faces drawn outward, the +x face a cell a wound hides, a cap square just inside it."""
import numpy as np

from mounts.sdk.core import sightlines as SL
from mounts.sdk.doom2016.checks import openings as OP

S = 10.0


def quad(corners, normal):
    p = np.array(corners, dtype=np.float64)
    n = np.tile(np.array(normal, dtype=np.float64), (4, 1))
    idx = np.array([[0, 1, 2], [0, 2, 3]])
    if np.dot(np.cross(p[1] - p[0], p[2] - p[0]), normal) < 0:
        idx = idx[:, ::-1]
    return p, n, idx


def box():
    faces = {
        "skin@w": quad([(S, 0, 0), (S, S, 0), (S, S, S), (S, 0, S)], (1, 0, 0)),
        "skin_nx": quad([(0, 0, 0), (0, 0, S), (0, S, S), (0, S, 0)], (-1, 0, 0)),
        "skin_py": quad([(0, S, 0), (0, S, S), (S, S, S), (S, S, 0)], (0, 1, 0)),
        "skin_ny": quad([(0, 0, 0), (S, 0, 0), (S, 0, S), (0, 0, S)], (0, -1, 0)),
        "skin_pz": quad([(0, 0, S), (S, 0, S), (S, S, S), (0, S, S)], (0, 0, 1)),
        "skin_nz": quad([(0, 0, 0), (0, S, 0), (S, S, 0), (S, 0, 0)], (0, 0, -1)),
        "cap": quad([(S - 0.5, 0.5, 0.5), (S - 0.5, S - 0.5, 0.5), (S - 0.5, S - 0.5, S - 0.5),
                     (S - 0.5, 0.5, S - 0.5)], (1, 0, 0)),
    }
    return OP.Surfaces([(name, p, n, idx) for name, (p, n, idx) in faces.items()])


def test_a_line_meets_a_triangle_front_on_and_from_behind():
    s = box()
    o = np.array([[S + 50, 5.0, 5.0]])
    d = np.array([[-1.0, 0.0, 0.0]])
    front, back, first = s.scene.meets(o, d, s.mask({"skin@w", "skin_nx"}))
    assert front[0] and back[0] and s.names[s.surface[first[0]]] == "skin@w"
    front, back, _ = s.scene.meets(o, d, s.mask({"skin_nx"}))
    assert not front[0] and back[0]                     # the +x face gone: inside the shell, the far face from behind


def test_a_cut_weight_above_the_line_discards_the_triangle_there():
    s = box()
    o = np.array([[S + 50, 5.0, 5.0]])
    d = np.array([[-1.0, 0.0, 0.0]])
    w = np.zeros(s.corner.shape)
    w[s.surface == 0] = 15.0
    front, _b, first = s.scene.meets(o, d, s.mask({"skin@w", "cap"}), w)
    assert front[0] and s.names[s.surface[first[0]]] == "cap"


def test_the_drawing_hides_the_wounds_cells_and_shows_its_kits():
    s = box()
    kits = {"k": ["cap"]}
    drawn, hidden = OP.drawing(s, kits, {"w": []}, {"w": ["skin@w"]}, ["w"])
    assert hidden == {"skin@w"} and "cap" not in drawn and "skin@w" not in drawn
    drawn, _ = OP.drawing(s, kits, {"w": ["k"]}, {"w": ["skin@w"]}, ["w"])
    assert "cap" in drawn
    drawn, _ = OP.drawing(s, kits, {"w": ["k"]}, {"w": ["skin@w"]}, [])
    assert "cap" not in drawn and "skin@w" in drawn          # every kit hidden at spawn


def test_wound_sets_are_each_wound_then_each_kill_once():
    sets = OP.wound_sets(["a", "b"], [("kill1", ["a", "b"]), ("kill2", ["a", "b"]), ("kill3", [])])
    assert sets == [("a", ["a"]), ("b", ["b"]), ("kill1", ["a", "b"])]


def test_the_generated_tables_are_read():
    gore = '["wounds/x/w"] = { "skin@w", "skin@w+v" },\n  ["wounds/x/v"] = { "skin@w+v" },'
    assert OP.lua_hides(gore) == {"w": ["skin@w", "skin@w+v"], "v": ["skin@w+v"]}
    sync = ('  ["a/helper"] = { graph = "ai/h", nodes = { "w" }, hides = { ["wounds/x/w"] = { "c@w" } } },\n'
            '  ["a/other"] = { graph = "ai/o", nodes = { }, hides = { } },\n')
    assert OP.sync_hides(sync) == {"a/helper": {"w": ["c@w"]}, "a/other": {}}
    md6 = 'meshKits {\n\t\tGore 2 {\n\t\t\t"k" = "a b"\n\t\t\t"j" = ""\n\t\t}\n'
    assert OP.gore_pairs(md6) == {"k": ["a", "b"], "j": [""]}
    assert OP.decl_kits('meshKits = {\n num = 2;\n item[0] = "k";\n item[1] = "j";\n }') == ["k", "j"]


def test_rays_at_start_outside_each_triangle_on_its_drawn_side():
    s = box()
    sel = s.mask({"skin@w"})
    o, d = SL.rays_at(s.scene.t[sel], s.scene.n[sel], limit=5)
    assert len(o) == 10 and (o[:, 0] > S).all() and (d[:, 0] < 0).all()
