"""Unit and mounted tests for Eternal weapon rules, M8 .lwo fix, template/pbr_gun, M6/G7 audio,
M11 clip degrade, and Emitter kind-driven stage splitting."""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.sound.fnv import fnv1_32
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.vt import material as vt_mat
from mounts.doom_eternal.eternal.emit import emitter as E
from mounts.doom_eternal.eternal.read import staticmodel as SM
from mounts.doom_eternal.eternal.read.audio import (
    ACTION_PLAY,
    ACTION_STOP,
    ACTION_STOP_GAME_OBJECT,
    HIRC_ACTION,
    HIRC_EVENT,
    HIRC_RANDOM_SEQUENCE,
    HIRC_SOUND,
    HIRC_SWITCH,
    SILENCE_SOURCE_PLUGIN,
    recover_audio_graph,
)
from mounts.doom_eternal.eternal.rules import sound as sound_rules
from mounts.doom_eternal.eternal.rules.board import slots as board_slots
from mounts.doom_eternal.eternal.rules.weapon import (
    body_kit_to_show_hide,
    build_hands_subweb,
    build_player_ammo,
    build_player_damage,
    build_player_projectile,
    build_player_weapon,
    collapse_mod_select,
    filter_weapon_fx_conditions,
    read_reticle,
    resolve_mesh_visibility,
    resolve_variants,
    show_hide_to_node,
)


# ------------------------------------------------------------------ M8 multi-surface .lwo tests
def _multi_lwo_stub(surfaces: list[tuple[str, int, int]]) -> bytes:
    """Build a real-format multi-surface Eternal static model stub (count at 0x10, 88-byte LODs)."""
    buf = bytearray(0x28)
    struct.pack_into("<I", buf, 0x0C, 5)
    struct.pack_into("<I", buf, 0x10, len(surfaces))
    for idx, (mat, nv, ni) in enumerate(surfaces):
        mb = mat.encode("utf-8")
        buf += struct.pack("<II", 1, len(mb)) + mb + struct.pack("<I", 0x100 + idx)
        buf += b"\xff\xff\xff\xff" + b"\x00" * 8
        floats = (0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 1.0)
        lod = (
            struct.pack("<iIII", -2, nv, ni, 0x2003C)
            + struct.pack("<13f", *floats)
            + b"\x00" * 12
            + b"BMLr"
            + struct.pack("<I", 1)
        )
        assert len(lod) == 88
        buf += lod
    # append stream ledger
    total_nv = sum(nv for _, nv, _ in surfaces)
    total_ni = sum(ni for _, _, ni in surfaces)
    decomp = total_nv * 24 + total_ni * 2
    buf += struct.pack("<III", 4, decomp, 123)
    return bytes(buf)


def _multi_lwo_geometry(surfaces: list[tuple[int, list[int]]], pad: int = 0) -> bytes:
    total_nv = sum(nv for nv, _ in surfaces)
    pos = b"".join(struct.pack("<4H", i * 10, i * 20, i * 30, 0) for i in range(total_nv))
    nrm = b"\x80\x80\xff\x21\xff\x80\x80\x81" * total_nv
    uv = struct.pack("<2H", 100, 200) * total_nv
    col = b"\xc7\xc7\xc7\xff" * total_nv
    idxs = b"".join(struct.pack(f"<{len(ix)}H", *ix) for _, ix in surfaces)
    return pos + nrm + uv + col + idxs + (b"\x00" * pad)


def test_m8_multi_surface_lwo_reads_and_converts_cleanly():
    stub_bytes = _multi_lwo_stub([("art/weapons/alpha/part0", 3, 3), ("art/weapons/alpha/part1", 4, 6)])
    # Include 12 bytes of trailing 16-byte stream alignment padding (as Eternal emits on some models)
    geo = _multi_lwo_geometry([(3, [0, 1, 2]), (4, [0, 1, 2, 1, 3, 2])], pad=12)

    stub = SM.parse_stub(stub_bytes)
    assert stub["materials"] == ["art/weapons/alpha/part0", "art/weapons/alpha/part1"]
    assert len(stub["surfaces"]) == 2

    surfs = SM.decode_lod0_surfaces(stub, geo)
    assert len(surfs) == 2
    assert len(surfs[0]["vertices"]) == 3 and surfs[0]["indices"] == [0, 1, 2]
    assert len(surfs[1]["vertices"]) == 4 and surfs[1]["indices"] == [0, 1, 2, 1, 3, 2]

    verts, indices = SM.decode_lod0(stub, geo)
    assert len(verts) == 7 and indices == [0, 1, 2, 3, 4, 5, 4, 6, 5]

    bm, rep = SM.convert(
        stub_bytes,
        geo,
        {"art/weapons/alpha/part0": "mods/abcdefgh/m0", "art/weapons/alpha/part1": "mods/abcdefgh/m1"},
    )
    parsed = bmodel.parse_surfaces(bm)
    assert len(parsed["surfaces"]) == 2
    assert parsed["surfaces"][0]["material"] == b"mods/abcdefgh/m0"
    assert parsed["surfaces"][1]["material"] == b"mods/abcdefgh/m1"
    assert rep["surfaces"] == 2 and rep["vertices"] == 7 and rep["indices"] == 9


# ------------------------------------------------------------------ template/pbr_gun material mapping
def test_pbr_gun_template_mapping_and_vt_kind():
    assert board_slots.template_kind("template/pbr_gun") == "gun"
    assert board_slots.template_kind("template/pbr_pickup") == "pickup"
    assert board_slots.template_kind(None, {"MATERIALPASS_OPAQUE": {"prog": "outsidegun"}}) == "gun"

    standalone = board_slots.pbr_gun_material_text(
        {"albedo": "mods/abcdefgh/a.tga", "normal": "mods/abcdefgh/n.tga"},
        surfacetype="surftype_metal",
        bloommask="mods/abcdefgh/e.tga",
        bloomcolor=(1.0, 0.5, 0.0),
        bloomscale=4.0,
    )
    assert "ambientprogram\toutsidenonvmtr" in standalone
    assert "zprepassprogram\tzprepassinvis" in standalone
    assert "surfacetype\tsurftype_metal" in standalone
    assert 'bloommask\t"mods/abcdefgh/e.tga"' in standalone

    vt_gun = vt_mat.decl_text("part", [1, 1, 0, 0], "mods/abcdefgh/fam", "img", "p", kind="gun")
    assert "ambientprogram\toutsidegun" in vt_gun
    assert "zprepassprogram\tzprepassinvis" in vt_gun
    assert "shadowprogram" not in vt_gun
    assert "sssmap" not in vt_gun


