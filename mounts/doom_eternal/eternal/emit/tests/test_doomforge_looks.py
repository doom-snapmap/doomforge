"""The Graphics SDK's writer (doomforge.doom2016.graphics) and the fills that translate a converter's description of a
draw into looks: the writer's lines for the defaults and for every field, and, for stand-ins of the Tyrant's two
layered materials and its three particle materials (one per mode), every look field against the component of the
program vector it was made from. No game input."""

from __future__ import annotations

import numpy as np

from mounts.sdk.doom2016.effects import materials as PM
from mounts.sdk.doom2016.graphics import (
    Layer, LayeredLook, ParticleLook, layered_material_lines, parse_particle_look, particle_material_lines)
from mounts.sdk.doom2016.vt import program as VP
from mounts.doom_eternal.eternal.audit.particleparms import particle_parm

BASE = ['diffusemap\t"d.tga"', "packedspec\t0.000000"]


# ------------------------------------------------------------------------------------------------ the writer
def test_a_look_of_defaults_writes_the_type_key_and_the_base_lines_only():
    assert layered_material_lines(LayeredLook(), BASE) == ["type\tlayered"] + BASE
    assert particle_material_lines(ParticleLook(), BASE) == ["type\tparticle"] + BASE


def test_every_layered_field_is_written_in_the_sdks_spelling_when_it_differs():
    look = LayeredLook(wounds=True, layermask="m/mask.tga", baseheight="m/bh.tga", baseheightblend=0.5,
                       basetiling=(2.0, 3.0), basescroll=(0.1, 0.0), baseglow=(0.5, 0.5, 0.5), burn="m/burn.tga",
                       burnglow="m/bg.tga", burnblood="m/bb.tga", burntiling=(8.0, 8.0),
                       burnnoise=(2.0, 3.0, 0.5, 0.25), burnheat=(1.0, 0.5, 0.0))
    look.layers[1] = Layer(colour="m/rock.tga", normal="m/rock_n.tga", smoothness=0.9, height="m/rock_h.tga",
                           specular=(0.2, 0.2, 0.2), glow="m/rock_g.tga", repeat=3.0, tiling=(2.0, 2.0),
                           scroll=(0.0, 0.5), coverage=0.5, heightblend=2.0, softness=0.5,
                           weights=(0.2, 0.5, 0.0, 0.0, 1.0))
    look.layers[3] = Layer(colour=(0.35, 0.05, 0.03))
    got = layered_material_lines(look, BASE)
    assert got[:3] == ["type\tlayered"] + BASE
    assert got[3:] == [
        "wounds\tyes", "layermask\tm/mask.tga",
        "layer2\tm/rock.tga", "layer2normal\tm/rock_n.tga", "layer2smoothness\t0.9", "layer2height\tm/rock_h.tga",
        "layer2specular\t{ 0.2, 0.2, 0.2 }", "layer2glow\tm/rock_g.tga", "layer2repeat\t3",
        "layer2tiling\t{ 2, 2 }", "layer2scroll\t{ 0, 0.5 }", "layer2coverage\t0.5", "layer2heightblend\t2",
        "layer2softness\t0.5", "layer2weights\t{ 0.2, 0.5, 0, 0, 1 }",
        "layer4\t{ 0.35, 0.05, 0.03 }",
        "baseheight\tm/bh.tga", "baseheightblend\t0.5", "basetiling\t{ 2, 3 }", "basescroll\t{ 0.1, 0 }",
        "baseglow\t{ 0.5, 0.5, 0.5 }", "burn\tm/burn.tga", "burnglow\tm/bg.tga", "burnblood\tm/bb.tga",
        "burntiling\t{ 8, 8 }", "burnnoise\t{ 2, 3, 0.5, 0.25 }", "burnheat\t{ 1, 0.5, 0 }"]


def test_a_layer_that_holds_a_default_writes_only_its_colour():
    look = LayeredLook()
    look.layers[0] = Layer(colour=(1.0, 1.0, 1.0), smoothness=0.5, height="h.tga", weights=(1, 1, 1, 1, 1))
    assert layered_material_lines(look, []) == ["type\tlayered", "layer1\t{ 1, 1, 1 }", "layer1height\th.tga"]


