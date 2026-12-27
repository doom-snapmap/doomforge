"""Verify the authored visor from the retail PK4s through the Lua and BIM readers."""

from collections import Counter
from io import BytesIO
import json
import os
from pathlib import Path
import re
import string
import struct
import subprocess

import numpy as np
from PIL import Image
import pytest

from mounts.sdk.core import paths, sources
from mounts.doom3.doom3 import hud, hud_font, material, read
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.modfolder.authoring import engine_name, engine_request


@pytest.fixture(scope="module")
def install():
    try:
        return SOURCE.locate()
    except sources.SourceError as exc:
        pytest.skip(str(exc))


@pytest.fixture(scope="module")
def visor(install, tmp_path_factory):
    if not (install / "d3xp/pak000.pk4").is_file():
        pytest.skip("Requires retail Resurrection of Evil")
    folder = tmp_path_factory.mktemp("visor")
    with read.Mount(install, "d3xp") as mount:
        catalog, tables, _ = material._catalog(mount)
        data = hud.emit_hud(mount, catalog, tables, folder)
        yield mount, folder, data


def test_conditional_blocks_are_not_flattened():
    layout = hud.parse_gui('''windowDef Test {
        rect 1,2,-3,-4
        onTime 0 {
            if("gui::a" == 1) {
                set "visible" "1" ;
            } else {
                set "visible" "0" ;
            }
        }
        onTime 0 { resetTime "10" ; }
    }''')
    win = layout["windows"]["Test"]
    assert win["mirror_x"] and win["mirror_y"]
    first, second = win["events"]
    branch, = first["commands"]
    assert branch["condition"] == '("gui::a" == 1)'
    assert branch["commands"][0]["value"] == 1
    assert branch["otherwise"][0]["value"] == 0
    assert second["commands"][0]["ms"] == 10
    with pytest.raises(ValueError, match="Unclosed"):
        hud.parse_gui("windowDef Test { rect 1,2,3,4")


@pytest.mark.mounted
@pytest.mark.parametrize("family", ["bank", "micro", "an", ""])
def test_font_pages_and_every_glyph(visor, family):
    mount, folder, data = visor
    stem = data["fonts"]["fonts/" + family if family else "fonts"]
    assert stem == "d3_" + (family or "default")
    info = json.loads((folder / f"fonts/{stem}.json").read_text(encoding="ascii"))
    assert info["texture"] == f"fonts/{stem}.png"
    with Image.open(folder / info["texture"]) as atlas:
        assert atlas.format == "PNG" and atlas.mode == "RGBA"
        assert atlas.size == (info["atlas_width"], info["atlas_height"])
        assert all(size & (size - 1) == 0 for size in atlas.size)
        assert atlas.getextrema()[3] == (0, 255)
        glyphs = info["glyphs"]
        assert 0 <= info["baseline"] <= info["line_height"] <= 65535
        assert glyphs["0"]["code"] == 48 and "48" not in glyphs
        assert glyphs["65533"]["code"] == 0 and "000" not in glyphs
        for glyph in glyphs.values():
            for field in ("x", "y", "w", "h", "advance", "x_off", "y_off"):
                assert isinstance(glyph[field], (int, float)) and abs(glyph[field]) <= 65535
            assert 0 <= glyph["x"] <= glyph["x"] + glyph["w"] <= atlas.width
            assert 0 <= glyph["y"] <= glyph["y"] + glyph["h"] <= atlas.height
        assert len(glyphs) == 256
        assert {g["code"] for g in glyphs.values()} == set(range(256))
        # sh_font_load treats a single ASCII key as the character itself.
        # Multi-digit decimal keys must neither alias a digit nor encode NUL.
        for key, glyph in glyphs.items():
            cp = ord(key) if len(key) == 1 else int(key)
            assert cp == (glyph["code"] or 0xfffd)
        for c in string.digits + string.ascii_letters + string.punctuation:
            g = glyphs[c]
            assert g["code"] == ord(c) and min(g["advance"], g["w"], g["h"]) > 0

        raw = mount.read(info["source"])
        assert len(raw) == 20548
        assert info["glyph_scale"] == struct.unpack_from("<f", raw, 20480)[0] == 1
        assert info["line_height"] == max(g["height"] for g in glyphs.values())
        assert info["baseline"] == max(g["top"] for g in glyphs.values())
        pages = {}
        for g in glyphs.values():
            offset = 80 * g["code"]
            assert tuple(g[k] for k in ("height", "top", "bottom", "pitch", "advance", "w", "h")) == (
                struct.unpack_from("<7i", raw, offset))
            assert g["y_off"] + g["top"] == info["baseline"]
            shader = raw[offset+48:offset+80].split(b"\0")[0].decode("ascii")
            assert shader == g["shader"]
            page = Path(info["source"]).parent.joinpath(Path(shader).name).as_posix().lower()
            assert page == g["page"]
            if page not in pages:
                pages[page] = Image.open(BytesIO(mount.read(page))).convert("RGBA")
            x, y, w, h = (g[k] for k in ("x", "y", "w", "h"))
            assert 0 <= x < x+w <= atlas.width and 0 <= y < y+h <= atlas.height
            assert (g["s"], g["t"], g["s2"], g["t2"]) == (
                x/atlas.width, y/atlas.height, (x+w)/atlas.width, (y+h)/atlas.height)
            uv = struct.unpack_from("<4f", raw, offset+28)
            box = tuple(round(v * size) for v, size in zip(uv, pages[page].size * 2))
            assert atlas.crop((x, y, x+w, y+h)).tobytes() == pages[page].crop(box).tobytes()
        assert len(pages) == {"bank": 8, "micro": 9, "an": 5, "": 7}[family]


