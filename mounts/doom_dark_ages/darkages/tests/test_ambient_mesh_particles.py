from collections import Counter
from pathlib import Path
import re
import struct

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import Node, parse, unquote
from mounts.doom_dark_ages.darkages import ambient_mesh_particles as meshes, particles
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.read.static_model import lod
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.doom_dark_ages.darkages.tests.test_ambient_families import _entry
from mounts.sdk.doom2016.effects.particle_budget import MAX_STAGE_VERTS
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def cyclic(face):
    return min(face[i:]+face[:i] for i in range(3))


def test_native_quad_strips_keep_winding_and_uv_seams():
    # Edges 6,7 are deliberately separate seam vertices and cannot share 0,2.
    original = [(0,1,2), (0,2,3), (6,7,4), (5,6,4)]
    quads = list(meshes.quad_indices(original))
    assert len(quads) == 2
    restored = [tri for a,b,d,c in quads for tri in ((a,b,c),(a,c,d)) if len(set(tri))==3]
    assert Counter(map(cyclic,restored)) == Counter(map(cyclic,original))
    assert list(meshes.quad_indices([0,1,2])) == [(0,1,2,2)]


def test_native_angular_curves_share_only_the_shape(tmp_path):
    ages = np.linspace(0, 1, 64)
    tables = []
    for scale, shift in ((-200., -37.), (540., 67.)):
        row = Node("value", children=[])
        values = shift + scale * (1-ages)**4
        meshes._parameter(row,ages,values,tables,tmp_path)
        assert len(tables) == 1 and row.scalar("tableIdx") == "0"
        pairs = (tmp_path / (tables[0]+".decl")).read_text().split("{")[-1]
        knots = np.array([(float(t),float(y)) for t,y in re.findall(r"([-+.\deE]+):([-+.\deE]+)",pairs)])
        result = float(row.scalar("val0"))*np.interp(ages,*knots.T)+float(row.scalar("val1"))
        np.testing.assert_allclose(result,values,atol=.0001)


@pytest.mark.mounted
@pytest.mark.parametrize(("slug","expected","level","triangles","count"),[
    ("fx_cosmic_debris_constant","debris_collision",4,24,50),
    ("fx_cosmic_cubes_b","stage",0,60,10),
    ("fx_dust_debris_falling_subtle_random_fast","debris_collision",4,24,3),
])
def test_mounted_mesh_shape_timing_and_textured_matched_uvs(slug,expected,level,triangles,count):
    entry = _entry(slug)
    with SOURCE.open(entry.resource_group) as catalog, paths.work_directory() as folder:
        (receipt,) = particles.ambient(catalog,folder,slug,entry.particles,entry.scale)
        s = next(s for s in receipt["stages"] if s["stage"]==expected)
        art = s["opaque_particle"]
        assert (art["lod"],art["source_triangles"],art["births_per_emission"]) == (level,triangles,count)
        source = lod(catalog,catalog.find("model",art["source_mesh"]),level)
        blob = (folder/(art["mesh"]+".pmodel")).read_bytes()
        num, = struct.unpack_from(">I",blob,8)
        assert num == art["vertices"] <= 136
        actual = np.array([struct.unpack_from(">5f",blob,12 + i*48) for i in range(num)])
        want = np.concatenate([np.column_stack([s.positions*UNITS_PER_METRE,s.uvs]) for s in source])
        assert np.min(np.linalg.norm(actual[:,None,:]-want[None,:,:],axis=2),axis=1).max() < 1e-4
        assert np.all(np.ptp(actual[:, :3],axis=0)>0)
        mat = (folder/(art["material"]+".decl")).read_text()
        assert "stageprogram\tparticleshighq" in mat and "skinvmtr" not in mat
        assert f'transmap\t"{art["texture"]}"' in mat
        tex = bimage.parse((folder / Path(art["texture"]).with_suffix(".bimage")).read_bytes())
        assert (tex.width,tex.height)==tuple(art["texture_dimensions"])==(1024,1024)
        pixels = np.asarray(bimage.decode_mip(tex.mips[0].data,tex.width,tex.height,tex.fmt)).reshape(-1,4)
        assert pixels[:,1].min()>=250 and np.ptp(pixels[:,0])>60
        assert art["source_rgb_rmse"] < 6 and art["source_rgb_p95_error"] < 12
        doc = parse((folder/(s["target_particle"]+".decl")).read_text()).get("edit")
        draws = [row for row in items(doc.get("stages")) if unquote(row.scalar("stageName")) in s["target_stage_names"]]
        assert len(draws) == s["target_stages"] and len(s["target_stage_names"]) == count
        periods = {}
        for row in draws:
            sys = row.get("systemProperties")
            assert sys.scalar("totalParticles") == "1" and num <= MAX_STAGE_VERTS
            assert unquote(sys.scalar("material")) == art["material"]
            assert unquote(sys.scalar("staticData")) == art["mesh"]+".lwo"
            red=row.find("colorAttributes","baseColor","baseColor[0]")
            blue=row.find("colorAttributes","baseColor","baseColor[2]")
            assert (red.scalar("tableIdx"),red.scalar("val0")) != (blue.scalar("tableIdx"),blue.scalar("val0"))
            assert row.scalar("orientation","type") == '"POR_XYZ"'
            assert all(row.find("size","size",f"size[{i}]") for i in range(3))
            periods.setdefault(row.scalar("stageName"),[]).append(float(sys.scalar("timeOffset")))
        if slug=="fx_cosmic_debris_constant":
            assert all(np.allclose(np.diff(t),.8) for t in periods.values())
            assert len({row.scalar("initialRotation","initialAngle","initialAngle[0]","val0") for row in draws})==count
            assert {"debris_collision","large_debris_collision","large_rock_explosion"} == {
                s["stage"] for s in receipt["stages"] if s.get("opaque_particle")}
        if slug=="fx_cosmic_cubes_b":
            assert all(len(times)==1 for times in periods.values())
            assert all(row.scalar("systemProperties","particleLife","val0")=="32" for row in draws)
        assert all(doc.find("bounds","b",f"b[{i}]") for i in range(2))
