"""R2 13954591 binary controls, malformed payloads and installed resource checks."""
import struct

import numpy as np
import pytest

from mounts.sdk.audit.world_fields import _pick_hits, check_ambient, check_collision, check_sound
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.world import acoustic, ambient, collision
from mounts.sdk.local_paths import resolve_local_path


def edit(data, offset, fmt, *values):
    changed = bytearray(data)
    struct.pack_into(">" + fmt, changed, offset, *values)
    return bytes(changed)


def field(data, offset):
    return struct.unpack_from(">I", data, offset)[0]


def tiled(n):
    return np.array([[(2*i, 0, 0), (2*i+1, 0, 0), (2*i, 1, 0)] for i in range(n)])


def surface_area(tris):
    a, b, c = tris.astype(np.float64).transpose(1, 0, 2)
    return np.linalg.norm(np.cross(b-a, c-a), axis=1).sum() / 2


@pytest.mark.parametrize("count,areas", [(1058, 1), (1059, 2), (2500, 4)])
def test_trace_scratch_and_splits_preserve_area(count, areas):
    source = tiled(count)
    data = collision.encode(source)
    result = check_collision(data, floor=True)
    assert result["areas"] == result["floor_pick_rays"] == areas
    assert result["peak_scratch"] <= 0x3a0
    assert surface_area(collision.triangles(data)) == count / 2
    if count == 1058:
        assert result["peak_scratch"] == 0x3a0
    else:
        with pytest.raises(ValueError):
            check_collision(edit(data, 69, "i", 0))  # outer cycle
        with pytest.raises(ValueError):
            check_collision(edit(data, 65, "f", -5000.))  # impossible cut


def test_split_across_each_axis_and_both_windings():
    # A triangle in exactly one half, a pair straddling the cut, and a case
    # with a vertex on the split plane leave no holes or duplicated faces.
    ramp = np.array([[-5, -1, 0], [5, -1, 5], [0, 1, 2.]])
    for axis in range(3):
        source = np.concatenate((tiled(1300) - (1300, 0, 0), [ramp, ramp[::-1]]))
        source = np.roll(source, axis, axis=2)
        data = collision.encode(source)
        assert check_collision(data)["areas"] >= 2
        assert surface_area(collision.triangles(data)) == pytest.approx(surface_area(source))


def test_floor_stacks_ramp_hole_and_duplicate_filter():
    ramp = np.array([[0, 0, 0], [10, 0, 5], [0, 10, 0]])
    data = collision.encode([ramp, np.roll(ramp, 1, axis=0), ramp+np.array([0, 0, 128]), np.zeros((3, 3))])
    assert check_collision(data, floor=True)["polygons"] == 2
    tris = collision.triangles(data, contents=1)
    np.testing.assert_allclose(_pick_hits(tris, (2, 2)), [1, 129])
    assert not len(_pick_hits(tris, (9, 9)))
    with pytest.raises(ValueError):
        check_collision(collision.encode([ramp[::-1]]), floor=True)
    with pytest.raises(ValueError):
        collision.encode([ramp * np.nan])


def test_float32_quantization_cannot_turn_a_sliver_into_a_blocker():
    # Rescaling can flip a near-collinear face when converted to binary32.
    sliver = [[-392.6, 1877.525, -166.2375], [-406.4477, 1851.2, -166.2375], [-455, 1758.9, -166.2375]]
    data = collision.encode([tiled(1)[0], sliver])
    assert check_collision(data, floor=True)["polygons"] == 1


def test_short_bounds_saturate_but_vertices_do_not():
    source = np.array([[[-50000., 0., 0.], [50000., 0., 0.], [0., 1., 0.]]])
    data = collision.encode(source)
    assert check_collision(data)["clipped_bounds"]
    np.testing.assert_array_equal(collision.triangles(data), source)


