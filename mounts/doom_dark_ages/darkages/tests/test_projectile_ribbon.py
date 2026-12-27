"""Check the native attached crown against its mounted source graph and geometry."""

import re

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.particles import projectile_presentation
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit, items, stage_material
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.doom_dark_ages.darkages import projectile_ribbon
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.units import UNITS_PER_METRE

pytestmark = pytest.mark.mounted


def test_mounted_soul_birth_flames_keep_original_clock_controls():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog:
        source=edit(catalog,"particle","character/lostsoul_pain/pe_alert_state")
        stages=items(source.get("stages"))
        for i, duration, width_end, count in ((0,1.25,.75,1),(6,1.,.25,2),(7,1.,.25,2)):
            geometry, timeline, gain=projectile_ribbon._finite(stages[i],.66)
            assert len(geometry["x"]) == 57 and gain > 0
            assert timeline["motion"][0] == duration
            assert timeline["growth"] == [1,1,0,.5,0,1,0]
            assert timeline["diameter"] == [1,1,0,width_end,0,1,4 if i == 0 else 0]
            assert timeline["alpha"][1] == count
            assert timeline["alpha"][-5:] == [0,duration,1,0,15]


def test_mounted_soul_paths_match_source_gpu_parametric_rotation():
    from mounts.doom_dark_ages.darkages.spatial_strip import _curve, _transforms

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog:
        for state in ("pe_angry_state", "pe_attack_state"):
            particle = edit(catalog, "particle", "character/lostsoul_pain/" + state)
            stages = [s for s in items(particle.get("stages")) if s.get("ribbon")]
            assert len(stages) == 8
            for stage in stages:
                count = int(stage.scalar("ribbon", "numKnots"))
                u = np.linspace(0, 1, count)
                point = np.zeros((count, 3))
                for block in ("preTransform", "postTransform"):
                    for op, *channels in _transforms(stage.find("parmTransform", block)):
                        xyz = np.array([projectile_ribbon._sample(channel, u) for channel in channels])
                        if op == "offset":
                            point += xyz.T
                            continue
                        # gpuparticlesimulate opcode 26 builds a quaternion and applies its conjugate.
                        cy, cp, cr = np.cos(np.deg2rad(xyz) / 2)
                        sy, sp, sr = np.sin(np.deg2rad(xyz) / 2)
                        q = np.column_stack((sr*cp*cy-cr*sp*sy, cr*sp*cy+sr*cp*sy, cr*cp*sy-sr*sp*cy))
                        w = cr*cp*cy+sr*sp*sy
                        point += 2*np.cross(np.cross(point, q) + w[:, None]*point, q)
                for offset in filter(None, items(stage.find("offsets", "offsets"))):
                    point += np.array([projectile_ribbon._sample(_curve(offset.get(k), 0), u) for k in "xyz"]).T
                np.testing.assert_allclose(projectile_ribbon._centres(stage, count, 1), point, atol=1e-9)


def table_values(folder, name):
    raw = (folder / (name + ".decl")).read_text()
    low, high = map(float, re.search(r"clamp min (\S+) max (\S+) left", raw).groups())
    keys = np.array([list(map(float, pair.split(":"))) for pair in re.findall(r"[-.\de+]+:[-.\de+]+", raw)])
    np.testing.assert_allclose(keys[:, 0], np.linspace(0, 1, len(keys)), atol=1e-8)
    return low + (high - low) * keys[:, 1]


