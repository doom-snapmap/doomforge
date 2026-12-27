"""This pass's effect rules on made-up decl text (no game data; the Eternal reflection dump is tracked):
lengths by Eternal's reflected units, disabled actions, render parm values, ribbon durations, the image format
table, and a particle stage's shading for Snapmap+'s particle program."""
from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.effects import materials as M16
from mounts.sdk.doom2016.image import bimage as B
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.read import typeinfo as T
from mounts.doom_eternal.eternal.rules import texture as TX
from mounts.doom_eternal.eternal.rules.effects import fxbuild as F


def _stage(body: str):
    return parse("{\n\titem[0] = {\n%s\n\t}\n}" % body).get("item[0]")


def test_the_reflection_gives_each_particle_and_fx_field_its_unit():
    assert T.unit("particle", "stages.item[0].systemProperties.cameraOffset") == "m"
    assert T.unit("particle", "edit.stages.item[].orientation.segmentLength") == "m"
    assert T.unit("particle", "stages.item[3].speed.speed.speed[1].val0") == "m/s"
    assert T.unit("particle", "stages.item[3].speed.speed.speed[1].variance") is None
    assert T.unit("particle", "stages.item[0].pivot.pivotOffset.x") is None
    assert T.unit("particle", "stages.item[0].size.aspectRatio.val0") is None
    assert T.unit("fx", "editEvents.item[2].extents.x") == "m"
    assert T.unit("fx", "editEvents.item[2].screenShakeParms.maxOffset.y") == "m"
    assert T.unit("fx", "editEvents.item[2].duration") is None
    assert T.unit("ribbon2", "lifespan") == "s"


def test_a_legacy_stage_converts_every_length_its_reflection_names_and_nothing_else():
    st = _stage('\t\tsystemProperties = {\n\t\t\tcameraOffset = -0.5;\n\t\t\tboundsExpansion = 2;\n\t\t}\n'
                '\t\torientation = {\n\t\t\ttype = "POR_TRAIL";\n\t\t\tsegmentLength = 0.2;\n\t\t}\n'
                '\t\tpivot = {\n\t\t\tpivotOffset = {\n\t\t\t\tx = -1;\n\t\t\t}\n\t\t}\n'
                '\t\tsize = {\n\t\t\tsize = {\n\t\t\t\tsize[0] = {\n\t\t\t\t\tval0 = 0.6;\n\t\t\t\t\tvariance = 0.4;\n'
                '\t\t\t\t}\n\t\t\t}\n\t\t}')
    F._prep_legacy(st)
    m = UNITS_PER_METRE
    assert abs(float(st.scalar("systemProperties", "cameraOffset")) + 0.5 * m) < 1e-4
    assert abs(float(st.scalar("systemProperties", "boundsExpansion")) - 2 * m) < 1e-4
    assert st.scalar("orientation", "segmentLength") == "0.2"          # a trail's segment step: seconds
    assert st.find("pivot", "pivotOffset").scalar("x") == "-1"
    assert abs(float(st.find("size", "size", "size[0]").scalar("val0")) - 0.6 * m) < 1e-4
    assert st.find("size", "size", "size[0]").scalar("variance") == "0.4"


def test_an_aimed_segment_and_a_helixs_sizes_are_lengths_its_rates_are_not():
    parms = "".join("parms[%d] = { val0 = %g; } " % (i, v) for i, v in enumerate((2, 2, 5, 7, -3)))
    st = _stage('orientation = { type = "POR_AIMED"; segmentLength = 0.2; } '
                'customPath = { type = "PPATH_HELIX"; parms = { ' + parms + '} }')
    F._prep_legacy(st)
    m = UNITS_PER_METRE
    assert abs(float(st.scalar("orientation", "segmentLength")) - 0.2 * m) < 1e-4
    got = [float(st.find("customPath", "parms", "parms[%d]" % i).scalar("val0")) for i in range(5)]
    assert got == pytest.approx([2 * m, 2 * m, 5 * m, 7, -3 * m], rel=1e-5)


