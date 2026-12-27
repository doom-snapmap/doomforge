"""Tests of the doomforge.eternal.audit comparison functions on synthetic decl text (no game data)."""

import struct

import numpy as np

from mounts.doom_eternal.eternal.audit import events, fx, tags
from mounts.doom_eternal.eternal.audit.core import DictMod, DictSource, DictStock, cmp_value, diff_flat
from mounts.sdk.doom2016.units import UNITS_PER_METRE

SRC_MD6 = '''{
\tevents {
\t\tanim "md6/characters/x/clip_a.md6anim" {
\t\t\tevent "ae_soundNoSkip" {
\t\t\t\tframe 9.7481
\t\t\t\trow 0
\t\t\t\tlocked 0
\t\t\t\tsoundevent "play_x_warn"
\t\t\t}
\t\t\tevent "ae_setBlackboardStringValue" {
\t\t\t\tframe 33.0000
\t\t\t\trow 3
\t\t\t\tlocked 0
\t\t\t\tstring "painString"
\t\t\t\tstring "combo"
\t\t\t}
\t\t\tevent "ae_startFX" {
\t\t\t\tframe 12.0000
\t\t\t\trow 2
\t\t\t\tlocked 0
\t\t\t\tfxCondition_t FX_CINEMATIC_5
\t\t\t}
\t\t\tevent "ae_setLaserState" {
\t\t\t\tframe 43.0000
\t\t\t\trow 13
\t\t\t\tdisabled 1
\t\t\t\tlocked 0
\t\t\t\tbool 1
\t\t\t}
\t\t}
\t\tanim "md6/characters/x/clip_gone.md6anim" {
\t\t\tevent "ae_sound" {
\t\t\t\tframe 1.0000
\t\t\t\trow 0
\t\t\t\tlocked 0
\t\t\t\tsoundevent "play_x_gone"
\t\t\t}
\t\t}
\t}
}
'''
EMIT_MD6 = '''{
\tevents {
\t\tanim "md6/mods/abcd/characters/x/clip_a.md6anim" {
\t\t\tevent "ae_soundNoSkip" {
\t\t\t\tframe 10
\t\t\t\trow 0
\t\t\t\tlocked 0
\t\t\t\tsound "mods/abcd/abcd_play_x_warn"
\t\t\t}
\t\t\tevent "ae_notify" {
\t\t\t\tframe 33
\t\t\t\trow 3
\t\t\t\tlocked 0
\t\t\t\tstring "blackboard:painString=combo"
\t\t\t}
\t\t\tevent "ae_startFX" {
\t\t\t\tframe 12
\t\t\t\trow 2
\t\t\t\tlocked 0
\t\t\t\tfxCondition_t FX_CINEMATIC_5
\t\t\t}
\t\t\tevent "ae_notify" {
\t\t\t\tframe 12
\t\t\t\trow 9
\t\t\t\tlocked 0
\t\t\t\tstring "equip:1"
\t\t\t}
\t\t}
\t}
}
'''


def _mod():
    return DictMod({}, salt="abcd")


def test_cmp_value_units():
    assert cmp_value("0.5", "%.8f" % (0.5 * UNITS_PER_METRE)) == "converted"
    assert cmp_value("1500", "1.5") == "converted"
    assert cmp_value("a", "a") == "same"
    assert cmp_value("2", "3") == "changed"


def test_diff_flat_reports_each_class():
    d = diff_flat({"a": "1", "b": "0.1", "c": "x", "gone": "9"}, {"a": "1", "b": "%.4f" % (0.1 * UNITS_PER_METRE), "c": "y", "new": "1"}, lambda v: v)
    assert d["same"] == ["a"] and d["converted"] == ["b"]
    assert d["changed"] == [("c", "x", "y")] and d["dropped"] == [("gone", "9")] and d["added"] == [("new", "1")]


def test_mod_norm_strips_namespace_and_prefix():
    m = _mod()
    assert m.norm("mods/abcd/abcd_play_x") == "play_x"
    assert m.norm("md6/mods/abcd/a/b.md6anim") == "md6/a/b.md6anim"
    assert m.norm("fx/other") == "fx/other"


def test_own_baked_skin_compares_to_source_before_unscoped_ancestor():
    m = DictMod({("fx", "mods/abcd/a"): "base", ("fx", "mods/abcd/skins/x/a"): "skin"})
    m.skin = "skins/x/"
    assert m.find("fx", "a") == ("fx", "mods/abcd/skins/x/a")
    assert m.norm("md6/mods/abcd/skins/x/a.md6anim") == "md6/a.md6anim"
    assert m.norm("md6/mods/abcd/skins/y/a.md6anim") == "md6/skins/y/a.md6anim"


