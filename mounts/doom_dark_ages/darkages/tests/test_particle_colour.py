import re

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.particle_colour import rendering_stages
from mounts.doom_dark_ages.darkages.particles import _particle
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.graphics.looks import parse_particle_look
from mounts.sdk.doom2016.image import bimage


def test_adjust_each_colour_input_before_interpolation():
    source = parse("""{ colorAdjustment = { rgbScale = { x = 0.5; } hueShift = -10; valueScale = 0.5; }
        stages = { num = 2; item[0] = { color = { color = {
          initialColor = { r = 1; g = 0; b = 0; a = 0.2; }
          colorGradient = { points = { num = 1; item[0] = { color = { r = 1; g = 0; b = 0; a = 0.7; } } } }
        } colorGradient = { gradient = { points = { num = 1; item[0] = { color = { r = 1; g = 0; b = 0; } } } } } } }
        item[1] = { color = { opacity = { baseValue = 0.6; } } } } }""")
    before = write(source)
    first, second = rendering_stages(source)
    def read(node):
        return [float(node.scalar(k, default="1")) for k in "rgba"]
    assert read(first.find("color", "color", "initialColor")) == pytest.approx([.25, -.25 / 6, 0, .2])
    assert read(first.find("color", "color", "colorGradient", "points", "item[0]", "color")) == pytest.approx(
        [.5, -.5 / 6, 0, .7])
    assert read(first.find("color", "colorGradient", "gradient", "points", "item[0]", "color")) == pytest.approx(
        [.25, -.25 / 6, 0, 1])
    assert second.find("color", "color", "initialColor") is None
    assert write(source) == before
    source.remove("colorAdjustment")
    assert rendering_stages(source)[0] is items(source.get("stages"))[0]


@pytest.mark.mounted
def test_mounted_attack_delivers_adjusted_sprite_ribbon_and_crown():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog, paths.work_directory() as folder:
        rows = []
        records = {r["stage"]: r for r in _particle(catalog, folder, "character/lostsoul_pain/pe_attack_state",
                                                     True, .66, rows, model_effects=True)}
        ribbon = (folder / (records["flame_crown_ribbon_mid"]["target_material"] + ".decl")).read_text()
        mid = .75 * 1.5 * 1.5 * (1 + .75*2)**2
        assert np.fromstring(re.search(r'color2\s+\{([^}]+)', ribbon)[1], sep=",") == pytest.approx([mid]*3+[1.5])
        jaw = records["flame_left_jaw"]
        stages = items(parse((folder / (jaw["target_particle"] + ".decl")).read_text()).find("edit", "stages"))
        sprite = next(s for s in stages if unquote(s.scalar("stageName")) in jaw["target_stage_names"])
        material = (folder / (unquote(sprite.scalar("systemProperties","material")) + ".decl")).read_text()
        authored = parse_particle_look(material)
        colour = float(sprite.scalar("colorAttributes","baseColor","baseColor[0]","val0"))
        assert authored.glow * colour == pytest.approx(.75 * 1.5 * 1.5 * (1+.75*2.5)**2)
        assert authored.coverage == (1.5, 1.)
        for binding in (parse_particle_look(material).colourramp, re.search(r'colourramp\s+"([^"]+)"', ribbon)[1]):
            lookup = bimage.parse((folder / (binding.removesuffix(".tga") + ".bimage")).read_bytes())
            row = np.frombuffer(lookup.mips[0].data, dtype=np.uint8).reshape(8,8,4)[0]
            assert row[0].tolist() == [59,32,79,255] and row[-1].tolist() == [168,71,177,255]
        crown = next(r for r in rows if r.scalar("type") == '"FX_MODEL"')
        assert [float(crown.scalar("color", k)) for k in "xyz"] == pytest.approx([.75]*3)
        crown_material = (folder / (records["flame_ball_curve_mesh4"]["target_material"] + ".decl")).read_text()
        surface = 1.5 * (1+.75*5)**2
        assert np.fromstring(re.search(r'color2\s+\{([^}]+)', crown_material)[1], sep=",") == pytest.approx([surface]*3+[1.5])