def test_a_render_parm_action_writes_its_parm_value_as_2016s_item_colour():
    ev = parse('{ item[0] = { type = "FX_RENDERPARM"; color = { x = 0.5; } renderParmParms = { declRenderParm = '
               '"iceweight"; parmType = "FX_PARM_VEC4"; vec4 = { x = 0; y = 0.25; } } } }').get("item[0]")

    class Ledger:
        rows = []

        def row(self, *a):
            self.rows.append(a)

    F.renderparm_value(Ledger(), ev, "a/b", "fx/a/b")
    assert [(c.key, c.value) for c in ev.get("color").children] == [("x", "0"), ("y", "0.25"), ("z", "1"), ("w", "1")]
    assert [c.key for c in ev.get("renderParmParms").children] == ["declRenderParm"]
    ev = parse('{ item = { renderParmParms = { color = { g = 0.5; a = 0.25; } } } }').get("item")
    assert F.eternal_parm_value(ev.get("renderParmParms")) == pytest.approx([1, 0.21404114, 1, 0.25])
    F.renderparm_value(Ledger(), ev, "a/b", "fx/a/b")
    assert [float(c.value) for c in ev.get("color").children] == pytest.approx([1, 0.21404114, 1, 0.25])
    assert F.eternal_parm_value(parse('{ r = { declRenderParm = "x"; } }').get("r")) is None


def test_eternal_bc7_srgb_is_carried_as_bc7():
    assert TX.PASSTHROUGH[35] == B.FMT_BC7 and TX.PASSTHROUGH[23] == B.FMT_BC7 and TX.PASSTHROUGH[34] == B.FMT_BC3


class _Effects:
    PROGRAM_TEMPLATES = ("template/effect/cpu_particle", "template/effect/cpu_particle_light_atlas")

    def __init__(self, template="template/effect/cpu_particle", uber_x=None):
        self.template, self.uber_x = template, uber_x

    def _merged(self, name):
        parms = {}
        if self.uber_x is not None:
            parms["particleuberparms1"] = parse("{ p = { x = %s; } }" % self.uber_x).get("p")
        return self.template, parms, None


class _Ctx:
    def __init__(self, effects):
        self.effects = effects


def test_a_legacy_stage_shades_by_its_own_render_mode_with_eternals_defaults():
    st = _stage('\t\tsystemProperties = {\n\t\t\tmaterial = "effect/fire/exp_m_02";\n\t\t}\n'
                '\t\trendering = {\n\t\t\trenderMode = "PRENDER_MODE_OLD_EXPLOSION";\n\t\t\temissiveMultiplier = 10;\n'
                '\t\t\texplosionGradient2 = {\n\t\t\t\tr = 1;\n\t\t\t\tg = 0.349;\n\t\t\t}\n\t\t}\n'
                '\t\tcolorAttributes = {\n\t\t\tsoftParticleAlphaScale = 0.4;\n\t\t}')
    s = F.stage_shading(_Ctx(_Effects(uber_x=1)), st)
    m = UNITS_PER_METRE
    assert s["mode"] == 4 and s["emissive_mult"] == 10 and s["mask_mult"] == 1.0
    assert s["colour"] == (1.0, 0.349, 0.0) and s["colour2"] == (0.0, 0.0, 0.0)
    assert abs(s["near_begin"] - 1.0 * m) < 1e-6 and abs(s["near_end"] - 0.5 * m) < 1e-6
    assert abs(s["soft"] - 0.4 * m) < 1e-6 and s["lit_scale"] == 1.0
    # no render mode: the material's, and the legacy emissive multiplier's default is 0
    plain = _stage('\t\tsystemProperties = {\n\t\t\tmaterial = "effect/smoke/smo_thin_m";\n\t\t}')
    s = F.stage_shading(_Ctx(_Effects(uber_x=1)), plain)
    assert s["mode"] == 1 and s["emissive_mult"] == 0.0 and abs(s["soft"] - m) < 1e-6
    # a liquid keeps 2016's blood program; a light stage and a distortion are not the program's
    assert F.stage_shading(_Ctx(_Effects(uber_x=2)), plain) is None
    assert F.stage_shading(_Ctx(_Effects(template="template/effect/cpu_distortion")), plain) is None
    light = _stage('\t\tlight = {\n\t\t\tisLight = true;\n\t\t}')
    assert F.stage_shading(_Ctx(_Effects()), light) is None


