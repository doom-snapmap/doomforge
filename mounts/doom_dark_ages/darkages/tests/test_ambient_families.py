from pathlib import Path
import re

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import particles, props
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.model import bmodel


def _entry(name):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    spec = props.load_prop_pack(Path("doomforge/props/dark-ages-cosmic-props.props.json"))
    return next(p for p in spec.props if p.id == name)


@pytest.mark.mounted
def test_source_parent_schedule_emits_visible_crystal_meshes():
    entry = _entry("fx_cosmic_cubes_a")
    with SOURCE.open(entry.resource_group) as catalog, paths.work_directory() as folder:
        (receipt,) = particles.ambient(catalog, folder, entry.id, entry.particles, entry.scale)
        stages = {s["stage"]: s for s in receipt["stages"]}
        doc = parse((folder / f"effects/{entry.id}.decl").read_text()).find("edit", "editEvents")
        actions = {unquote(a.scalar("name")): a for a in items(doc) if a.scalar("type") == '"FX_MODEL"'}
        assert len(actions) == 12
        for cohort, start, life, relay in [
            ("cube_entrance_", 0, 4, "spawn_entrance"),
            ("cube_", 4, 12, "spawn_moving_cubes"),
            ("cube_exit_", 24.98, 4, "spawn_exit"),
        ]:
            assert stages[relay]["status"] == "compiled-relay"
            assert len(stages[relay]["children"]) == 4
            for i in range(1, 5):
                name = f"{cohort}{i}"
                audit, row = stages[name], actions[name]
                assert audit["parent_chain"] == ["spawn", relay]
                assert audit["birth_s"] == pytest.approx(start)
                assert audit["lifetime_s"] == life and audit["root_period_s"] == 17
                assert row.scalar("looping") == "true" and float(row.scalar("duration")) == 17
                assert all(
                    float(row.scalar("delay", axis, default="0")) == pytest.approx(start) for axis in "xy"
                )
                for key in (
                    "offsetTableX",
                    "offsetTableY",
                    "offsetTableZ",
                    "rotateTablePitch",
                    "rotateTableYaw",
                    "rotateTableRoll",
                    "sizeTable",
                ):
                    text = (folder / (unquote(row.scalar(key)) + ".decl")).read_text()
                    assert 1 < text.count(":") <= 64
                    if key == "sizeTable":
                        assert "min 0 " in text and float(re.search(r"max ([\d.e+-]+)", text)[1]) > 0
                assert audit["material_override"] == "art/tiles/stone/crystal_b"
        row = actions["cube_1"]
        shader = (folder / (unquote(row.scalar("modelParms", "customMaterial")) + ".decl")).read_text()
        vt = re.search(r'landpagefile\s+"([^"]+)"', shader)[1]
        assert (folder / (vt + "_sq1.mega2")).stat().st_size > 3_000_000
        path = Path(unquote(row.scalar("modelParms", "modelName"))).with_suffix(".bmodel")
        draws = bmodel.parse_surfaces((folder / path).read_bytes())["surfaces"]
        assert sum(s["ni"] // 3 for s in draws) == 60
        verts = np.frombuffer(b"".join(draws[0]["verts"]), dtype=">f4").reshape(-1, 12)
        assert np.all(np.ptp(verts[:, :5], axis=0) > 0)
        assert np.max(np.ptp(stages["cube_1"]["position_bounds_units"], axis=0)) > 40


@pytest.mark.mounted
@pytest.mark.parametrize(
    "slug,seconds",
    [
        ("fx_vista_energy_a", 10),
        ("fx_pillar_wispy_energy", 2),
        ("fx_pillar_wispy_energy_white", 2),
        ("labyrinth_monolith_lower", 2),
        ("wretch_shrine", 2),
    ],
)
def test_parent_birth_builds_a_visible_per_particle_ribbon(slug, seconds):
    entry = _entry(slug)
    with SOURCE.open(entry.resource_group) as catalog, paths.work_directory() as folder:
        (receipt,) = particles.ambient(
            catalog, folder, entry.id, entry.particles, entry.scale, offset=entry.particle_offset
        )
        stage = next(s for s in receipt["stages"] if s["stage"] == "followerRibbon")
        native = parse((folder / (stage["target_particle"] + ".decl")).read_text()).find("edit", "stages")
        followers = [s for s in items(native) if unquote(s.scalar("stageName")) == "followerRibbon"]
        assert len(followers) == stage["target_stages"] > 0
        assert stage["source_controls"]["follower"]["parent"] == "Leader"
        for s in followers:
            assert s.scalar("orientation", "type") == '"POR_TRAIL"'
            assert int(s.scalar("orientation", "numTrails")) == 18
            assert float(s.scalar("orientation", "segmentLength")) == pytest.approx(seconds / 19)
            alpha = s.find("colorAttributes", "baseColor", "baseColor[3]")
            assert float(alpha.scalar("val0", default="1")) > 0 or float(alpha.scalar("val1", default="0")) > 0
            assert "debug" not in s.scalar("systemProperties", "material")
            assert (folder / (unquote(s.scalar("systemProperties", "material")) + ".decl")).is_file()
            assert stage["source_controls"]["follower"]["sampled_motion_axes"]
            assert max(stage["source_controls"]["follower"]["sampled_motion_range_metres"]) > 0.1
        assert sum(int(s.scalar("systemProperties", "totalParticles")) for s in followers) > 0
