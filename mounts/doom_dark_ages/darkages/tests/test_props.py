"""Unit tests for Dark Ages prop porting, multi-group static models, and cineractive clips."""

from __future__ import annotations

from pathlib import Path
import struct

import numpy as np
import pytest

from mounts.doom_dark_ages.darkages import props
from mounts.doom_dark_ages.darkages.read import static_model
from mounts.sdk.doom2016.modfolder import authoring


pytestmark = pytest.mark.unit


def test_only_companion_origin_blockout_cube_is_removed():
    from types import SimpleNamespace

    def cube(material, offset=0, size=.16165):
        corners = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
        faces = []
        for axis in range(3):
            for side in (-1, 1):
                a, b, c, d = np.where(corners[:, axis] == side)[0]
                faces.extend((a, b, c, b, c, d))
        return SimpleNamespace(name="draw", material=material, positions=corners*size+offset,
                               indices=np.array(faces))

    red = "art/design/blockout/red_01"
    marker, rock = cube(red), cube("art/kits/terrain/cliffs/sharp_d")
    assert props._filter_render_surfaces([marker, rock]) == (rock,)
    assert props._filter_render_surfaces([marker]) == (marker,)
    for other in (cube(red, offset=1), cube(red, size=2), cube("art/design/blockout/blue_01")):
        assert props._filter_render_surfaces([other, rock]) == (other, rock)


def _make_v81_asset(groups_spec, levels=1):
    """Build a synthetic multi-group v81 static model header + decoded stream."""
    groups = len(groups_spec)
    header = bytearray(struct.pack("<6I", 0, 0, 0, levels, groups, 0))
    header.extend(bytes(4 * levels))

    stream = bytearray()
    for mat_name, verts, flags in groups_spec:
        mat = mat_name.encode("utf-8")
        vcount = len(verts)
        indices = np.arange(vcount, dtype="<u2")
        lo = verts.min(axis=0)
        hi = verts.max(axis=0)
        span = float(max((hi - lo).max(), 1e-4))
        qxyz = np.rint((verts - lo) / span * 65535.0).astype("<u2")
        xyz4 = np.zeros((vcount, 4), dtype="<u2")
        xyz4[:, :3] = qxyz
        nrm = np.full((vcount, 8), 128, dtype="u1")
        nrm[:, 2] = 255
        uv = np.zeros((vcount, 2), dtype="<u2")
        stride = 20 + (4 if flags[0] & 8 else 0) + (4 if (flags[1] & 0x80) or (flags[3] & 0x20) else 0)
        extra = bytes(vcount * (stride - 20 + (4 if flags[3] & 64 else 0) + (8 if flags[3] & 8 else 0)))
        chunk = bytearray()
        chunk.extend(verts.astype("<f4").tobytes() if flags[0] == 0x1d else xyz4.tobytes())
        chunk.extend(bytes(-len(chunk) % 8))
        chunk.extend(nrm.tobytes())
        chunk.extend(uv.tobytes())
        chunk.extend(extra)
        chunk.extend(indices.tobytes())
        chunk.extend(bytes(-len(chunk) % 8))
        stream.extend(chunk)

        header.extend(struct.pack("<I", len(mat)))
        header.extend(mat)
        rec = bytearray(112)
        struct.pack_into("<II", rec, 20, vcount, len(indices))
        struct.pack_into("<4B", rec, 40, *flags)
        struct.pack_into("<13f", rec, 44, *lo, *hi, *lo, span, 0.0, 0.0, 1.0)
        header.extend(rec)
        header.extend(struct.pack("<I", 1) * (levels-1))

    header.extend(struct.pack("<4I", 4, len(stream), len(stream), 0))
    header.extend(bytes(16 * (levels-1)))
    return bytes(header), bytes(stream)


