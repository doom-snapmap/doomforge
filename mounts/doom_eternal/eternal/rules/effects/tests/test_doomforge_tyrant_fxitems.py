"""Per-type parms of an fx item, Eternal -> 2016. Made-up decl text; no game data."""
from __future__ import annotations

from types import SimpleNamespace

from mounts.doom_eternal.eternal.rules.effects import fxbuild as F
from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def test_stage_sound_uses_the_active_particle_system():
    stage = parse('''{ edit = { stages = {
        item[0] = { sound = { event = "old"; } soundNEW = { event = "unused_new"; } }
        item[1] = { newSystem = true; sound = { event = "unused_old"; } soundNEW = { event = "new"; } }
        item[2] = { newSystem = true; soundNEW = { event = "new"; } }
    } } }''')
    context = SimpleNamespace(src=SimpleNamespace(tree=lambda kind, name: stage))
    assert F.particle_stage_sounds(context, "sparks") == ["old", "new"]


class Ledger:
    def __init__(self):
        self.rows, self.drops = [], []

    def row(self, decl, t16, key, value, src="", src_key="", src_value=None, rule="copied"):
        self.rows.append((key, value, src_key, src_value))

    def drop(self, decl, t16, key, value, src, reason):
        self.drops.append((key, value))


def event(body: str):
    return parse("{\n\titem[2] = {\n%s\n\t}\n}" % body).get("item[2]")


def _vec(ev, key):
    return [float(c.value) for c in ev.get(key).children]


def test_an_items_extents_are_a_length():
    ev = event('\t\ttype = "FX_LIGHT";\n\t\textents = {\n\t\t\tx = 1;\n\t\t\ty = 2;\n\t\t\tz = 0.5;\n\t\t}')
    ctx = Ledger()
    F._item_extents(ctx, ev, "a/b", "fx/a/b")
    assert [round(v, 3) for v in _vec(ev, "extents")] == [round(UNITS_PER_METRE * k, 3) for k in (1, 2, 0.5)]


class _FxCtx(Ledger):
    def __init__(self):
        super().__init__()
        self.notes = []
        self.corpus = SimpleNamespace(_leaf_enum=lambda *a: ("FX_LIGHT", "FX_BLUR_RADIAL"))
        self.effects = SimpleNamespace()
        self.stock = SimpleNamespace(has_name=lambda *a: False)

    def note(self, *a):
        self.notes.append(a)


def test_a_radial_blur_item_is_dropped_for_every_decl_and_named_in_the_report():
    tree = parse('{ edit = { editEvents = { num = 2; item[0] = { name = "haze"; type = "FX_BLUR_RADIAL"; size = 3; '
                 'blurRadial2Parms = { peakRadius = 6; fadeSlope = 2.5; } } '
                 'item[1] = { name = "glow"; type = "FX_LIGHT"; extents = { x = 1; } } } } }')
    ctx = _FxCtx()
    F.prepare_fx(ctx, tree, "fx/a/b", "fx/a/b", set())
    events = tree.find("edit", "editEvents")
    assert [e.scalar("name") for e in events.children if e.key.startswith("item[")] == ['"glow"']
    assert "BLUR_RADIAL" not in str(tree.find("edit", "editEvents").children) and "radial" not in repr(ctx.rows)
    assert ctx.drops and ctx.drops[0][1] == '"FX_BLUR_RADIAL"'
    assert ctx.notes == [("radial blur", 'fx/a/b ("haze")', F.RADIAL_BLUR_NOT_CARRIED)]
    assert "no radial blur" in F.RADIAL_BLUR_NOT_CARRIED


def _stage(body: str):
    return parse("{\n\titem[4] = {\n%s\n\t}\n}" % body).get("item[4]")


def test_a_light_stage_without_a_material_gets_the_default_point_light_and_its_intensity_as_brightness():
    st = _stage('\t\tsystemProperties = {\n\t\t\ttotalParticles = 1;\n\t\t}\n\t\tlight = {\n\t\t\tisLight = true;\n'
                '\t\t\tintensity = {\n\t\t\t\tval0 = 7;\n\t\t\t\teditCalcType = "PARTICLE_EDIT_CALC_PARAMETRIC_EVAL";\n'
                '\t\t\t\tcalcType = "PARTICLE_CALC_PARAMETRIC_EVAL";\n\t\t\t}\n\t\t}')
    F._prep_legacy(st)
    sp = st.get("systemProperties")
    assert sp.scalar("isLight") == "true"
    assert sp.scalar("material") == '"lights/defaultpointlight"'
    b = st.find("colorAttributes", "brightness")
    assert b is not None and b.scalar("val0") == "7" and b.scalar("calcType") == '"PARTICLE_CALC_PARAMETRIC_EVAL"'


def test_a_light_stage_keeps_its_own_material_and_a_constant_default_intensity_writes_no_brightness():
    st = _stage('\t\tsystemProperties = {\n\t\t\tmaterial = "lights/gaus";\n\t\t}\n\t\tlight = {\n\t\t\tisLight = true;\n'
                '\t\t\tintensity = {\n\t\t\t\teditCalcType = "PARTICLE_EDIT_CALC_CONSTANT";\n\t\t\t}\n\t\t}')
    F._prep_legacy(st)
    assert st.find("systemProperties", "material").value == '"lights/gaus"'
    assert [c.key for c in st.get("systemProperties").children].count("material") == 1
    assert st.find("colorAttributes", "brightness") is None


def test_a_particle_stage_that_is_no_light_gets_no_light_material():
    st = _stage('\t\tsystemProperties = {\n\t\t\ttotalParticles = 2;\n\t\t}')
    F._prep_legacy(st)
    assert st.find("systemProperties", "material") is None