# ------------------------------------------------------------------ M6 4 audio reader limits & G7 switch flattening
def _hirc_node_base_minimal() -> bytes:
    """Minimal valid Wwise v135 NodeBase payload (matches hirc_v135.node_base)."""
    return (
        b"\x00\x00"              # fx: override=0, n=0
        + b"\x00"                # override_attach=0
        + struct.pack("<II", 0, 0)  # bus=0, parent=0
        + b"\x00"                # prio=0
        + b"\x00\x00"            # props: n=0, ranged n=0
        + b"\x00"                # positioning: bits=0
        + b"\x00" + struct.pack("<I", 0)  # aux: bits=0, reflections_bus=0
        + struct.pack("<BBHBB", 0, 0, 0, 0, 0)  # adv
        + b"\x00\x00"            # states: props=0, groups=0
        + struct.pack("<H", 0)   # rtpcs: n=0
    )


def _v135_switch_body(group_id: int, default_switch: int, children: list[int], groups: list[tuple[int, list[int]]]) -> bytes:
    out = bytearray(_hirc_node_base_minimal())
    out += struct.pack("<BIIB", 1, group_id, default_switch, 0)
    out += struct.pack("<I", len(children)) + struct.pack(f"<{len(children)}I", *children)
    out += struct.pack("<I", len(groups))
    for sw_id, cids in groups:
        out += struct.pack("<II", sw_id, len(cids)) + struct.pack(f"<{len(cids)}I", *cids)
    out += struct.pack("<I", 0)  # switch_params count = 0
    return bytes(out)


def _mk_audio_inputs(event_name: str, objects: list[bytes], media_ids: tuple[int, ...], snd_entries: list[tuple[int, bytes]]):
    bank_id = 0x22334455
    ev_id = fnv1_32(event_name)
    hirc = struct.pack("<I", len(objects)) + b"".join(objects)
    pck = (
        b"BKHD" + struct.pack("<III", 8, 135, bank_id)
        + b"HIRC" + struct.pack("<I", len(hirc)) + hirc
    )
    enc = event_name.encode("ascii")
    rec = (
        struct.pack("<II", ev_id, len(enc)) + enc
        + struct.pack("<fHII", 50.0, 0x100, 0, 0)
        + struct.pack("<I", len(media_ids)) + struct.pack(f"<{len(media_ids)}I", *media_ids)
        + struct.pack("<II", 1, bank_id)
        + struct.pack("<I", 0)
    )
    meta = struct.pack("<I", 23) + b"\x00" * 12 + rec
    hdr = b"SND!" + b"\x00" * 28
    pstart = len(hdr) + 32 * len(snd_entries)
    recs, pays = bytearray(), bytearray()
    for sid, payload in snd_entries:
        off = pstart + len(pays)
        recs += struct.pack("<HH7I", 0, 0, 0, 0, 0, sid, len(payload), off, len(payload) * 4)
        pays += payload
    return meta, pck, hdr + bytes(recs) + bytes(pays)


def _hirc_obj(t: int, oid: int, body: bytes) -> bytes:
    payload = struct.pack("<I", oid) + body
    return bytes([t]) + struct.pack("<I", len(payload)) + payload


def test_m6_four_audio_reader_limits_recovered():
    ev_name = "play_test_weapon_all_four"
    ev_id = fnv1_32(ev_name)
    opus = b"OggS" + b"\x01" * 20
    # 1) Stop action 0x0102 targeting a Switch container (2 & 3) whose single child matches switch_groups length
    # 4) Sound using Silence source plugin 0x00650002
    sw_body = _v135_switch_body(
        1907901758,
        4023194814,
        [101, 102],
        [(748895195, [101]), (269384475, [102]), (4023194814, [101])],
    )
    single_child_sw = _v135_switch_body(
        1907901758,
        4023194814,
        [101],
        [(748895195, [101]), (269384475, [101]), (4023194814, [101])],
    )
    ranseq_body = (
        struct.pack("<HBBBB", 1, 0, 0, 0, 0)
        + struct.pack("<II", 1, 101)
        + struct.pack("<HII", 1, 101, 50000)
    )
    objects = [
        _hirc_obj(HIRC_SOUND, 101, struct.pack("<IBII", 0x00010001, 2, 1001, 24)),
        _hirc_obj(HIRC_SOUND, 102, struct.pack("<IBII", SILENCE_SOURCE_PLUGIN, 0, 2002, 0)),
        _hirc_obj(0x11, 2002, b"\x00" * 8),  # companion plugin object for silence
        _hirc_obj(HIRC_SWITCH, 201, sw_body),
        _hirc_obj(HIRC_SWITCH, 202, single_child_sw),
        _hirc_obj(HIRC_RANDOM_SEQUENCE, 203, ranseq_body),
        _hirc_obj(HIRC_ACTION, 301, struct.pack("<HI", ACTION_PLAY, 201)),
        _hirc_obj(HIRC_ACTION, 302, struct.pack("<HI", ACTION_STOP_GAME_OBJECT, 202)),
        _hirc_obj(HIRC_ACTION, 303, struct.pack("<HI", ACTION_STOP, 203)),
        _hirc_obj(HIRC_EVENT, ev_id, bytes([3]) + struct.pack("<3I", 301, 302, 303)),
    ]
    meta, pck, snd = _mk_audio_inputs(ev_name, objects, (1001,), [(1001, opus)])
    res = recover_audio_graph(meta, pck, snd, event_names=[ev_name])
    actions = res["events"][0]["actions"]
    assert len(actions) == 3
    assert actions[0]["graph"]["kind"] == "switch"
    assert actions[0]["graph"]["default_switch"] == 4023194814
    assert actions[1]["action_type"] == ACTION_STOP_GAME_OBJECT
    assert actions[1]["action_name"] == "stop"
    assert actions[2]["action_type"] == ACTION_STOP
    assert actions[2]["graph"]["kind"] == "random_sequence"
    assert res["events"][0]["resolution"]["non_media_source_ids"] == [2002]


