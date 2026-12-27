"""Eternal static models (fx FX_MODEL items) carried as 2016 .bmodel, the wound-layer key set (synthetic data only)."""

from __future__ import annotations

import struct
from types import SimpleNamespace

import pytest

from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.core.decl import decltext as T
from mounts.doom_eternal.eternal.rules.effects import fxbuild
from mounts.doom_eternal.eternal.read import staticmodel as SM
from mounts.doom_eternal.eternal.rules.effects.effects import Effects
from mounts.sdk.doom2016.units import UNITS_PER_METRE

MATERIAL = "models/synthetic/thing_mat"


def _stub(nverts: int, stored: int, decomp: int, voff=(-1.0, -0.5, 0.0), vscale=4.0, uvoff=(0.25, 0.5), uvscale=2.0):
    head = bytearray(0x28) + struct.pack("<I", 1)
    name = MATERIAL.encode()
    body = bytes(head) + struct.pack("<I", len(name)) + name + b"\x01\x02\x03\x04" + b"\xff\xff\xff\xff" + b"\0" * 8
    floats = (0, 0, 0, 3, 1.5, 4) + voff + (vscale,) + uvoff + (uvscale,)
    lod = struct.pack("<iIII", -2, nverts, 99, 0x2003C) + struct.pack("<13f", *floats)
    ledger = struct.pack("<III", 4, decomp, stored)
    return body + lod + b"\0" * 8 + ledger


def _geometry(verts, indices):
    nv = len(verts)
    pos = b"".join(struct.pack("<4H", *v["xyz"], 0) for v in verts)
    nrm = b"".join(v["normal"] + v["tangent"] for v in verts)
    uv = b"".join(struct.pack("<2H", *v["uv"]) for v in verts)
    col = b"".join(v["color"] for v in verts)
    return pos + nrm + uv + col + struct.pack(f"<{len(indices)}H", *indices)


VERTS = [
    {"xyz": (0, 0, 0), "normal": b"\x80\x80\xff\x21", "tangent": b"\xff\x80\x80\x81", "uv": (0, 0), "color": b"\xc7\xc7\xc7\xff"},
    {"xyz": (65535, 0, 0), "normal": b"\x80\x80\xff\x21", "tangent": b"\xff\x80\x80\x81", "uv": (65535, 0), "color": b"\xc7\xc7\xc7\xff"},
    {"xyz": (0, 65535, 32768), "normal": b"\x80\x80\xff\x21", "tangent": b"\xff\x80\x80\x81", "uv": (0, 65535),
     "color": b"\xc7\xc7\xc7\xff"},
]


def test_stub_parse_and_ledger_size():
    geometry = _geometry(VERTS, [0, 1, 2])
    stub = _stub(3, stored=77, decomp=len(geometry))
    parsed = SM.parse_stub(stub)
    assert parsed["materials"] == [MATERIAL]
    lod = parsed["lods"][0]
    assert lod["nverts"] == 3 and lod["voff"] == (-1.0, -0.5, 0.0) and lod["vscale"] == 4.0
    assert lod["uvoff"] == (0.25, 0.5) and lod["uvscale"] == 2.0
    assert SM.lod0_decompressed_size(stub, 77) == len(geometry)
    with pytest.raises(SM.StaticModelError):
        SM.lod0_decompressed_size(stub, 78)


def test_decode_converts_metres_to_units_and_keeps_packed_vectors():
    geometry = _geometry(VERTS, [0, 1, 2])
    verts, indices = SM.decode_lod0(SM.parse_stub(_stub(3, 1, len(geometry))), geometry)
    assert indices == [0, 1, 2]
    assert verts[0]["pos"] == pytest.approx((-1.0 * UNITS_PER_METRE, -0.5 * UNITS_PER_METRE, 0.0), abs=1e-4)
    assert verts[1]["pos"][0] == pytest.approx((-1.0 + 4.0) * UNITS_PER_METRE, abs=1e-3)
    assert verts[2]["pos"][2] == pytest.approx((32768 / 65535.0) * 4.0 * UNITS_PER_METRE, abs=1e-3)
    assert verts[1]["uv"] == pytest.approx((0.25 + 2.0, 0.5))
    assert verts[0]["normal"] == b"\x80\x80\xff\x21" and verts[0]["tangent"] == b"\xff\x80\x80\x81"
    with pytest.raises(SM.StaticModelError):
        SM.decode_lod0(SM.parse_stub(_stub(3, 1, 10)), geometry[:20])