def test_events_same_hook_dropped_and_added():
    stock = DictStock(events=["ae_soundNoSkip", "ae_startFX", "ae_notify"])
    out = events.audit_events(SRC_MD6, EMIT_MD6, _mod(), stock)
    by = {(r["clip"].rsplit("/", 1)[-1], r["source"]["name"]): r for r in out["rows"]}
    snd = by[("clip_a.md6anim", "ae_soundNoSkip")]
    assert snd["status"] == "same" and any("frame 9.7481 -> 10" in n for n in snd["notes"])
    hook = by[("clip_a.md6anim", "ae_setBlackboardStringValue")]
    assert hook["status"] == "hook" and hook["emitted"]["args"][0][1] == "blackboard:painString=combo"
    assert by[("clip_a.md6anim", "ae_startFX")]["status"] == "same"
    disabled = by[("clip_a.md6anim", "ae_setLaserState")]
    assert disabled["status"] == "dropped" and disabled["source"]["disabled"]
    gone = by[("clip_gone.md6anim", "ae_sound")]
    assert gone["status"] == "dropped" and "absent" in " ".join(gone["notes"])
    assert [a["args"][0][1] for a in out["added"]] == ["equip:1"]
    assert out["clips_missing_from_emitted"] == ["md6/characters/x/clip_gone.md6anim"]
    assert out["by_type"]["ae_soundNoSkip"] == {"same": 1}


def test_events_flag_names_outside_stock_vocabulary():
    emit = EMIT_MD6.replace('"ae_startFX"', '"ae_madeUp"')
    out = events.audit_events(SRC_MD6, emit, _mod(), DictStock(events=["ae_soundNoSkip", "ae_notify"]), registry={"ae_startFX"})
    names = {o["name"] for o in out["emitted_names_outside_stock_vocab"]}
    assert "ae_madeUp" in names
    assert "ae_notify" not in names


def test_events_unknown_hook_string_is_flagged():
    emit = EMIT_MD6.replace("equip:1", "something odd")
    out = events.audit_events(SRC_MD6, emit, _mod(), DictStock(events=["ae_notify"]))
    assert out["ae_notify_strings_not_a_known_hook"] == {"something odd": 1}


