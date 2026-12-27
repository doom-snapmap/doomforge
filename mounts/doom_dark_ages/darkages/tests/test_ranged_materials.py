"""Compare native projectile blade colour and coverage to the mounted particle shader."""

import re

import numpy as np
import pytest
from PIL import Image

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.particles import _particle
from mounts.doom_dark_ages.darkages.particle_model_art import _material
from mounts.doom_dark_ages.darkages.particle_colour import rendering_stages
from mounts.doom_dark_ages.darkages.read.image import raw_mips, read_mip
from mounts.doom_dark_ages.darkages.read.presentation import edit, items, stage_material
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.graphics.looks import parse_particle_look
from mounts.sdk.doom2016.effects import particle_motion as motion
from mounts.sdk.doom2016.image import bimage

pytestmark = pytest.mark.mounted


@pytest.fixture(scope="module")
def catalog():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as mounted:
        yield mounted


def test_charge_palette_is_decoded_once_for_each_native_program(catalog):
    particle = edit(catalog, "particle", "character/lostsoul_pain/pe_attack_state")
    stage = rendering_stages(particle)[0]
    source_material = stage_material(stage)
    stops = np.array([[59, 32, 79], [69, 35, 88], [80, 39, 97], [90, 42, 105],
                      [101, 46, 114], [114, 50, 126], [141, 61, 151], [168, 71, 177]])
    with paths.work_directory() as folder:
        outputs = []
        for use_mesh in (False, True):
            mat, name, original, _ = _material(catalog, folder, source_material, stage, "charge",
                                                strip_atlas=(8, 8), instance_mesh=use_mesh)
            program = "type\tsoftsurface" if use_mesh else "type\tribbon"
            material = (folder / (mat + ".decl")).read_text()
            assert program in material
            outputs.append(name)
            image = bimage.parse((folder / name).read_bytes())
            mip = next(m for m in image.mips if max(m.width, m.height) == 256)
            source = np.asarray(read_mip(catalog, catalog.find("image", original), 256))
            if not use_mesh:
                ref = re.search(r'colourramp\s+"(.*?)\.tga"', material).group(1)
                ramp = bimage.parse((folder / (ref+".bimage")).read_bytes())
                pixels = np.frombuffer(ramp.mips[0].data, dtype=np.uint8).reshape(8,8,4)
                np.testing.assert_array_equal(pixels[0,:,:3], stops)
                assert image.fmt == 25 and mip.data == next(raw_mips(catalog, catalog.find("image", original), 256))[2]
                continue
            channels = [np.interp(source[..., 0] / 255, np.linspace(0, 1, 8), c / 255) for c in stops.T]
            rgba = np.stack([*(np.rint(255 * x) for x in channels), source[..., 1]], axis=-1).astype("uint8")
            assert Image.fromarray(rgba).tobytes("bcn", 3) == mip.data
        assert outputs[0] != outputs[1]


def test_king_blade_palette_replaces_luminance_and_keeps_coverage(catalog):
    name = "character/baron/king_fire_ball"
    particle = edit(catalog, "particle", name)
    stages = items(particle.get("stages"))
    with paths.work_directory() as folder:
        records = _particle(catalog, folder, name, True, 1., [], model_effects=True)
        seen = set()
        for instance, record in zip(items(particle.get("instances")), records, strict=True):
            if record["status"] != "native-model" or record["target_image"] in seen:
                continue
            seen.add(record["target_image"])
            stage = stages[int(instance.scalar("stageIndex"))]
            knots = items(stage.find("color", "colorGradient", "gradient", "points"))
            times = [float(k.scalar("t", default="0")) for k in knots]
            colours = np.array([[float(k.scalar("color", c, default="1")) for c in "rgba"] for k in knots])
            eight = (np.rint(255*np.array([np.interp(np.linspace(0, 1, 8), times, v) for v in colours.T]))
                     if knots else np.full((4, 8), 255))
            native = bimage.parse((folder / record["target_image"]).read_bytes())
            assert native.fmt == bimage.FMT_RGBA8
            image = catalog.find("image", record["source_image"])
            source = np.asarray(read_mip(catalog, image, max(native.width, native.height)))
            target = np.frombuffer(native.mips[0].data, dtype=np.uint8).reshape(native.height, native.width, 4)
            values = np.arange(256)/255.
            lut = np.array([np.interp(values, np.linspace(0, 1, 8), c/255.) for c in eight])
            ix = source[:, :, 0]
            expected = np.stack([np.rint(255*c[ix]) for c in lut[:3]] + [np.rint(source[:, :, 1]*lut[3][ix])], axis=2)
            np.testing.assert_array_equal(target, expected)
            if knots:
                assert np.any(np.abs(expected[:, :, :3] * (1 - ix[:, :, None]/255.)) > 8)
            else:
                assert np.all(ix == 255)
        assert len(seen) == 2


def test_projectile_wisps_apply_the_alpha_palette_to_eroded_coverage(catalog):
    with paths.work_directory() as folder:
        records = _particle(catalog, folder, "character/baron/baron_chaos_parent_01", True, 1., [], model_effects=True)
        row = next(r for r in records if r["stage"] == "meteor_wisps")
        particle = parse((folder / (row["target_particle"] + ".decl")).read_text()).get("edit")
        target = next(s for s in items(particle.get("stages")) if unquote(s.scalar("stageName")) in row["target_stage_names"])
        assert float(target.scalar("genericParm", "genericParm", "genericParm[1]", "val0")) == pytest.approx(.8)
        reference = unquote(target.scalar("systemProperties", "material"))
        look = parse_particle_look((folder / (reference + ".decl")).read_text())
        assert look.erosion == "yes" and look.colourramp
        pixels = bimage.parse((folder / (look.colourramp[:-4] + ".bimage")).read_bytes())
        table = np.frombuffer(pixels.mips[0].data, dtype=np.uint8).reshape(8, 8, 4)
        assert (table == table[:, :1, :]).all() and (table[0, 0] != table[-1, 0]).any()
        assert "color.colorGradient" not in row["source_controls"]


