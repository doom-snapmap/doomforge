"""Unit tests for the source-neutral DOOM 2016 weapon writer (doomforge/doom2016/weapon/)."""

from __future__ import annotations

import json

import pytest

from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.anim.editor import md6def_tail_problem
from mounts.sdk.doom2016.modfolder import authoring, modjson
from mounts.sdk.doom2016.weapon import (
    CUSTOM_BIT_MASK_MAX,
    CUSTOM_BIT_MASK_MIN,
    HandsAliasSpec,
    HandsEdgeSpec,
    HandsNodeSpec,
    HandsTreeSpec,
    custom_family_bit,
    custom_family_value,
    hands_prop_md6def,
    hands_subweb_decl,
    hands_subweb_path,
    icon_material_decl,
    is_custom_family_value,
    pickup_entitydef_decl,
    propitem_decl,
    register_hands_in_modjson,
    reticle_decl,
    spawner_entitydef_decl,
    toybox_weapon_decl,
    weapon_family_inspector_decl,
)


def test_hands_prop_md6def_matches_g1_contract():
    text = hands_prop_md6def("mods/abcdefgh/objects/weapons/alpha.md6")
    assert 'inherit "player/fp_hands.md6"' in text
    assert 'prop "mods/abcdefgh/objects/weapons/alpha.md6"' in text
    assert 'tag "right_hand"' in text
    assert 'parent "righthandattach"' in text
    assert md6def_tail_problem(text) is None


def test_hands_subweb_decl_matches_g1_contract_and_parses():
    from mounts.sdk.doom2016.anim.decltree import parse_text, unq

    nodes = [
        HandsNodeSpec(
            name="idle",
            trees=(
                HandsTreeSpec(0, "anim0", (HandsAliasSpec("md6/mods/abcdefgh/hands_idle.md6anim", "WRAP_REPEAT"),)),
                HandsTreeSpec(1, "anim0", (HandsAliasSpec("md6/mods/abcdefgh/wpn_idle.md6anim", "WRAP_REPEAT"),)),
            ),
            edges=(HandsEdgeSpec("shoot", blend_parms={"destDuration": 3, "exceptLooping": True}),),
        ),
    ]
    text = hands_subweb_decl("alpha_subweb", "mods/abcdefgh/objects/weapons/alpha.md6", nodes)
    parsed = parse_text(text)
    mi = parsed.find("modelInfos")
    assert mi is not None and len(mi.children) == 1
    assert unq(mi.children[0].head[0]) == "mods/abcdefgh/objects/weapons/alpha.md6"
    st = parsed.find("states")
    assert st is not None and [s.name for s in st.all("state")] == ["idle"]
    sws = parsed.find("subWebs")
    assert sws is not None
    sw = sws.all("subWeb")[0]
    assert sw.name == "alpha_subweb"
    node = sw.all("node")[0]
    assert node.name == "idle"
    trees = list(node.find("blendTrees").all("tree"))
    assert [t.value("modelIndex") for t in trees] == ["0", "1"]