@pytest.mark.parametrize("levels", [1, 5])
def test_static_model_lod0_multigroup_and_vpaint(monkeypatch, levels):
    v0 = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    v1 = np.array([[0.0, 0.0, 2.0], [2.0, 0.0, 2.0], [0.0, 2.0, 2.0]], dtype=np.float32)
    header, stream = _make_v81_asset([
        ("art/kits/cosmic/mat_a", v0, (0x3c, 0, 2, 1)),
        ("art/kits/cosmic/mat_b", v1, (0x3c, 0, 2, 0x21)),
        ("art/kits/cosmic/mat_c", v1, (0x3c, 0x80, 0, 1)),
        ("art/kits/cosmic/mat_d", v0, (0x3c, 0, 2, 0x61)),
        ("art/kits/cosmic/mat_e", v1, (0x3c, 0x80, 0, 9)),
        ("art/kits/cosmic/mat_f", v1, (0x1d, 0x80, 0, 1)),
        ("art/kits/cosmic/mat_g", v0, (0x1d, 0, 2, 1)),
    ], levels)

    class _Entry:
        name = "art/kits/cosmic/test.lwo"
        asset_type = "model"
        resource_version = 81
        stream_hash = 0x1234

    class _Archive:
        path = Path("fake/dir/test.resources")

    class _Asset:
        entry = _Entry()
        archive = _Archive()

    class _Catalog:
        def body(self, _asset):
            return header

        def decoder(self, packed, decoded, _kind):
            assert len(packed) == decoded
            return packed

    monkeypatch.setattr(static_model, "read_chunk", lambda *_a, **_k: stream)
    surfaces = static_model.lod0(_Catalog(), _Asset())
    assert [s.material for s in surfaces] == [f"art/kits/cosmic/mat_{x}" for x in "abcdefg"]
    for s, expected in zip(surfaces, [v0,v1,v1,v0,v1,v1,v0], strict=True):
        assert np.allclose(s.positions, expected, atol=1e-3)
        assert np.all(s.normals[:, 2] > .999)
        assert np.array_equal(s.indices, [0,1,2])


def test_animated_prop_decls_use_clean_author_layout():
    entry = props.PropEntry(
        id="giant_caco",
        name="Giant Cosmic Cacodemon",
        description="A towering cosmic leviathan.",
        kind="animated",
        resource_group="game/sp/m10_cosmic_b/m10_cosmic_b",
        source_model="characters/cacodemon_giant/base/cacodemon_giant",
        animations=(
            props.PropAnim("idle", "Hover Idle", "md6/idle.md6anim", True),
            props.PropAnim("float", "Drifting Flight", "md6/float.md6anim", True),
        ),
    )
    salt = "k8csmprp"
    strings: dict[str, str] = {}
    ent = props._animated_entity_decl(entry, salt)
    tpl = props._animated_template_decl(entry, (128.0, 128.0, 128.0))
    insp = props._anim_inspector_decl(entry.id, entry.animations, strings)
    act_ent = props._animated_set_anim_entity_decl(entry)
    act_sedef = props._animated_set_anim_sedef_decl(entry)
    web = props._animated_animweb(
        f"meshes/{entry.id}.md6",
        [("idle", "ambient/idle", True), ("float", "ambient/float", True)],
        editor_states=True,
    )

    for text in (ent, tpl, insp, act_ent, act_sedef, web):
        assert "mods/" not in text, f"Author text must not hardcode mods/<salt>/: {text}"

    assert 'class = "idAnimated_AnimWeb_Coop";' in ent
    assert "echoModel" not in ent
    assert "isEchoModel" not in tpl
    idx_a = props._animated_snap_entity_index(salt, entry.id)
    idx_b = props._animated_snap_entity_index(salt, "armada_tentacle")
    assert idx_a != idx_b and idx_a >= 100_000 and idx_b >= 100_000
    assert f"snapEntityIndex = {idx_a};" in ent
    assert 'animWebDecl = "decls/animweb/props/giant_caco_editor";' in tpl
    assert 'item[5] = "decls/snapeditorentitydef/actions/giant_caco_set_anim";' in tpl
    assert strings == {"giant_caco_anim_idle": "Hover Idle", "giant_caco_anim_float": "Drifting Flight"}

    # Verify Snapmap+ forward rewrite maps author names to the expected engine namespace.
    rewritten_ent = authoring.engine_text(salt, ent, set(strings))
    assert f'model = "mods/{salt}/giant_caco.md6";' in rewritten_ent
    assert f'webDecl = "mods/{salt}/props/giant_caco_play";' in rewritten_ent
    assert f'initialAnimWebPath = "mods/{salt}/props/giant_caco_play/ambient/idle";' in rewritten_ent

    rewritten_insp = authoring.engine_text(salt, insp, set(strings))
    assert f'displayName = "#str_{salt}_giant_caco_anim_idle";' in rewritten_insp
    assert f'previewValue = "mods/{salt}/props/giant_caco_editor/ambient/idle";' in rewritten_insp
    assert f'value = "mods/{salt}/props/giant_caco_play/ambient/float";' in rewritten_insp


