from pathlib import Path
import struct

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages import particles
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.doom_dark_ages.darkages.tests.test_ambient_families import _entry
from mounts.sdk.doom2016.model.particle import STOCK_MAX_PARTICLE_VERTICES


@pytest.mark.mounted
def test_recurring_source_children_respect_native_pools_and_visible_source_materials():
    p=_entry("cosmic_key_podium")
    with SOURCE.open(p.resource_group) as catalog,paths.work_directory() as folder:
        receipt,=particles.ambient(catalog,folder,p.id,p.particles,p.scale,offset=p.particle_offset,angles=p.particle_angles)
        by={s["stage"]:s for s in receipt["stages"]}
        assert all(s["status"]=="native-particle" for s in by.values())
        doc=parse((folder/(by["fog"]["target_particle"]+".decl")).read_text()).find("edit","stages")
        for name,pool,births in [("fog",60,32),("trail",30,8),("sparks",10,32)]:
            b=by[name]["source_controls"]["recurring_child"]
            assert b["parent"]=="parent" and b["particle_pool"]==pool and b["source_births_per_second"]==births
            found=[r for r in items(doc) if unquote(r.scalar("stageName")).split("~")[0]==name]
            assert 0<sum(int(r.scalar("systemProperties","totalParticles")) for r in found)==b["native_slots"]<=pool
            assert all("debug" not in st.scalar("systemProperties","material") for st in found)
            if name=="trail":
                assert all(st.scalar("orientation","type")=='"POR_TRAIL"' for st in found)
                assert max(b["sampled_motion_range_metres"])>0
        fx=parse((folder/f"effects/{p.id}.decl").read_text())
        assert float(items(fx.find("edit","editEvents"))[0].scalar("offset","z"))>70


@pytest.mark.mounted
@pytest.mark.parametrize("slug",["city_portal_a","fx_rect_portal_cosmic","fx_rect_portal_b_rect_always_on","fx_m9_cosmic_realm_a_dmc_gate_portal"])
def test_emitter_splines_keep_both_visible_textured_edges_and_stock_vertex_limits(slug):
    e=_entry(slug)
    with SOURCE.open(e.resource_group) as catalog,paths.work_directory() as out:
        r,=particles.ambient(catalog,out,e.id,e.particles,e.scale,offset=e.particle_offset,angles=e.particle_angles)
        edges=[s for s in r["stages"] if s.get("source_curve")]
        assert len(edges)==2 and edges[0]["source_curve"]!=edges[1]["source_curve"]
        for edge in edges:
            native=parse((out/(edge["target_particle"]+".decl")).read_text()).find("edit","stages")
            stages=[st for st in items(native) if unquote(st.scalar("stageName")) in edge["target_stage_names"]]
            assert len(stages)==edge["target_stages"]>=1
            for row in stages:
                assert row.scalar("orientation","type")=='"POR_XYZ"'
                assert (out/(unquote(row.scalar("systemProperties","material"))+".decl")).exists()
            qs=0; corners=[]
            for mesh in edge["models"]:
                b=(out/mesh["model"]).read_bytes()
                count=struct.unpack_from(">i",b,8)[0]
                assert count==mesh["vertices"]<=STOCK_MAX_PARTICLE_VERTICES
                qs+=count//4
                v=np.frombuffer(b[12:],dtype=">f4").reshape(-1,12);corners.extend(v[:,:5].tolist())
            assert qs==edge["samples"]-1
            span=np.ptp(corners,axis=0)
            assert max(span[:3])>10 and min(span[3:])>.1
        ev=items(parse((out/f"effects/{e.id}.decl").read_text()).find("edit","editEvents"))
        if slug=="city_portal_a":
            assert all(float(row.scalar("rotOffsetAngles","roll"))==90 for row in ev)
            assert all(float(row.scalar("offset","z"))>180 for row in ev)
        else:
            assert all(row.scalar("rotOffsetAngles","roll") is None for row in ev)
