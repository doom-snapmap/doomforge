from collections import defaultdict
from pathlib import Path
import re

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import particles
from mounts.doom_dark_ages.darkages.opaque_particles import FRAMES, GRID, SWATCH_HEIGHT, SWATCH_WIDTH
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.read.static_model import lod, lod0
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model import bmodel


@pytest.mark.mounted
def test_opaque_stage_dispatch_preserves_sprite_siblings_and_stationary_island():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    from mounts.doom_dark_ages.darkages import props
    spec = props.load_prop_pack(Path("doomforge/props/dark-ages-cosmic-props.props.json"))
    for slug, expected_sprites in (
            ("fx_cosmic_cubes_b", {"stage", "stage1"}),
            ("fx_cosmic_debris_constant", {"dust", "debris_collision", "large_debris_collision", "large_rock_explosion"}),
            ("fx_cosmic_debris_constant_no_dust", {"dust", "debris_collision", "large_debris_collision", "large_rock_explosion"}),
            ("fx_cosmic_debris_singularity", {"debris_collision", "debris_collision_large"}),
            ("fx_cosmic_singularity_b", {"energy_rings", "distort", "hard_ring", "energy_rings1"}),
            ("fx_dust_debris_falling_subtle_random_fast", {"dust", "debris_collision"})):
        entry = next(p for p in spec.props if p.id == slug)
        with SOURCE.open(entry.resource_group) as catalog, paths.work_directory() as folder:
            receipt, = particles.ambient(catalog, folder, entry.id, entry.particles, entry.scale)
            by_name = {r["stage"]: r for r in receipt["stages"]}
            sprites = {n for n, r in by_name.items() if r["status"] == "native-particle"}
            assert expected_sprites <= sprites
            for name in sprites:
                controls = by_name[name]["source_controls"]
                if "opaqueMesh" in controls:
                    assert controls["opaqueMesh"]["material"] and controls["opaqueMesh"]["material_override"]
            assert all(r.get("reason") for r in by_name.values() if r["status"] == "source-only")
            if slug == "fx_cosmic_singularity_b":
                assert by_name["stage"]["status"] == "native-ribbon"
                assert by_name["rising_large_debris"]["status"] == "native-model"
                island = by_name["rising_large_debris1"]
                assert island["status"] == "native-model" and island["source_lod"] == 0
                assert island["triangles"] == 24755
                data = (folder / Path(island["model"]).with_suffix(".bmodel")).read_bytes()
                assert sum(d["ni"] // 3 for d in bmodel.parse_surfaces(data)["surfaces"]) == island["triangles"]


@pytest.mark.mounted
def test_debris_ring_preserves_mesh_timing_mask_and_independent_spin():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    group = "game/dlc/m18_cosmic_maze/m18_cosmic_maze"
    particle = "maps/dlc_cosmic_maze/cosmic_singularity_debris_ring"
    with SOURCE.open(group) as catalog, paths.work_directory() as folder:
        stage, = particles.ambient(catalog, folder, "ring", [particle], 1.)[0]["stages"]
        source = catalog.find("model", stage["source_mesh"])
        assert sum(len(s.indices) // 3 for s in lod0(catalog, source)) == 963
        assert [len(s.indices) // 3 for s in lod(catalog, source, -1)] == [50, 6]
        assert stage["triangles_per_rock"] == 56
        assert stage["source_albedo"] == "art/design/blockout/black.tga$streamed$mtlkind=albedo"
        assert stage["particles_per_emission"] * stage["lifetime_s"] / stage["cycle_s"] == 500
        rows = items(parse((folder / "effects/ring.decl").read_text()).find("edit", "editEvents"))
        assert len(rows) == 11
        for i, row in enumerate(rows):
            assert row.scalar("type") == '"FX_MODEL"'
            assert row.scalar("rotationType") == '"FX_ROT_EXPLICIT_TABLES_LOCAL"'
            assert row.scalar("duration") == "11"
            assert row.scalar("looping") == "true"
            assert float(row.scalar("delay", "x")) == float(row.scalar("delay", "y")) == i
            assert unquote(row.scalar("modelParms", "modelName")) == stage["model"]
        clk = (folder / (unquote(rows[0].scalar("customTable1")) + ".decl")).read_text()
        assert "min 0 max 64" in clk
        yaws = [(folder / (unquote(row.scalar("rotateTableYaw")) + ".decl")).read_text() for row in rows]
        assert all(t.count(":") <= 64 for t in yaws) and len(set(yaws)) == 11

        material = (folder / (unquote(rows[0].scalar("modelParms", "customMaterial")) + ".decl")).read_text()
        assert "flipbook { 8, 8 }" in material
        texture = Path(re.search(r'transmap\s+"([^"]+)"', material)[1]).with_suffix(".bimage")
        atlas = bimage.parse((folder / texture).read_bytes())
        pixels = np.asarray(bimage.decode_mip(atlas.mips[0].data, atlas.width, atlas.height, atlas.fmt)).reshape(
            atlas.height, atlas.width, 4)
        assert not pixels[:, :, :3].any()
        # The diagonal swatch of each cell carries its own opacity gradient.
        for k in range(FRAMES):
            x, y = (k % GRID) * GRID * SWATCH_WIDTH, (k // GRID) * GRID * SWATCH_HEIGHT
            cell = pixels[y:y + GRID*SWATCH_HEIGHT, x:x + GRID*SWATCH_WIDTH, 3].copy()
            sx, sy = (k % GRID) * SWATCH_WIDTH, (k // GRID) * SWATCH_HEIGHT
            swatch = cell[sy:sy+SWATCH_HEIGHT, sx:sx+SWATCH_WIDTH]
            np.testing.assert_array_equal(swatch[:, 0], np.linspace(0, 255, SWATCH_HEIGHT))
            swatch[:] = 0
            assert not cell.any()

        mesh = (folder / Path(stage["model"]).with_suffix(".bmodel")).read_bytes()
        draws = bmodel.parse_surfaces(mesh)["surfaces"]
        triplets = []
        for draw in draws:
            vertices = np.frombuffer(b"".join(draw["verts"]), dtype=">f4").reshape(-1, 12)
            # One complete authored source rock per block of 56 consecutive triangles.
            triplets.append(vertices[np.array(draw["indices"]).reshape(-1, 3), :5])
        rocks = np.concatenate(triplets).reshape(-1, 56, 3, 5)
        axes = defaultdict(list)
        for rock in rocks:
            u, v = rock[0, 0, 3:]
            k = int(u * GRID) + GRID * int(v * GRID)
            direction = rock[0, 1, :3] - rock[0, 0, :3]
            axes[k].append(direction / np.linalg.norm(direction))
        assert len(axes[21]) == len(axes[45]) == 50
        assert len(axes[1]) < 10
        delta = np.sum(np.array(axes[21]) * axes[45], axis=1)
        assert np.ptp(delta) > .5
