import struct
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from mounts.cod_waw.codwaw.read.fastfile import FastFile, unlinker
from mounts.cod_waw.codwaw.read.impact import SURFACES, bullet_impacts, compact_impact_table
from mounts.cod_waw.codwaw.source import SOURCE
from mounts.sdk.core.sources import SourceError
from mounts.sdk.doom2016.image import bimage, decalatlas


def test_compact_surface_table_resolves_slots_and_preserves_source_nulls():
    stub = b"\xff" * 4 + bytes(32) + b",test/hit\x00"
    data = bytearray(stub + b"\xff" * 8 + b"\x00" + bytes(16 * 35 * 4))
    offset = len(stub) + 9
    struct.pack_into("<I", data, offset + 35 * 4 + 9 * 4, 0x80000011)
    zone = FastFile(bytes(data), 0, (), (), ((26, 0xfffffffe), (27, 0xfffffffe)), 0)
    rows = compact_impact_table(zone, ["test/hit"])
    assert len(rows) == 16 and all(len(row) == len(SURFACES) for row in rows)
    assert rows[0]["glass"] is None and rows[1]["glass"] == "test/hit"
    struct.pack_into("<I", data, offset, 0x80000aff)
    with pytest.raises(ValueError, match="Unknown T4 impact"):
        compact_impact_table(replace(zone, payload=bytes(data)), ["test/hit"])
    with pytest.raises(ValueError, match="16 impact rows"):
        compact_impact_table(replace(zone, payload=zone.payload[:-1]), ["test/hit"])


def test_decal_atlas_decodes_independently_and_preserves_alpha():
    rgba = np.zeros((8, 12, 4), dtype=np.uint8)
    rgba[..., 2] = 254
    rgba[..., 0] = np.arange(12, dtype=np.uint8) * 20
    rgba[..., 3] = rgba[..., 0]
    texture = bimage.parse(decalatlas.cook(Image.fromarray(rgba)))
    assert texture.fmt == bimage.FMT_BC7 and texture.tex_filter == 5
    assert [(m.width, m.height) for m in texture.mips] == [(12, 8), (6, 4)]
    for m in texture.mips:
        assert len(m.data) == 16 * ((m.width + 3) // 4) * ((m.height + 3) // 4)
    decoded = np.array(Image.frombytes("RGBA", (12, 8), texture.mips[0].data, "bcn", 7))
    assert np.abs(rgba.astype(int) - decoded).max() <= 3


def test_lifetime_curve_retains_midpoint_smoke_and_shares_identical_tables(tmp_path):
    from mounts.cod_waw.codwaw.effects import _curve, _particle_file
    stage = {"alpha": _curve([0., 0.8, 0.]), "other": _curve([0., 0.8, 0.])}
    _particle_file(tmp_path, "particles/hit", [stage], 500)
    table, = (tmp_path / "decls/table").rglob("*.decl")
    assert "0.5:1" in table.read_text()
    body = (tmp_path / "particles/hit.decl").read_text()
    assert body.count("tableIdx = 0;") == 2 and 'tableDecls = {' in body


def test_retail_impact_graph_maps_normal_and_exit_independently():
    from mounts.cod_waw.codwaw.read.fx import weapon_effects
    from mounts.cod_waw.codwaw.impactfx import SURFACE_SLOTS
    try:
        folder = SOURCE.locate() / "zone/english"
        unlinker()
    except SourceError as exc:
        pytest.skip(str(exc))
    zones = tuple(folder / (n + ".ff") for n in ("common", "nazi_zombie_factory", "nazi_zombie_factory_patch"))
    if not all(z.is_file() for z in zones):
        pytest.skip("Der Riese zones unavailable")
    rows = bullet_impacts(zones, "bullet_small")
    normal, exit = rows["normal"], rows["exit"]
    assert len(SURFACE_SLOTS) == 36 and set(SURFACE_SLOTS.values()) <= normal.keys()
    assert normal["rock"] == "impacts/small_rock_1" and exit["rock"] == "impacts/small_rock"
    assert normal["water"] == "impacts/small_waterhit" and exit["water"] == "impacts/fx_bullet_water_trail_uw"
    assert exit["flesh_body_nonfatal"] is None and exit["flesh_head_fatal"] == "impacts/flesh_hit_head_fatal_exit"
    roots = {n for row in rows.values() for n in row.values() if n}
    graph = weapon_effects(zones, roots)
    assert len(roots) == 23 and len(graph) == 31
    glass = graph[normal["glass"]].stages
    assert any(s.assets == ("fx_glass_piece01", "fx_glass_piece02") for s in glass)
    assert any(s.kind == "decal" and s.assets[:2] == ("mc/gfx_impact_glass01", "wc/gfx_impact_glass01")
               for s in glass)
    head = graph[exit["flesh_head_fatal"]].stages
    assert sum(s.impact == "impacts/flesh_hit_splat" for s in head) == 2


def test_first_person_tracer_override_requires_the_source_profile():
    from mounts.cod_waw.codwaw.impactfx import hide_first_person_tracers
    assert hide_first_person_tracers(.2, 0)
    assert not hide_first_person_tracers(.2, .2)
    assert not hide_first_person_tracers(0, 0)