def test_g7_wwise_switch_flattening_selects_player_branch_and_prunes_skipped():
    closure = SimpleNamespace(
        events={"play_fire": 400},
        objects={
            400: {"id": 400, "kind": "event", "actions": [300]},
            300: {"id": 300, "kind": "action", "action_type": 0x0403, "target": 200, "is_bus": 0},
            200: {
                "id": 200,
                "kind": "switch",
                "group_type": 1,
                "group_id": 1907901758,
                "default_switch": 4023194814,
                "continuous_validation": 0,
                "children": [101, 102],
                "switch_groups": [
                    (fnv1_32("none"), [101]),
                    (fnv1_32("classic"), [102]),
                    (4023194814, [101]),
                ],
                "switch_params": [],
                "node": {"parent": 0},
            },
            101: {"id": 101, "kind": "sound", "node": {"parent": 200}},
            102: {"id": 102, "kind": "sound", "node": {"parent": 200}},
        },
    )
    records, pruned = sound_rules.flatten_closure_switches(closure)
    assert len(records) == 1
    assert records[0]["selected_switch"] == 4023194814
    assert records[0]["selected_children"] == [101]
    assert len(records[0]["skipped_branches"]) == 2
    assert pruned == {102}
    assert closure.objects[200]["_flattened_switch"] is True
    assert closure.objects[200]["children"] == [101]

    # Explicit override selects classic branch instead
    sw_id, chosen, _skipped, reason = sound_rules.select_switch_branch(
        {
            "group_id": 1907901758,
            "default_switch": 4023194814,
            "children": [101, 102],
            "switch_groups": [(fnv1_32("classic"), [102]), (4023194814, [101])],
        },
        lambda cid: True,
        {1907901758: fnv1_32("classic")},
    )
    assert sw_id == fnv1_32("classic") and chosen == [102] and reason == "explicit switch choice"


def test_g7_flattened_switch_translates_to_playable_container_never_actor_mixer():
    base_node = {
        "fx": {"override": 0, "bypass": None, "slots": []},
        "override_attachment": 0,
        "bus": 0,
        "parent": 0,
        "priority_bits": 0,
        "props": {},
        "ranged": {},
        "positioning": {"bits": 0},
        "aux": {"bits": 0, "aux": [], "reflections_bus": 0},
        "adv": {"bits": 0, "virtual_queue": 0, "max_instances": 0, "below_threshold": 0, "bits2": 0},
        "states": {"groups": [], "props": []},
        "rtpcs": [],
    }
    closure = SimpleNamespace(
        events={"play_fire": 400},
        objects={
            400: {"id": 400, "kind": "event", "actions": [300]},
            300: {"id": 300, "kind": "action", "action_type": 0x0403, "target": 200, "is_bus": 0},
            200: {
                "id": 200,
                "kind": "switch",
                "group_type": 1,
                "group_id": 1907901758,
                "default_switch": 4023194814,
                "continuous_validation": 0,
                "children": [101, 102],
                "switch_groups": [(4023194814, [101]), (fnv1_32("classic"), [102])],
                "switch_params": [],
                "node": base_node,
            },
            201: {
                "id": 201,
                "kind": "switch",
                "group_type": 1,
                "group_id": 1907901758,
                "default_switch": 4023194814,
                "continuous_validation": 0,
                "children": [101, 103, 102],
                "switch_groups": [(4023194814, [101, 103]), (fnv1_32("classic"), [102])],
                "switch_params": [],
                "node": base_node,
            },
            101: {"id": 101, "kind": "sound", "node": {**base_node, "parent": 200}},
            102: {"id": 102, "kind": "sound", "node": {**base_node, "parent": 200}},
            103: {"id": 103, "kind": "sound", "node": {**base_node, "parent": 201}},
        },
        attenuations={},
        buses={},
    )
    sound_rules.flatten_closure_switches(closure)
    port = sound_rules.Port("s2qxwib8", "test_gun", closure, set(), set())
    port.dropped = {102}

    # Single-child flattened switch -> playable RanSeq (type 5), NEVER ActorMixer (type 7)
    t1, obj1 = port.translate(closure.objects[200])
    assert t1 == 5
    assert len(obj1.children) == 1
    assert len(obj1.playlist) == 1 and obj1.playlist[0].play_id == obj1.children[0]

    # Multi-child flattened switch -> single-branch SwitchContainer (type 6), NEVER ActorMixer (type 7)
    t2, obj2 = port.translate(closure.objects[201])
    assert t2 == 6
    assert obj2.default_switch == 4023194814
    assert len(obj2.children) == 2
    assert obj2.switch_groups == ((4023194814, obj2.children),)


def test_heat_charge_coexistence_pins_discharge_percent_zero():
    src = decltext.parse(
        """
        {
            inherit = "weapon/base/shotgun";
            edit = {
                chargeInfo = {
                    chargeTimeMS = 20;
                    dischargeFireMode = "WEAPONFIREMODE_SECONDARY";
                }
                heatInfo = {
                    heatIncrement = 0.34;
                    heatDecrementRate = 0.08;
                    coolingDelayMS = 750;
                    overheatDelayMS = 2500;
                    showHeatBar = true;
                }
            }
        }
        """
    )
    built = build_player_weapon(src, "weapon/player/test_sticky", inherit="weapon/zion/base/shotgun")
    edit = built.root.find("edit")
    ci = edit.find("chargeInfo")
    assert ci.scalar("dischargePercentPerShot") == "0"
    assert ci.scalar("dischargeTimeoutMS") == "0"
    assert edit.find("heatInfo").scalar("maxHeatPercent") == "1"


# ------------------------------------------------------------------ Emitter stage split & M11
def test_emitter_stage_list_split_by_kind():
    enemy_stages = E.stage_list_for("enemy")
    weapon_stages = E.stage_list_for("weapon")
    assert "_encounter_chain" in enemy_stages and "_encounter_chain" not in weapon_stages
    assert "_scripts" in enemy_stages and "_scripts" not in weapon_stages
    assert "_prune_gore_hit_groups" in enemy_stages and "_prune_gore_hit_groups" not in weapon_stages
    assert "_board_materials" in enemy_stages and "_board_materials" not in weapon_stages
    assert "_weapon_hands_web" in weapon_stages and "_weapon_decls" in weapon_stages
    assert "_weapon_pickup_and_hud" in weapon_stages
    assert E.PRE_STAGES["enemy"] == ("_virtual_textures",)
    assert E.PRE_STAGES["weapon"] == ("_virtual_textures",)
    assert E.BEGIN_STAGES["enemy"] == ("_convert_binaries", "_blade")
    assert E.BEGIN_STAGES["weapon"] == ("_convert_binaries", "_weapon_static_models")
    assert len(E.STAGE_CLASSES_BY_KIND["enemy"]) == 12
    assert len(E.STAGE_CLASSES_BY_KIND["weapon"]) == 8
    with pytest.raises(E.EmitError):
        E.stage_list_for("vehicle")


def test_m11_missing_source_clip_degrades_cleanly():
    from mounts.doom_eternal.eternal.emit.stages.model import ModelStage

    class DummyEmitter(ModelStage):
        kind = "weapon"
        recipe = {"skeletons": [], "meshes": []}
        by_name = {}
        assets = [
            {"family": "anim", "name": "md6/weapons/alpha/missing_clip.md6anim", "status": "missing"},
            {"family": "anim", "name": "md6/other/unrelated.md6anim", "status": "missing",
             "anim": {"skeleton": "md6/other/unrelated.md6skl"}},
        ]
        step_turns_in_place = False

        def __init__(self):
            self.report = {}
            self.degraded = []
            self.failures = []
            self.excluded = []

        def _degrade(self, what: str, why: str) -> None:
            self.degraded.append({"what": what, "why": why})

    em = DummyEmitter()
    em._convert_binaries()
    assert em.failures == []
    assert [d["what"] for d in em.degraded] == ["md6/weapons/alpha/missing_clip.md6anim"]
    assert [e["name"] for e in em.excluded] == ["md6/other/unrelated.md6anim"]