def test_mounted_soul_held_model_atlases_keep_the_complete_owner_clock():
    import struct
    from mounts.doom_dark_ages.darkages.particle_model_art import world_model
    from mounts.doom_dark_ages.darkages.particles import _source_image
    from mounts.doom_dark_ages.darkages.read.image import raw_mips
    from mounts.sdk.doom2016.model import bmodel

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog, paths.work_directory() as folder:
        for name, grid, window in (("pe_angry_state", (4, 8), 3.), ("pe_attack_state", (8, 8), 20.)):
            particle = "character/lostsoul_pain/" + name
            stage = items(edit(catalog, "particle", particle).get("stages"))[0]
            rows, record = world_model(catalog, folder, particle, name, stage, .66, {},
                                       active_projectile=True, owner_window=window)
            assert record["status"] == "native-model", record
            row, = rows
            assert float(row.scalar("duration")) == window
            assert row.scalar("customRenderParm") == '"gpuparticletexanimparms0"'
            assert list(table_values(folder, unquote(row.scalar("customTable1")))) == [0, window * 32]
            n = np.prod(grid)
            assert list(table_values(folder, unquote(row.scalar("customTable2")))) == [n, n]
            geometry = catalog.body(catalog.find("staticParticleModel", record["source_model"]))
            original_uv = np.array([struct.unpack_from(">ff", geometry, i + 32) for i in range(8, len(geometry), 80)])
            mesh = bmodel.parse((folder / record["target_model"]).read_bytes())
            cooked_uv = np.array([struct.unpack_from(">ff", vertex, 12) for vertex in mesh["verts"]])
            center, scale = 127. / 255., float(np.float16(1.10000002))
            np.testing.assert_allclose(cooked_uv, (original_uv - center) * scale + center, atol=1.e-7)
            material = (folder / (record["target_material"] + ".decl")).read_text()
            assert f"flipbook\t{{ {grid[0]}, {grid[1]} }}" in material
            assert "type\tsoftsurface" in material and "motionmap" not in material and "[temp2]" not in material
            ramp = re.search(r'colourramp\s+"(.*?)\.tga"', material)[1]
            assert bimage.parse((folder / (ramp + ".bimage")).read_bytes()).width == 8
            image = bimage.parse((folder / record["target_image"]).read_bytes())
            parms = edit(catalog, "material2", stage_material(stage)).get("Parms")
            source = _source_image(catalog, unquote(parms.scalar("particletexturemap", "filePath")), "bc5")
            assert image.fmt == 25
            for dst, (_, size, src) in zip(image.mips, raw_mips(catalog, source, max(image.width, image.height))):
                assert (dst.width, dst.height) == size and dst.data == src
            # The final-to-first blend occurs during the first loop and again late in the held stage.
            for t in [(n - .25) / 32, window - .25 / 32]:
                clock = np.interp(t / window, [0., 1.], table_values(folder, unquote(row.scalar("customTable1"))))
                assert clock % n == pytest.approx(n - .25)


def test_model_surface_large_finite_grid_without_depth_and_a_nonblended_sequence():
    from mounts.doom_dark_ages.darkages.particle_model_art import world_model

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog, paths.work_directory() as folder:
        particle = "character/lostsoul_pain/pe_angry_state"
        stage = items(edit(catalog, "particle", particle).get("stages"))[0].copy()
        stage.get("rendering").set("softParticleAlphaScale", "0")
        anim = stage.find("texture", "animation")
        anim.set("numColumns", "16")
        anim.set("startFrameType", '"PSTART_FRAME_CONSTANT_FRAME"')
        anim.set("startFrame", "19")
        for blended in ("true", "false"):
            anim.set("useFrameBlending", blended)
            rows, record = world_model(catalog, folder, particle, "control", stage, .66, {},
                                       active_projectile=True, owner_window=3.)
            assert record["status"] == "native-model", record
            material = (folder / (record["target_material"] + ".decl")).read_text()
            row, = rows
            assert "softdistance" not in material
            if blended == "true":
                assert "flipbook\t{ 16, 8 }" in material and row.get("customTable2") is None
                np.testing.assert_array_equal(table_values(folder, unquote(row.scalar("customTable1"))), [19, 115])
            else:
                assert "stageprogram\tbasicblendtwoside" in material and "flipbook\t" not in material
                assert "smatrix.w" in material and len(record["target_tables"]) == 2


