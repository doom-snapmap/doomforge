"""One family for several boards (doomforge.doom2016.vt.family). No game input."""

from mounts.sdk.doom2016.vt import family, mega2
from mounts.sdk.doom2016.vt.board import check_layout


def _board(names, square=1):
    rows = []
    for i, (name, material, size) in enumerate(names):
        rows.append({"name": name, "material": material, "kind": "body", "rect": [i * 2160, 0, size, size],
                     "albedo": name + "_albedo.png", "normal": name + "_normal.png"})
    return {"family": "mods/x/one", "square": square, "quality": 30, "materials": rows}


def test_a_finer_member_quantizer_survives_the_merge_in_either_order():
    parts = [("a", _board([("a", "m/a", 1024)])), ("b", _board([("b", "m/b", 1024)]))]
    parts[1][1]["quality"] = 20
    for rows in (parts, parts[::-1]):
        assert family.merge(rows, "mods/salt/pack")[0]["quality"] == 20


def test_one_owner_keeps_its_board_as_it_is():
    lay = _board([("torso", "m/a_torso", 2048), ("head", "m/a_head", 1024)])
    out, names, report = family.merge([("a", lay)], "mods/salt/a")
    assert out["materials"] == lay["materials"] and out["planned"] and out["family"] == "mods/salt/a"
    assert names[("a", "torso")] == "torso" and report["shared"] == []


def test_each_owner_gets_a_square_and_the_first_keeps_its_rectangles():
    a = _board([("torso", "m/a_torso", 2048), ("kit", "m/kit", 1024)])
    b = _board([("body", "m/b_body", 2048), ("kit", "m/kit", 1024), ("kit_gib", "m/b_gib", 0)])
    b["materials"][2] = {"name": "kit_gib", "material": "m/b_gib", "kind": "gib", "pages_of": "kit"}
    out, names, report = family.merge([("a", a), ("b", b)], "mods/salt/pack")
    check_layout(out)
    rows = {m["name"]: m for m in out["materials"]}
    # the first owner: square 1, rectangles as in its own board
    assert rows["a/torso"]["rect"] == a["materials"][0]["rect"] and rows["a/torso"]["square"] == 1
    # the second: a square of its own
    assert rows["b/body"]["square"] == 2 and rows["b/body"]["rect"][:2] == [0, 0]
    # the material both name is placed once, the first owner's; the second's piece draws those pages
    assert "b/kit" not in rows and names[("b", "kit")] == "a/kit" and rows["b/kit_gib"]["pages_of"] == "a/kit"
    assert report["shared"] == [{"material": "m/kit", "pages_of": "a", "also": "b"}]
    assert [blk["square"] for blk in report["blocks"]] == [1, 2]


def test_blocks_share_a_square_once_every_square_has_one():
    parts = [("d%d" % i, _board([("body", "m/d%d" % i, 1024)])) for i in range(family.SQUARES + 2)]
    out, _names, report = family.merge(parts, "mods/salt/pack")
    check_layout(out)
    squares = [blk["square"] for blk in report["blocks"]]
    assert squares[:family.SQUARES] == list(range(1, family.SQUARES + 1)) and squares[family.SQUARES:] == [1, 2]
    again, _n, _r = family.merge(parts[:-1], "mods/salt/pack")       # adding an owner at the end moves no earlier block
    assert again["materials"] == out["materials"][:len(again["materials"])]
    assert all(m["rect"][0] % mega2.PAGE == 0 and m["rect"][1] % mega2.PAGE == 0 for m in out["materials"])
