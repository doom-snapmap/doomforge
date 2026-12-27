"""The subsurface plane bytes and the cap blood blend in 2016's reading (R-LK1): 2016 reads every page plane through
the sRGB view, so a subsurface image Eternal reads as it is stored is written sRGB-encoded; the blend's red is 2016's
inverse-sense blood mask of Eternal's decoded green."""
from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
from PIL import Image

from mounts.doom_eternal.eternal.rules.board import bake as BK


def _images(tmp_path, fmt_sss=23, fmt_blood=35):
    (tmp_path / "images.json").write_text(json.dumps({"x_sss": {"source": "s", "format": fmt_sss},
                                                      "x_blood": {"source": "b", "format": fmt_blood}}))
    Image.new("RGB", (8, 8), (64, 64, 64)).save(tmp_path / "x_sss.png")
    Image.new("RGBA", (8, 8), (255, 188, 0, 255)).save(tmp_path / "x_blood.png")


def test_png_srgb_reads_the_eternal_format_beside_the_image(tmp_path):
    _images(tmp_path)
    assert BK._png_srgb(str(tmp_path), "x_sss.png") is False
    assert BK._png_srgb(str(tmp_path), "x_blood.png") is True
    assert BK._png_srgb(str(tmp_path), "unknown.png") is True          # not recorded: copied as it is


def test_srgb_encode_bytes_is_what_a_2016_srgb_view_decodes_back():
    a = np.array([0, 10, 64, 128, 255], np.uint8)
    e = BK.srgb_encode_bytes(a)
    dec = np.where(e / 255.0 <= 0.04045, e / 255.0 / 12.92, ((e / 255.0 + 0.055) / 1.055) ** 2.4)
    assert np.allclose(dec * 255.0, a, atol=1.0) and e[2] > a[2]


def test_a_linear_subsurface_image_is_written_encoded_in_both_planes(tmp_path):
    _images(tmp_path)
    m = {"name": "x", "rect": [0, 0, 8, 8], "sss": "x_sss.png"}
    p = BK.material_planes(m, str(tmp_path))
    want = int(BK.srgb_encode_bytes(np.array([64], np.uint8))[0])
    assert int(p[1, 0, 0, 0]) == want and int(p[2, 0, 0, 1]) == want
    _images(tmp_path, fmt_sss=35)
    p = BK.material_planes(m, str(tmp_path))
    assert int(p[1, 0, 0, 0]) == 64                                     # an _SRGB image's bytes stay as they are


def test_the_cap_blood_blend_is_the_inverse_of_eternals_decoded_level(tmp_path):
    from mounts.doom_eternal.eternal.emit.stages.board import BoardStage
    _images(tmp_path)
    put = []
    st = SimpleNamespace(vt_images=str(tmp_path), _fail=lambda *a: None, _put=put.append,
                         names=SimpleNamespace(add=lambda n: None, image_path=lambda n: n, raw_name=lambda n: n))
    from mounts.sdk.doom2016.image import bimage as B
    cooked = {}
    real = B.cook
    B.cook = lambda pixels, w, h, fmt: cooked.setdefault("px", pixels) and b"x"
    try:
        BoardStage._blood_blend(st, "models/x/x_wounds", "x_blood.png")
    finally:
        B.cook = real
    r = cooked["px"][0][0]
    level = ((188 / 255 + 0.055) / 1.055) ** 2.4              # bc7srgb: the green Eternal reads, decoded
    assert abs(r - round(255 * (1 - level))) <= 1 and cooked["px"][0][:3] == (r, r, r)
