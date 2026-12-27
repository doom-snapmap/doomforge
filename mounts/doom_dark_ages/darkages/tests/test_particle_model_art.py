from collections import Counter
import math
import re
import struct

import numpy as np
import pytest
from PIL import Image

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import particle_model_art
from mounts.doom_dark_ages.darkages.particles import _angle_basis, _particle
from mounts.doom_dark_ages.darkages.read.image import raw_mips
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.units import UNITS_PER_METRE

pytestmark = pytest.mark.mounted


@pytest.fixture(scope="module")
def catalog():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as source:
        yield source


def _table(folder, row, field):
    name = unquote(row.scalar(field))
    text = (folder / (name + ".decl")).read_text()
    low, high = map(float, re.search(r"min (\S+) max (\S+)", text).groups())
    return np.array([(float(t), low + (high - low)*float(v))
                     for t, v in re.findall(r"([\de.+-]+):([\de.+-]+)", text)])


@pytest.mark.parametrize("stage_index,count,vertex_count,tris", [(0,20,496,214), (1,19,336,144)])
def test_waveblast_carries_closed_source_mesh_and_ballistic_rock_instances(catalog, stage_index, count, vertex_count, tris):
    particle = "character/baron/baron_waveblast"
    decl = edit(catalog, "particle", particle)
    stage = items(decl.get("stages"))[stage_index]
    name = unquote(items(decl.get("instances"))[stage_index].scalar("name"))
    with paths.work_directory() as folder:
        rows, receipt = particle_model_art.world_model(catalog, folder, particle, name, stage, 1., {})
        assert receipt["status"] == "native-model"
        assert receipt["target_instances"] == len(rows) == count
        assert "fixed horizontal plane" in receipt["source_controls"]["collision.world"]
        assert "deterministic" in receipt["source_controls"]["variation"]
        model = bmodel.parse((folder / receipt["target_model"]).read_bytes())
        source = catalog.body(catalog.find("staticParticleModel", receipt["source_model"]))
        assert model["ni"] == 3*tris
        assert model["nv"] == struct.unpack_from(">I", source, 4)[0] == vertex_count
        positions = []
        for i, v in enumerate(model["verts"]):
            s = source[8+80*i:8+80*(i+1)]
            p = struct.unpack_from(">3f", v)
            assert p == pytest.approx([x*UNITS_PER_METRE for x in struct.unpack_from(">3f", s)])
            assert v[12:20] == s[32:40]
            assert v[20:32] == s[20:32]
            positions.append(p)
        edges = Counter()
        for tri in zip(*[iter(model["indices"])]*3):
            pts = [tuple(round(x/UNITS_PER_METRE, 4) for x in positions[j]) for j in tri]
            assert len(set(pts)) == 3
            for p, q in zip(pts, pts[1:] + pts[:1]):
                edges[tuple(sorted((p,q)))] += 1
        assert set(edges.values()) == {2}

        atlas = bimage.parse((folder / receipt["target_image"]).read_bytes())
        asset = catalog.find("image", receipt["source_image"])
        assert (atlas.width, atlas.height) == (256, 256)
        for mip, (_, size, data) in zip(atlas.mips, raw_mips(catalog, asset, 256), strict=True):
            lum, alpha, _ = Image.frombytes("RGB", size, data, "bcn", (5, "")).split()
            assert mip.data == Image.merge("RGBA", (lum,lum,lum,alpha)).tobytes()

        starts, airborne = set(), 0
        for i, row in enumerate(rows):
            assert row.scalar("name") == f'"{name}_{i}"'
            assert row.scalar("group") == f'"{name}"'
            assert unquote(row.scalar("modelParms", "customMaterial")) == receipt["target_material"]
            assert unquote(row.scalar("modelParms", "modelName")) == receipt["target_model_ref"]
            life = float(row.scalar("duration"))
            assert 0 < life <= 3.901
            x, y, z = [_table(folder, row, "offsetTable"+axis) for axis in "XYZ"]
            starts.add((x[0,1], y[0,1]))
            assert math.hypot(x[0,1], y[0,1]) <= .501*UNITS_PER_METRE
            size = _table(folder, row, "sizeTable")
            assert .035 - 1e-7 <= size[0,1] <= .065 + 1e-7
            assert size[-1,1] <= size[0,1]
            for axis, speed in (("Roll",4),("Yaw",5)):
                rot = _table(folder, row, "rotateTable"+axis)
                assert (rot[-1,1]-rot[0,1])/life == pytest.approx(math.degrees(speed))
            if z[2,1] > z[1,1] > z[0,1]:
                dt = z[1,0] * life
                accel = (z[2,1]-2*z[1,1]+z[0,1]) / dt**2
                assert accel == pytest.approx(-10*UNITS_PER_METRE, rel=.001)
                airborne += 1
        assert len(starts) == count
        assert airborne > 0


def test_stock_sized_source_mesh_uses_the_ordinary_particle_writer(catalog):
    particle = "character/baron/fire_ball_king_impact"
    stage = items(edit(catalog, "particle", particle).get("stages"))[0]
    with paths.work_directory() as folder:
        assert particle_model_art.world_model(catalog, folder, particle, "impact", stage, 1, {}) is None
        assert not list(folder.iterdir())