def test_static_prop_decls_solid_and_nonsolid():
    solid_entry = props.PropEntry(
        id="cosmic_pillar",
        name="Cosmic Pillar",
        description="A solid basalt pillar.",
        kind="static",
        resource_group="game/sp/m9_cosmic_a/cosmic_a",
        source_model="art/kits/cosmic/city/city_pillar_a.lwo",
        solid=True,
    )
    nonsolid_entry = props.PropEntry(
        id="cosmic_tendril",
        name="Cosmic Tendril",
        description="A creeping tendril.",
        kind="static",
        resource_group="game/sp/m9_cosmic_a/cosmic_a",
        source_model="art/kits/cosmic/city/city_tendril_a.lwo",
        solid=False,
    )
    solid_ent = props._static_entity_decl(solid_entry, ((-10, -3, -8), (40, 15, 2)))
    nonsolid_ent = props._static_entity_decl(nonsolid_entry)
    assert 'type = "CLIPMODEL_BOX";' in solid_ent
    clip = props.decltext.parse(solid_ent).find("edit", "clipModelInfo")
    assert [float(clip.get("size").scalar(k)) for k in "xyz"] == [50, 18, 10]
    assert [float(clip.get("offset").scalar(k)) for k in "xyz"] == [15, 6, -8]
    assert "dynamicObstacle = true;" in solid_ent
    assert "CLIPMODEL_AUTO" not in nonsolid_ent
    assert "isSolid = false;" in nonsolid_ent
    assert "isSolid" not in props._static_template_decl(nonsolid_entry, (64.0, 64.0, 64.0))


def test_dark_ages_cosmic_props_manifest_integrity():
    from tools.mods import campaign_tile_descriptions as ctd

    manifest = Path(__file__).resolve().parents[2] / "packs" / "dark-ages-cosmic-props.props.json"
    spec = props.load_prop_pack(manifest)
    assert spec.id == "dark-ages-cosmic-props"
    assert spec.salt and spec.salt != "exo5mlm7"
    assert spec.salt == "k8csmprp"
    assert len(spec.props) == 461
    assert len(spec.skies) == 4 and all(s.source_image and s.resource_group for s in spec.skies)
    assert sum(p.kind == "fx" for p in spec.props) == 38
    assert sum(bool(p.particles) and p.kind != "fx" for p in spec.props) == 11
    merged = {p.id: len(p.attachments) for p in spec.props if p.attachments}
    assert sum(merged.values()) == 33
    assert merged.items() >= {
        "cosmic_pillar_b": 1, "cosmic_pillar_c": 1, "cosmic_monolith_citadel": 1, "sewer_eyes_tower": 9,
        "maze_oracle": 2, "lantern_hanging_a": 2, "door_finger_a": 1}.items()
    companions = {a.source_model for p in spec.props for a in p.attachments}
    assert not companions.intersection(p.source_model for p in spec.props)
    assert set(spec.tabs) == {"cosmic-props", "cosmic-fx"}
    for p in spec.props:
        assert p.tab in spec.tabs
        problems = ctd.check(p.description)
        assert not problems, f"{p.id}: description failed Toybox check: {problems} ({p.description!r})"
        assert p.kind in ("static", "posed_static", "animated", "fx")
        if p.kind == "fx":
            assert not p.source_model and p.particles and p.tab == "cosmic-fx"
            assert min(p.fx_size) > 0 and not p.solid
        if p.kind == "animated":
            assert len(p.animations) >= 1
            if len(p.animations) > 1:
                assert "Properties" in p.description or "Set Animation" in p.description, (
                    f"{p.id}: multi-animation prop should mention Properties or Set Animation"
                )
        assert "art/skies/" not in p.source_model.lower()


def test_skin_layers_mip_cache_dedups_and_bounds_memory():
    from mounts.doom_dark_ages.darkages.skin_layers import MipCache

    cache = MipCache(max_bytes=128)
    calls = []

    def make(tag, nbytes):
        calls.append(tag)
        return np.zeros(nbytes, dtype=np.uint8)

    a1 = cache.get_or_load(("a", 0), lambda: make("a", 64))
    a2 = cache.get_or_load(("a", 0), lambda: make("a", 64))
    assert a1 is a2 and calls == ["a"]
    cache.get_or_load(("b", 0), lambda: make("b", 64))
    cache.get_or_load(("c", 0), lambda: make("c", 64))
    # Byte budget (128) evicted ("a", 0) when ("c", 0) was added.
    cache.get_or_load(("a", 0), lambda: make("a2", 64))
    assert calls == ["a", "b", "c", "a2"]