def test_convert_writes_a_round_tripping_bmodel_naming_the_given_material():
    geometry = _geometry(VERTS, [0, 1, 2])
    out, info = SM.convert(_stub(3, 1, len(geometry)), geometry, "mods/abcdefgh/" + MATERIAL)
    parsed = bmodel.parse(out)
    assert parsed["material"] == b"mods/abcdefgh/" + MATERIAL.encode()
    assert parsed["nv"] == 3 and parsed["ni"] == 3 and parsed["indices"] == [0, 1, 2]
    assert info["eternal_material"] == MATERIAL and info["vertices"] == 3
    assert parsed["bmin"][0] == pytest.approx(-1.0 * UNITS_PER_METRE, abs=1e-3)


# ---------------------------------------------------------------- the effect material and the fx item
class _Assets:
    def __init__(self, texts, body):
        self.texts, self.body = texts, body

    def decl_text(self, type_folder, name):
        return self.texts.get(name)

    def read(self, ref):
        return self.body


class _Stock:
    def check(self, text):
        return []


EMISSIVE_RT = '{ inherit = "template/emissive"; edit = { Parms = { surfaceemissivescale = 1; } } }'
EMISSIVE = '{ edit = { Parms = { surfaceemissivescale = 1; } } }'
BLADE_MAT = ('{ inherit = "template/emissive_rt"; edit = { Parms = { surfaceemissivescale = 10; '
             'surfaceemissivecolor = { y = 0.5; z = 0.25; w = 0.4; } '
             'surfaceemissivemask = { filePath = "effect/texture/fire/mask.tga"; } } } }')


def _effects(material_text=BLADE_MAT, stub=None):
    geometry = _geometry(VERTS, [0, 1, 2])
    stub = stub or _stub(3, 1, len(geometry))
    row = {"asset_type": "model", "status": "extracted", "body": {}, "streams": [{"stored": {}}]}
    ctx = SimpleNamespace(src=SimpleNamespace(asset=lambda n: row if n == "models/synthetic/thing.lwo" else None))
    texts = {"models/synthetic/thing_mat": material_text, "template/emissive_rt": EMISSIVE_RT,
             "template/emissive": EMISSIVE}
    eff = Effects(ctx, _Assets(texts, stub), _Stock())
    eff._image = lambda path, kind, prefer="": "effect/texture/fire/mask"
    return eff


def test_emissive_rt_model_is_an_effect_surface_on_basicadd():
    eff = _effects()
    rec = eff.fx_model("models/synthetic/thing.lwo")
    assert rec["material"] == "mods/{{salt}}/" + MATERIAL and rec["out"] == "models/synthetic/thing.lwo"
    text = eff.materials[MATERIAL]["text"]
    lines = text.split("\n")
    assert "stageprogram\tbasicadd" in lines                                  # models/weapons/tracer/hellified_shotgun_tracer
    assert "transmap\tmods/{{salt}}/effect/texture/fire/mask.tga" in lines
    assert "color2\t{ 1.000000, 0.500000, 0.250000, 1.000000 }" in lines      # x absent in the decl: 1
    # additive: no program of this kind reads the instance alpha and a material expression reads the material's
    # own parms, so the factor is Eternal's scale alone
    assert "factor	10.000000" in lines and not any(line.startswith("temp") for line in lines)
    assert not any(line.startswith("color\t") for line in lines)
    assert "ambientprogram" not in text                                         # not the virtual-texture board