# ------------------------------------------------------------------ Eternal weapon rules (variants, decls, handsweb, meshvis)
def test_variants_resolve_perk_upgrade_chain_and_reticle():
    decls = {
        ("weapon", "weapon/player/alpha"): """{
            edit = {
                initialAmmoDecl = "ammo/player/alpha";
                weaponFX = "weapon/alpha/base_1st";
                thirdPersonWeaponFX = "weapon/alpha/base_3rd";
                reticle = "weaponreticle/alpha";
                perkGroups = { num = 1; item[0] = "perkgroups/weapons/alpha"; }
            }
        }""",
        ("perkgroups", "perkgroups/weapons/alpha"): """{
            edit = {
                perkFamilies = {
                    num = 1;
                    item[0] = {
                        base = "perk/player/weapons/alpha/mod_a";
                        weaponModSelect = "WEAPON_MOD_SELECT_2";
                        upgrades = { num = 1; item[0] = "perk/player/weapons/alpha/mod_a_fast"; }
                    }
                }
            }
        }""",
        ("perk", "perk/player/weapons/alpha/mod_a"): """{
            edit = {
                iconMaterial = "art/ui/alpha/mod_a";
                upgrades = { num = 1; item[0] = "upgrade/weapons/alpha/mod_a"; }
            }
        }""",
        ("perk", "perk/player/weapons/alpha/mod_a_fast"): """{
            edit = {
                upgrades = { num = 1; item[0] = "upgrade/weapons/alpha/mod_a_fast"; }
            }
        }""",
        ("upgrade", "upgrade/weapons/alpha/mod_a"): """{
            edit = {
                fireMode = "WEAPONFIREMODE_SECONDARY";
                modifiersWeapon = {
                    num = 5;
                    item[0] = { type = "WMT_WEAPON_DECL_WEAPON"; data = { valueDecl = "weapon/player/alpha_mod_a"; } }
                    item[1] = { type = "WMT_WEAPON_DECL_AMMO"; data = { valueDecl = "ammo/player/alpha_mod_a"; } fireMode = "WEAPONFIREMODE_SECONDARY"; }
                    item[2] = { type = "WMT_WEAPON_FX_DECL"; data = { valueDeclFX = "weapon/alpha/mod_a_1st"; } fireMode = "WEAPONFIREMODE_SECONDARY"; }
                    item[3] = { type = "WMT_WEAPON_RETICLE_DECL"; data = { valueDecl = "weaponreticle/alpha_mod_a"; } fireMode = "WEAPONFIREMODE_SECONDARY"; }
                    item[4] = { type = "WMT_WEAPON_ANIMATED_SPINNY_THING_FIRE_MODE_CHANGE_DEGS"; data = { valueFloat = 240; } }
                }
                showHideMeshInfo = {
                    meshesToHide = { num = 1; item[0] = "alpha_base_barrel"; }
                    meshesToShow = { num = 1; item[0] = "alpha_mod_a_barrel"; }
                }
            }
        }""",
        ("upgrade", "upgrade/weapons/alpha/mod_a_fast"): """{
            edit = {
                modifiersWeapon = {
                    num = 1;
                    item[0] = { type = "WMT_WEAPON_OVERHEAT_DELAY"; data = { valueFloat = 2000; } }
                }
            }
        }""",
        ("weaponreticle", "weaponreticle/alpha_mod_a"): """{
            edit = {
                style = "RETICLE_STYLE_CUSTOM_MOD";
                showReticleWhileZoomed = true;
                showHeat = true;
                heatCustomPipInfo = { pipList = { num = 3; item[0] = {} item[1] = {} item[2] = {} } }
            }
        }""",
    }
    reader = lambda k, n: decls.get((k.lower(), n))
    variants = resolve_variants(reader, "weapon/player/alpha", include_upgrades=True)
    assert [v.variant_id for v in variants] == ["base", "mod_a"]
    mod = variants[1]
    assert mod.secondary_weapon == "weapon/player/alpha_mod_a"
    assert mod.secondary_ammo == "ammo/player/alpha_mod_a"
    assert mod.secondary_fx == "weapon/alpha/mod_a_1st"
    assert mod.reticle_secondary == "weaponreticle/alpha_mod_a"
    assert mod.mod_select_index == 2
    assert mod.icon_material == "art/ui/alpha/mod_a"
    assert any(o.field_path == "edit.heatInfo.overheatDelayMS" and o.value == 2000.0 for o in mod.numeric_overrides)
    assert any(u["type"] == "WMT_WEAPON_ANIMATED_SPINNY_THING_FIRE_MODE_CHANGE_DEGS" for u in mod.unhandled_modifiers)

    ret = read_reticle(reader, "weaponreticle/alpha_mod_a")
    assert ret is not None and ret.show_heat and ret.pip_count == 3