def test_write_member_bakes_level0_once_and_downsamples_mips(monkeypatch, tmp_path):
    from mounts.doom_dark_ages.darkages import materials
    from mounts.doom_dark_ages.darkages.gore import Tile
    from mounts.sdk.doom2016.vt import mega2

    tile = Tile(0, 0, 128, 128, (1, 1))
    tiles = materials.Atlas({"mat_a": tile})
    tiles.owners = {"mat_a": tile}
    tiles.maps = {"mat_a": {}}
    tiles.cutoffs = {"mat_a": 0.5}
    tiles.lights = {"mat_a": ((1.0, 1.0, 1.0), 0.0)}
    tiles.bloom_tints = {"mat_a": (1.0, 1.0, 1.0)}
    tiles.blends = {"mat_a": None}
    tiles.source_terms = {"mat_a": {"passes": {}}}
    tiles.cells = [(level, 0, 0) for level in range(12)]

    plane_calls = []

    def fake_planes(_cat, _maps, size, _cutoff, **_kw):
        plane_calls.append(size)
        arr = np.zeros((3, size[1], size[0], 4), dtype=np.uint8)
        arr[0, :, :, :3] = 200
        arr[0:2, :, :, 3] = 128
        arr[2, :, :, 2] = 255
        return arr

    monkeypatch.setattr(materials, "_planes", fake_planes)
    out = tmp_path / "test_sq1.mega2"
    materials._write_member(None, tiles, out)
    # Only L0 comes from source textures. The product builds all eleven upper levels.
    assert plane_calls == [(128, 128)]
    proof_dir = tmp_path / "verified" / ".build"
    proof_dir.parent.mkdir()
    proof = mega2.verify_canonical(out, build_dir=proof_dir)
    assert (proof_dir / "pyramid" / f"{proof['sha256']}.cache").is_file()
    assert (proof["l0"], proof["pages"], proof["bytes"]) == (1, 12, out.stat().st_size)
    member = mega2.Member(out)
    try:
        assert member.page_count == 12
    finally:
        member.data.close()


def test_cache_slot_handles_windows_extended_path_prefix(monkeypatch, tmp_path):
    from mounts.doom_dark_ages.darkages import materials
    from mounts.doom_dark_ages.darkages.gore import Tile

    monkeypatch.setattr(materials.paths, "home", lambda: tmp_path)
    stage = tmp_path / "cache" / "cosmic-elemental" / "mods" / ".staging"
    stage.mkdir(parents=True)
    prefixed = Path(f"\\\\?\\{stage.resolve()}") / "test_sq1.mega2"
    tile = Tile(0, 0, 128, 128, (1, 1))
    tiles = materials.Atlas({"mat_a": tile})
    tiles.owners = {"mat_a": tile}
    tiles.maps = {"mat_a": {}}
    tiles.cutoffs = {"mat_a": 0.5}
    tiles.lights = {"mat_a": ((1.0, 1.0, 1.0), 0.0)}
    tiles.bloom_tints = {"mat_a": (1.0, 1.0, 1.0)}
    tiles.blends = {"mat_a": None}
    tiles.source_terms = {"mat_a": {"passes": {}}}
    tiles.cells = [(0, 0, 0)]
    cached_mega, cached_meta = materials._cache_slot(prefixed, tiles, False)
    assert cached_mega is not None and cached_meta is not None
    assert cached_mega.parent == tmp_path.resolve() / "cache" / "_shared" / "vt-members"