def test_a_new_system_stage_folds_its_vertex_lighting_terms():
    unlit = _stage('\t\tnewSystem = true;\n\t\tsystemPropertiesNEW = {\n\t\t\tmaterial = "effect/spark/x";\n'
                   '\t\t\temissive = 2;\n\t\t}\n\t\trenderingNEW = {\n\t\t\tmode = "PRENDER_MODE_UNLIT";\n\t\t}')
    s = F.stage_shading(_Ctx(_Effects()), unlit)
    assert s["mode"] == 0 and abs(s["gp0"] - (3.0 ** 2 - 1) / 200) < 1e-9 and s["gp3"] == 1.0
    assert s["emissive_mult"] == 1.0 and abs(s["near_end"] - 0.1 * UNITS_PER_METRE) < 1e-6
    lit = _stage('\t\tnewSystem = true;\n\t\tsystemPropertiesNEW = {\n\t\t\tmaterial = "effect/spark/x";\n'
                 '\t\t\temissive = 2;\n\t\t}')
    s = F.stage_shading(_Ctx(_Effects()), lit)
    assert s["mode"] == 1 and s["lit_scale"] == 3.0 and abs(s["gp0"] - 0.01) < 1e-9
    out = _stage('\t\tsystemProperties = {\n\t\t}')
    F._new_generic_parms(out, s)
    gp = out.find("genericParm", "genericParm")
    assert [gp.find(f"genericParm[{i}]").scalar("val0") for i in range(4)] == ["0.01", "0", "0", "1"]


from mounts.sdk.doom2016.graphics.looks import PARTICLE_FIELDS


def test_ribbon_length_coordinates_are_independent_of_a_scrolling_texture():
    from mounts.doom_eternal.eternal.rules.effects.effects import Effects, PREFIX

    fx = object.__new__(Effects)
    fx.materials = {"trail": {"out": "trail", "text": "{\nstageprogram\tribbonblend\ntiling\t{ 1, 1, -1, 0 }\n}\n"}}
    name = fx.ribbon("trail", lengthfade=(0.1, 0.2)).removeprefix(PREFIX)
    text = fx.materials[name]["text"]
    assert "type\tribbon" in text and "lengthfade\t" in text
    assert "tiling\t{ 1, 1, -1, 0 }" in text
    assert "lengthfade" not in fx.materials["trail"]["text"]
    assert name == fx.ribbon("trail", lengthfade=(0.1, 0.2)).removeprefix(PREFIX)
    assert name != fx.ribbon("trail", lengthfade=(0.2, 0.1)).removeprefix(PREFIX)


def test_ribbon_death_colour_uses_linear_rgb_and_keeps_life_and_length_independent():
    from mounts.doom_eternal.eternal.rules.effects.effects import Effects, PREFIX

    edit = parse("{ edit = { fadeInFraction = 0.2; fadeOutFraction = 0.3; "
                 "ribbonSegment = { colorOnSpawn = { r = 0.5; a = 0.8; } "
                 "colorOnDeath = { b = 0; a = 0.4; } } } }").get("edit")
    age = F._ribbon_age(edit)
    assert age == ((F.idcolor_linear(0.5), 1, 1, .8), (1, 1, 0, .4), (.2, .3))
    fx = object.__new__(Effects)
    fx.materials = {"trail": {"out": "trail", "text": "{\nstageprogram\tribbonblend\n}\n"}}
    name = fx.ribbon("trail", lengthfade=(.1, .4), age=age).removeprefix(PREFIX)
    text = fx.materials[name]["text"]
    fields = dict(line.split("\t", 1) for line in text.splitlines() if "\t" in line)
    def values(key):
        return tuple(float(x) for x in fields[key].strip("{} ").split(","))
    assert values("lengthfade") == (.1, .4) and values("lifefade") == (.2, .3)
    assert values("deathcolour") == (1, 1, 0, .4)
    assert F._ribbon_age(parse("{edit = {ribbonSegment = {colorOnDeath = {r = 1;}}}}").get("edit")) is None