def test_flight_halfspaces_and_closed_faces():
    data = collision.box((-5, -3, -2, 6, 7, 9))
    assert len(data) == 709
    assert check_collision(data, flight=True)["contents"] == 0x4000
    assert not len(collision.triangles(data, contents=1))
    faces = collision.triangles(data)
    assert len(faces) == 12
    a, b, c = faces.transpose(1, 0, 2)
    assert ((np.cross(b-a, c-a) * (a - np.array([.5, 2., 3.5]))).sum(axis=1) > 0).all()
    with pytest.raises(ValueError):
        check_collision(edit(data, len(data)-8, "f", 9.), flight=True)
    with pytest.raises(ValueError):
        collision.box((0, 1, 2, 3, 4, 2))


def test_detect_hidden_occupants_spans_cycles_vertices_and_open_edges():
    data = collision.encode(tiled(2))
    body = 65 + 32

    def table(i):
        return body + field(data, body + 40 + 8*i)

    for offset, fmt, value in (
        (24, "B", 1), (49, "I", 0x9401), (57, "I", 0xffffffff), (body+108, "I", 2),
        (body+40, "I", 111), (body+36, "I", 0x80000001),
        (table(0), "h", 0), (table(1), "H", 65535), (table(2), "I", 0x400),
        (table(2)+8, "I", 42), (table(3)+12, "B", 1), (table(3)+13, "B", 2), (table(4), "H", 0x8000),
        (table(5), "H", 65535), (table(6), "f", np.nan),
    ):
        with pytest.raises(ValueError):
            check_collision(edit(data, offset, fmt, value))


def elbow():
    # Two air cells. A missing quadrant must classify as void.
    planes = ((1, 0, 0, 0), (1, 0, 0, 512), (0, 1, 0, 256), (0, 1, 0, -256),
              (0, 0, 1, 0), (0, 0, 1, -256), (1, 0, 0, -256), (0, 1, 0, 0))
    topology = ((0, 7, 2), (1, 3, 0), (2, 4, 0), (3, 0, 5), (4, 6, 0), (5, 0, -1),
                (6, 0, 8), (7, 9, 0), (3, 0, 10), (4, 11, 0), (5, 0, -2))
    nodes = [(planes[p], front, back) for p, front, back in topology]
    # Input may have the reverse winding. The writer orders it against the BSP.
    portals = [(2, 1, ((0, 0, 0), (0, 256, 0), (0, 256, 256), (0, 0, 256)))]
    return acoustic.encode((), nodes, portals, (1, 1))


def test_sound_empty_and_attached_postmerge():
    data = acoustic.encode((-512, -256, 0, 0, 256, 256), (), (), (1,))
    assert len(data) == 240
    assert check_sound(data, witnesses=[(-300, -100, 10)])["post_merge"] == 0
    doors = [(0, -192, 0, 0, 192, 256), (-512, -192, 0, -512, 192, 256),
             (-448, -256, 0, -64, -256, 256), (-448, 256, 0, -64, 256, 256)]
    assert check_sound(data, doors=doors)["post_merge"] == 4
    with pytest.raises(ValueError):
        check_sound(data, doors=[(-480, -96, 0, -480, 96, 256)])  # both sides in air
    with pytest.raises(ValueError):
        check_sound(data, doors=[(256, -96, 0, 256, 96, 256)])  # both sides in void


def test_bad_partition_cannot_reach_the_writer():
    plane = (1, 0, 0, 0)
    for nodes in ((), [(plane, -1, 1)], [(plane, -1, -1)], [(plane, -2, 2)]):
        with pytest.raises(ValueError):
            acoustic.encode((-128, -128, 0, 128, 128, 256), nodes, (), (0, 1))


def test_sound_elbow_signs_and_cutout():
    data = elbow()
    result = check_sound(data, witnesses=[(-300, -100, 10), (40, 100, 10)])
    assert result["portals"] == 1 and result["areas"] == 2
    with pytest.raises(ValueError):
        check_sound(data, witnesses=[(40, -100, 10)])
    offset = 4
    spans = []
    for stride in (16, 12, 4, 16, 4, 8, 8):
        spans.append(offset + 4)
        offset += 4 + field(data, offset)*stride
    for start, fmt, value in ((4, "I", 0xffffffff), (spans[0], "f", 2),
                              (spans[1]+12, "f", np.nan), (spans[2], "i", 0),
                              (spans[3]+26, "h", 111), (spans[4], "i", 1),
                              (spans[5]+14, "H", 2), (spans[6]+12, "h", 1)):
        with pytest.raises(ValueError):
            check_sound(edit(data, start, fmt, value))