def test_rgb_emission_write_image_respects_max_side(monkeypatch, tmp_path):
    from PIL import Image
    from mounts.doom_dark_ages.darkages import materials, rgb_emission

    class _FakeCatalog:
        def find(self, kind, name):
            return (kind, name)

    seen_limits = []

    def fake_read_mips(_cat, _asset, limit):
        seen_limits.append(limit)
        w, h = limit, max(1, limit // 2)
        out = []
        while True:
            out.append(Image.fromarray(np.full((h, w, 3), 180, dtype=np.uint8), mode="RGB"))
            if w == 1 and h == 1:
                break
            w, h = max(1, w // 2), max(1, h // 2)
        return out

    monkeypatch.setattr(rgb_emission, "read_mips", fake_read_mips)
    src = materials.SourceImage("fake/glow", (1024, 512), (1024, 512), 33)
    rel = rgb_emission.write_image(_FakeCatalog(), tmp_path, src, max_side=256)
    assert seen_limits == [256]
    bimage = tmp_path / rel.replace(".tga", ".bimage")
    assert bimage.is_file() and bimage.stat().st_size < 450_000


def test_skin_layers_bake_separable_and_const_fastpath(monkeypatch):
    from PIL import Image
    from mounts.doom_dark_ages.darkages import materials, skin_layers

    class _FakeCatalog:
        def find(self, kind, name):
            return (kind, name)

    rng = np.random.default_rng(7)
    tex_by_name = {
        "mask": np.full((16, 16, 4), (255, 0, 0, 255), dtype=np.uint8),
        "const_h": np.full((1, 1, 4), (128, 128, 128, 255), dtype=np.uint8),
        "alb": rng.integers(40, 220, size=(16, 16, 4), dtype=np.uint8),
        "nrm": np.full((16, 16, 4), (128, 128, 255, 255), dtype=np.uint8),
        "spec": np.full((16, 16, 4), (90, 90, 90, 255), dtype=np.uint8),
    }

    def fake_read_mip(_cat, asset, _max_side):
        arr = tex_by_name[asset[1]]
        return Image.fromarray(arr, mode="RGBA")

    monkeypatch.setattr(skin_layers, "read_mip", fake_read_mip)
    si = lambda n, sz: materials.SourceImage(n, sz, sz, 23)
    detail = skin_layers.Detail(
        channel=0,
        name="layer0",
        layer_weight=1.0,
        height_scale=0.0,
        softness=0.1,
        tiling=(2.0, 2.0),
        height_tiling=(1.0, 1.0),
        maps=(
            ("albedo", si("alb", (16, 16))),
            ("normal", si("nrm", (16, 16))),
            ("specular", si("spec", (16, 16))),
            ("smoothness", si("const_h", (1, 1))),
            ("heightmap", si("const_h", (1, 1))),
        ),
        weights=(0.5, 0.5, 1.0, 1.0, 0.0),
    )
    blend = skin_layers.Blend(
        mask=si("mask", (16, 16)),
        base_height=si("const_h", (1, 1)),
        height_scale=0.0,
        mode=0,
        layers=(detail,),
    )
    planes = np.zeros((3, 32, 32, 4), dtype=np.uint8)
    planes[0, :, :, 3] = 255
    planes[2, :, :, :2] = 128
    planes[2, :, :, 2] = 255
    skin_layers.bake(_FakeCatalog(), planes, blend, mip_cache=skin_layers.MipCache(max_bytes=1 << 20))
    assert planes[0, :, :, :3].mean() > 40.0
    assert planes[1, :, :, 1].mean() > 50.0


def _sample_icon_bimage() -> bytes:
    from PIL import Image
    from mounts.doom_dark_ages.darkages import prop_icons

    return prop_icons.encode_icon_bimage(Image.new("RGBA", (256, 256), (90, 140, 210, 255)))


def test_prop_icon_format2_emission_and_inplace_apply(tmp_path):
    import json
    from mounts.sdk.doom2016.image import bimage

    salt = "k8csmprp"
    blob = _sample_icon_bimage()
    parsed = bimage.parse(blob)
    assert (parsed.width, parsed.height, parsed.fmt) == (256, 256, bimage.FMT_BC3)

    static_entry = props.PropEntry(
        id="cosmic_pillar",
        name="Cosmic Pillar",
        description="A solid monolithic pillar that makes reliable cover in a firefight.",
        kind="static",
        tab="cosmic-monuments",
        resource_group="game/sp/m9_cosmic_a/cosmic_a",
        source_model="art/kits/cosmic/city/city_pillar_a.lwo",
    )
    anim_entry = props.PropEntry(
        id="cosmic_orb",
        name="Cosmic Orb",
        description="A hovering orb. Change its pulse in Properties or with Set Animation.",
        kind="animated",
        tab="cosmic-animated",
        resource_group="game/sp/m9_cosmic_a/cosmic_a",
        source_model="props/cosmic_monolith_sphere/base/cosmic_monolith_sphere",
        animations=(
            props.PropAnim("idle", "Dormant", "md6/idle.md6anim", True),
            props.PropAnim("pulse", "Pulse", "md6/pulse.md6anim", True),
        ),
    )
    spec = props.PropPackSpec(
        id="test-prop-pack",
        name="Test Prop Pack",
        description="Test pack.",
        source_game="doom-the-dark-ages",
        tabs={"cosmic-monuments": "Cosmic Monuments", "cosmic-animated": "Cosmic Animated"},
        props=(static_entry, anim_entry),
        salt=salt,
    )

    # Fallback templates (no custom icon).
    assert "previewImage" not in props._static_template_decl(static_entry, (64.0, 64.0, 128.0))
    assert f'previewImage = "{props.DEFAULT_PROP_ICON}";' in props._animated_template_decl(anim_entry, (64.0, 64.0, 64.0))

    # Build a minimal cooked format-2 mod folder without icons, then apply icons + descriptions in place.
    mod_dir = tmp_path / "cooked_mod"
    for d in ("entities", "editor/strings", "editor/templates"):
        (mod_dir / d).mkdir(parents=True, exist_ok=True)
    (mod_dir / "mod.json").write_text(
        json.dumps({"name": spec.name, "description": "Old.", "snapmap-plus": {"format": 2, "salt": salt}}, indent=2),
        encoding="utf-8",
    )
    (mod_dir / "entities/cosmic_pillar.decl").write_text(
        props._static_entity_decl(static_entry, ((-32, -32, 0), (32, 32, 128))), encoding="utf-8")
    (mod_dir / "entities/cosmic_orb.decl").write_text(props._animated_entity_decl(anim_entry, salt), encoding="utf-8")
    (mod_dir / "editor/templates/cosmic_pillar.decl").write_text(
        props._static_template_decl(static_entry, (64.0, 64.0, 128.0)), encoding="utf-8",
    )
    (mod_dir / "editor/templates/cosmic_orb.decl").write_text(
        props._animated_template_decl(anim_entry, (64.0, 64.0, 64.0)), encoding="utf-8",
    )
    (mod_dir / "editor/strings/en.json").write_text(
        json.dumps({"cosmic_pillar_name": "Old", "cosmic_pillar_desc": "Old desc."}, indent=2),
        encoding="utf-8",
    )
    (mod_dir / "editor/toybox.json").write_text(
        json.dumps({
            "tiles": {
                "cosmic_pillar": {
                    "entity": "entities/cosmic_pillar",
                    "template": "editor/templates/cosmic_pillar.decl",
                    "title": "cosmic_pillar_name",
                    "description": "cosmic_pillar_desc",
                    "tab": "cosmic-monuments",
                    "order": 0,
                },
                "cosmic_orb": {
                    "entity": "entities/cosmic_orb",
                    "template": "editor/templates/cosmic_orb.decl",
                    "title": "cosmic_orb_name",
                    "description": "cosmic_orb_desc",
                    "tab": "cosmic-animated",
                    "order": 1,
                },
            }
        }, indent=2),
        encoding="utf-8",
    )

    icons_dir = tmp_path / "icons"
    icons_dir.mkdir()
    (icons_dir / "cosmic_pillar.bimage").write_bytes(blob)

    result = props.apply_pack_updates(mod_dir, spec, icons_dir=icons_dir)
    assert result["descriptions_updated"] == 2
    assert result["icons_applied"] == ["cosmic_pillar"]
    assert result["icons_missing"] == ["cosmic_orb"]

    # Verify format-2 author layout and Snapmap+ forward rewrite via authoring.engine_text / EngineView.
    mat_path = mod_dir / "materials/icons/cosmic_pillar.decl"
    img_path = mod_dir / "images/icons/cosmic_pillar.bimage"
    assert mat_path.is_file() and img_path.is_file()
    mat_text = mat_path.read_text(encoding="utf-8")
    assert '"images/icons/cosmic_pillar.tga"' in mat_text
    assert "mods/" not in mat_text

    rewritten_mat = authoring.engine_text(salt, mat_text, set())
    assert f'"mods/{salt}/icons/cosmic_pillar.tga"' in rewritten_mat
    assert authoring.engine_request(salt, "images/icons/cosmic_pillar.bimage") == (
        f"generated/image/mods/{salt}/icons/cosmic_pillar.bimage"
    )
    assert authoring.engine_request(salt, "materials/icons/cosmic_pillar.decl") == (
        f"generated/decls/material/mods/{salt}/icons/cosmic_pillar.decl"
    )

    view = authoring.EngineView(mod_dir)
    pillar_sedef = view.text(f"generated/decls/snapeditorentitydef/mods/{salt}/cosmic_pillar.decl")
    orb_sedef = view.text(f"generated/decls/snapeditorentitydef/mods/{salt}/cosmic_orb.decl")
    assert pillar_sedef is not None and f'previewImage = "mods/{salt}/icons/cosmic_pillar";' in pillar_sedef
    assert orb_sedef is not None and f'previewImage = "{props.DEFAULT_PROP_ICON}";' in orb_sedef
    assert not (mod_dir / "editor/strings/en.json").exists()
    flat_strings = json.loads((mod_dir / "editor/strings.json").read_text(encoding="utf-8"))
    assert flat_strings["cosmic_pillar_desc"] == static_entry.description
    assert flat_strings["cosmic_orb_desc"] == anim_entry.description


def test_prop_icons_offline_studio_planning_places_all_props_and_colossi():
    import json
    from mounts.doom_dark_ages.darkages import prop_icons as pi
    from src import corpus_validator

    manifest = Path(__file__).resolve().parents[2] / "packs" / "dark-ages-cosmic-props.props.json"
    spec, salt, tiles = pi.load_prop_tiles(manifest)
    assert len(tiles) == len(spec.props)

    # Stress-test with realistic sizes up to ~3,000 units, below-origin drops, and high-floating offsets.
    by_id = {t.slug: t for t in tiles}
    by_id["the_old_one_colossal"].size = (2037.5, 2902.2, 2992.9)
    by_id["the_old_one_colossal"].offset = (-535.1, 504.8, 9.4)
    by_id["cosmic_tentacles_vista"].size = (1319.1, 2549.4, 1458.8)
    by_id["cosmic_tentacles_vista"].offset = (2.7, -461.0, -729.4)
    by_id["vista_cosmic_cacodemon"].size = (1261.6, 1267.4, 2267.8)
    by_id["vista_cosmic_cacodemon"].offset = (0.0, 0.0, -629.3)
    by_id["cosmic_monolith_vista"].size = (614.2, 636.1, 2190.7)
    by_id["cosmic_monolith_citadel"].size = (376.5, 376.5, 733.6)
    by_id["cosmic_monolith_citadel"].offset = (0.0, 0.0, 874.8)
    by_id["cosmic_column_b"].size = (192.9, 275.2, 883.5)
    by_id["cosmic_column_b"].offset = (-0.2, -32.5, -840.0)

    plan = pi.plan_prop_studio(tiles)
    assert plan["unplaced"] == []
    placed_slugs = [st["slug"] for batch in plan["batches"] for st in batch]
    assert len(placed_slugs) == len(spec.props) and set(placed_slugs) == {p.id for p in spec.props}

    # Every camera eye stays strictly inside its planned Modern Grid Room shell (stock or resized).
    for batch in plan["batches"]:
        for st in batch:
            gs = st.get("grid_size") or pi.STOCK_GRID_SIZE
            _room, shell, _ceil, shell_ceil = pi.modern_grid_bounds(int(gs[0]), int(gs[1]), int(gs[2]))
            ex, ey, ez = st["pose"]["eye"]
            assert shell[0] <= ex <= shell[1], f"{st['slug']}: eye.x out of room ({ex} not in {shell[:2]})"
            assert shell[2] <= ey <= shell[3], f"{st['slug']}: eye.y out of room ({ey} not in {shell[2:]})"
            assert 16.0 <= ez <= shell_ceil, f"{st['slug']}: eye.z out of room ({ez} > {shell_ceil})"

    # Colossal props automatically request an enlarged Modern Grid Room and keep hero 20 deg pitch.
    assert plan["batch_grid_sizes"]
    colossal_idx, colossal_st = next((i, row) for i, batch in enumerate(plan["batches"])
                                      for row in batch if row["slug"] == "the_old_one_colossal")
    assert len(plan["batches"][colossal_idx]) > 1
    assert plan["batch_grid_sizes"][str(colossal_idx)] == colossal_st["grid_size"]
    assert colossal_st["grid_size"][0] > pi.STOCK_GRID_SIZE[0]
    assert colossal_st["grid_size"][1] > pi.STOCK_GRID_SIZE[1]
    assert colossal_st["grid_size"][2] > pi.STOCK_GRID_SIZE[2]
    assert colossal_st["pose"]["angles"][0] == pytest.approx(20.0)
    assert colossal_st["wall"]["size"][0] > 5120.0

    # Verify automatic lifts with positive floor clearance for below-origin and high-floating props,
    # and confirm the 3D studio geometry + spatial-isolation audit passes with zero violations.
    from tools.mods import studio_geometry as sg
    assert plan["lifts"]["cosmic_column_b"] >= 840.0 + sg.FLOOR_CLEARANCE_STATIC
    assert plan["lifts"]["cosmic_monolith_citadel"] == pytest.approx(-874.8 + sg.FLOOR_CLEARANCE_STATIC)
    assert plan["geometry_audit"]["ok"] is True, plan["geometry_audit"]["violations"][:5]
    assert plan["geometry_audit"]["violation_count"] == 0

    # Verify studio rawmap serialization & structural validation for packed and isolated colossal batches.
    base_path = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "maps" / "test_baseline_small_13k.json"
    base = json.loads(base_path.read_text(encoding="utf-8"))
    packed_idx = next(i for i, b in enumerate(plan["batches"]) if len(b) > 1)
    fx_batches = plan["fx_batches"]
    assert {s["slug"] for i in fx_batches for s in plan["batches"][i]} == {p.id for p in spec.props if p.kind == "fx"}
    for bi in (packed_idx, colossal_idx, fx_batches[0]):
        raw, man = pi.build_prop_studio_rawmap(plan["batches"][bi], "black", base, salt=salt, pack_name=spec.name)
        parsed = json.loads(raw.decode("utf-8"))
        report = corpus_validator.validate_rawmap(parsed)
        errors = report.fatals()
        assert not errors, f"Batch {bi} rawmap validation errors: {errors}"
        assert len(man) == len(plan["batches"][bi])
        assert parsed["snapmap-plus"]["mods"][0]["mod"] == salt
        assert parsed["snapmap-plus"]["format"] == 3
        assert parsed["snapmap-plus"]["mods"][0]["roots"] == sorted({
            st["spec"]["runtime_name"] for st in plan["batches"][bi]})
        keys = parsed["references"]["entityEntRefs"]["keyValues"]
        for row in man:
            uid = row["tile"]
            assert keys[uid + 1] - keys[uid] == int(bi in fx_batches)


def test_animated_animweb_omits_random_start_in_editor_subweb():
    specs = [("idle", "idle", True), ("pulse", "pulse", False)]
    play_decl = props._animated_animweb("md6/test", specs, editor_states=False)
    editor_decl = props._animated_animweb("md6/test", specs, editor_states=True)
    assert "randomStart" in play_decl
    assert "randomStart" not in editor_decl


def test_icon_export_requires_fresh_accepted_tiles_and_records_verification(tmp_path):
    from PIL import Image
    from mounts.doom_dark_ages.darkages import prop_icons as pi

    manifest = Path(__file__).resolve().parents[2] / "packs" / "dark-ages-cosmic-props.props.json"
    slug = props.load_prop_pack(manifest).props[0].id
    cfg = pi.cap.CaptureConfig(run_dir=tmp_path)
    pi.cap._write(tmp_path / "plan.json", {"batches": [[{"slug": slug}]], "camera": pi.asdict(pi.t.CameraModel())})
    pi.cap._write(tmp_path / "review.json", {})
    icons = tmp_path / "icons"
    icons.mkdir()
    pi.cap._write(icons / "INDEX.json", {"icons": {slug: {"capture_run": "old"}}})
    with pytest.raises(ValueError, match="Missing accepted captures"):
        pi.export_pack_icons(cfg, manifest, icons_dir=icons)
    assert pi.cap._read(icons / "INDEX.json")["icons"][slug]["capture_run"] == "old"

    (tmp_path / "tiles").mkdir()
    png = tmp_path / "tiles" / f"{slug}.png"
    Image.new("RGBA", (256, 256), (80, 10, 200, 255)).save(png)
    pi.cap._write(tmp_path / "matte.json", [{"slug": slug, "tile": str(png)}])
    pi.cap._write(tmp_path / "review.json", {slug: {"accepted": True}})
    pi.cap._write(tmp_path / "poses-00.json", {slug: {"eye": [0,0,1], "angles": [0,0,0], "target": [1,0,1], "distance": 1}})
    for side in ("black", "white"):
        pi.cap._write(tmp_path / f"shoot-00-{side}.json",
                      {"rows": [{"slug": slug, "paths": [str(tmp_path / side)], "client_box": [0,0,256,256]}]})
    result = pi.export_pack_icons(cfg, manifest, icons_dir=icons)
    assert result["written"] == [slug] and result["problems"] == []
    saved = pi.cap._read(icons / "INDEX.json")
    assert saved["problems"] == [] and saved["icons"][slug]["verdict"]["result"] == "accepted on first shot"
    pi.cap._write(tmp_path / "visual-rejections.json", {slug: "Native editor volume visible in both exposures"})
    with pytest.raises(ValueError, match="Missing accepted captures"):
        pi.export_pack_icons(cfg, manifest, icons_dir=icons)


def test_load_icon_bimage_falls_back_to_tracked_png(tmp_path):
    from PIL import Image
    from mounts.sdk.doom2016.image import bimage

    icons_dir = tmp_path / "icons"
    (icons_dir / "png").mkdir(parents=True)
    Image.new("RGBA", (256, 256), (40, 180, 220, 255)).save(icons_dir / "png" / "glow_prop.png")
    # No .bimage on disk (fresh git clone where *.bimage is gitignored)
    blob = props._load_icon_bimage(icons_dir, "glow_prop")
    assert blob is not None
    parsed = bimage.parse(blob)
    assert (parsed.width, parsed.height, parsed.fmt) == (256, 256, bimage.FMT_BC3)
    assert props._load_icon_bimage(icons_dir, "does_not_exist") is None


def test_translucent_fx_icon_loads_from_png_and_cooked_image(tmp_path):
    from PIL import Image, ImageDraw

    folder = tmp_path / "png"
    folder.mkdir()
    sprite = Image.new("RGBA", (256, 256))
    sprite.save(folder / "empty.png")
    ImageDraw.Draw(sprite).ellipse((34, 90, 221, 178), fill=(88, 150, 170, 96))
    sprite.save(folder / "mist.png")
    assert props._load_icon_bimage(tmp_path, "empty", translucent=True) is None
    cooked = props._load_icon_bimage(tmp_path, "mist", translucent=True)
    assert cooked is not None
    (tmp_path / "mist.bimage").write_bytes(cooked)
    assert props._load_icon_bimage(tmp_path, "mist", translucent=True) == cooked