@pytest.mark.parametrize("name,expected", [
    ("baron_chaos_parent_01", {"fireblade_vertical1", "fireblade_vertical2"}),
    ("baron_chaos_child_01", {f"fireblade_vertical{i}" for i in range(1,5)}),
    ("scythe_linear_projectile", {"flame3d_bicone", "distortion_bicone"}),
])
def test_projectile_models_keep_authored_motion_texture_and_lifecycle(catalog, name, expected):
    particle = "character/baron/" + name
    with paths.work_directory() as folder:
        rows = []
        receipts = _particle(catalog, folder, particle, True, 1., rows, model_effects=True)
        models = {r["stage"]:r for r in receipts if r["status"] == "native-model"}
        actions = {unquote(row.scalar("group")):row for row in rows if row.scalar("type") == '"FX_MODEL"'}
        assert set(models) == set(actions) == expected
        for record in models.values():
            row = actions[record["stage"]]
            assert record["target_instances"] == 1
            assert row.scalar("originType") == '"FX_ORG_TRACK_POS"'
            assert row.scalar("localOffset") is None
            assert row.scalar("startCondition","item[0]") == '"FX_PROJECTILE_LAUNCH"'
            assert {unquote(x.value) for x in items(row.get("stopCondition"))} == {"FX_PROJECTILE_EXPLODE","FX_PROJECTILE_STOP"}
            assert all((folder/(table + ".decl")).is_file() for table in record["target_tables"])
        if name == "scythe_linear_projectile":
            row = actions["distortion_bicone"]
            assert row.scalar("rotationType") == '"FX_ROT_EXPLICIT_TABLES_LOCAL"'
            assert float(row.scalar("duration")) == .5
            record = models["distortion_bicone"]
            material = (folder / (record["target_material"]+".decl")).read_text()
            assert "stageprogram\tparticledistortion" in material
            atlas = bimage.parse((folder / record["target_image"]).read_bytes())
            assert atlas.fmt == bimage.FMT_BC3
            original = raw_mips(catalog,catalog.find("image",record["source_image"]),max(atlas.width,atlas.height))
            assert [m.data for m in atlas.mips] == [data for _,dim,data in original if min(dim)>=4]
        elif name == "baron_chaos_parent_01":
            for stage,rate in (("fireblade_vertical1",24),("fireblade_vertical2",20)):
                record = models[stage]
                mat = (folder/(record["target_material"]+".decl")).read_text()
                assert f"temp1\t{rate/64:.9g}" in mat
                assert "smatrix.w" in mat and "tmatrix.w" in mat
            assert float(actions["fireblade_vertical1"].scalar("fadeInTime")) == 1.
        else:
            for stage in expected - {"fireblade_vertical"}:
                row = actions[stage]
                assert (folder/(unquote(row.scalar("sizeTable"))+".decl")).is_file()
                relative = _table(folder,row,"offsetTableY")
                assert relative[0,1] != relative[-1,1]
                # All four authored translations reach their endpoint at 200 ms.
                at_end = np.interp(.2/float(row.scalar("duration")), *relative.T)
                assert at_end == pytest.approx(relative[-1,1])
                assert "final proportions are exact" in models[stage]["source_controls"]["size3D"]


def test_projectile_graph_composes_changing_offsets_and_yaw_in_the_model_tables(catalog):
    with paths.work_directory() as folder:
        rows = []
        graph_roll = np.array([[1,0,0],[0,0,-1],[0,1,0]])
        _particle(catalog, folder, "character/baron/scythe_linear_projectile", True, 1., rows,
                  model_effects=True, model_basis=graph_roll)
        row = next(r for r in rows if r.scalar("group") == '"distortion_bicone"')
        pitch, yaw, roll = [_table(folder,row,"rotateTable"+axis) for axis in ("Pitch","Yaw","Roll")]
        half_turn = np.diag([-1., 1., -1.])
        for t in np.linspace(0,1,65):
            rotation = [np.interp(t,*curve.T) for curve in (pitch,yaw,roll)]
            expected = graph_roll @ half_turn @ _angle_basis([0,-360*t,90]).T @ half_turn
            np.testing.assert_allclose(_angle_basis(rotation), expected, atol=1e-6)
        child = "character/baron/baron_chaos_child_01"
        rows = []
        _particle(catalog,folder,child,True,1.,rows,model_effects=True,model_basis=np.diag([-1,-1,1]))
        row = next(r for r in rows if r.scalar("group") == '"fireblade_vertical1"')
        assert _table(folder,row,"offsetTableY")[[0,-1],1] == pytest.approx(
            np.array([1.2,-.2])*UNITS_PER_METRE)


def test_reflected_impact_skips_its_unspawned_ring(catalog):
    with paths.work_directory() as folder:
        rows = []
        particle = "character/hellknight/hellknight_impact_reflected"
        records = _particle(catalog, folder, particle, False, 1., rows, model_effects=True)
        ref, = [r for r in records if r["stage"] == "ring_mesh"]
        assert ref["status"] == "source-inactive"
        assert not any(r.scalar("group") == '"ring_mesh"' for r in rows)