def test_hands_subweb_and_attachment_tags_authoring_roundtrip(tmp_path):
    salt = "abcdefgh"
    eng = tmp_path / "engine"
    assets = eng / "assets"
    carrier_rel = f"generated/decls/md6def/mods/{salt}/player/alpha_carrier.md6.decl"
    subweb_rel = hands_subweb_path("alpha_subweb", salt=salt)
    (assets / carrier_rel).parent.mkdir(parents=True, exist_ok=True)
    (assets / carrier_rel).write_text(
        hands_prop_md6def(f"mods/{salt}/objects/weapons/alpha.md6"),
        encoding="utf-8",
    )
    (assets / subweb_rel).parent.mkdir(parents=True, exist_ok=True)
    (assets / subweb_rel).write_text(
        hands_subweb_decl("alpha_subweb", f"mods/{salt}/objects/weapons/alpha.md6", ()),
        encoding="utf-8",
    )
    author = register_hands_in_modjson(
        {"name": "Alpha Mod", "description": "Weapon test"},
        attachment_tags=[f"mods/{salt}/player/alpha_carrier.md6"],
        hands_subwebs=[subweb_rel],
    )
    (eng / "mod.json").write_text(modjson.render(author, {"format": 2, "salt": salt}), encoding="utf-8")

    out = tmp_path / "author"
    summary = authoring.translate_folder(eng, out, lua=False)
    assert summary["salt"] == salt
    assert (out / "decls" / "hands_subweb" / "alpha_subweb.decl").is_file()
    assert set(modjson.read_existing(out)) == {"name", "description", "snapmap-plus"}
    doc = modjson.read_sources(out)
    assert doc["attachment_tags"] == ["meshes/player/alpha_carrier.md6"]
    assert doc["hands_subwebs"] == ["decls/hands_subweb/alpha_subweb.decl"]
    # Verify EngineView resolves both back to the exact engine names
    view = authoring.EngineView(out)
    assert subweb_rel.lower() in view.requests()
    assert f"mods/{salt}/objects/weapons/alpha.md6" in view.text(subweb_rel)


def test_pickup_chain_and_custom_family_inspector():
    prop = propitem_decl("mods/abcdefgh/weapon/player/alpha")
    assert 'inventoryDecl = "mods/abcdefgh/weapon/player/alpha"' in prop
    assert decltext.parse(prop).scalar("inherit") == '"weapon/coop/base"'

    pickup = pickup_entitydef_decl(
        "mods/abcdefgh/objects/weapons/alpha_pickup.bmodel",
        "mods/abcdefgh/weapon/coop/alpha",
        show_hide={"meshesToHide": ["part_b"], "meshesToShow": ["part_a"]},
    )
    p_root = decltext.parse(pickup)
    assert decltext.unquote(p_root.scalar("edit", "useableComponentDecl")) == "mods/abcdefgh/weapon/coop/alpha"
    assert decltext.unquote(p_root.scalar("edit", "renderModelInfo", "showHideMeshInfo", "meshesToShow", "item[0]")) == "part_a"

    spawner = spawner_entitydef_decl(
        "#str_alpha_name",
        "mods/abcdefgh/coop/pickup/alpha_one_use",
        "mods/abcdefgh/coop/pickup/alpha_drop",
        "mods/abcdefgh/weapon/coop/alpha",
        "mods/abcdefgh/objects/weapons/alpha_world.md6",
    )
    assert 'class = "idSnapMapGameEntity_Spawner"' in spawner

    fam_bit = custom_family_bit("alpha-weapon")
    fam_str = custom_family_value("alpha-weapon")
    assert CUSTOM_BIT_MASK_MIN <= fam_bit <= CUSTOM_BIT_MASK_MAX
    assert fam_bit >= 65536 and (fam_bit & (fam_bit - 1)) == 0
    assert fam_str == str(fam_bit)
    assert fam_str == custom_family_value("ALPHA-WEAPON")  # deterministic
    assert is_custom_family_value(fam_str)
    assert not is_custom_family_value("32")
    assert not is_custom_family_value("WEAPON_FAMILY_POWER_WEAPONS")

    fam_insp = weapon_family_inspector_decl(fam_str)
    f_root = decltext.parse(fam_insp)
    assert decltext.unquote(f_root.scalar("edit", "weaponFamily")) == fam_str

    toybox = toybox_weapon_decl(
        "mods/abcdefgh/snapmaps/pickups/weapons/alpha",
        "#str_alpha_name",
        "#str_alpha_desc",
        "mods/abcdefgh/icons/alpha",
        "mods/abcdefgh/objects/weapons/alpha_world.md6",
        sort_priority=500,
        weapon_mod_inspector="mods/abcdefgh/alpha_weapon",
    )
    t_root = decltext.parse(toybox)
    assert decltext.unquote(t_root.scalar("inherit")) == "weapons/weapon_base"
    assert decltext.unquote(t_root.scalar("edit", "metaCategoryNameTag")) == "#str_snapentity_metacategory_toybox"
    assert decltext.unquote(t_root.scalar("edit", "categoryNameTag")) == "#str_snapentity_category_weapons"
    assert decltext.unquote(t_root.scalar("edit", "sortPriority")) == "500"
    assert decltext.unquote(t_root.scalar("edit", "flags", "placeable")) == "true"
    assert decltext.unquote(
        t_root.scalar("edit", "propertySheets", "item[0]", "properties", "item[6]", "inspector")
    ) == "mods/abcdefgh/alpha_weapon"

    # Pickup module no longer exports raw shadow override of weapon_inspector.decl
    from mounts.sdk.doom2016.weapon import pickup as pickup_mod

    assert not hasattr(pickup_mod, "WEAPON_INSPECTOR_PATH")
    assert not hasattr(pickup_mod, "append_weapon_inspector_row")


