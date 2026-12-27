import math
import re
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.core.package import load
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import gibs, ragdoll_body
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.read.mesh import load_rigged_lod0
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model import capsule
from tools.mods.campaign_revenant_geometry import parse_bcm, validate_area_references


def test_gib_with_many_draws_is_retained_for_material_packing(monkeypatch):
    draws = tuple(SimpleNamespace(name=f"draw{i}") for i in range(65))
    catalog = SimpleNamespace(find=lambda *_: object())
    monkeypatch.setattr(gibs, "actor_inheritance", lambda *_: ([], "jaw_model", None, None))
    monkeypatch.setattr(gibs, "model_binding", lambda *_: (b"{ edit = {} }", "jaw_mesh"))
    monkeypatch.setattr(gibs, "read_ragdoll", lambda *_: object())
    monkeypatch.setattr(gibs, "load_rigged_lod0", lambda *_: (object(), draws))
    wounds = {"jaw_hit": {"spawning": {"spawnEntities": {"num": 1, "item[0]": {"entityDef": "jaw"}}}}}
    assert gibs.read_gibs(catalog, wounds)["jaw"].draws == draws


@pytest.mark.parametrize("radius,half_length", [(100., 0.), (97., 1.8), (13., 75.)])
def test_compound_contact_against_an_analytic_capsule(radius, half_length):
    contact = capsule.build(radius, half_length)
    info = parse_bcm(contact.bcm)
    assert len(info["areas"]) == 8 and info["nodes"] == 7
    mesh, volume = [], 0.
    for area in info["areas"]:
        blob = contact.bcm[area["blob"]:area["blob"]+area["size"]]
        t = area["tables"]
        validate_area_references(blob,t)
        def rows(index, fmt):
            return [struct.unpack_from(fmt,blob,t[index]["offset"]+i*struct.calcsize(fmt)) for i in range(t[index]["count"])]
        vertices = np.array(rows(6, ">3f4x"))
        edges = rows(5, ">2H")
        indices = [v for v, in rows(4, ">H")]
        facets = rows(3, ">6hBBH")
        assert len(vertices) <= 32 and len(edges) <= 32 and len(facets) <= 16
        visits = {}
        for *_, count,start in facets:
            selected = indices[start:start+count]
            segment = [edges[v&0x3fff][::(-1 if v&0x8000 else 1)] for v in selected]
            assert all(a[1] == b[0] for a,b in zip(segment,[*segment[1:],segment[0]]))
            for a,b in segment:
                visits[a,b] = visits.get((a,b),0)+1
            points = vertices[[a for a,b in segment]]
            norm = np.cross(points[1]-points[0],points[2]-points[0])
            assert norm @ (points.mean(axis=0)-vertices.mean(axis=0)) > 0
            for j in range(1,len(points)-1):
                volume += np.linalg.det(points[[0,j,j+1]]) / 6
        assert all(visits[b,a] == visits[a,b] == 1 for a,b in visits)
        mesh.extend(vertices)
    assert volume == pytest.approx(contact.volume, rel=2e-6)
    z = (np.arange(16384)+.5)/8192-1
    angle = np.arange(len(z))*math.pi*(3-math.sqrt(5))
    radial = np.sqrt(1-z*z)
    directions = np.column_stack([radial*np.cos(angle),radial*np.sin(angle),z])
    difference = (directions @ np.array(mesh).T).max(axis=1) - radius - abs(z)*half_length
    assert abs(difference).max() <= contact.error_bound
    assert contact.error_bound < radius*.034


@pytest.mark.mounted
@pytest.mark.parametrize("suffix,count,mass,gravity", [
    ("base/painelemental", 32, 2692., 1.5), ("gore/chainsaw/painelemental_cshorizontal", 34, 2014., 1.8)])
def test_mounted_body_shape_mass_and_constraint_ranges(tmp_path, suffix, count, mass, gravity):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open_package(load("cosmic-elemental")) as catalog:
        model, mesh = model_binding(catalog, "characters/painelemental/"+suffix)
        rig, _ = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        ragdoll = gibs.read_ragdoll(catalog, parse(model.decode()))
    details = []
    assert ragdoll.gravity_factor == pytest.approx(gravity)
    gibs.bind_gravity(tmp_path, "member/", ["figure", "figure_copy"], ragdoll.gravity_factor)
    script = (tmp_path / "scripts/ragdoll_figure.lua").read_text()
    assert 'on.spawn("member/figure", configure)' in script and 'on.spawn("member/figure_copy", configure)' in script
    assert float(re.search(r"ragdoll_gravity\(([^)]+)\)", script)[1]) == pytest.approx(gravity)
    gibs.bind_gravity(tmp_path, "", ["stock"], 1.0)
    assert not (tmp_path / "scripts/ragdoll_stock.lua").exists()
    text, links = gibs._figure(ragdoll, rig, "meshes/test.md6", folder=tmp_path, body_details=details)
    assert len(links) == count-1 and len(details) == count
    assert sum(d["mass_kg"] for d in details) == mass
    assert text.count("inertiaScale (") == count
    paths = re.findall(r'custom\( "([^"]+)\.lwo"',text)
    assert len(paths) == 30 and all((tmp_path/(p+".bcm")).is_file() for p in paths)
    assert max(d["contact_error_bound_m"] for d in details) < .062
    names = {n.casefold(): i for i,n in enumerate(rig.joint_names)}
    for (name, _, tag), row in zip(ragdoll.bodies, details, strict=True):
        inverse = np.asarray(rig.inverse_bind[names[name]]).reshape(3, 4)
        world = np.linalg.inv(np.vstack([inverse, [0, 0, 0, 1]]))
        body = ragdoll_body.from_tag(tag, world)
        points = np.array([tag.read(p, "3f") for p in tag.objects("hkFloat3")])
        centre_m = (world @ (*points.mean(axis=0), 1))[:3]
        np.testing.assert_allclose(body.centre / UNITS_PER_METRE, centre_m, atol=.00011)
        np.testing.assert_allclose(body.basis.T @ body.basis, np.eye(3), atol=2e-5)
        assert np.linalg.det(body.basis) == pytest.approx(1, abs=2e-5)
        if row["source_shape"] == "hknpCapsuleShape":
            axis = world[:3, :3] @ (points[1]-points[0])
            assert abs(body.basis[:,2] @ axis) == pytest.approx(np.linalg.norm(axis), abs=1e-5)
        else:
            assert body.shape == "box"
        density = float(next(l.split()[1] for l in body.lines("collision/test") if "density" in l))
        assert body.volume*density == pytest.approx(body.mass, rel=1e-8)
        assert np.isfinite(body.inertia_scale).all()
    assert len(set(re.findall(r"model (\w+)\(", text))) >= 2
    assert all(r["bind_anchor_difference_m"] < .002 for r in links)
    assert all(r["limits_degrees"][0] <= r["limits_degrees"][1] for r in links if r["type"] == "hinge")
    assert "pyramidLimit" in text
    parents = {r["parent"] for r in links}
    assert all(r["type"] != "fixed" for r in links if r["joint"] in parents)
    assert any(r.get("native_swing") == "locked_ball_and_socket" for r in links)
    for _joint, lo, hi in re.findall(r'hinge "([^"]+)".*?limit ([\d.e+-]+), ([\d.e+-]+), 0, 0', text, re.S):
        assert math.isfinite(float(lo)) and math.isfinite(float(hi))