def test_every_particle_field_is_written_in_the_sdks_spelling_when_it_differs():
    look = ParticleLook(lighting="explosion", glow=4.0, glowmask="m/em.tga", glowmaskcolour=(1.0, 0.4, 0.1),
                        glowmaskstrength=2.0, gradient=(1.0, 0.5, 0.0, 1.0, 1.0, 0.8), nearfade=(40.0, 8.0),
                        softdistance=5.0, depthoffset=1.5, litscale=3.0)
    got = particle_material_lines(look, BASE)
    assert got == ["type\tparticle"] + BASE + [
        "lighting\texplosion", "glow\t4", "glowmask\tm/em.tga", "glowmaskcolour\t{ 1, 0.4, 0.1 }",
        "glowmaskstrength\t2", "gradient\t{ 1, 0.5, 0, 1, 1, 0.8 }", "nearfade\t{ 40, 8 }", "softdistance\t5",
        "depthoffset\t1.5", "litscale\t3"]
    assert parse_particle_look("{\n" + "\n".join(got) + "\n}\n") == look


# ------------------------------------------------------------------------------------------------ the layered fill
class _Images:
    """The stand-in for the board's images: a name in CONSTS is one colour, a name ending ``_img`` is a real image."""

    CONSTS = {"const:white": (1, 1, 1, 1), "const:black": (0, 0, 0, 1), "const:mid": (0.498039216,) * 3 + (1,)}

    def const(self, name):
        return np.asarray(self.CONSTS[name], np.float32) if name in self.CONSTS else None

    def meta(self, name):
        return {"format": 54}

    def mips(self, name):
        raise KeyError(name)


def _layer(prefix, **over):
    res = {"albedo": prefix + "_a_img", "normal": prefix + "_n_img", "smoothness": prefix + "_s_img",
           "heightmap": prefix + "_h_img", "specular": "const:white", "bloommaskmap": "const:black"}
    res.update(over)
    return {"res": res, "tiling": (1.0, 1.0), "scroll": (0.0, 0.0), "albedo_scale": 1.0, "albedo_bias": 0.0,
            "spec_scale": 1.0, "spec_bias": 0.0, "emissive_colour": (1.0, 1.0, 1.0), "emissive_scale": 0.0}


def _spec(name, layers, **over):
    spec = {"material": name, "base": {"tiling": (1.0, 1.0), "scroll": (0.0, 0.0), "emissive_colour": (1.0, 1.0, 1.0),
                                       "emissive_scale": 1.0, "res": {"heightmap": "const:mid"}},
            "layers": layers, "mask": "mask_img", "layerscale": [1.0] * 4, "tiling": (1.0,) * 4,
            "hscale": (1.0,) * 4, "soft": (0.25,) * 4, "s_albedo": (1.0,) * 4, "s_normal": (1.0,) * 4,
            "s_spec": (1.0,) * 4, "s_smooth": (1.0,) * 4, "s_emissive": (1.0,) * 4, "blendheightmapscale": 1.0}
    spec.update(over)
    return spec


# the numbers of the Tyrant's head and wound materials (their emitted vectors)
HEAD = _spec("head", [_layer("pores"), _layer("rock"), _layer("pimples"), _layer("pores4")],
             tiling=(20.0, 3.0, 50.0, 1.0), s_albedo=(-0.1, 0.0, 0.2, 1.0), s_normal=(0.3, 0.5, 0.2, 1.0),
             s_spec=(0.0, 0.0, 0.0, 1.0), s_smooth=(0.0, 0.0, 0.0, 1.0))
WOUNDS = _spec("wounds", [_layer("pores"), _layer("rock"), _layer("pimples"), _layer("pores4")],
               tiling=(20.0, 6.0, 10.0, 10.0), s_albedo=(0.5, 1.0, 0.0, 1.0), s_normal=(1.0,) * 4,
               s_spec=(-1.0, -1.0, 0.5, 0.0), s_smooth=(1.0, 0.0, 1.0, 1.0), s_emissive=(1.0, 1.0, 0.0, 0.0))


def _image_of(res):
    return res if isinstance(res, str) else "const/" + "_".join("%g" % x for x in res[1])