def test_hud_icon_material_and_reticle_decl():
    mat = icon_material_decl("mods/abcdefgh/icons/alpha.tga")
    assert "stageprogram\tguiblend" in mat
    assert "transmap\tmods/abcdefgh/icons/alpha.tga" in mat

    ret = reticle_decl("RETICLE_STYLE_CUSTOM", show_while_zoomed=True, show_heat=True, reticle_model_scale=0.5)
    root = decltext.parse(ret)
    assert decltext.unquote(root.scalar("edit", "style")) == "RETICLE_STYLE_CUSTOM"
    assert decltext.unquote(root.scalar("edit", "showHeat")) == "true"
    assert decltext.unquote(root.scalar("edit", "reticleModelScale")) == "0.5"


def test_hud_weapon_icon_framing_crops_padded_square_to_wide_bc3_bimage():
    from mounts.sdk.doom2016.image import bimage as BIMG
    from mounts.sdk.doom2016.weapon.hud import encode_hud_weapon_icon_bimage, frame_hud_weapon_icon

    # Synthetic 128x128 square icon with a 100x34 horizontal bar (like Eternal's 512x512 SWF weapon icons)
    w, h = 128, 128
    pixels = [(0, 0, 0, 0)] * (w * h)
    for y in range(47, 81):
        for x in range(14, 114):
            # Mark left barrel tip distinctly to test flip_x
            pixels[y * w + x] = (255, 255, 255, 255 if x < 40 else 200)

    framed, out_w, out_h = frame_hud_weapon_icon(pixels, w, h)
    assert out_w % 4 == 0 and out_h % 4 == 0
    assert 2.4 <= (out_w / out_h) <= 3.0
    # Verify left side kept bright alpha=255
    left_alphas = [framed[y * out_w + x][3] for y in range(out_h) for x in range(out_w // 2) if framed[y * out_w + x][3] > 10]
    right_alphas = [framed[y * out_w + x][3] for y in range(out_h) for x in range(out_w // 2, out_w) if framed[y * out_w + x][3] > 10]
    assert max(left_alphas) == 255 and max(right_alphas) == 200

    # flip_x mirrors the icon horizontally
    flipped, fw, fh = frame_hud_weapon_icon(pixels, w, h, flip_x=True)
    assert (fw, fh) == (out_w, out_h)
    right_flipped = [flipped[y * fw + x][3] for y in range(fh) for x in range(fw // 2, fw) if flipped[y * fw + x][3] > 10]
    assert max(right_flipped) == 255

    # Encode to 1-mip BC3 bimage matching stock DOOM 2016 HUD weapon icons
    raw, bw, bh = encode_hud_weapon_icon_bimage(pixels, w, h)
    parsed = BIMG.parse(raw)
    assert (parsed.width, parsed.height) == (bw, bh)
    assert parsed.fmt == BIMG.FMT_BC3
    assert len(parsed.mips) == 1
    assert BIMG.serialize(parsed) == raw