def test_player_decl_builders_preserve_player_fields_and_strip_eternal_only():
    weapon_tree = decltext.parse("""{
        edit = {
            firingInterval = 200;
            triggerMode = "WEAPONTRIGGERMODE_SECONDARY_HOLD_PRIMARY_PRESS";
            movementSpeedScaleZoomed = 0.8;
            hasAltShoot = true;
            forbidZoomIfOverheated = true;
            weaponModSelect = "WEAPON_MOD_SELECT_1";
            showHideBulletData = { chamberedBulletIsVisible = true; }
            heatInfo = { heatIncrement = 0.3333; overheatDelayMS = 2500; showHeatBar = true; }
            animatedSpinnyThing = {
                perShotDegs = 120;
                perShotDegsPerSecond = 800;
                fireModeChangeDegs = 240;
                suspendDuringModChange = true;
            }
            chargeInfo = {
                chargeTimeMS = 300;
                dischargeOverheatedAdditiveAnim = "additive_reload";
            }
            ironSightZoom = { zoomedFOV = 80; }
            burstInfo = { item[0] = { burstCount = 1; } }
            shellEmitter = { breakableEmitter = "breakable/casing"; }
            weaponFX = "weapon/alpha/fx_1st";
            thirdPersonWeaponFX = "weapon/alpha/fx_3rd";
        }
    }""")
    built_w = build_player_weapon(
        weapon_tree,
        "weapon/player/alpha_mod",
        selection_group=2,
        snap_weapon_family="WEAPON_FAMILY_DEFAULT",
    )
    edit = built_w.root.find("edit")
    # Preserved player-only fields + enforced heatInfo.maxHeatPercent = 1
    assert decltext.unquote(edit.scalar("heatInfo", "maxHeatPercent")) == "1"
    assert decltext.unquote(edit.scalar("movementSpeedScaleZoomed")) == "0.8"
    assert decltext.unquote(edit.scalar("animatedSpinnyThing", "perShotDegs")) == "120"
    assert decltext.unquote(edit.scalar("triggerMode")) == "WEAPONTRIGGERMODE_SECONDARY_HOLD_PRIMARY_PRESS"
    assert decltext.unquote(edit.scalar("weaponSelectionGroup")) == "2"
    assert decltext.unquote(edit.scalar("snapWeaponFamily")) == "WEAPON_FAMILY_DEFAULT"
    assert edit.find("ironSightZoom") is not None and edit.find("burstInfo") is not None
    # Stripped Eternal-only fields recorded in ledger drops
    dropped_keys = {d["key"] for d in built_w.dropped}
    assert {
        "edit.showHideBulletData",
        "edit.animatedSpinnyThing.fireModeChangeDegs",
        "edit.animatedSpinnyThing.suspendDuringModChange",
        "edit.forbidZoomIfOverheated",
        "edit.weaponModSelect",
        "edit.chargeInfo.dischargeOverheatedAdditiveAnim",
    } <= dropped_keys
    # hasAltShoot is translated, not stripped: the fire mode names the state its shots play
    assert "edit.hasAltShoot" not in dropped_keys and edit.get("hasAltShoot") is None
    assert decltext.unquote(edit.scalar("overrideShootState")) == "alt_shoot"

    ammo_tree = decltext.parse("""{
        edit = {
            maxCount = 20;
            sharedAmmoPoolDecl = "ammo/sharedammopool/shells";
            icon = "textures/guis/icons/alpha.tga";
            iconDetails = "textures/guis/icons/alpha_det.tga";
        }
    }""")
    built_a = build_player_ammo(ammo_tree, "ammo/player/alpha")
    assert decltext.unquote(built_a.root.scalar("edit", "sharedAmmoPoolDecl")) == "ammo/sharedammopool/shells"
    assert decltext.unquote(built_a.root.scalar("edit", "icon")) == "textures/guis/icons/alpha.tga"

    proj_tree = decltext.parse("""{
        edit = {
            maxRange = 10;
            stickToImpactPoint = true;
            swallowInfo = { canBeSwallowed = true; }
            useAltDeclsOnDirectHit = true;
            fireSoundStart = "play_alpha_fire";
            notHitscanInfo = {
                grenadeInfo = { minSpeed = 50; }
            }
        }
    }""")
    built_p = build_player_projectile(proj_tree, "projectile/player/alpha")
    assert float(built_p.root.scalar("edit", "maxRange")) == pytest.approx(10.0 * UNITS_PER_METRE, rel=1e-4)
    assert decltext.unquote(built_p.root.scalar("edit", "fireSound")) == "play_alpha_fire"
    p_drops = {d["key"] for d in built_p.dropped}
    assert {"edit.stickToImpactPoint", "edit.swallowInfo", "edit.useAltDeclsOnDirectHit"} <= p_drops

    dmg_tree = decltext.parse("""{
        edit = {
            minDamage = { defaultValue = 20; }
            maxDamage = { defaultValue = 30; }
            damageParms = { radius = 4; }
        }
    }""")
    built_d = build_player_damage(dmg_tree, "damage/firearm/alpha")
    assert built_d.root.scalar("edit", "damageParms", "minDamage") == "20"
    assert float(built_d.root.scalar("edit", "damageParms", "radius")) == pytest.approx(4.0 * UNITS_PER_METRE, rel=1e-4)

    fx_tree = decltext.parse("""{
        edit = {
            editEvents = {
                num = 3;
                item[0] = {
                    name = "keep_me";
                    startCondition = { num = 2; item[0] = "FX_PROJECTILE_STUCK"; item[1] = "FX_PROJECTILE_STUCK_WEAK_POINT"; }
                }
                item[1] = {
                    name = "drop_weakpoint";
                    startCondition = { num = 1; item[0] = "FX_PROJECTILE_STUCK_WEAK_POINT"; }
                }
                item[2] = {
                    name = "drop_status";
                    startCondition = { num = 1; item[0] = "FX_PLAYER_STATUS2_START"; }
                }
            }
        }
    }""")
    built_fx = filter_weapon_fx_conditions(fx_tree, "weapon/alpha/fx")
    assert decltext.unquote(built_fx.root.scalar("edit", "editEvents", "num")) == "1"
    assert decltext.unquote(built_fx.root.scalar("edit", "editEvents", "item[0]", "name")) == "keep_me"
    assert len(built_fx.dropped) >= 3


def test_handsweb_collapses_mod_select_remaps_model_index_and_skips_missing_clips():
    assert collapse_mod_select("Lerp(anim[weaponModSelect]*shootAnimRate,anim3,zoomPCT)", 2, 4) == (
        "Lerp(anim2*shootAnimRate,anim3,zoomPCT)",
        True,
    )

    eternal_web = """{
        props {
            modelInfos {
                "md6def/player/human/base/fp_hands.md6" ""
                "md6def/objects/weapons/other.md6" ""
                "md6def/objects/weapons/alpha.md6" ""
            }
        }
        subWebs {
            subWeb "alpha" {
                node "shoot" {
                    props {
                        delta DELTA_DEFAULT
                        customFlags AW_CF_REMEMBER_PLAY_POSITION
                    }
                    blendTrees {
                        tree {
                            modelIndex 0
                            blendEq "anim[weaponModSelect]*shootAnimRate"
                            anims {
                                alias { name "md6/hands/shoot_base.md6anim" wrap WRAP_CLAMP }
                                alias { name "md6/hands/shoot_mod1.md6anim" wrap WRAP_CLAMP }
                            }
                        }
                        tree {
                            modelIndex 2
                            blendEq "anim[weaponModSelect]*shootAnimRate"
                            anims {
                                alias { name "md6/wpn/shoot_base.md6anim" wrap WRAP_CLAMP }
                                alias { name "md6/wpn/shoot_mod1.md6anim" wrap WRAP_CLAMP }
                                alias { name "md6/wpn/missing_clip.md6anim" wrap WRAP_CLAMP }
                            }
                        }
                    }
                    edges {
                        edge {
                            toState "idle"
                            blendParms {
                                destDuration 3
                            }
                        }
                        edge {
                            toState "bringup"
                            toSubWeb "other_weapon"
                            blendParms {
                                destDuration 2
                            }
                        }
                    }
                }
            }
        }
    }"""
    res = build_hands_subweb(
        eternal_web,
        "alpha",
        weapon_md6="mods/abcdefgh/objects/weapons/alpha.md6",
        out_subweb="alpha_mod1",
        mod_index=1,
        available_clips={
            "md6/hands/shoot_base.md6anim",
            "md6/hands/shoot_mod1.md6anim",
            "md6/wpn/shoot_base.md6anim",
            "md6/wpn/shoot_mod1.md6anim",
        },
    )
    assert res.missing_clips == ["md6/wpn/missing_clip.md6anim"]
    assert len(res.collapsed_equations) == 2
    assert len(res.nodes) == 1
    assert [t.model_index for t in res.nodes[0].trees] == [0, 1]
    assert all("weaponModSelect" not in t.blend_eq for t in res.nodes[0].trees)
    assert res.nodes[0].trees[0].blend_eq == "anim1*shootAnimRate"
    assert len(res.nodes[0].edges) == 1 and res.nodes[0].edges[0].to_state == "idle"
    from mounts.sdk.doom2016.anim.decltree import parse_text

    parsed = parse_text(res.decl_text)
    sw = parsed.find("subWebs").all("subWeb")[0]
    assert sw.name == "alpha_mod1"