def test_lit_model_material_is_not_carried_and_says_why():
    eff = _effects('{ inherit = "template/character"; edit = {} }')
    eff.assets.texts["template/character"] = "{ }"
    rec = eff.fx_model("models/synthetic/thing.lwo")
    assert "skip" in rec and "lit surface" in rec["skip"]
    assert eff.fx_model("models/none.lwo")["skip"] == "the model is not in the Eternal inventory"


class _Corpus:
    def record(self, *a):
        return {"enum": ["FX_CINEMATIC_5", "FX_NONE"]}

    def _leaf_enum(self, *a):
        return ["FX_MODEL", "FX_PARTICLE"]


class _FxCtx:
    def __init__(self, effects):
        self.corpus, self.effects = _Corpus(), effects
        self.dropped, self.table, self.notes = [], [], []
        self.stock = SimpleNamespace(has_name=lambda *a: False)

    def drop(self, decl, t16, key, value, src, reason):
        self.dropped.append((key, reason))

    def row(self, *a, **k):
        self.table.append(a)

    def note(self, *a):
        self.notes.append(a)

    def carry(self, *a):
        return a[-1]


FX = ('{ edit = { editEvents = { num = 1; item[0] = { name = "blade"; type = "FX_MODEL"; '
      'startCondition = { num = 1; item[0] = "FX_CINEMATIC_5"; } modelParms = { staticModel = "%s"; } } } } }')


def test_fx_model_item_takes_the_stock_modelname_form():
    ctx = _FxCtx(_effects())
    tree = T.parse(FX % "models/synthetic/thing.lwo")
    fxbuild.prepare_fx(ctx, tree, "fx/x", "src", {"FX_CINEMATIC_5", "FX_NONE"})
    mp = tree.find("edit", "editEvents", "item[0]", "modelParms")
    assert mp.scalar("modelName") == '"mods/{{salt}}/models/synthetic/thing.lwo"'
    assert mp.scalar("customMaterial") == '"mods/{{salt}}/' + MATERIAL + '"'
    assert mp.get("staticModel") is None and not ctx.dropped


def test_shield_table_defaults_and_damage_channel():
    from mounts.doom_eternal.eternal.rules.effects import shield_surface as shield
    row = T.parse('{ shieldColorTable = { num = 2; item[0] = { color = { b = 0; a = 0.5; } } '
                  'item[1] = { color = { r = 0.125; } } } }')
    assert shield.tint(row, 0) == (1, 1, 0, .5)
    assert shield.tint(row, -1) == (.125, 1, 1, 1)
    assert shield.coverage(0, 1, .5) == .5
    assert shield.coverage(0, 1, .125) == 1
    assert shield.coverage(0, 1, 1) == 0


def test_unattached_effect_model_respects_the_authored_two_sided_flag():
    model = "models/synthetic/thing.lwo"
    assert not _effects().fx_model(model)["two_sided"]
    text = BLADE_MAT.replace("Parms =", 'Flags = "MATERIAL_TWOSIDED"; Parms =')
    assert _effects(text).fx_model(model)["two_sided"] == (MATERIAL,)


def test_two_sided_static_surface_only_adds_missing_faces():
    from mounts.sdk.doom2016.model.bmodel import double_sided
    indices = (0, 1, 2, 0, 2, 1, 0, 3, 1)
    paired = double_sided(indices)
    assert paired == indices + (0, 1, 3)
    assert double_sided(paired) == paired


def test_fx_model_item_without_a_carryable_model_is_dropped_with_the_reason():
    ctx = _FxCtx(_effects())
    tree = T.parse(FX % "models/missing.lwo")
    fxbuild.prepare_fx(ctx, tree, "fx/x", "src", {"FX_CINEMATIC_5", "FX_NONE"})
    assert tree.find("edit", "editEvents", "item[0]") is None
    assert "static model not carried: the model is not in the Eternal inventory" in ctx.dropped[0][1]


