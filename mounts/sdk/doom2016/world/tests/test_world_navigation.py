"""AAS2 module fixtures, geometry and corruption controls."""
from pathlib import Path

import numpy as np
import pytest

from mounts.sdk.audit.world_nav import check_nav
from mounts.sdk.doom2016.world.navigation import _raster, encode
from mounts.sdk.doom2016.world.aas import augment
from mounts.sdk.doom2016.world.aas import codec as aas
from tools.aas_validate_codec import check_invariants


BOUNDS = (-1280, -1280, 0, 1280, 1280, 512)
DOORS = ((-1280, -256, 0, -1280, 256, 256), (1280, -256, 0, 1280, 256, 256),
         (-256, -1280, 0, 256, -1280, 256), (-256, 1280, 0, 256, 1280, 256))


def _floor(x=-1280, y=-1280, right=1280, top=1280, z=0):
    a, b, c, d = (x, y, z), (right, y, z), (right, top, z), (x, top, z)
    return np.array([[a, b, c], [a, c, d]], dtype=float)


@pytest.fixture(scope="module")
def room():
    data = _floor()
    return encode(48, BOUNDS, DOORS, data, data)


@pytest.mark.parametrize("size", [48, 96, 128])
def test_joins_match_measured_profile(size):
    floor = _floor()
    data = encode(size, BOUNDS, DOORS, floor, floor)
    f = aas.read_binary(data)
    assert aas.write_binary(f) == data
    assert all(ok for _, ok in check_invariants(f, "four-way"))
    stats = check_nav(data, size, DOORS)
    assert len(stats["lumps"]) == 22
    assert stats["joins"] == 16 and stats["clusters"] == 1 and stats["reaches"] == 24
    r = size // 2
    end = augment.point_area(f, 1280, 0, 2)
    assert f.areaBounds[end] == aas.AreaBounds(1280-32-r, r-192, 0, 1280+r, 192-r, 0)
    assert augment.point_area(f, 1280, 193-r, 2) == 0
    assert augment.point_area(f, 1280+r+1, 0, 2) == 0


@pytest.mark.parametrize("size", [48, 96, 128])
def test_closed_graph_with_stacked_floors_and_steps(size):
    floor = np.concatenate((_floor(right=0), _floor(x=0, z=16), _floor(z=256)))
    data = encode(size, BOUNDS, (), floor, floor)
    f = aas.read_binary(data)
    stats = check_nav(data, size)
    assert stats["joins"] == 0 and stats["clusters"] == 2 and stats["areas"] == 3
    assert stats["reaches"] > 0
    left, right = augment.point_area(f, -1, 0, 2), augment.point_area(f, 1, 0, 18)
    assert left != right and 0 not in (left, right)
    assert augment.point_area(f, 0, 0, 2) == left
    assert augment.point_area(f, 0, 0, 258) not in (left, right, 0)
    assert augment.point_area(f, 1280, 0, 2) == 0
    assert {r.from_area for r in f.reachabilities} == {left, right}


def test_triangular_wall_only_obstructs_its_local_height():
    wall = np.array([[[0, 8, 0], [64, 8, 0], [64, 8, 64]]], float)
    for face in (wall, wall[:, ::-1]):
        # The low end of this wall is below step height. Its opposite
        # vertical edge remains a blocker through the last column.
        (_, lo, hi), = _raster(face, floor=False)
        np.testing.assert_allclose(lo, 0)
        np.testing.assert_allclose(hi, [16, 32, 48, 64, 64])


def test_column_headroom_walls_and_holes():
    floor = np.concatenate((_floor(right=-256), _floor(x=256),
                            _floor(x=-256, right=256, top=-256), _floor(x=-256, right=256, y=256)))
    roof = _floor(x=-900, right=-400, z=120)[:, ::-1]
    wall = _floor()
    wall[:, :, 2] = (wall[:, :, 0]+1280)/10
    wall[:, :, 0] = 640
    solids = np.concatenate((floor, roof, wall))
    for size in (48, 96, 128):
        data = encode(size, BOUNDS, (), floor, solids)
        check_nav(data, size)
        f = aas.read_binary(data)
        assert augment.point_area(f, 0, 0, 2) == 0
        assert augment.point_area(f, 640, 0, 2) == 0
        assert bool(augment.point_area(f, -608, 0, 2)) == (size == 48)
        assert augment.point_area(f, 864, 0, 2) != 0