def test_the_tyrants_two_layered_materials_hold_every_vector_component_as_a_look_field():
    for spec, wounds in ((HEAD, False), (WOUNDS, True)):
        vec, tex = VP.program_parms(spec, _Images(), 1.0)
        notes = []
        look = VP.program_look(spec, _Images(), 1.0, _image_of, wounds, notes)
        assert notes == [] and look.wounds is wounds
        assert look.layermask == tex["layerblendmask"]
        for i, layer in enumerate(look.layers):
            k = i + 1
            assert layer.colour == tex["blendlayer%dalbedomap" % k] and layer.normal == tex["blendlayer%dnormalmap" % k]
            assert layer.smoothness == tex["blendlayer%dsmoothnessmap" % k]
            assert layer.height == tex["blendlayer%dheightmap" % k]
            assert layer.repeat == vec["layerstilingfactor"][i] and layer.coverage == vec["multiblendlayerscale"][i]
            assert layer.heightblend == vec["multiblendheightmapscale"][i]
            assert layer.softness == vec["multiblendsoftness"][i]
            assert layer.tiling == tuple(vec["blendlayer%dtiling" % k][:2])
            assert layer.scroll == tuple(vec["blendlayer%dtiling" % k][2:])
            assert layer.specular == tuple(vec["blendlayer%dspecular" % k][:3])
            assert layer.glow == tuple(vec["blendlayer%demissive" % k][:3])
            assert layer.weights == tuple(vec[n][i] for n in (
                "multiblendalbedoscale", "multiblendnormalscale", "multiblendspecularscale",
                "multiblendsmoothnessscale", "multiblendemissivescale"))
        assert look.baseheight == float(np.float32(0.498039216))     # the constant base height, as a value
        assert look.baseheightblend == vec["blendheightmapscale"][0]
        assert look.basetiling == tuple(vec["blendlayer0tiling"][:2])
        assert look.basescroll == tuple(vec["blendlayer0tiling"][2:])
        assert look.baseglow == tuple(vec["blendlayer0emissive"][:3])
        assert vec["multilayerember"] == [0.0] * 4 and (look.burn, look.burnglow, look.burnblood) == (None,) * 3
        assert look.burntiling == tuple(vec["multilayerembertiling"][:2])
        assert look.burnnoise == tuple(vec["multilayerembernoise"]) and look.burnheat == tuple(vec["multilayeremberhot"][:3])


def test_the_tyrants_materials_write_the_fields_that_differ_with_the_vectors_numbers():
    look = VP.program_look(HEAD, _Images(), 1.0, _image_of, False)
    lines = layered_material_lines(look, [])
    assert "layer1repeat\t20" in lines and "layer3repeat\t50" in lines and "layer4repeat\t1" not in lines
    assert "layer1weights\t{ -0.1, 0.3, 0, 0, 1 }" in lines
    assert "layer4specular\t{ 1, 1, 1 }" in lines and "layer1specular\t{ 0, 0, 0 }" not in lines
    assert "layer1smoothness\t0.5" not in lines and "layer4coverage\t0" in lines     # the mask has no alpha layer
    assert not any(ln.startswith("wounds") for ln in lines)
    wounds = layered_material_lines(VP.program_look(WOUNDS, _Images(), 1.0, _image_of, True), [])
    assert "wounds\tyes" in wounds and "layer2specular\t{ 1, 1, 1 }" in wounds


def test_an_absent_layer_writes_nothing_and_an_extra_image_is_a_layers_specular_glow_or_the_burn():
    class Images(_Images):
        def const(self, name):
            return None if name.endswith("_img") else super().const(name)

    spec = _spec("ember", [_layer("a", specular="spec_img"), None, _layer("c", bloommaskmap="glow_img"), None])
    spec["layers"][2]["emissive_scale"] = 1.0
    spec["base"]["res"]["bloommaskmap"] = "base_glow_img"
    spec["ember"] = {"burnt": "burnt_img", "capblood": "blood_img", "tiling": (6.0, 6.0),
                     "noise_tiling": (1.0, 2.0, 0.5, 0.25), "colour": (2.0, 0.2, 0.0)}
    notes = []
    look = VP.program_look(spec, Images(), 1.0, _image_of, False, notes)
    # the program binds two extra images: the burnt tile and the base glow (burnglow) keep theirs, the rest is a colour
    lines = layered_material_lines(look, [])
    assert not any(ln.startswith(("layer2", "layer4")) for ln in lines)
    assert look.burn == "burnt_img" and look.burnglow == "base_glow_img" and look.burnblood is None
    assert "burntiling\t{ 6, 6 }" in lines and "burnnoise\t{ 1, 2, 0.5, 0.25 }" in lines
    assert "burnheat\t{ 2, 0.2, 0 }" in lines and any("mean colour" in n for n in notes)