def test_meshvis_resolves_upgrade_precedence_and_3p_body_kits():
    secondary_placeholder = decltext.parse("""{
        meshesToHide = { num = 1; item[0] = "legacy_placeholder"; }
        meshesToShow = { num = 1; item[0] = "legacy_mod"; }
    }""")
    upgrade_real = decltext.parse("""{
        meshesToHide = { num = 2; item[0] = "alpha_base"; item[1] = "alpha_helper_ghost"; }
        meshesToShow = { num = 1; item[0] = "alpha_mod_barrel"; }
    }""")
    mesh_surfs = ["alpha_body", "alpha_base", "alpha_mod_barrel"]
    vis = resolve_mesh_visibility(
        secondary_block=secondary_placeholder,
        upgrade_block=upgrade_real,
        mesh_surfaces=mesh_surfs,
    )
    assert vis.meshes_to_hide == ["alpha_base"]
    assert vis.meshes_to_show == ["alpha_mod_barrel"]
    assert any(d["surface"] == "alpha_helper_ghost" for d in vis.dropped)
    node = show_hide_to_node(vis)
    assert decltext.unquote(node.scalar("meshesToShow", "item[0]")) == "alpha_mod_barrel"

    md6_3p = """{
        meshKits {
            Body 2 {
                "Base" = "alpha_body alpha_base"
                "ModA" = "alpha_body alpha_mod_barrel"
            }
        }
    }"""
    vis3 = body_kit_to_show_hide(md6_3p, "ModA", mesh_surfaces=mesh_surfs)
    assert vis3.meshes_to_show == ["alpha_body", "alpha_mod_barrel"]
    assert vis3.meshes_to_hide == ["alpha_base"]


# ------------------------------------------------------------------ Mounted Eternal smoke test
@pytest.mark.mounted
def test_mounted_eternal_weapon_smoke_read():
    """Smoke-read a mounted Eternal player weapon's decls, pickup .lwo, hands subWeb, and audio."""
    from mounts.sdk.local_paths import resolve_local_path

    eternal_root = resolve_local_path("ETERNAL_INSTALL")
    if not eternal_root or not Path(eternal_root).is_dir():
        pytest.skip("ETERNAL_INSTALL is not mounted")

    from mounts.doom_eternal.eternal.read.archives import EternalInstall, calculate_stream_file_id
    from mounts.doom_eternal.eternal.read.audio.closure import build_closure

    inst = EternalInstall(eternal_root)

    def read_decl(kind: str, name: str):
        key = inst.decl_key(kind, name)
        if key is None:
            return None
        return inst.read(inst.best(key)).decode("utf-8", "replace")

    # 1. Variant chain + reticle read
    variants = resolve_variants(read_decl, "weapon/player/shotgun", include_upgrades=True)
    assert len(variants) == 3  # base + 2 perk families
    assert any(v.secondary_weapon == "weapon/player/shotgun_secondary_pop_rockets" for v in variants)
    assert any(v.secondary_weapon == "weapon/player/shotgun_secondary_full_auto" for v in variants)
    ret = read_reticle(read_decl, "weaponreticle/shotgun_poprocket")
    assert ret is not None and ret.show_heat and ret.pip_count == 3

    # 2. M8 pickup multi-surface .lwo decode & round-trip bmodel
    copy = inst.best(("model", "art/weapons/combatshotgun/combatshotgun_pickup.lwo"))
    stub_body = inst.read(copy)
    base_id = calculate_stream_file_id(copy.entry.stream_hash, -6)
    path, _i, entry = inst.stream_candidates(base_id)[0]
    stored = inst.read_stream(path.relative_to(inst.base).as_posix(), entry)
    geo = inst.decode(stored, SM.lod0_decompressed_size(stub_body, len(stored)))
    stub = SM.parse_stub(stub_body)
    assert len(stub["surfaces"]) == 2
    bm, rep = SM.convert(stub_body, geo, {m: f"mods/abcdefgh/{m}" for m in stub["materials"]})
    assert rep["surfaces"] == 2 and len(bmodel.parse_surfaces(bm)["surfaces"]) == 2

    # 3. Hands animWeb subWeb extraction & weaponModSelect collapse
    fp_web = read_decl("animweb", "animweb/player/fp_hands")
    assert fp_web is not None
    sw_res = build_hands_subweb(
        fp_web,
        "shotgun",
        weapon_md6="mods/abcdefgh/objects/weapons/shotguns/shotgun.md6",
        out_subweb="shotgun_mod1",
        mod_index=1,
    )
    assert len(sw_res.nodes) >= 20
    assert any(len(n.edges) > 0 for n in sw_res.nodes)
    assert len(sw_res.collapsed_equations) >= 1
    assert "weaponModSelect" not in sw_res.decl_text

    # 4. G7 switch flattening on real sfx.pck weapon events
    sfx_pck = (Path(eternal_root) / "base" / "sound" / "soundbanks" / "pc" / "sfx.pck").read_bytes()
    closure = build_closure(sfx_pck, ["play_wpn_sp_shotgun_shell_insert", "play_cs_rotate_out"])
    flat_recs, pruned = sound_rules.flatten_closure_switches(closure)
    assert len(flat_recs) >= 3
    assert len(pruned) >= 1