@pytest.mark.mounted
@pytest.mark.parametrize("size", [12, 24])
def test_smaller_font_records(install, size):
    with read.Mount(install) as mount:
        for family in ("micro", "bank", "an"):
            _, info = hud_font.read_font(mount, family, size)
            assert info["glyph_scale"] == 48 / size and len(info["glyphs"]) == 256


@pytest.mark.mounted
def test_complete_gui_and_includes(visor, install):
    mount, _, data = visor
    assert (data["active"], data["width"], data["height"]) == ("d3xp", 640, 480)
    base, xp = (data["layouts"][name] for name in ("base", "d3xp"))
    assert base["archive"] == "pak006.pk4" and xp["archive"] == "d3xp/pak000.pk4"
    assert xp["includes"] == ["guis/d3xp-weapons.pd", "guis/hud_bloodstone.pd", "guis/hud_powerup.pd"]
    assert base["weapons"]["weapon_soulcube"] == "WeapIcon9"
    assert xp["weapons"]["weapon_grabber"] == "WeapIcon2"
    assert xp["weapons"]["weapon_shotgun_double"] == "WeapIcon5"
    assert xp["weapons"]["weapon_bloodstone_active3"] == "WeapIcon15"
    with read.Mount(install) as original:
        for source, layout, count in [(original, base, 242), (mount, xp, 279)]:
            text = read.uncomment(source.text("guis/hud.gui"))
            for path in layout["includes"]:
                text = text.replace(f'#include "{path}"', read.uncomment(source.text(path)))
            windows = layout["windows"]
            assert len(windows) == count
            assert layout["order"] == re.findall(r"\bwindowDef\s+(\w+)", text)
            assert set(windows) == set(layout["order"])
            rects = re.findall(r"(?im)^\s*rect\s+([^\n]+)", text)
            for name, rect in zip(layout["order"], rects, strict=True):
                coords = [c.strip() if "gui::" in c else float(c) for c in rect.split(",")]
                win = windows[name]
                assert win["rect"] == coords
                assert win["mirror_x"] == rect.split(",")[2].strip().startswith("-")
                assert win["mirror_y"] == rect.split(",")[3].strip().startswith("-")
            assert all(w["parent"] in windows for k, w in windows.items() if k != "Desktop")
            events = [e for w in windows.values() for e in w["events"]]
            assert len(events) == len(re.findall(r"\b(?:onTime|onNamedEvent)\s", text))
            counts = Counter(cmd["op"] for event in events for cmd in hud._commands(event["commands"]))
            for op in ("transition", "set", "resetTime", "if", "localSound"):
                assert counts[op] == len(re.findall(rf"(?m)^\s*{op}\b", text))
            assert set(re.findall(r"#str_\d+", text)) <= data["strings"].keys()
            assert set(re.findall(r'\bbackground\s+"(?!gui::)([^"]+)"', text)) <= data["materials"].keys()
    assert "Stone3Pulse" not in base["windows"]
    assert {k for k in xp["windows"] if k.startswith("Stone") and k.endswith("Pulse")} == {
        "StonePulse", "Stone2Pulse", "Stone3Pulse"}