# ------------------------------------------------------------------------------------------------ the particle fill
def _old_vectors(mode, emissive_mult, mask_mult, depth_offset, near_begin, near_end, soft, colour, colour2,
                 emissive_map, lit_scale):
    """What the converter wrote before looks, one vector a key."""
    return {"eternalparticle": [mode, emissive_mult, mask_mult, depth_offset],
            "eternalparticlefade": [near_begin, near_end, soft, 1.0 if emissive_map else 0.0],
            "eternalparticlecolor": list(colour[:3]) + [1.0],
            "eternalparticlecolor2": list(colour2[:3]) + [lit_scale]}


STAGES = {   # one stage of each mode: unlit, lit, explosion
    "unlit": (0, 1.0, 0.0, 0.0, 52.5, 26.2, 52.5, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0), None, 1.0),
    "lit": (1, 1.0, 2.0, 0.0, 52.5, 26.2, 21.0, (1.0, 0.4, 0.1), (0.0, 0.0, 0.0), "mods/s/em.tga", 3.0),
    "explosion": (4, 10.0, 1.0, 1.5, 0.0, 0.0, 21.0, (1.0, 0.3, 0.0), (1.0, 0.4, 0.1), "mods/s/em.tga", 1.0),
}


def test_the_particle_looks_of_the_three_modes_hold_the_old_vectors_components():
    for name, args in STAGES.items():
        mode, _e, _m, _d, nb, ne, soft, _c1, _c2, sheet, _ls = args
        v = _old_vectors(*args)
        look = PM.particle_look(*args)
        assert look.lighting == {0: "unlit", 1: "lit", 4: "explosion"}[mode], name
        assert float(mode) == v["eternalparticle"][0] and look.glow == v["eternalparticle"][1]
        assert look.glowmaskstrength == v["eternalparticle"][2] and look.depthoffset == v["eternalparticle"][3]
        # the fade's two distances when it is on; the soft distance, its third component
        assert look.nearfade == ((v["eternalparticlefade"][0], v["eternalparticlefade"][1]) if nb > ne else None)
        assert look.softdistance == v["eternalparticlefade"][2]
        assert look.glowmask == sheet and (look.glowmask is not None) == bool(v["eternalparticlefade"][3])
        assert look.litscale == v["eternalparticlecolor2"][3]
        if mode == 4:      # the explosion's gradient: the colour vector's rgb then the second's
            assert list(look.gradient) == v["eternalparticlecolor"][:3] + v["eternalparticlecolor2"][:3]
        else:              # the emissive mask's colour
            assert list(look.glowmaskcolour) == v["eternalparticlecolor"][:3]
        # a reader of the written material (the audits) gets the vectors back for the components the mode reads
        text = "{\n" + "\n".join(PM.particle_program_lines("t.tga", *args[:10], None, args[10])) + "\n}\n"
        got = {k: particle_parm(text, k) for k in v}
        assert got["eternalparticle"] == v["eternalparticle"], name
        assert got["eternalparticlefade"][2:] == v["eternalparticlefade"][2:], name
        assert mode == 0 or got["eternalparticlecolor"][:3] == v["eternalparticlecolor"][:3]
        assert got["eternalparticlecolor2"][3] == v["eternalparticlecolor2"][3]


def test_the_particle_check_names_the_stage_lines_and_the_tail_only():
    lines = PM.particle_program_lines("t.tga", 1, 1, 0, 0, 40, 8, 5, (1, 1, 1), (0, 0, 0), None, (4, 4))
    text = PM.particle_check_text(lines)
    assert "transmap\tt.tga" in text and "texanimdims" in text and "lighting" not in text and "look\t" not in text