def test_mounted_soul_ribbons_preserve_active_motion_and_texture_flips():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    groups = {"optical": 0, "default-motion-image": 0, "zero-scale": 0}
    flips = {}
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog, paths.work_directory() as folder:
        for state in ("pe_alert_state", "pe_angry_state", "pe_attack_state"):
            stages = items(edit(catalog, "particle", "character/lostsoul_pain/" + state).get("stages"))
            for index, stage in enumerate(stages):
                if not stage.get("ribbon"):
                    continue
                refs, record = projectile_ribbon.emit(catalog, folder, stage, .66)
                material = (folder / (record["target_material"] + ".decl")).read_text()
                metres = 1. if state == "pe_alert_state" else 2.
                assert float(re.search(r"^softdistance\s+(\S+)", material, re.M)[1]) == pytest.approx(metres * UNITS_PER_METRE)
                config = table_values(folder, next(t for t in record["target_tables"] if t.endswith("_config")))
                distance = float(stage.scalar("rendering", "cameraOffset", default="0"))
                flags = 13 if stage.scalar("texture", "u", "flip") else 9
                spatial = any(p.scalar("object","functionOf") == '"FUNCTION_OF_RIBBON_FRACTION"'
                              for p in items(stage.find("color","opacity","modifiers")))
                assert refs and round(config[16]) == (flags | (16 if distance else 0) |
                       (32 if state == "pe_alert_state" else 0) | (64 if spatial else 0))
                assert list(config[17:]) == ([] if state == "pe_alert_state" else [0.])
                offsets = [t for t in record["target_tables"] if t.endswith("_camera")]
                assert bool(offsets) == bool(distance)
                for offset in offsets:
                    pivot = [sum(float(row.scalar(k, "baseValue", default="0")) for row in items(stage.find("offsets", "offsets")) if row) for k in "xyz"]
                    np.testing.assert_allclose(table_values(folder, offset), np.array([*(v*.66 for v in pivot), distance])*UNITS_PER_METRE, atol=2e-6)
                if stage.scalar("texture", "u", "flip"):
                    flips[state, index] = True
                params = edit(catalog, "material2", stage_material(stage)).get("Parms")
                motion = unquote(params.scalar("particlemotionmap", "filePath", default=""))
                scale = [float(params.scalar("particlemotionvectorscale", axis)) for axis in "xy"]
                if not any(scale):
                    groups["zero-scale"] += 1
                elif motion.removesuffix(".tga") == "textures/system/constant_color/black_noalpha":
                    groups["default-motion-image"] += 1
                else:
                    groups["optical"] += 1
                    motion_path = re.search(r'motionmap\s+"(.*?)\.tga"', material).group(1)
                    assert (folder / (motion_path + ".bimage")).is_file()
                    actual = re.search(r'motionscale\s+\{(.*?)\}', material).group(1)
                    np.testing.assert_allclose(list(map(float, actual.split(","))), np.array(scale) / config[:2])
                    continue
                assert "motionmap" not in material and "motionscale" not in material
    assert groups == {"optical": 7, "default-motion-image": 7, "zero-scale": 5}
    assert set(flips) == {("pe_alert_state", 0), ("pe_attack_state", 1)}