def test_lit_model_material_the_layout_bakes_goes_to_the_board_not_to_an_effect_decl():
    eff = _effects('{ inherit = "template/character"; edit = { RenderLayers = {} } }')
    eff.board_layout = {MATERIAL}
    rec = eff.fx_model("models/synthetic/thing.lwo")
    assert rec["material"] == "mods/{{salt}}/" + MATERIAL and MATERIAL in eff.board
    assert MATERIAL not in eff.materials                  # the emitter writes the board material, not this module


def test_particle_mesh_is_rewritten_in_2016_field_order_with_places_in_units():
    import struct

    from mounts.doom_eternal.eternal.read import staticmodel as SM

    def vert(x, y, z, s, t, n=b"\x80\x80\xff\x00", tan=b"\xff\x80\x80\x80", col=b"\xc7\xc7\xc7\xff"):
        return struct.pack(">3f", x, y, z) + bytes(8) + n + tan + col + struct.pack(">2f", s, t) + bytes(8)

    quad = [vert(-0.5, -0.5, 0.0, 0.0, 1.0), vert(-0.5, 0.5, 0.0, 0.0, 0.0),
            vert(0.5, -0.5, 0.0, 1.0, 1.0), vert(0.5, 0.5, 0.25, 1.0, 0.0)]
    body = b"\x01LMP" + struct.pack(">I", 4) + b"".join(quad)
    out, info = SM.particle_model(body)
    assert out[:4] == b"\x01LMP" and struct.unpack(">i", out[8:12])[0] == 4 and len(out) == 12 + 48 * 4
    last = out[12 + 48 * 3:]
    x, y, z, s, t = struct.unpack(">5f", last[:20])
    assert abs(x - 0.5 * UNITS_PER_METRE) < 1e-4 and abs(z - 0.25 * UNITS_PER_METRE) < 1e-4 and (s, t) == (1.0, 0.0)
    assert last[20:32] == b"\x80\x80\xff\x00" + b"\xff\x80\x80\x80" + b"\xc7\xc7\xc7\xff"      # normal, tangent, colour
    assert last[32:40] == bytes(8) and last[40:48] == b"\xff\xff\x00\x00\x00\x00\x00\x00"       # as every 2016 member
    assert info["quads"] == 1 and info["bounds"][1][0] == round(0.5 * UNITS_PER_METRE, 3)
    for bad in (b"\x02LMP" + body[4:], body[:-1], b"\x01LMP" + struct.pack(">I", 3) + b"".join(quad[:3])):
        try:
            SM.particle_model(bad)
        except SM.StaticModelError:
            continue
        raise AssertionError("a malformed particle mesh was accepted")



def test_a_scrolling_texture_matrix_is_written_as_expressions_per_moving_axis():
    assert Effects._scroll(-1.0, 0.0) == ["temp1	-1.000000", "smatrix.w	time * temp1"]
    assert Effects._scroll(0.5, 2.0) == ["temp1	0.500000", "smatrix.w	time * temp1", "temp2	2.000000",
                                         "tmatrix.w	time * temp2"]
    assert Effects._scroll(0.0, 0.0) == []


def test_the_key_check_lets_a_program_take_the_parms_its_own_source_reads():
    from mounts.doom_eternal.eternal.rules.effects.effects import StockMaterials
    stock = StockMaterials.__new__(StockMaterials)
    stock.keys = {"basicblendtwoside": {"stageprogram": 2, "transmap": 2}, "basicadd": {"stageprogram": 1, "transmap": 1}}
    ok = "\n".join(["{", "stageprogram\tbasicblendtwoside", "transmap\tx.tga", "color2\t{ 1, 1, 1, 1 }",
                    "temp1\t-1.000000", "smatrix.w\ttime * temp1", "}", ""])
    assert stock.check(ok) == []
    bad = stock.check(ok.replace("basicblendtwoside", "basicadd"))
    assert any("smatrix.w" in line for line in bad) and any("color2" in line for line in bad)
