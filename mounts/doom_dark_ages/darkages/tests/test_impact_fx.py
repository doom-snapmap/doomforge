import json
from pathlib import Path
import subprocess

import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import impact_fx, particle_collision
from mounts.doom_dark_ages.darkages.read.image import raw_mips
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.effects.particle_motion import Motion
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.local_paths import resolve_local_path

pytestmark = pytest.mark.mounted


@pytest.fixture(scope="module")
def catalog():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog:
        yield catalog


def test_world_impact_uses_source_stages_and_native_finite_lifetime(catalog):
    with paths.work_directory() as work:
        for source, count, seconds in (
            ("baron_atttack_groundsmash", 9, 2.423),
            ("baron_atttack_groundsmash_ch01", 5, 2.024),
            ("baron_atttack_groundsmash_epic_green", 7, 2.673),
            ("baron_waveblast", 4, 3.899),
        ):
            name = "character/baron/" + source
            action = {"particle": name}
            if source.endswith("epic_green"):
                action["velocity"] = [1., 1., 1.]
            stem, out = impact_fx.write_world_effect(catalog, work, action)
            if "velocity" in action:
                assert out["emitter_velocity"]["unconverted_inheriting_stage_indices"] == []
            assert out["lifetime"] == pytest.approx(seconds)
            assert len(out["stages"]) == count
            assert {r["status"] for r in out["stages"]} <= {"native-particle", "native-light", "native-model"}
            if source == "baron_waveblast":
                models = [r for r in out["stages"] if r["status"] == "native-model"]
                assert sorted(r["target_instances"] for r in models) == [19, 20]
            entity = parse((work / ("entities/" + stem + ".decl")).read_text())
            assert unquote(entity.scalar("inherit")) == "func/fx"
            assert unquote(entity.scalar("edit", "fxEffect")) == out["effect"]
            fx = parse((work / (out["effect"] + ".decl")).read_text())
            for item in items(fx.find("edit", "editEvents")):
                for cond in ("startCondition", "stopCondition"):
                    assert [unquote(v.value) for v in items(item.get(cond))] == ["FX_NONE"]


def test_hard_collision_uses_source_records_and_leaves_other_stages_alone(catalog):
    source = edit(catalog, "particle", "character/baron/baron_atttack_groundsmash")
    debris = items(source.get("stages"))[7]
    motion, limits = Motion(), {}
    particle_collision.apply(debris, motion, limits)
    assert motion.collide_min_life == pytest.approx(.2)
    assert motion.collide_thickness == pytest.approx(metres_to_units(2))
    assert motion.collide_elasticity == motion.collide_restitution == .5
    assert motion.collide_penetration == pytest.approx(metres_to_units(.02))
    assert motion.collide_speed == pytest.approx(metres_to_units(.141))
    assert limits == {"collision.world": "sampled surfaces under and behind the emitter"}
    mesh, limits = Motion(), {}
    particle_collision.apply(items(source.get("stages"))[0], mesh, limits)
    assert not mesh.collides() and not limits
    row = items(debris.find("collision", "collisions"))[0]
    row.set("source", '"PCOLLISION_SOURCE_VOLUME"')
    particle_collision.apply(debris, mesh, limits)
    assert not mesh.collides() and "collision.collisions" in limits


def test_ground_decal_material_delivers_all_three_original_images(catalog):
    original = {"material": "effect/decal/impact/character/gladiator/impact", "normal": [0, 0, 1],
                "size": [3, 3], "emissive": {"r": .80546987, "g": 1.}, "lifetime_ms": 5000,
                "fade_out_ms": 1000, "fade_in_ms": 200, "emissive_ms": 115, "clip_depth": .32}
    with paths.work_directory() as work:
        folder, unit = work / "mod", work / "unit"
        folder.mkdir()
        unit.mkdir()
        (folder / "mod.json").write_text(json.dumps({"name": "Impact", "snapmap-plus": {"format": 2, "salt": "test0001"}}))
        stem, out = impact_fx.write_world_effect(catalog, folder, {"decal": original})
        fx = parse((folder / (out["effect"] + ".decl")).read_text())
        row, = items(fx.find("edit", "editEvents"))
        assert row.scalar("rotationType") == '"FX_ROT_EXPLICIT_ANGLES"'
        assert float(row.scalar("size")) == pytest.approx(metres_to_units(3))
        assert float(row.scalar("decalParms", "depth")) == pytest.approx(metres_to_units(.32))
        assert row.scalar("decalParms", "emissiveLifetime") == "115"
        assert row.scalar("decalParms", "emissiveTint", "w") == "1"
        assert [float(row.scalar(k)) for k in ("duration", "fadeInTime", "fadeOutTime")] == pytest.approx((5., .2, 1.))
        imgs = out["decal"]["images"]
        assert set(imgs) == {"decalnormal", "decalalbedo", "decalspecular"}
        expected = {out["emitter"] + ".decl", out["effect"] + ".decl", out["decal"]["material"] + ".decl"}
        for im in imgs.values():
            name = im["atlas"] + ".bimage"
            expected.add(name)
            blob = bimage.parse((folder / name).read_bytes())
            assert blob.tex_filter == 5 and blob.fmt == bimage.FMT_BC7
            source = raw_mips(catalog, catalog.find("image", im["source"]), max(im["size"]))
            for mip, (_, size, blocks) in zip(blob.mips, source):
                assert (mip.width, mip.height) == tuple(max(x, 4) for x in size)
                assert mip.data == blocks
        cli = Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT")) / "tests/obj/unit_cli.exe"
        if cli.is_file():
            subprocess.run([cli, f"mod={folder}", f"out={unit}", "doom=" + str(resolve_local_path("DOOM_INSTALL")),
                            "names=mods/test0001/" + stem], check=True, capture_output=True)
            stored, = (unit / "units").glob("*.json")
            assert expected == {r["path"] for r in json.loads(stored.read_bytes())["files"]}