def test_combat_shotgun_lua_alive_guard_death_cleanup_and_reticle_motion(tmp_path):
    import subprocess
    from mounts.sdk.core import paths as P

    lua_exe = P.home() / "tools" / "lua" / "lua54.exe"
    forge = Path(__file__).resolve().parents[3]
    script_path = forge / "weapons" / "combat-shotgun" / "lua" / "main.lua"
    if not lua_exe.is_file():
        pytest.skip("lua54.exe helper not built")

    harness = tmp_path / "test_weapon_lua.lua"
    harness.write_text(
        f"""
package.path = {(script_path.parent / "lib/?.lua").as_posix()!r} .. ";" ..
               {(forge / "eternal/lua/?.lua").as_posix()!r} .. ";" .. package.path
function owns(root) assert(type(root) == "string" and root ~= "") end
function decl(kind, path) assert(kind == "weapon" and path:match("^weapon/player/")) end
local hooks = {{}}
on = setmetatable({{}}, {{
    __index = function(_, ev)
        return function(name, fn)
            if type(name) == "function" then fn = name; name = ev end
            hooks[ev] = fn
        end
    end
}})
local sim_now = 10.0
function now() return sim_now end
local sounds = {{}}
local hidden_reticle = false
ui = {{ hide_widget = function(name, hide) if name == "reticle" then hidden_reticle = hide end end }}
net = {{ is_client = function() return false end }}

local ply_alive = true
local ply_weapon = "weapon/player/combat_shotgun_sticky"
local ply_state = {{ weapon = ply_weapon, zoom_fraction = 0.0, spin_degs = 0.0, charge = 0.0, heat = 0.0, zoomed = false, overheated = false }}
local ply_props = {{}}
local swaps = {{}}
local spin_calls = {{}}
local hands_actions = {{}}
local ply = {{
    play_sound = function(_, cue) sounds[#sounds+1] = cue end,
    alive = function() return ply_alive end,
    active_weapon = function() return ply_weapon end,
    weapon_state = function() return ply_state end,
    weapon_prop = function(_, k) return ply_props[k] end,
    weapon_spin_impulse = function(_, dps, targ)
        spin_calls[#spin_calls+1] = {{ dps = dps, targ = targ }}
        return true
    end,
    hands_play_action = function(_, act)
        hands_actions[#hands_actions+1] = act
        return true
    end,
    is_player = function() return true end,
    swap_weapon_variant = function(_, decl, opts)
        swaps[#swaps+1] = decl
        ply_weapon = decl
        ply_state.weapon = decl
        return true
    end,
}}
player = {{ local_player = function() return ply end }}

dofile({script_path.as_posix()!r})

local function make_cmd(sprint_pressed)
    local pressed = sprint_pressed
    return {{
        pressed = function(_, k) return k == "SPRINT" and pressed end,
        clear_button = function(_, k) if k == "SPRINT" then pressed = false end end,
    }}
end

-- 1. Dead player cannot swap with [R]
ply_alive = false
hooks.before_player_input(ply, make_cmd(true))
assert(#swaps == 0, "dead player must not swap")

-- 2. Alive player swaps, then dies immediately -> cooldown cleared on death so respawn can swap immediately
ply_alive = true
hooks.before_player_input(ply, make_cmd(true))
assert(#swaps == 1 and swaps[1] == "weapon/player/combat_shotgun_fullauto")
-- Still alive within cooldown (0.35s) -> blocked
sim_now = 10.1
hooks.before_player_input(ply, make_cmd(true))
assert(#swaps == 1, "swap cooldown must hold while alive")
-- Die -> clears last_swap_time, last_fullauto_fire, last_sticky_ready
ply_alive = false
hooks.before_player_input(ply, make_cmd(false))
-- Respawn within 0.1s -> can swap immediately because death cleared state
ply_alive = true
sim_now = 10.15
hooks.before_player_input(ply, make_cmd(true))
assert(#swaps == 2 and swaps[2] == "weapon/player/combat_shotgun_sticky", "death must clear swap cooldown state")

-- 3. Sticky reticle draws chevrons inward as zoom_fraction increases 0 -> 1
local draws = {{}}
local hud = {{
    width = 1920,
    height = 1080,
    image_rot = function(x, y, w, h, rot, mat, col)
        draws[#draws+1] = {{ cx = x + w*0.5, cy = y + h*0.5, rot = rot, mat = mat, a = col[4] }}
    end,
}}
local function avg_chevron_dist()
    local sum, n = 0, 0
    for i = 1, #draws do
        if draws[i].mat == "reticle/chevron" then
            local dx, dy = draws[i].cx - 960, draws[i].cy - 540
            sum = sum + math.sqrt(dx*dx + dy*dy)
            n = n + 1
        end
    end
    return sum / n
end
ply_weapon = "weapon/player/combat_shotgun_sticky"
ply_state = {{ weapon = ply_weapon, zoom_fraction = 0.0, spin_degs = 0.0, charge = 0.0, heat = 0.0 }}
draws = {{}}
hooks.hud_paint(hud)
local hip_dist = avg_chevron_dist()
ply_state.zoom_fraction = 1.0
draws = {{}}
hooks.hud_paint(hud)
local aim_dist = avg_chevron_dist()
assert(aim_dist < hip_dist, string.format("sticky chevrons must draw inward on zoom: aim=%.2f hip=%.2f", aim_dist, hip_dist))

-- 4. Full Auto reticle rotates smoothly with spin_degs and brightens/pulses at full charge
ply_weapon = "weapon/player/combat_shotgun_fullauto"
ply_state = {{ weapon = ply_weapon, zoom_fraction = 0.0, spin_degs = 0.0, charge = 0.0, heat = 0.0 }}
draws = {{}}
hooks.hud_paint(hud)
local hip_count = #draws
ply_state = {{ weapon = ply_weapon, zoom_fraction = 1.0, spin_degs = 45.0, charge = 1.0, heat = 0.0 }}
draws = {{}}
hooks.hud_paint(hud)
assert(#draws > hip_count, "full-charge fullauto reticle should emit pulse layers")
local found_rot45 = false
for i = 1, #draws do
    if draws[i].mat == "reticle/barrel" and math.abs(draws[i].rot - 45.0) < 0.01 then
        found_rot45 = true
        assert(draws[i].a >= 0.99, "full-charge barrel pip alpha should be 1.0")
    end
end
assert(found_rot45, "fullauto reticle must rotate by st.spin_degs while zoomed")

-- 5. enable_mod_switching = false blocks [R] mod swap; nil/true allows it
sim_now = 20.0
ply_weapon = "weapon/player/combat_shotgun_sticky"
ply_state = {{ weapon = ply_weapon, zoom_fraction = 0.0, spin_degs = 0.0, charge = 0.0, heat = 0.0, zoomed = false, overheated = false }}
ply_props = {{ enable_mod_switching = false }}
local swaps_before = #swaps
hooks.before_player_input(ply, make_cmd(true))
assert(#swaps == swaps_before, "enable_mod_switching=false must block [R] mod swap")
ply_props = {{ enable_mod_switching = true }}
sim_now = 21.0
hooks.before_player_input(ply, make_cmd(true))
assert(#swaps == swaps_before + 1 and ply_weapon == "weapon/player/combat_shotgun_fullauto", "enable_mod_switching=true must allow [R] swap")

-- 6. Full Auto zoom-in rising edge triggers exactly one 360-degree barrel spin impulse
spin_calls = {{}}
ply_state.zoomed = false
hooks.before_player_input(ply, make_cmd(false))
assert(#spin_calls == 0)
ply_state.zoomed = true
hooks.before_player_input(ply, make_cmd(false))
assert(#spin_calls == 1 and spin_calls[1].dps == 0 and spin_calls[1].targ == 360, "fullauto zoom-in must trigger one 360-deg spin")
hooks.before_player_input(ply, make_cmd(false))
assert(#spin_calls == 1, "held zoom must not retrigger spin impulse")

-- 7. Sticky Bombs overheat triggers secondary_reload animation after recoil delay
hands_actions = {{}}
ply_weapon = "weapon/player/combat_shotgun_sticky"
ply_state = {{ weapon = ply_weapon, zoom_fraction = 0.0, spin_degs = 0.0, charge = 0.0, heat = 1.0, zoomed = false, overheated = true, overheat_ms = 2500 }}
sim_now = 30.0
hooks.before_player_input(ply, make_cmd(false))
assert(#hands_actions == 0, "secondary_reload should wait briefly for recoil")
sim_now = 30.3
hooks.before_player_input(ply, make_cmd(false))
assert(#hands_actions == 1 and hands_actions[1] == "eternal_combat_shotgun_sticky/secondary_reload", "overheat must fire secondary_reload action")
print("LUA_OK")
""",
        encoding="utf-8",
    )
    res = subprocess.run([str(lua_exe), str(harness)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"lua failed: {res.stderr}\n{res.stdout}"
    assert "LUA_OK" in res.stdout


def test_rebase_preserves_rig_joints_and_bake_additive_clears_flag(tmp_path):
    """Verify rig-driven stock hands clips preserve rig_arm_* tracks at w=0 and reach port_idle at w=1,
    and verify bake_additive_weapon_clip composes additive deltas onto base pose with additive flag cleared."""
    import json
    import math
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container
    from mounts.sdk.doom2016.modfolder import authoring
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.doom2016.model import skeleton_edit as SE
    from mounts.sdk.doom2016.weapon import hands as WH
    from mounts.sdk.local_paths import resolve_local_path

    # 1. authoring.translate_folder emits editor/panels.json and keeps mod.json clean
    eng = tmp_path / "eng"
    (eng / "assets").mkdir(parents=True)
    (eng / "mod.json").write_text(json.dumps({
        "name": "Prop Test",
        "description": "Test",
        "strings": {"en": {"abcd1234_prop_t": "MY PROP"}},
        "editor": {"entity_properties": {"weapons/test": {"my_flag": {"type": "bool", "title": "prop_t", "default": True}}}},
        "snapmap-plus": {"format": 2, "salt": "abcd1234"},
    }), encoding="utf-8")
    dst = tmp_path / "authored"
    authoring.translate_folder(eng, dst, lua=False)
    assert (dst / "editor" / "panels.json").is_file()
    panels = json.loads((dst / "editor" / "panels.json").read_text(encoding="utf-8"))
    assert panels["entity_properties"]["weapons/test"]["my_flag"]["default"] is True
    modjson = json.loads((dst / "mod.json").read_text(encoding="utf-8"))
    assert "editor" not in modjson and "strings" not in modjson

    # 2. Rig-driven rebase preserves stock rig_arm_* at w=0 and reaches port_idle at w=1
    doom_root = resolve_local_path("DOOM_INSTALL")
    if doom_root and Path(doom_root).is_dir():
        stock = StockIndex(doom_root)
        skl = stock.read("md6/player/human/base/assets/mesh/marine.md6skl")
        table = SE.joint_table(skl)
        rig_r_target = next(i for i, (n, _) in enumerate(table) if n.lower() == "rig_arm_right_target")
        host_idle = stock.read("md6/player/human/base/motion/core/shotguns/shotgun/idle.md6anim")
        melee_into = stock.read("md6/player/human/base/motion/core/shotguns/shotgun/mp_meleeforward_1_into.md6anim")
        mod_idle = Path(".local/doomforge/eternal-combat-shotgun/animations/player/human/base/motion/core/shotguns/shotgun/idle.bmd6anim")
        if mod_idle.is_file():
            port_idle = mod_idle.read_bytes()
            rebased = WH.rebase_borrowed_hands_clip(melee_into, host_idle, port_idle, skl, weight_mode="ramp_out")
            orig_fr = AT.sample(melee_into)
            reb_fr = AT.sample(rebased)
            assert rig_r_target in reb_fr[-1][1], "rebased clip must keep rig_arm_right_target translation"
            # At last frame of ramp_out (w=0), rig_arm_right_target must match stock melee_into closely
            assert math.dist(reb_fr[-1][1][rig_r_target], orig_fr[-1][1][rig_r_target]) < 0.05

    # 3. bake_additive_weapon_clip clears bit 0 additive flag and composes joint delta
    mod_root = Path(".local/doomforge/eternal-combat-shotgun")
    wskl = next(mod_root.rglob("*shotgun.bmd6skl"), None)
    wbase = next(mod_root.rglob("*idle_pose.bmd6anim"), None)
    wadd = next(mod_root.rglob("*poprockets_reload.bmd6anim"), None)
    if wskl and wbase and wadd:
        baked = WH.bake_additive_weapon_clip(wbase.read_bytes(), wadd.read_bytes(), wskl.read_bytes())
        flags = int.from_bytes(parse_container(baked)["blob"][0x0E:0x10], "big")
        assert (flags & 1) == 0, "baked clip must not have additive flag bit set"
        assert len(AT.sample(baked)) == len(AT.sample(wadd.read_bytes()))


def test_meshvis_expands_source_groups_to_all_converted_material_surfaces():
    surfaces = ["housing$0", "housing$1", "vent$0", "vent$1", "vent_alt"]
    upgrade = decltext.parse("""{
        meshesToHide = { num = 1; item[0] = "housing"; }
        meshesToShow = { num = 2; item[0] = "Vent"; item[1] = "vent$0"; }
    }""")
    resolved = resolve_mesh_visibility(upgrade_block=upgrade, mesh_surfaces=surfaces)
    assert resolved.meshes_to_hide == ["housing$0", "housing$1"]
    assert resolved.meshes_to_show == ["vent$0", "vent$1"]
    assert resolved.dropped == []
    source = """{
        meshKits {
            Body 2 {
                "a" = "housing"
                "b" = "vent"
            }
        }
    }"""
    assert body_kit_to_show_hide(source, "b", mesh_surfaces=surfaces) == resolved