def test_mounted_moving_projectile_crown_and_hemisphere():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    name = "projectile_ent/ai/painelemental/lostsoul_linear"
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog, paths.work_directory() as folder:
        actor = actor_edit(catalog, actor_inheritance(catalog, name)[0])
        result = projectile_presentation(catalog, folder, name, actor, None)
        travel, impact = result["inputs"]
        assert (travel["particle"], impact["particle"]) == ("character/lostsoul/angry_state", "character/lostsoul/explosion")
        particle = edit(catalog, "particle", travel["particle"])
        source = items(particle.get("instances"))
        records = travel["stages"]
        assert len(records) == len(source) == 28
        assert [r["stage"] for r in records] == [unquote(s.scalar("name")) for s in source]

        fx = parse((folder / (result["fx_decl"] + ".decl")).read_text())
        events = {unquote(r.scalar("name")): r for r in items(fx.find("edit", "editEvents"))}
        model, *ribbons = records[:10]
        assert (model["status"], model["source_model"], model["source_vertices"], model["triangles"]) == (
            "native-model", "effect/model/half_sphere_02.lwo", 1524, 744)
        model_event = events[model["stage"] + "_0"]
        assert model_event.scalar("type") == '"FX_MODEL"'
        assert model_event.get("rotOffsetAngles") is None and model_event.scalar("localOffset") is None
        # Verify the baked PALIGN_TYPE_EMITTER hemisphere cups upward (+Z) over the forehead.
        from mounts.sdk.doom2016.model import bmodel
        mesh = bmodel.parse((folder / model["target_model"]).read_bytes())
        assert mesh["bmax"][2] > -mesh["bmin"][2]
        image = bimage.parse((folder / model["target_image"]).read_bytes())
        assert (image.width, image.height, image.fmt) == (1024, 2048, 25)
        assert len(model["target_tables"]) == 2
        assert all((folder / (table + ".decl")).is_file() for table in model["target_tables"])
        assert sorted(r["samples"] for r in ribbons) == [25] + [41] * 8
        assert all(r["status"] == "native-ribbon" for r in ribbons)
        for event in [model_event, *(events[r["stage"]] for r in ribbons)]:
            assert event.scalar("startCondition", "item[0]") == '"FX_PROJECTILE_LAUNCH"'
            assert [c.value for c in event.get("stopCondition").children[1:]] == ['"FX_PROJECTILE_EXPLODE"', '"FX_PROJECTILE_STOP"']
            assert event.scalar("looping") == "true" and event.scalar("fadeOutTime") == "0.25"
            assert event.scalar("originType") == '"FX_ORG_TRACK_POS"' and event.scalar("rotationType") == '"FX_ROT_TRACK_AXIS"'

        channels = {}
        for index, r in enumerate(ribbons, 1):
            ev = events[r["stage"]]
            assert ev.scalar("type") == '"FX_RIBBON"' and unquote(ev.scalar("ribbonParms", "declRibbon")) == r["declaration"]
            decl = parse((folder / (r["declaration"] + ".decl")).read_text())
            assert unquote(decl.scalar("edit", "material")) == r["target_material"]
            mat = (folder / (r["target_material"] + ".decl")).read_text()
            assert all(t + "[0]" in mat for t in r["target_tables"])
            image = bimage.parse((folder / r["target_image"]).read_bytes())
            assert "flipbook\t{ 8, 8, 90 }" in mat and r["frame_blending"]
            assert (image.width, image.height, image.fmt) == (2048, 2048, 25)
            curves = {t.rsplit("_", 1)[1]: table_values(folder, t) for t in r["target_tables"]}
            channels[r["stage"]] = curves
            stage = items(particle.get("stages"))[index]
            offset = float(stage.scalar("rendering", "cameraOffset", default="0"))
            keys = {"x", "y", "z", "width", "amplitude"}
            opacity = stage.find("color","opacity","modifiers")
            if opacity:
                keys.add("opacity")
                t = np.linspace(0., 1., r["samples"])
                np.testing.assert_allclose(curves["opacity"],np.cos(t*np.pi/2),atol=1e-7)
            assert set(curves) == keys | {"config"} | ({"camera"} if offset else set())
            assert all(len(curves[key]) == r["samples"] for key in keys)
            if offset:
                assert curves["camera"][3] == pytest.approx(offset * UNITS_PER_METRE)
            angle = stage.scalar("rendering", "viewAngleFade")
            np.testing.assert_allclose(curves["config"], [8, 8, 24, .1, 8, 2, 2, 50*UNITS_PER_METRE, 1000*UNITS_PER_METRE,
                                                        r["samples"],r["samples"],0,0,0,0,0,9 | (16 if offset else 0) | (64 if opacity else 0),
                                                        *([float(angle)] if angle else [])], rtol=2e-6)
        mid = channels["flame_crown_ribbon_mid"]
        unit = .5 * UNITS_PER_METRE
        np.testing.assert_allclose([mid[k][-1] for k in ("x", "y", "z")],
                                   unit*np.array([-2.5, 0, .45+5*np.cos(np.pi/6)]), rtol=1e-6)
        np.testing.assert_allclose(mid["width"][[0, 20, 40]], unit*.5*np.array([0, 7*.625, 7*.25]), rtol=1e-6)
        np.testing.assert_allclose(mid["amplitude"][[0, -1]], [0, 8*.5*unit], rtol=1e-6)
        assert min(channels["flame_crown_ribbon"]["width"]) < 0