def test_impact_children_follow_their_own_spark_with_inherited_speed(catalog):
    name = "character/witch/parryable_projectile_impact"
    with paths.work_directory() as folder:
        records = _particle(catalog, folder, name, False, 1., [])
        child = next(r for r in records if "parent_births" in r)
        family = child["parent_births"]
        native = parse((folder / (child["target_particle"] + ".decl")).read_text()).find("edit", "stages")
        stages = items(native)
        parent = next(i for i, s in enumerate(stages) if unquote(s.scalar("stageName")) == family["parent"])
        assert motion.read(stages[parent]).family == -1
        assert stages[parent].scalar("systemProperties", "totalParticles") == "7"
        children = [(i, s) for i, s in enumerate(stages) if unquote(s.scalar("stageName")) in child["target_stage_names"]]
        np.testing.assert_allclose([float(s.scalar("systemProperties", "timeOffset")) for _, s in children], np.arange(1, 9)*.01)
        assert [int(s.scalar("systemProperties", "totalParticles")) for _, s in children] == [7]*7 + [1]
        for i, s in children:
            m = motion.read(s)
            assert m.family - 1000 + i == parent and m.parent_velocity == pytest.approx(.35)
            assert m.accel[2] < 0 and s.scalar("distribution", "type") == '"PDIST_SPHERE"'
            assert s.scalar("systemProperties", "cycles") == "1" and s.scalar("systemProperties", "spawnBunching") == "0"
            assert float(s.scalar("systemProperties", "particleLife", "val0")) == pytest.approx(.2275)
            assert float(s.scalar("systemProperties", "particleLife", "val1")) == pytest.approx(.4725)


@pytest.mark.parametrize("name", ["character/baron/scythe_linear_projectile", "character/battleknight/axe_linear_projectile"])
def test_travelling_discs_use_the_emitter_basis_and_rotate_in_particle_time(catalog, name):
    with paths.work_directory() as folder:
        records = _particle(catalog, folder, name, True, 1., [], model_effects=True)
        discs = [r for r in records if r["stage"] in ("flame_disc", "distortion_disc")]
        assert len(discs) == 2
        for record in discs:
            table = parse((folder / (record["target_particle"] + ".decl")).read_text()).find("edit", "stages")
            native = [row for row in items(table) if unquote(row.scalar("stageName")) in record["target_stage_names"]]
            assert native
            for row in native:
                assert row.scalar("orientation", "type") == '"POR_XYZ"' and row.scalar("orientation", "world") != "true"
                angles = [row.find("initialRotation", "initialAngle", f"initialAngle[{i}]") for i in range(3)]
                for t in np.linspace(0., 1., 9):
                    r, p, y = [np.deg2rad(float(a.scalar("val0")) * (1-t) + float(a.scalar("val1")) * t) for a in angles]
                    native_x = [np.cos(y)*np.cos(p), np.sin(y)*np.cos(p), -np.sin(p)]
                    native_y = [np.cos(y)*np.sin(p)*np.sin(r)-np.sin(y)*np.cos(r),
                                np.sin(y)*np.sin(p)*np.sin(r)+np.cos(y)*np.cos(r), np.cos(p)*np.sin(r)]
                    expected = [90, 180, 55] if record["stage"] == "flame_disc" else [90, 0, -360*t]
                    sr, sp, sy = np.sin(np.deg2rad(expected) / 2)
                    cr, cp, cy = np.cos(np.deg2rad(expected) / 2)
                    q = np.array([sr*cp*cy-cr*sp*sy, cr*sp*cy+sr*cp*sy, cr*cp*sy-sr*sp*cy])
                    w = cr*cp*cy+sr*sp*sy
                    # Render-cache composes the local rotation with the emitter Y half-turn.
                    # The vertex shader inverse-rotates its S and T basis and negates S.
                    half_turn = np.array([0., 1., 0.])
                    q, w = w*half_turn + np.cross(q, half_turn), -q@half_turn
                    axes = np.eye(3)[:2]
                    source = axes + 2*np.cross(-q, w*axes + np.cross(-q, axes))
                    source[0] *= -1
                    np.testing.assert_allclose([native_x, native_y], source, atol=1e-7)
                if record["stage"] == "distortion_disc":
                    assert angles[1].scalar("calcType") == '"PARTICLE_CALC_PARAMETRIC_EVAL"'
                    assert row.scalar("systemProperties", "textureRotate") == '"PTEXTURE_ROTATE_90_CW"'


def test_side_blades_keep_their_primary_plane_and_report_the_secondary_tilt(catalog):
    name = "character/baron/baron_chaos_child_01"
    with paths.work_directory() as folder:
        records = _particle(catalog, folder, name, True, 1., [], model_effects=True)
        layers = [r for r in records if r["stage"] in ("haze", "haze_init", "fireblade_horizontal1")]
        assert len(layers) == 3
        for record in layers:
            assert record["source_controls"]["rotation2"]["angle"]["baseValue"] == "-19"
            table = parse((folder / (record["target_particle"] + ".decl")).read_text()).find("edit", "stages")
            rows = [r for r in items(table) if unquote(r.scalar("stageName")) in record["target_stage_names"]]
            assert rows and all(r.scalar("orientation", "type") == '"POR_XYZ"' for r in rows)
            assert all(r.scalar("initialRotation", "initialAngle", "initialAngle[1]", "val0") == "-90" for r in rows)
