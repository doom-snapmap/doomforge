"""A destructible fx's render parm items, converted for the material of the pieces they reach (R-G9).

DOOM Eternal plays a destructible's fx on the destructible's render entity; its FX_RENDERPARM items are seen only
through what that material's characteropaque reads: ``instanceemissivecolor`` multiplies the layer emissive of a
material with enableinstanceemissivecolor (not an ember), ``gunglow`` / ``color2`` / ``color3`` light only a heatmask.
2016's page programs read none of them; the tint is the pages' bloomcolor times Eternal's colour, written raw."""

from __future__ import annotations

from mounts.doom_eternal.eternal.rules.effects import fxbuild
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_eternal.eternal.rules.board.multilayer import Decls

FX = """{
    edit = { editEvents = {
        num = 4;
        item[0] = { name = "glow"; type = "FX_RENDERPARM"; duration = 100;
                    renderParmParms = { declRenderParm = "gunglow"; parmType = "FX_PARM_VEC4"; } }
        item[1] = { name = "turn_off_all_glow"; type = "FX_RENDERPARM"; delayMin = 200; delayMax = 200;
                    fadeInTime = 1800; color = { x = 0; y = 0; z = 0; w = 0; }
                    renderParmParms = { declRenderParm = "instanceemissivecolor"; parmType = "FX_PARM_VEC4";
                                        vec4 = { x = 0; y = 0; z = 0; w = 0; } } }
        item[2] = { name = "reset_glow"; type = "FX_RENDERPARM"; duration = 10;
                    color = { x = 0.973445475; y = 0.291770697; z = 0.0865004659; w = 0; }
                    renderParmParms = { declRenderParm = "instanceemissivecolor"; parmType = "FX_PARM_VEC4";
                                        vec4 = { x = 0.973445475; y = 0.291770697; z = 0.0865004659; w = 0; } } }
        item[3] = { name = "splash"; type = "FX_PARTICLE"; particleParms = { declPrt = "p/x"; } }
    } }
}"""


class _Ctx:
    def __init__(self):
        self.dropped, self.table = [], []
        self.eternal_material_decls = Decls(lambda path: "{}")

    def drop(self, decl, t16, key, value, src, reason):
        self.dropped.append((key, reason))

    def row(self, *a, **k):
        self.table.append(a)


def _items(tree):
    ev = tree.find("edit", "editEvents")
    return {unquote(c.scalar("name")): c for c in ev.children if c.key.startswith("item[")}


def test_heat_omission_names_the_inherited_image_on_the_actual_receiver(monkeypatch):
    monkeypatch.setattr(fxbuild, "_receiver_emissive", lambda ctx, name: (None, "no bloom"))
    ctx = _Ctx()
    materials = {"material2/m/stocked.decl": '{ inherit = "m/base"; }',
                 "material2/m/base.decl": '{ edit = { Parms = { heatmask = { filePath = "gibs/heat.tga"; } } } }',
                 "material2/m/black.decl": '{ edit = { Parms = { heatmask = { filePath = "textures/system/constant_color/black_noalpha.tga"; } } } }'}
    ctx.eternal_material_decls = Decls(materials.__getitem__)
    for receiver, expected in (("m/stocked", "uses Eternal heatmask gibs/heat.tga"),
                               ("m/black", "has none"), ("m/unknown", "could not be resolved")):
        tree = parse(FX)
        ctx.dropped.clear()
        fxbuild.adapt_renderparms(ctx, tree, "f", "fx/f", receiver)
        [why] = [why for key, why in ctx.dropped if key.endswith("(glow)")]
        assert receiver in why and expected in why and "gunglow" in why
        assert set(_items(tree)) == {"splash"}


def test_a_lit_receiver_takes_the_tint_on_its_bloomcolor(monkeypatch):
    colour = [1.0, 0.136713, 0.031915]
    monkeypatch.setattr(fxbuild, "_receiver_emissive", lambda ctx, r: (colour, None))
    ctx, tree = _Ctx(), parse(FX)
    sig = fxbuild.adapt_renderparms(ctx, tree, "f", "fx/f", "m/armleft_destructable")
    items = _items(tree)
    assert "glow" not in items and "splash" in items                  # gunglow: no heatmask, dropped
    reset = items["reset_glow"]
    assert unquote(reset.get("renderParmParms").scalar("declRenderParm")) == "bloomcolor"
    c = reset.get("color")
    assert abs(float(c.scalar("x")) - 0.973445) < 1e-5 and abs(float(c.scalar("y")) - 0.291770697 * 0.136713) < 1e-5
    assert abs(float(c.scalar("z")) - 0.0865004659 * 0.031915) < 1e-5
    off = items["turn_off_all_glow"]
    assert unquote(off.get("renderParmParms").scalar("declRenderParm")) == "bloomcolor"
    assert float(off.get("color").scalar("x")) == 0.0 and off.get("renderParmParms").get("vec4") is None
    assert ("glow", "dropped") in sig and len(sig) == 3
    # Eternal applies an item past its end once more; 2016 writes it at its stop only with forceValueWhenStopped:
    # the 10 ms item ends at its colour, the fade without a duration ends only with the fx (Eternal writes nothing)
    assert reset.get("renderParmParms").scalar("forceValueWhenStopped") == "true"
    assert off.get("renderParmParms").scalar("forceValueWhenStopped") is None


def test_a_receiver_without_an_instance_emissive_drops_the_tint(monkeypatch):
    monkeypatch.setattr(fxbuild, "_receiver_emissive", lambda ctx, r: (None, "m/gun has no bloommask emissive"))
    ctx, tree = _Ctx(), parse(FX)
    sig = fxbuild.adapt_renderparms(ctx, tree, "f", "fx/f", "m/gun_destructable")
    assert set(_items(tree)) == {"splash"}
    assert all(s[1] == "dropped" for s in sig) and len(ctx.dropped) == 3
    assert any("no bloommask" in why for _k, why in ctx.dropped)
