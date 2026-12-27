"""An Eternal hair card on 2016's hair programs (doomforge.eternal.rules.board.hair): no game data."""
from __future__ import annotations

import pytest

from mounts.doom_eternal.eternal.rules.board import hair as H

# a hair card of the third ported demon (Eternal's material2 over template/hair), resolved
CARD = {"tiling.x": "1", "tiling.y": "1", "tiling.z": "3", "tiling.w": "3", "hairdiffusewrap": "1",
        "hairalphatestvalue": "0.833000004", "hairspecularshiftscale": "5", "hairanisospecularshift1": "-0.681999981",
        "hairanisospecularshift2": "0.0280000009", "hairanisosmoothness1": "0.375",
        "hairanisosmoothness2": "0.563000023"}


def test_the_hair_passes_are_eternals_hair_programs():
    passes = {"MATERIALPASS_OPAQUE": "hairnew", "MATERIALPASS_Z_PREPASS": "prezdrawalphahair",
              "MATERIALPASS_SHADOW": "hairshadow", "MATERIALPASS_BLEND_ECHO": "hairEcho"}
    assert H.is_hair(passes)
    assert not H.is_hair({**passes, "MATERIALPASS_Z_PREPASS": "prezdrawalpha"})
    assert not H.is_hair({"MATERIALPASS_OPAQUE": "characteropaque"})


def test_a_hair_card_is_written_on_2016s_hair_programs_with_eternals_numbers():
    look = H.look(CARD)
    look.specular, look.smoothness = 0.05, 0.4
    text = "\n".join(look.lines("models/x/hair", "models/x/hair_hairshift"))
    for line in H.PROGRAM_LINES:                        # 2016's hair cards (olivia_haircard) write the four
        assert line in text
    # the pre-pass, shadow and blended edge clip with the death fade (Snapmap+'s variants); the opaque pass is 2016's
    for key, prog in (("zprepassprogram", "hairprez"), ("shadowprogram", "hairshadow"), ("stageprogram", "hairblending")):
        assert f'{key}	"snapmapplus/hair/{prog}"' in text
    assert "ambientprogram	hairnew" in text
    assert "sparediffusemap\tmodels/x/hair" in text and "sparepowermap\tmodels/x/hair_hairshift" in text
    # the alpha test through 2016's degamma of the albedo's alpha: degamma(a) >= w exactly where a >= 0.833
    w = float(text.split("hairparms\t{ ")[1].split(" }")[0].split(", ")[3])
    assert H.srgb_to_linear(0.833000004) == pytest.approx(w, abs=1e-6) and w == pytest.approx(0.6615, abs=1e-3)
    assert "hairparms\t{ 0.050000, 0.400000, 1.000000," in text
    assert "anisospecularparms\t{ -0.682000, 0.028000, 0.375000, 0.563000 }" in text
    assert "tiling\t{ 1.000000, 1.000000, 0.000000, 0.000000 }" in text and not look.dropped


def test_a_tiled_card_is_reported():
    look = H.look({**CARD, "tiling.x": "2"})
    assert look.dropped and "untiled" in look.dropped[0]


def test_the_shift_mask_is_re_encoded_for_2016s_fixed_scale():
    """2016: saturate(degamma(x) * 4); Eternal: saturate(mask * scale) on the linear mask."""
    raw = list(range(0, 256, 5))
    for scale in (0.0, 1.0, 5.0, 0.1, 4.135):
        out = H.shift_mask_values(raw, scale)
        for v, x in zip(raw, out):
            eternal = min(1.0, v / 255.0 * scale)
            assert min(1.0, H.srgb_to_linear(x / 255.0) * 4) == pytest.approx(eternal, abs=0.02)


def test_constant_images_and_the_coverage_mean():
    assert H.constant("textures/system/constant_color/black_noalpha") == 0.0
    assert H.constant("textures/system/constant_color/white.tga") == 1.0
    assert H.constant("models/monsters/x/hair_s.tga") is None
    assert H.coverage_mean([1.0, 0.0, 0.5], [0.0, 1.0, 1.0]) == pytest.approx(0.25)
    assert H.coverage_mean([1.0], [0.0]) is None
