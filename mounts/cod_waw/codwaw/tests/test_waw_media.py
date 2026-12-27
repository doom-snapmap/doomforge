"""Archive, surface and sound contracts, including malformed and shared T4 records."""
import io
import json
import re
from pathlib import Path
import struct
import wave
import zipfile

import numpy as np
from PIL import Image
import pytest

from mounts.cod_waw.codwaw.material import material_images, write_materials
from mounts.cod_waw.codwaw.read.iwd import IwdMount
from mounts.cod_waw.codwaw.read.iwi import parse_iwi
from mounts.cod_waw.codwaw.read.sound import SoundZone, name_hash
from mounts.cod_waw.codwaw.sound import write_sounds
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.sound import hirc_v113 as hirc
from mounts.sdk.doom2016.sound import wwise_ima_multi as ima
from mounts.sdk.doom2016.vt import hdp, mega2, page


def _raw_iwi(image):
    data = image.tobytes("raw", "BGRA")
    size = 28 + len(data)
    return struct.pack("<4sBB3H4I", b"IWi\x06", 1, 2, *image.size, 1, *([size] * 4)) + data


def test_iwd_order_and_iwi_color_channels(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    color = Image.new("RGBA", (2, 4), (30, 50, 70, 90))
    for number, body in enumerate((b"older", _raw_iwi(color))):
        with zipfile.ZipFile(main / f"iw_{number:02}.iwd", "w") as archive:
            archive.writestr("Images/Tile.iwi", body)
    raw = IwdMount(tmp_path).read("images\\TILE.IWI")
    assert parse_iwi(raw).rgba().getpixel((0, 0)) == (30, 50, 70, 90)
    with pytest.raises(ValueError, match="extent"):
        parse_iwi(raw[:-1])
    with pytest.raises(ValueError, match="Trailing"):
        parse_iwi(raw + b"x")


def test_iwi_bc1_inverse_mips_and_header_sizes():
    colors = [0xf800, 0x07e0, 0x001f]
    blocks = [struct.pack("<HHI", c, c, 0) for c in colors]
    data = struct.pack("<4sBB3H4I", b"IWi\x06", 11, 0, 4, 4, 1, 52, 44, 36, 36) + b"".join(blocks)
    tex = parse_iwi(data)
    assert tex.mips == tuple(reversed(blocks))
    assert tex.rgba(2).getpixel((0, 0)) == (255, 0, 0, 255)
    assert tex.rgba().getpixel((0, 0)) == (0, 0, 255, 255)
    with pytest.raises(ValueError, match="extent"):
        parse_iwi(data[:16] + struct.pack("<I", 40) + data[20:])


def test_native_material_and_wrapped_uv_region(tmp_path):
    root = tmp_path / "export/materials/mc"
    root.mkdir(parents=True)
    data = {"_type": "material", "_version": 1, "_game": "t4", "textures": [
        {"name": "colorMap", "image": "color"}, {"name": "normalMap", "image": "$identitynormalmap"},
        {"name": "specularMap", "image": "spec"}]}
    (root / "tile.json").write_text(json.dumps(data))
    tiny = dict(data, textures=[{"name": "colorMap", "image": "tiny"}, *data["textures"][1:]])
    (root / "tiny.json").write_text(json.dumps(tiny))
    content = tmp_path / "game/main"
    content.mkdir(parents=True)
    with zipfile.ZipFile(content / "iw_00.iwd", "w") as z:
        z.writestr("images/color.iwi", _raw_iwi(Image.new("RGBA", (16, 16), (227, 37, 49, 255))))
        z.writestr("images/tiny.iwi", _raw_iwi(Image.new("RGBA", (8, 8), (0, 0, 0, 255))))
        z.writestr("images/spec.iwi", _raw_iwi(Image.new("RGBA", (1, 1), (212, 157, 52, 117))))
    mount = IwdMount(content.parent)
    maps = material_images(data, mount)
    assert maps["powermap"].getpixel((0, 0)) == 117
    assert maps["bumpmap"].getpixel((0, 0)) == (128, 128, 255)
    diffuse_only = dict(data, techniqueSet="mc_l_sm_r0c0", textures=data["textures"][:2])
    diffuse_maps = material_images(diffuse_only, mount)
    assert diffuse_maps["specularmap"].getpixel((0, 0)) == (0, 0, 0)
    assert diffuse_maps["powermap"].getpixel((0, 0)) == 0
    out = tmp_path / "native"
    refs = write_materials([tmp_path / "export"], mount, {("tile", "gun"): (-1.25, -0.5, 1.1, 1.2),
                                                               ("tile", "pickup"): (0, 0, 1, 1),
                                                               ("tiny", "gun"): (0, 0, 1, 1)},
                           out, "test0001")
    assert refs["tile", "gun"] == "mods/test0001/surfaces/gun/tile"
    text = (out / "materials/surfaces/gun/tile.decl").read_text()
    vm = np.array([16, 16, (120 - 64) // 2 + 32, (120 - 48) // 2 + 16]) / mega2.TEXELS
    assert ", ".join(f"{v:.10f}" for v in vm) in text
    assert all(bimage.parse(p.read_bytes()).mips for p in (out / "images/surfaces").glob("*.bimage"))
    pickup = (out / "materials/surfaces/pickup/tile.decl").read_text()
    assert "ambientprogram\toutsidenonvmtr" in pickup
    assert "shadowprogram\tshadownonvmtr" in pickup
    assert "landpagefile" not in pickup
    slots = dict(re.findall(r'spare(\w+map)\s+"([^"]+)"', pickup))
    assert set(slots) == {"diffusemap", "bumpmap", "specularmap", "powermap"}
    for role, path in slots.items():
        img = bimage.parse((out / Path(path).with_suffix(".bimage")).read_bytes())
        assert (img.width, img.height) == maps[role].size
        if role == "bumpmap":
            mip = img.mips[0]
            r, g, b, a = Image.frombytes("RGBA", (1, 1), mip.data, "bcn", 3).getpixel((0, 0))
            assert abs(g - 128) < 4 and b == 255 and a == 128
    reader = mega2.Member(out / "virtual-textures/surfaces_sq1.mega2")
    try:
        # An 8x8 finish should retain its specular and normal values in its
        # one-texel mip and the coarser filters used at oblique angles.
        tiny_decl = (out / "materials/surfaces/gun/tiny.decl").read_text()
        transform = re.search(r"(?m)^virtualmapping\s+\{([^}]+)\}", tiny_decl)[1]
        size = np.rint(np.fromstring(transform, sep=",") * mega2.TEXELS).astype(int)
        assert tuple(size[:2]) == (8, 8)
        centre = size[2:] + 4
        values = []
        for level in (0, 3, 4):
            px, py = centre // (1 << level)
            payload = reader.page(level, px // mega2.PAGE, py // mega2.PAGE)
            plane = page.parse(payload)["streams"]["p1"]
            texels = np.frombuffer(hdp.decode(plane), np.uint8).reshape(128, 128, 4)
            values.append(texels[py % mega2.PAGE + mega2.BORDER, px % mega2.PAGE + mega2.BORDER])
        np.testing.assert_allclose(values[1:], np.broadcast_to(values[0], (2, 4)), atol=5)
    finally:
        reader.data.close()


def _alias(name, address, secondary, sound_pointer, body=b"", delay=0):
    row = bytearray(184)
    struct.pack_into("<6I", row, 0, address, name_hash(name), 0, secondary, 0, sound_pointer)
    struct.pack_into("<6f", row, 28, 0.75, 0.95, 0.9, 1.1, 0, 500)
    struct.pack_into("<f", row, 60, 1)
    struct.pack_into("<I", row, 124, delay)
    header = struct.pack("<3I", 0xffffffff, 0xffffffff, 1) + name.encode() + b"\0"
    return header + row + body


@pytest.mark.parametrize("filename", ["sfx/cue.wav", ",sfx/cue.wav"])
def test_layered_shared_soundfile_native_bank(tmp_path, filename):
    sample = io.BytesIO()
    with wave.open(sample, "wb") as f:
        f.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        f.writeframes(np.arange(220, dtype="<i2").tobytes())
    source = sample.getvalue()
    file_data = struct.pack("<5I", 0x0101, 0xffffffff, 0, 0, 0)
    loaded = struct.pack("<3I", 0xffffffff, 0xffffffff, len(source)) + filename.encode() + b"\0" + source
    addr = 0x80001001
    # Four bytes of NUL-terminated list name, then 184 alias bytes and
    # six bytes of secondary name (rounded to a four-byte boundary).
    pointer = addr + 4 + 184 + 8
    data = (_alias("one", addr, 0xffffffff, 0xffffffff, b"layer\0" + file_data + loaded)
            + _alias("layer", 0x80002001, 0, pointer, delay=75))
    zone = SoundZone(data, ["one", "layer"])
    assert zone.resolve("one")[0].secondary == "layer"
    assert zone.resolve("layer")[0].file == filename
    export = tmp_path / "export"
    sound_dir = export / "sound/sfx"
    sound_dir.mkdir(parents=True)
    (sound_dir / "cue.wav").write_bytes(source)
    refs = write_sounds([(zone, export)], None, ["one"], tmp_path / "mod", "test0001")
    assert refs == {"one": "sounds/one"}
    raw = (tmp_path / "mod/sounds/weapon.bnk").read_bytes()
    chunks = dict(hirc.walk_bank(raw))
    assert struct.unpack_from("<I", chunks[b"BKHD"])[0] == 113
    _, off, n = struct.unpack("<III", chunks[b"DIDX"])
    info = ima.parse_wem(chunks[b"DATA"][off:off+n])
    assert info["channels"] == 1
    cursor = hirc.Cursor(chunks[b"HIRC"])
    actions, events = [], []
    for _ in range(cursor.u32()):
        kind = cursor.u8()
        body = cursor.take(cursor.u32())
        if kind == 3:
            actions.append(hirc.parse_action_full(body))
        if kind == 4:
            events.append(hirc.parse_event(body))
    cursor.exact()
    assert events == [hirc.Event(hirc.fnv1_32("play_one"), tuple(a.object_id for a in actions))]
    assert actions[1].properties == (hirc.Property(0x0e, 75),)

    # The perspective event uses different media routes and retains layers at
    # their source delay. A third-person-only event keeps its local branch empty.
    from mounts.sdk.doom2016.sound.bank_check import parse_bank
    paired = tmp_path / "paired"
    refs = write_sounds([(zone, export)], None, ["one", "layer"], paired, "test0001",
                        locality_pairs=[("one", "layer"), ("", "layer")])
    objs = parse_bank((paired / "sounds/weapon.bnk").read_bytes())["objs"]
    first = hirc.fnv1_32("first_person")
    third = hirc.fnv1_32("third_person")
    for pair, expected in [(("one", "layer"), [(1, 0), (1, 1)]), (("", "layer"), [(0, 1)])]:
        event_id = hirc.fnv1_32("play_" + refs[pair].removeprefix("sounds/"))
        switches = [objs[objs[a]["target"]] for a in objs[event_id]["actions"]]
        assert [(len(s["switch"][first]), len(s["switch"][third])) for s in switches] == expected
        for s in switches:
            assert s["type"] == 6 and s["group"] == hirc.fnv1_32("locality")
            assert s["default"] == third
            assert all(objs[i]["att"] is None for i in s["switch"][first])
            assert all(objs[i]["att"] is not None for i in s["switch"][third])