@pytest.mark.parametrize("count,expected", [(1, 104), (2, 2244), (4, 5020)])
def test_ambient_signed_rgb_triplets(count, expected):
    positions = [(128*(2*(i&1)-1), 128*(2*(i>>1)-1), 64) for i in range(count)]
    rgb = [(0.02, -0.01, 0.005)+(0.,)*24]*count
    data = ambient.encode(positions, rgb)
    assert len(data) == expected
    assert check_ambient(data)["samples"] == count
    assert data[-60:] == struct.pack(">27e3h", *rgb[-1], *positions[-1])


def test_ambient_shared_tree_expansion_has_a_budget():
    sample = ambient.encode([(0, 0, 0)], np.ones((1, 27)))[-60:]
    chain = b"".join(struct.pack(">8I", *([j] * 8)) for j in (*range(1, 9), 0x40000000))
    data = struct.pack(">III", 0x21155702, 9, 1) + chain + sample
    with pytest.raises(ValueError, match="expansion"):
        check_ambient(data)


def test_ambient_rejects_bad_graph_and_fields():
    data = ambient.encode([(-64, 0, 32), (64, 0, 32)], [[0.01]*27]*2)
    for offset, fmt, value in ((4, "I", 0xffffffff), (12, "I", 0), (12, "I", 0x40000002),
                               (12, "I", 0x80000000), (len(data)-60, "H", 0x7e00)):
        with pytest.raises(ValueError):
            check_ambient(edit(data, offset, fmt, value))
    for pos in ([(0, 0, 0)]*2, [(32768, 0, 0)], [(0, .5, 0)]):
        with pytest.raises(ValueError):
            ambient.encode(pos, np.ones((len(pos), 27)))


@pytest.mark.parametrize("data,check", [
    (elbow(), check_sound),
    (collision.encode(tiled(1)), check_collision),
    (ambient.encode([(-64, 0, 32), (64, 0, 32)], [[0.01]*27]*2), check_ambient),
])
def test_every_short_prefix_and_trailer_is_rejected(data, check):
    for i in range(len(data)):
        with pytest.raises(ValueError):
            check(data[:i])
    with pytest.raises(ValueError):
        check(data + b"x")


@pytest.fixture(scope="module")
def stock():
    try:
        return StockIndex(resolve_local_path("DOOM_INSTALL"))
    except (FileNotFoundError, RuntimeError) as exc:
        pytest.skip(f"Requires installed DOOM 2016 archives: {exc}")


@pytest.mark.mounted
def test_stock_multilevel_floor_is_ccw(stock):
    name = "maps/modules/ind_dlc/ind_totally_blank_room_4x/ind_totally_blank_room_4x_floor_collision.bcm"
    tris = collision.triangles(stock.read(name))
    np.testing.assert_allclose(np.unique(_pick_hits(tris, (10, 11))), [0, 3360])


@pytest.mark.mounted
def test_mounted_basin_binary_profile(stock):
    prefix = "maps/game/mp/mp_basin/mp_basin/"
    world = stock.read(prefix + "_combo/world.bcm")
    result = check_collision(world, stock=True)
    assert result["polygons"] == 1021010
    assert result["peak_scratch"] == 640
    assert not result["contents"] & 0x9400
    faces = collision.triangles(world, contents=9)
    a, b, c = faces.transpose(1, 0, 2)
    normal = np.cross(b-a, c-a)
    floor = faces[normal[:, 2] >= .7 * np.linalg.norm(normal, axis=1)]
    assert len(floor) == 145096
    data = collision.encode(floor)
    assert check_collision(data, floor=True)["floor_pick_rays"] > 1
    snd = check_sound(stock.read(prefix + "mp_basin.sbsp"), stock=True)
    assert (snd["areas"], snd["portals"]) == (455, 1701)
    sh = check_ambient(stock.read(prefix + "mp_basin.ambientsh"), stock=True)
    assert (sh["nodes"], sh["samples"]) == (7600, 301)