def test_ribbon_node_turbulence_converts_source_units_and_preserves_optional_birth_offset():
    from mounts.sdk.core.decl.decltext import parse
    from mounts.sdk.doom2016.units import UNITS_PER_METRE
    from mounts.doom_eternal.eternal.rules.effects import fxbuild as F
    import pytest

    node = F._ribbon_turbulence(parse("{edit = {turbulenceMagnitude = {x = 0.191; z = -0.2;}}}").get("edit"))
    assert float(node.scalar("frequency")) == pytest.approx(1 / UNITS_PER_METRE)
    assert float(node.scalar("magic", "x")) == pytest.approx(.191 * UNITS_PER_METRE)
    assert float(node.scalar("magic", "y")) == 0
    assert float(node.scalar("magic", "z")) == pytest.approx(-.2 * UNITS_PER_METRE)
    assert float(node.scalar("magic", "w")) == float(node.scalar("velocity")) == 1
    assert node.scalar("magnitude") == "-84001"
    node = F._ribbon_turbulence(parse("{edit = {turbulenceMagnitude = {y = 1;} turbulenceScale = 0; "
                                      "turbulenceSpeedScale = 0; turbulenceOnSpawnPos = true;}}").get("edit"))
    assert node.scalar("magnitude") == "-84002" and float(node.scalar("velocity")) == 0
    assert float(node.scalar("frequency")) == pytest.approx(100 / UNITS_PER_METRE)
    assert float(node.scalar("magic", "w")) == 100
    assert F._ribbon_turbulence(parse("{edit = {turbulenceScale = 2;}}").get("edit")) is None


def test_new_lit_stage_preserves_far_fade_and_the_mask_colour_at_full_strength():
    from mounts.sdk.doom2016.graphics import parse_particle_look

    stage = _stage('\t\tnewSystem = true;\n\t\tsystemPropertiesNEW = {\n\t\t\tmaterial = "effect/misc/x";\n\t\t}\n'
                   '\t\trenderingNEW = {\n\t\t\temissiveMaskMultiplier = 2;\n\t\t\temissiveMaskColor2 = {\n'
                   '\t\t\t\tr = 0.7;\n\t\t\t\tb = 0.71;\n\t\t\t}\n\t\t\tfarFadeBeginDistance = 2;\n'
                   '\t\t\tfarFadeEndDistance = 4;\n\t\t}')
    s = F.stage_shading(_Ctx(_Effects()), stage)
    assert s["glowmaskcolour2"] == (0.7, 1.0, 0.71)
    assert s["farfade"] == (2 * UNITS_PER_METRE, 4 * UNITS_PER_METRE)
    lines = M16.particle_program_lines("mods/s/p.tga", s["mode"], s["emissive_mult"], s["mask_mult"], 0, 0, 0,
                                       s["soft"], s["colour"], s["colour2"], None, None,
                                       glowmaskcolour2=s["glowmaskcolour2"], farfade=s["farfade"])
    look = parse_particle_look("\n".join(lines))
    assert look.glowmaskcolour2 == s["glowmaskcolour2"]
    assert look.farfade == tuple(round(n, 6) for n in s["farfade"])


def test_a_particle_material_is_a_look_with_the_stage_constants_that_differ_from_the_defaults():
    lines = M16.particle_program_lines("mods/s/img.tga", 4, 10, 1, 0, 52.5, 26.2, 21, (1, 0.3, 0), (1, 0.4, 0.1),
                                       "mods/s/em.tga", (8, 8))
    text = "\n".join(lines)
    assert lines[0] == "type\tparticle" and "stageprogram" not in text and "eternalparticle" not in text
    assert "transmap\tmods/s/img.tga" in lines
    assert "texanimdims\t{ 8.000000, 8.000000, 0.000000, 0.000000 }" in lines
    for line in ("lighting\texplosion", "glow\t10", "glowmask\tmods/s/em.tga", "glowmaskstrength\t1",
                 "gradient\t{ 1, 0.3, 0, 1, 0.4, 0.1 }", "nearfade\t{ 52.5, 26.2 }", "softdistance\t21"):
        assert line in lines, line
    assert "depthoffset" not in text and "litscale" not in text and "particlelightatlasprogram" not in text
    unlit = M16.particle_program_lines("mods/s/img.tga", 0, 1, 0, 0, 52.5, 26.2, 52.5, (1, 1, 1), (0, 0, 0), None, None)
    assert [ln for ln in unlit if ln.split("\t")[0] in PARTICLE_FIELDS] == [
        "nearfade\t{ 52.5, 26.2 }", "softdistance\t52.5"]