def test_slope_and_high_step_do_not_create_a_cliff_link():
    from mounts.sdk.doom2016.world import navigation

    ramp = _floor(x=-512, right=512, top=0)
    ramp[:, :, 2] = (ramp[:, :, 0] + 512)/4
    floor = np.concatenate((ramp, _floor(x=-512, right=512, y=0, z=320)))
    # Check the unquantized walk graph on its own. The ramp rises four
    # units per raster sample and cannot walk onto the upper floor.
    walk = navigation._profile(48)
    cells = navigation._rectangles(navigation._supports(BOUNDS, floor, floor, 24, 96))
    neighbors = navigation._topology(walk, cells)
    navigation._clusters(walk, cells, neighbors)
    assert len(walk.clusters)-1 == 2
    assert max(abs(r.sz-r.ez) for r in walk.reachabilities) == 4

    # Closed rooms quantize heights to six units and bake animated ledge
    # climbs and drops. Only a paired traversal may cross the cliff.
    data = encode(48, BOUNDS, (), floor, floor)
    stats = check_nav(data, 48)
    nav = aas.read_binary(data)
    assert stats["clusters"] == 1 and stats["traversals"] > 0
    assert max(abs(r.sz-r.ez) for r in nav.reachabilities if r.travel_flags == 32) == 6
    crossings = {i for i, r in enumerate(nav.reachabilities) if abs(r.sz-r.ez) > 18}
    assert crossings == {p.d28 for p in nav.traversalPoints[1:]}
    pairs = {(nav.reachabilities[i].from_area, nav.reachabilities[i].to_area) for i in crossings}
    assert pairs == {(b, a) for a, b in pairs}


def test_invalid_support_or_door():
    floor = _floor()
    with pytest.raises(ValueError, match="clear areas"):
        encode(48, BOUNDS, (), floor[:, ::-1], floor)
    with pytest.raises(ValueError, match="doorway"):
        encode(48, BOUNDS, [(-1280, -100, 0, -1280, 100, 256)], floor, floor)
    floor[0, 0, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        encode(48, BOUNDS, (), floor, floor)


def test_truncated_and_wrong_class(room):
    for data in (room[:393], room[:-1], room+b"x", room[:34]+b"\xff"*4+room[38:]):
        with pytest.raises(ValueError, match="AAS2"):
            check_nav(data, 48, DOORS)
    with pytest.raises(ValueError, match="class"):
        check_nav(room, 96, DOORS)
    with pytest.raises(ValueError, match="ledge"):
        check_nav(room, 48)


@pytest.mark.parametrize("table,row,field,bad", [
    ("nodes", 1, "child0", 1),
    ("areas", 1, "first_reach_from", 199),
    ("areaBounds", 1, "maxz", 11),
    ("clusters", 1, "w1", 7),
    ("edges", 1, "v0", -1),
    ("edgeIndex", 0, "value", 0),
    ("portals", 0, "pad", 0),
    ("obstaclePVS", 0, "value", 255),
    ("planes", 0, "dist", float("nan")),
    ("reachabilities", 0, "next_to", 0),
    ("reachabilities", 0, "ex", 12000),
    ("trees", 0, "a", 0),
])
def test_invalid_references_rejected(room, table, row, field, bad):
    f = aas.read_binary(room)
    setattr(getattr(f, table)[row], field, bad)
    with pytest.raises(ValueError, match="AAS2"):
        check_nav(aas.write_binary(f), 48, DOORS)


@pytest.mark.mounted
@pytest.mark.parametrize("archive,leaf,doors", [
    ("gameresources", "mp_basin", ()),
    ("snap_gameresources", "ind_totally_blank_room_4x",
     ((-256, -1280, 0, 256, -1280, 256), (-256, 3840, 0, 256, 3840, 256))),
])
def test_mounted_walk_and_join_controls(archive, leaf, doors):
    from mounts.sdk.local_paths import resolve_local_path
    from tools.mods.campaign_interactables import index, payload

    try:
        base = Path(resolve_local_path("DOOM_INSTALL")) / "base"
    except RuntimeError:
        pytest.skip("needs DOOM_INSTALL")
    if not (base / (archive + ".pindex")).is_file():
        pytest.skip("requires the installed game archives")
    checked = set()
    for e in index(base, archive):
        if e[0] != "aas" or not e[4] or leaf + "/" not in e[1] or ".aas_monster" not in e[1]:
            continue
        data = payload(base, e)
        size = int(e[1].split(".aas_monster")[-1])
        stats = check_nav(data, size, doors, stock=True)
        assert stats["joins"] == len(doors)*4 and stats["reaches"] > 0
        assert aas.write_binary(aas.read_binary(data)) == data
        checked.add(size)
    assert checked == {48, 96, 128}


def test_portal_wall_is_not_inset_twice_and_solid_return_rejects():
    floor = _floor()
    left = _floor(x=1248, top=-192, z=64)
    right = _floor(x=1248, y=192, z=64)
    solids = np.concatenate((left, right, floor))
    data = encode(48, BOUNDS, DOORS, floor, solids)
    assert check_nav(data, 48, DOORS)["areas"] == 5
    cap = _floor(x=1248, y=-192, top=192, z=64)
    with pytest.raises(ValueError, match="Blocked"):
        encode(48, BOUNDS, DOORS, floor, np.concatenate((solids, cap)))


def test_distant_supports_use_compressed_obstacle_rows():
    # Each floor is clear for 48, but too far from the others to share a step.
    floor = np.concatenate([_floor(x, y, x+128, y+128)
                            for x in range(-6000, 6000, 1200)
                            for y in range(-6000, 6000, 1200)])
    bounds = (-6400, -6400, 0, 6400, 6400, 256)
    data = encode(48, bounds, (), floor, floor)
    stats = check_nav(data, 48)
    assert stats["areas"] == stats["clusters"] == 100
    assert stats["reaches"] == 0
    assert any(t.value >= 192 for t in aas.read_binary(data).obstaclePVS)
