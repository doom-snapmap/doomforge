"""Unit tests for the unified cod-waw-weapons multi-class pack and generalized converters."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from mounts.cod_waw.codwaw.balance import bullet_damage, family_damage_scale, projectile_damage
from mounts.cod_waw.codwaw.gunplay import (
    is_bolt_action,
    total_fire_interval_ms,
    uses_looping_cycle,
    weapon_fields,
)
from mounts.cod_waw.codwaw.read.fx import _name as fx_name, weapon_effects
from mounts.cod_waw.codwaw.read.weapon import WeaponDef, parse_weaponfile
from mounts.sdk.doom2016.weapon import family as weapon_family


pytestmark = pytest.mark.unit

_WEAPONS_ROOT = Path(__file__).resolve().parents[2] / "packages/weapons"


def _weapon(name: str, **fields) -> WeaponDef:
    base = {
        "fireType": "Full Auto",
        "weaponClass": "smg",
        "weaponType": "bullet",
        "fireTime": "0.1",
        "rechamberTime": "0",
        "damage": "100",
        "minDamage": "60",
        "shotCount": "1",
        "clipSize": "30",
        "startAmmo": "150",
        "maxAmmo": "150",
    }
    base.update({k: str(v) for k, v in fields.items()})
    return WeaponDef(name, base)


def test_waw_pack_manifest_and_strict_pap_naming():
    mod_path = _WEAPONS_ROOT / "cod-waw-weapons.mod.json"
    assert mod_path.is_file(), "cod-waw-weapons.mod.json must exist"
    mod = json.loads(mod_path.read_text(encoding="utf-8"))
    assert mod["id"] == "cod-waw-weapons"
    assert mod["salt"] == "q5sqh7e7"
    members = mod["packages"]
    assert len(members) >= 38
    assert len(set(members)) == len(members)

    tiles = set()
    variant_count = 0
    for pkg_id in members:
        pkg_path = _WEAPONS_ROOT / pkg_id / "package.json"
        assert pkg_path.is_file(), f"Missing package.json for {pkg_id}"
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        variants = pkg["target"]["variants"]
        assert variants, f"{pkg_id} must define at least one variant"
        for src_name, meta in variants.items():
            variant_count += 1
            tile = meta["tile"]
            assert tile not in tiles, f"Duplicate tile {tile!r} in {pkg_id}"
            tiles.add(tile)
            title = meta["title"]
            assert title.strip() == title and title, f"Empty/untrimmed title for {pkg_id}/{src_name}"
            assert not re.search(r"\(\s*pack[- ]?a[- ]?punch", title, re.I), (
                f"Forbidden PaP parenthetical suffix in {pkg_id}/{src_name}: {title!r}"
            )
            assert "(pap)" not in title.lower(), f"Forbidden (PaP) suffix in {title!r}"
    assert variant_count >= 60


def test_extended_snap_weapon_family_ids():
    # Legacy 15-bit custom bits remain supported.
    for key in ("ppsh41", "reaper", "stg44"):
        legacy = weapon_family.custom_family_bit(key)
        assert legacy >= (1 << 16)
        assert weapon_family.is_custom_family_value(str(legacy))

    # Extended 16,383-family tagged IDs (0x40000000 | (slot << 16)) are positive int32,
    # non-overlapping with stock bits 0..14, and deterministic.
    seen = set()
    for i in range(64):
        key = f"waw_test_family_{i}"
        val = weapon_family.extended_family_id(key)
        assert 0x40010000 <= val <= 0x7FFF0000
        assert (val & 0xFFFF) == 0
        sval = weapon_family.extended_family_value(key)
        assert sval == str(val)
        assert weapon_family.is_custom_family_value(sval)
        seen.add(val)
    assert len(seen) == 64

    # Stock bit flags 0..14 must never register as custom.
    for bit in range(15):
        assert not weapon_family.is_custom_family_value(str(1 << bit))
    assert not weapon_family.is_custom_family_value("0")
    assert not weapon_family.is_custom_family_value("-1")


def test_fx_empty_names_and_cross_zone_prefix():
    assert weapon_effects((), ()) == {}
    assert weapon_effects((), ("", "")) == {}
    assert fx_name(",weapon/muzzleflashes/fx_rifle") == "weapon/muzzleflashes/fx_rifle"


def test_gunplay_non_auto_classes():
    auto = _weapon("zombie_ppsh", fireType="Full Auto", fireTime="0.048")
    assert uses_looping_cycle(auto)
    assert not is_bolt_action(auto)
    assert total_fire_interval_ms(auto) == 48

    semi = _weapon("zombie_colt", fireType="Single Shot", weaponClass="pistol", fireTime="0.135")
    assert not uses_looping_cycle(semi)
    assert not is_bolt_action(semi)
    beh = weapon_fields(semi)
    assert beh["singleTapFire"] is True
    assert beh["singleTapFireADS"] is True
    assert beh["initialBurstMode"] == "BURSTMODE_FULLAUTO"

    bolt = _weapon("zombie_kar98k", fireType="Single Shot", weaponClass="rifle",
                   boltAction="1", rechamberAnim="viewmodel_kar98k_rechamber",
                   fireTime="0.33", rechamberTime="0.93")
    assert not uses_looping_cycle(bolt)
    assert is_bolt_action(bolt)
    assert total_fire_interval_ms(bolt) == 1260

    flame = _weapon("m2_flamethrower_zombie", fireType="Full Auto", weaponType="gas", fireTime="0.1")
    assert uses_looping_cycle(flame)


def test_projectile_and_bullet_balance_classes():
    rocket = _weapon("panzerschrek_zombie", weaponType="projectile", weaponClass="rocketlauncher",
                     damage="300", minDamage="300", explosionInnerDamage="1000", explosionOuterDamage="300")
    direct, inner, outer = projectile_damage(rocket, family_damage_scale(rocket))
    assert direct > 0 and inner >= outer > 0

    raygun = _weapon("ray_gun", weaponType="projectile", weaponClass="pistol",
                     damage="1000", explosionInnerDamage="1500", explosionOuterDamage="300")
    r_dir, r_in, r_out = projectile_damage(raygun, family_damage_scale(raygun))
    assert r_dir > 0 and r_in > 0 and r_out > 0

    flame = _weapon("m2_flamethrower_zombie", weaponType="gas", weaponClass="rifle",
                    damage="120", minDamage="40")
    f_dir, f_in, f_out = projectile_damage(flame, family_damage_scale(flame))
    assert f_dir > 0 and f_in >= f_out >= 0

    shotgun = _weapon("zombie_shotgun", fireType="Single Shot", weaponClass="spread",
                      damage="150", minDamage="45", shotCount="8", fireTime="0.3", rechamberTime="0.65")
    scale = family_damage_scale(shotgun)
    dmg = bullet_damage(shotgun, scale)
    assert dmg["maxDamage"] >= dmg["minDamage"] > 0


def test_notetrack_sound_map_allows_identical_duplicates_only():
    raw = (
        b"WEAPONFILE\\fireType\\Single Shot\\notetrackSoundMap\\"
        b"clip_in wp_clip_in\nclip_in wp_clip_in\n"
    )
    parsed = parse_weaponfile("dup_ok", raw)
    assert parsed.notetrack_sounds() == {"clip_in": "wp_clip_in"}

    bad = (
        b"WEAPONFILE\\fireType\\Single Shot\\notetrackSoundMap\\"
        b"clip_in wp_clip_a\nclip_in wp_clip_b\n"
    )
    with pytest.raises(ValueError, match="Invalid notetrackSoundMap"):
        parse_weaponfile("dup_bad", bad).notetrack_sounds()


def test_phase3_edge_clamping_and_pistol_clip_drop():
    import numpy as np
    from mounts.cod_waw.codwaw.read.xanim import Track, XAnim
    from mounts.cod_waw.codwaw.weapon_models import _clamp_edge_frames, _extend_dropped_pistol_clip
    from mounts.sdk.doom2016.weapon import hands as wh

    # _clamp_edge_frames guarantees every edge stays in range of actual clip frame counts.
    n_dry = wh.HandsNodeSpec(
        "dryfire",
        (wh.HandsTreeSpec(0, "anim0", (wh.HandsAliasSpec("dry_h.md6anim"),)),
         wh.HandsTreeSpec(1, "anim0", (wh.HandsAliasSpec("dry_v.md6anim"),))),
        (wh.HandsEdgeSpec("idle", blend_parms={"sourceStartFrame": 4, "sourceDuration": 32767,
                                               "destStartFrame": 0, "destDuration": 3}),),
    )
    n_idle = wh.HandsNodeSpec(
        "idle",
        (wh.HandsTreeSpec(0, "anim0", (wh.HandsAliasSpec("idle_h.md6anim"),)),
         wh.HandsTreeSpec(1, "anim0", (wh.HandsAliasSpec("idle_v.md6anim"),))),
        (),
    )
    out = _clamp_edge_frames([n_dry, n_idle], {"dry_h.md6anim": 2, "dry_v.md6anim": 2,
                                               "idle_h.md6anim": 2, "idle_v.md6anim": 2})
    bp = out[0].edges[0].blend_parms
    assert bp["sourceStartFrame"] <= 1
    assert bp["destDuration"] <= 1

    # _extend_dropped_pistol_clip continues a stalled pistol j_clip downward past -30 in.
    tr = np.zeros((24, 3), dtype=float)
    tr[4] = [-1.0, 0.0, -3.5]
    tr[5] = [-2.0, 0.0, -6.5]
    for f in range(6, 15):
        tr[f] = [-2.9, 0.0, -7.84]
    tr[16] = [-1.5, 0.0, -4.0]
    xa = XAnim(24, 30, False, 1,
               {"j_clip": Track((0,), np.array([[0., 0., 0., 1.]]))},
               {"j_clip": Track(tuple(range(24)), tr)}, (), None)
    fixed = _extend_dropped_pistol_clip(xa)
    fixed_tr = fixed.translations["j_clip"].sample(24)
    assert fixed_tr[10, 2] < -25.0
    assert fixed_tr[0, 2] == 0.0


def test_phase3_heat_fields_and_magazine_row():
    from mounts.cod_waw.codwaw.emit import _magazine_row
    from mounts.cod_waw.codwaw.weapon import _heat_fields

    flame = _weapon("m2_flamethrower_zombie", weaponType="gas", weaponClass="gas",
                    fireTime="0.2", overheatRate="30", cooldownRate="9", overheatEndVal="60")
    hf = _heat_fields(flame, {})
    assert hf["heatDecrement"] >= 0.25
    assert hf["overheatRecoveryPercent"] == pytest.approx(0.6)

    kick_fields = {"gunMaxPitch": "5", "gunMaxYaw": "5"}
    for pose in ("hip", "ads"):
        for k, v in (
            ("GunKickPitchMin", "0"), ("GunKickPitchMax", "0"), ("GunKickYawMin", "0"), ("GunKickYawMax", "0"),
            ("ViewKickPitchMin", "1"), ("ViewKickPitchMax", "2"), ("ViewKickYawMin", "-1"), ("ViewKickYawMax", "1"),
            ("ViewKickCenterSpeed", "500"), ("GunKickAccel", "100"), ("GunKickSpeedMax", "100"),
            ("GunKickSpeedDecay", "10"), ("GunKickStaticDecay", "10"),
            ("GunKickReducedKickBullets", "0"), ("GunKickReducedKickPercent", "100"),
        ):
            kick_fields[pose + k] = v
    panzer = _weapon("panzerschrek_zombie", weaponType="projectile", weaponClass="rocketlauncher",
                     adsFire="1", lowAmmoWarningThreshold="0.25", adsTransInTime="0.5",
                     adsTransOutTime="0.6", hipSpreadStandMin="2", hipSpreadMax="5",
                     hipSpreadMoveAdd="1", hipSpreadDecayRate="4", hipSpreadDuckedMin="1.5",
                     hipSpreadDuckedMax="4", hipSpreadDuckedDecay="1.2",
                     hipSpreadProneMin="1", hipSpreadProneMax="3", hipSpreadProneDecay="1.2",
                     hipSpreadTurnAdd="0.5", hipSpreadFireAdd="0.5",
                     adsSpread="0", lastShotSoundPlayer="weap_ping", **kick_fields)
    row = _magazine_row(panzer, "panzerschreck", "Panzerschreck", {"effects": {}},
                        {"weap_ping": "sounds/ping"}, icon_stem="hud_icon")
    assert "ads_fire_only=true" in row
    assert "last_shot_sound=" not in row


def test_per_weapon_owned_entry_scripts_keep_fx_literals_out_of_shared_lib(tmp_path):
    from mounts.cod_waw.codwaw.emit import _weapon_entry_lua, _weapon_recipe_lua, _write_weapon_scripts

    kick_fields = {
        "gunMaxPitch": "5", "gunMaxYaw": "5",
        "lowAmmoWarningThreshold": "0.25",
        "adsTransInTime": "0.2", "adsTransOutTime": "0.2",
        "hipSpreadStandMin": "2", "hipSpreadMax": "5",
        "hipSpreadMoveAdd": "1", "hipSpreadDecayRate": "4",
        "hipSpreadDuckedMin": "1.5", "hipSpreadDuckedMax": "4", "hipSpreadDuckedDecay": "1.2",
        "hipSpreadProneMin": "1", "hipSpreadProneMax": "3", "hipSpreadProneDecay": "1.2",
        "hipSpreadTurnAdd": "0.5", "hipSpreadFireAdd": "0.5",
        "adsSpread": "0",
    }
    for pose in ("hip", "ads"):
        for k, v in (
            ("GunKickPitchMin", "0"), ("GunKickPitchMax", "0"), ("GunKickYawMin", "0"), ("GunKickYawMax", "0"),
            ("ViewKickPitchMin", "1"), ("ViewKickPitchMax", "2"), ("ViewKickYawMin", "-1"), ("ViewKickYawMax", "1"),
            ("ViewKickCenterSpeed", "500"), ("GunKickAccel", "100"), ("GunKickSpeedMax", "100"),
            ("GunKickSpeedDecay", "10"), ("GunKickStaticDecay", "10"),
            ("GunKickReducedKickBullets", "0"), ("GunKickReducedKickPercent", "100"),
        ):
            kick_fields[pose + k] = v

    colt = _weapon("zombie_colt", weaponClass="pistol", **kick_fields)
    tesla = _weapon("tesla_gun", weaponType="projectile", impactType="tank_shell", damage="0", clipSize="3", **kick_fields)
    flame = _weapon("m2_flamethrower_zombie", weaponType="gas", weaponClass="gas", **kick_fields)

    colt_entry = _weapon_entry_lua(colt, "colt", "M1911", {"effects": {}}, {}, icon_stem="hud_colt")
    tesla_entry = _weapon_entry_lua(tesla, "wunderwaffe", "Wunderwaffe DG-2", {"effects": {}}, {}, icon_stem="hud_dg2")
    flame_entry = _weapon_entry_lua(flame, "flamethrower", "M2 Flamethrower", {"effects": {}}, {}, icon_stem="hud_m2")

    _write_weapon_scripts(tmp_path, {
        "colt": colt_entry,
        "wunderwaffe": tesla_entry,
        "flamethrower": flame_entry,
    })

    scripts = tmp_path / "scripts"
    assert not (scripts / "main.lua").exists()
    assert not (scripts / "lib" / "magazines.lua").exists()
    assert sorted(p.name for p in scripts.glob("*.lua")) == ["colt.lua", "flamethrower.lua", "wunderwaffe.lua"]

    shared_lib = (scripts / "lib" / "waw_weapon.lua").read_text(encoding="utf-8")
    assert "waw/tesla_arc" not in shared_lib
    assert "waw/flame_burn" not in shared_lib
    assert "waw/tesla_shock" not in shared_lib

    assert 'owns("weapon/player/colt")' in colt_entry
    assert 'owns("weapons/colt")' in colt_entry
    assert 'decl("weapon", "weapon/player/colt")' in colt_entry
    assert "on." not in colt_entry
    assert "waw/tesla_arc" not in colt_entry and "waw/flame_burn" not in colt_entry

    assert 'arc_beam="waw/tesla_arc"' in tesla_entry
    assert 'burn_fx_small="waw/flame_burn_small_fx"' in flame_entry
    assert 'hud_icon="hud_m2"' in flame_entry and 'overheat=true' in flame_entry
    assert 'hud_icon="hud_dg2"' in tesla_entry and 'overheat=true' not in tesla_entry