@pytest.mark.mounted
def test_clusters_and_timeline(visor):
    w = visor[2]["layouts"]["d3xp"]["windows"]
    assert w["BorderLA"]["rect"] == [384, 416, -256, 64] and w["BorderLA"]["mirror_x"]
    assert w["RadioWinBG1"]["mirror_y"] and not w["RadioWinBG1"]["mirror_x"]
    assert w["MPHealth"]["rect"] == [90, 436, 39, 32] and w["MPHealth"]["shear"] == [0, -.33]
    assert w["MPArmor"]["rect"] == [28, 441, 34, 32] and w["MPArmor"]["shear"] == [0, -.30]
    assert w["ammovalue2"]["shear"] == [0, .33] and w["ammovalue3"]["shear"] == [0, .40]
    assert w["Border_2"]["matcolor"][-1] == '(85 - "gui::player_health") / 100'
    assert w["Lines2_2"]["matcolor"][-1] == '(70 - "gui::player_health") / 100'
    assert w["Stamina"]["rect"][2] == '("gui::player_stamina" * 1.33)'
    assert w["AirStatus"]["rect"][2] == '("gui::player_air" * 0.95)'
    assert w["Hits"]["text"] == "gui::projectilepct"
    for name in ("HealthFlash", "ArmorFlash", "AmmoFlash1", "AmmoFlash2", "WeaponFlash"):
        fade = w[name]["events"][0]["commands"][0]
        assert fade["ms"] == 400 and fade["start"][3] > fade["end_value"][3] == 0
    assert w["DDWaveForm"]["parent"] == "RadioWin" and w["DDWaveForm"]["matscalex"] == 2
    assert w["AudioWaveForm"]["matcolor"] == [1, .2, .1, .6]
    assert w["AudioWaveForm"]["background"] == w["DDWaveForm"]["background"] == "gui/wav"
    assert [e["ms"] for e in w["RadioWin2Scroll1"]["events"]] == [0, 10000, 20000]
    assert [e["ms"] for e in w["animObjDown"]["events"]] == [50, 400, 450, 500, 600]
    slide = w["animObjDown"]["events"][1]["commands"][3]
    assert (slide["target"], slide["ms"], slide["accel"], slide["decel"]) == ("ObjPopBox::rect", 500, .2, .8)
    for i in range(1, 6):
        assert [e["ms"] for e in w[f"ItemPickup{i}"]["events"]] == [0, 1500]
        assert w[f"ItemText{i}BG"]["text"] == f"gui::itemtext{i}"
    assert w["ObjectItem"]["background"] == "gui::itemicon" and w["Sshot1"]["background"] == "gui::screenshot"
    assert {"TipPopBox", "ObjPopBoxC", "NewPDA", "LocationText", "InvItem", "CubePulseParent"} <= w.keys()