FX_SRC = '''{
\tedit = {
\t\teditEvents = {
\t\t\tnum = 2;
\t\t\titem[0] = {
\t\t\t\tname = "blade";
\t\t\t\ttype = "FX_MODEL";
\t\t\t\ttagNames = {
\t\t\t\t\tnum = 1;
\t\t\t\t\titem[0] = "fx_blade";
\t\t\t\t}
\t\t\t\tstartCondition = {
\t\t\t\t\tnum = 1;
\t\t\t\t\titem[0] = "FX_CINEMATIC_5";
\t\t\t\t}
\t\t\t\tmodelParms = {
\t\t\t\t\tstaticModel = "models/m/blade.lwo";
\t\t\t\t}
\t\t\t}
\t\t\titem[1] = {
\t\t\t\tname = "glow";
\t\t\t\ttype = "FX_PARTICLE";
\t\t\t\tdelayMin = 150;
\t\t\t\ttagNames = {
\t\t\t\t\tnum = 1;
\t\t\t\t\titem[0] = "fx_blade";
\t\t\t\t}
\t\t\t\tstartCondition = {
\t\t\t\t\tnum = 1;
\t\t\t\t\titem[0] = "FX_CINEMATIC_5";
\t\t\t\t}
\t\t\t\tparticleParms = {
\t\t\t\t\tdeclPrt = "c/blade_energy";
\t\t\t\t}
\t\t\t\tdecalParms = {
\t\t\t\t\tskipAlbedoTextureRead = true;
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''
FX_EMIT = '''{
\tedit = {
\t\teditEvents = {
\t\t\tnum = 1;
\t\t\titem[0] = {
\t\t\t\tname = "glow";
\t\t\t\ttype = "FX_PARTICLE";
\t\t\t\tdelay = {
\t\t\t\t\tx = 0.15;
\t\t\t\t}
\t\t\t\ttagNames = {
\t\t\t\t\tnum = 1;
\t\t\t\t\titem[0] = "fx_blade";
\t\t\t\t}
\t\t\t\tstartCondition = {
\t\t\t\t\tnum = 1;
\t\t\t\t\titem[0] = "FX_CINEMATIC_5";
\t\t\t\t}
\t\t\t\tparticleParms = {
\t\t\t\t\tdeclPrt = "mods/abcd/c/blade_energy";
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''


def test_fx_items_dropped_and_converted_and_checked():
    src = DictSource({("fx", "c/blade"): FX_SRC})
    mod = DictMod({("fx", "mods/abcd/c/blade"): FX_EMIT, ("particle", "mods/abcd/c/blade_energy"): "{}"}, salt="abcd")
    stock = DictStock(fx_types=["FX_PARTICLE", "FX_MODEL"], starts=["FX_CINEMATIC_5"])
    out = fx.audit_fx(src, mod, stock, {"fx_blade": {"_info"}}, {}, {})
    rows = {r["source"]["name"]: r for r in out["rows"]}
    assert rows["blade"]["status"] == "dropped"
    glow = rows["glow"]
    assert glow["status"] == "same"      # the delay unit change and the editor-only decal flag are not losses
    kinds = {(c["kind"], c["where"]) for c in glow["emitted_checks"]}
    assert ("particle", "mod") in kinds and ("tag", "emitted md6def: _info") in kinds


def test_fx_flags_values_outside_stock_vocabulary():
    src = DictSource({("fx", "c/blade"): FX_SRC})
    mod = DictMod({("fx", "mods/abcd/c/blade"): FX_EMIT}, salt="abcd")
    out = fx.audit_fx(src, mod, DictStock(fx_types=["FX_MODEL"], starts=[]), {}, {}, {})
    glow = [r for r in out["rows"] if r["id"].endswith(":glow")][0]
    assert any("FX_PARTICLE" in f for f in glow["flags"])
    assert any("FX_CINEMATIC_5" in f for f in glow["flags"])
    assert any(c["kind"] == "tag" and c["where"] == "missing" for c in glow["emitted_checks"])
    assert any(c["kind"] == "particle" and c["where"] == "missing" for c in glow["emitted_checks"])


def test_condition_links_count_raisers_and_listeners():
    src = DictSource({("fx", "c/blade"): FX_SRC})
    mod = DictMod({("fx", "mods/abcd/c/blade"): FX_EMIT}, salt="abcd")
    s_ev = events.parse_events(SRC_MD6)
    out = fx.audit_fx(src, mod, DictStock(starts=["FX_CINEMATIC_5"]), {}, s_ev, {})
    link = out["condition_links"]["FX_CINEMATIC_5"]
    assert link["events_source"] == 1 and link["events_emitted"] == 0
    assert len(link["source_listeners"]) == 2 and len(link["emitted_listeners"]) == 1


PART_SRC = '''{
\tedit = {
\t\tstages = {
\t\t\tnum = 2;
\t\t\titem[0] = {
\t\t\t\tstageName = "A";
\t\t\t\tsystemProperties = {
\t\t\t\t\tmaterial = "effect/m1";
\t\t\t\t\tcycles = 1;
\t\t\t\t}
\t\t\t\trendering = {
\t\t\t\t\tspecular = 1;
\t\t\t\t}
\t\t\t}
\t\t\titem[1] = {
\t\t\t\tstageName = "B";
\t\t\t\tnewSystem = true;
\t\t\t\tsystemPropertiesNEW = {
\t\t\t\t\tmaterial = "effect/m2";
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''
PART_EMIT = '''{
\tedit = {
\t\tstages = {
\t\t\tnum = 2;
\t\t\titem[0] = {
\t\t\t\tstageName = "A";
\t\t\t\tsystemProperties = {
\t\t\t\t\tmaterial = "mods/abcd/effect/m1";
\t\t\t\t\tcycles = 1;
\t\t\t\t}
\t\t\t}
\t\t\titem[1] = {
\t\t\t\tstageName = "B";
\t\t\t\tsystemProperties = {
\t\t\t\t\tmaterial = "mods/abcd/effect/m2";
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''


def test_particle_stage_loss_and_material_check():
    src = DictSource({("particle", "c/p"): PART_SRC})
    mat = 'diffusemap "mods/abcd/tex/m1.tga"\n'
    mod = DictMod({("particle", "mods/abcd/c/p"): PART_EMIT, ("material", "mods/abcd/effect/m1"): mat},
                  salt="abcd", images=["mods/abcd/tex/m1"])
    out = fx.audit_particles(src, mod, DictStock(), [])
    row = out["rows"][0]
    a, b = row["stages"]
    assert a["status"] == "same" and a["editor_fields_dropped"] >= 1
    assert a["material_check"] == {"name": "mods/abcd/effect/m1", "where": "mod",
                                   "images": [{"image": "mods/abcd/tex/m1.tga", "where": "mod"}]}
    assert b["status"] == "changed" and b["new_system"] and b["material_check"]["where"] == "missing"
    assert row["status"] == "changed"


def test_particle_decl_not_emitted_is_dropped():
    out = fx.audit_particles(DictSource({("particle", "c/p"): PART_SRC}), DictMod({}, salt="abcd"), DictStock(), [])
    assert out["rows"][0]["status"] == "dropped"


MD6_TAGS_SRC = '''{
\tprops {
\t\tprop "_info" {
\t\t\ttag "muzzle" {
\t\t\t\ttrans ( 0.5 0 0 )
\t\t\t\trot ( 0 0 0 1 )
\t\t\t\tparent "origin"
\t\t\t}
\t\t\ttag "gone" {
\t\t\t\ttrans ( 0 0 0 )
\t\t\t\trot ( 0 0 0 1 )
\t\t\t\tparent "origin"
\t\t\t}
\t\t}
\t}
}
'''


def test_tag_conversion_and_missing():
    emit = MD6_TAGS_SRC.replace("0.5 0 0", "%.6f 0 0" % (0.5 * UNITS_PER_METRE)).replace('tag "gone"', 'tag "other"')
    out = tags.audit_tags(MD6_TAGS_SRC, emit, None, None, [], [], None, False, [])
    rows = {r["id"]: r for r in out["tag_rows"]}
    assert rows["muzzle"]["status"] == "same"
    assert rows["gone"]["status"] == "dropped"
    assert out["emitted_only_tags"] == ["other"]


def _skel(inv_t, little: bool):
    """One joint whose model-to-joint matrix is identity with translation ``inv_t``; eight padded joints."""
    end = "<" if little else ">"
    nj, pj = 1, 8
    base, invoff = 64, 64 + pj * 0x28
    blob = bytearray(invoff + pj * 48)
    hdr = struct.pack(end + "10H", len(blob), nj, 0, 0, base, invoff, 0, 0, 0, 0)
    blob[:len(hdr)] = hdr
    for j in range(pj):
        m = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]
        if j == 0:
            m[3], m[7], m[11] = inv_t
        struct.pack_into(end + "12f", blob, invoff + j * 48, *m)
    names = b"".join(struct.pack("<I", len(n)) + n for n in [b"root"] + [b""] * 7)
    if little:
        return struct.pack("<I", len(blob)) + bytes(blob) + names
    return b"\x0e\x02SM" + b"\x00" * 4 + struct.pack(">I", len(blob)) + bytes(blob) + names


def test_skeleton_bind_position_and_tag_distance():
    s = tags.parse_skeleton(_skel((0.0, -2.0, 0.0), True), cooked=False)
    assert s["names"] == ["root"]
    assert np.allclose(s["pos"][0], [0, 2.0, 0])      # joint position is minus the inverse translation
    e = tags.parse_skeleton(_skel((0.0, -2 * UNITS_PER_METRE, 0.0), False), cooked=True)
    cmp = tags.compare_skeletons(s, e)
    assert cmp["max_joint_distance"] < 1e-3 and cmp["joints_over_1_unit"] == []
    tag = {"trans": [1.0, 0.0, 0.0], "rot": [0, 0, 0, 1], "parent": "root"}
    p = tags.tag_position(tag, s, UNITS_PER_METRE)
    assert np.allclose(p, [1 * UNITS_PER_METRE, 2 * UNITS_PER_METRE, 0.0])
    assert tags.tag_position({**tag, "parent": "nope"}, s) is None


def test_geometric_flag_over_one_unit():
    s = tags.parse_skeleton(_skel((0.0, -2.0, 0.0), True), cooked=False)
    e = tags.parse_skeleton(_skel((0.0, -(2 * UNITS_PER_METRE + 1.26), 0.0), False), cooked=True)     # 1.26 units further than 2 m
    assert tags.compare_skeletons(s, e)["joints_over_1_unit"] == ["root"]


def test_fk_effectors_are_listed():
    fk = '''{
\tedit = {
\t\tsubGraphs = {
\t\t\titem[0] = {
\t\t\t\tobject = {
\t\t\t\t\teffectors = {
\t\t\t\t\t\titem[0] = {
\t\t\t\t\t\t\tobject = {
\t\t\t\t\t\t\t\tname = "focus_aim";
\t\t\t\t\t\t\t\ttagName = "muzzlereference";
\t\t\t\t\t\t\t}
\t\t\t\t\t\t}
\t\t\t\t\t}
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
'''
    assert [(e["name"], e["tag"]) for e in tags.fk_effectors(fk)] == [("focus_aim", "muzzlereference")]