@pytest.mark.mounted
def test_all_materials_resolve_and_keep_source_pixels(visor):
    mount, folder, data = visor
    decls, images = set(), set()
    for name, stages in data["materials"].items():
        assert stages
        for stage in stages:
            path = f'materials/{stage["material"]}.decl'
            decls.add(path)
            assert engine_request("test1234", path).startswith("generated/decls/material/mods/test1234/hud/d3_visor/")
            decl = (folder / path).read_text(encoding="ascii")
            assert "stageprogram\tguiblend" in decl
            transmap = re.search(r"transmap\s+(\S+)", decl)[1]
            image = transmap.removesuffix(".tga") + ".bimage"
            images.add(image)
            assert engine_request("test1234", image) == (
                "generated/image/" + engine_name("test1234", transmap).removesuffix(".tga") + ".bimage")
            cooked = bimage.parse((folder / image).read_bytes())
            assert cooked.fmt == bimage.FMT_RGBA8 and len(cooked.mips) == 1
            assert (stage["width"], stage["height"]) == (cooked.width, cooked.height)
            assert cooked.repeat == int(stage.get("clamp", False))
            pixels = np.frombuffer(cooked.mips[0].data, np.uint8).reshape(cooked.height, cooked.width, 4)
            program = stage["map"]
            file = program.removeprefix("makealpha(").removesuffix(")")
            src = np.asarray(Image.open(BytesIO(mount.read(file))).convert("RGBA"))
            if program.startswith("makealpha("):
                assert (pixels[..., :3] == 255).all()
                np.testing.assert_array_equal(pixels[..., 3], src[..., :3].sum(axis=2) // 3)
            elif stage.get("additive"):
                assert "alphablendingmode\t1.000000" in decl
                color = pixels[..., :3].astype(float) * pixels[..., 3:] / 255
                np.testing.assert_array_equal(color.round(), src[..., :3])
            else:
                np.testing.assert_array_equal(pixels, src)
            if name.startswith(("gui/", "guis/")):
                # ib_m2 really is a uniform translucent plate with alpha 77.
                alpha = pixels[..., 3]
                assert alpha.max() > 0 and alpha.min() < 255, name
                assert alpha.min() < alpha.max() or name == "guis/assets/pda/ib_m2"
    for ext, files in (("decl", decls), ("bimage", images)):
        assert {f.relative_to(folder).as_posix() for f in folder.rglob("*." + ext)} == files
    assert {p[:-4] for p in mount.names if p.startswith(("guis/assets/hud/items/", "guis/assets/hud/icons/"))
            and p.endswith(".tga")} <= data["materials"].keys()


@pytest.mark.mounted
def test_waveform_mask_damage_and_curves(visor):
    _, _, data = visor
    shaders = data["materials"]
    flat, wave = shaders["gui/wav"]
    assert flat["map"].endswith("wavflat.tga") and wave["map"].endswith("/wav.tga")
    assert wave["transforms"] == [["centerscale", "1", "wavtable[time * 0.6]"],
                                  ["scroll", "time * 1", "0"], ["scale", "2", "1"]]
    stamina = shaders["gui/hell/stamina"]
    assert len(stamina) == 5 and stamina[1]["maskcolor"]
    assert all(s["mask_stage"] == 2 and s["additive"] for s in stamina[2:])
    assert stamina[-1]["rgb"] == "pdinouthold[ time * 2 ]"
    assert shaders["guis/assets/hud/icons/scube2w"][0]["transforms"] == [["rotate", "time * -0.6"]]
    assert shaders["guis/assets/hud/icons/scube2w2"][0]["transforms"] == [["rotate", "time * 1"]]
    assert shaders["gui/hud/bloodstone"][0]["red"] == "hud1 [ time * 2 ]"
    assert shaders["armorvieweffect"][0]["map"] == "makealpha(textures/sfx/armorvieweffect2.tga)"
    assert shaders["leftslash"][0]["map"] == shaders["rightslash"][0]["map"]
    assert shaders["rightslash"][0]["transforms"] == [["scale", "-1", "1"]]
    assert shaders["genericdamage"][0]["blend"] == "gl_dst_color,gl_zero"
    assert len({d["material"] for d in data["damage"].values()}) == 11
    assert all(d["material"] in shaders for d in data["damage"].values())
    assert data["damage"]["damage_impfireball"]["blob_time"] == 300
    assert data["tables"]["pdflick2"] == [1, .82]
    assert data["tables"]["subtleflick"] == [1, .92]
    assert data["tables"]["pdinouthold"] == [.75, .5, .45]
    assert data["tables"]["pdfullfade"] == [1, .3]
    assert len(data["tables"]["wavtable"]) == 21
    assert data["table_flags"]["tunnelvisionsolidalpha"]["clamp"]


@pytest.mark.mounted
def test_sounds_and_retail_exceptions(visor):
    mount, _, data = visor
    sounds = data["sounds"]
    assert sounds["guisounds_objnew_up"]["samples"] == ["sound/ed/gui/objnew_up.ogg"]
    assert sounds[data["soulcube_ready"]]["samples"] == ["sound/weapons/soulcube/energize_01.ogg"]
    assert sounds["guisounds_powerup"] == {"undeclared": True}
    for cue in sounds.values():
        if not cue.get("undeclared"):
            assert cue["samples"]
            for path, archive in zip(cue["samples"], cue["archives"], strict=True):
                assert mount.archive(path) == archive and mount.read(path)[:4] in (b"OggS", b"RIFF")
    for pickup in data["pickups"].values():
        if "sound" in pickup:
            assert pickup["sound"] in sounds
        if "icon" in pickup:
            assert pickup["icon"] in data["materials"]
    for layout in data["layouts"].values():
        windows = layout["windows"]
        commands = [cmd for win in windows.values() for event in win["events"]
                    for cmd in hud._commands(event["commands"])]
        assert {cmd["shader"] for cmd in commands if cmd["op"] == "localSound"} <= sounds.keys()
        assert {cmd["target"] for cmd in commands if cmd.get("missing_target")} == {"Hr::background"}
        assert not any(name.lower() == "hr" for name in windows)


@pytest.mark.mounted
def test_lua_host_loads_visor(visor):
    _, folder, _ = visor
    lua = Path(os.environ.get("DOOMFORGE_LUA") or paths.lua_host())
    if not lua.is_file():
        pytest.skip("Build the Lua 5.4 test host")
    subprocess.run([lua, "-e", """
        local v = dofile("scripts/huds/doom3_visor_data.lua")
        local w = v.layouts[v.active].windows
        assert(#v.layouts.base.order == 242 and #v.layouts.d3xp.order == 279)
        assert(v.width == 640 and v.height == 480)
        assert(w.BorderLA.rect[3] == -256 and w.BorderLA.mirror_x and not w.BorderLA.mirror_y)
        assert(w.MPArmor.shear[2] == -.30 and w.MPHealth.forecolor[3] == .7)
        assert(v.tables.pdflick2[2] == .82 and v.tables.subtleflick[2] == .92)
        assert(v.tables.pdinouthold[3] == .45 and v.tables.pdfullfade[2] == .3)
        assert(v.materials[w.DDWaveForm.background][2].transforms[2][1] == "scroll")
        assert(v.fonts[w.MPHealth.font] == "d3_micro")
        assert(v.strings[w.RadioWin2Scroll2.text]:find("Radio Transmission"))
        assert(w.HealthFlash.events[1].commands[1].ms == 400)
    """], cwd=folder, check=True)


@pytest.mark.mounted
def test_base_only_matches_base_layout(install, tmp_path, visor):
    with read.Mount(install) as mount:
        catalog, tables, _ = material._catalog(mount)
        base = hud.emit_hud(mount, catalog, tables, tmp_path)
    assert base["active"] == "base" and set(base["layouts"]) == {"base"}
    assert base["layouts"]["base"] == visor[2]["layouts"]["base"]
    assert "gui/hud/bloodstone" not in base["materials"]
    assert "guisounds_powerup" not in base["sounds"]
    for name, stages in base["materials"].items():
        assert stages == visor[2]["materials"][name]
    assert base["tables"] == visor[2]["tables"]
