import json
import struct

from mounts.sdk.audit.fx import audit_fx
from mounts.sdk.audit.weapons import audit_weapons
from mounts.sdk.doom2016.modfolder.weapon import emit_weapon_limits
from mounts.sdk.doom2016.model.particle import PMODEL_MAGIC


def write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def pack(root):
    write(root, "mod.json", json.dumps({
        "name": "Magazine", "snapmap-plus": {"format": 2, "salt": "test2016"},
        "animation_events": ["meshes/local/hands.md6"],
    }))
    write(root, "decls/weapon/primary.decl", '''{ edit = {
        secondaryFireDecl = "mods/test2016/alt";
    } }''')
    write(root, "decls/weapon/alt.decl", '''{ edit = {
        noAmmoCache = false; handsModelMD6 = "meshes/local/view.md6";
        initialAmmoDecl = "decls/ammo/mag";
        validAmmoClips = { num = 1; item[0] = { validAmmoDecl = "decls/ammo/mag"; } }
    } }''')
    write(root, "meshes/local/hands.md6.decl", 'event "ae_reloadWeaponRight"')
    write(root, "decls/ammo/mag.decl", '''{ edit = {
        maxCount = 9000000; projectileDecl = "decls/projectile/bolt";
    } }''')
    write(root, "decls/projectile/bolt.decl", '''{ edit = {
        altSplashDamageDecl = "decls/damage/shock"; damageScale = 100;
    } }''')
    write(root, "decls/damage/shock.decl", '{ edit = { damageParms = { maxDamageScalar = 100; } } }')


def kinds(root):
    return {r["kind"] for r in audit_weapons(root)["findings"]}


def test_private_magazine_requires_linked_ammo_and_commit_event(tmp_path):
    pack(tmp_path)
    assert audit_weapons(tmp_path)["ok"]
    write(tmp_path, "meshes/local/hands.md6.decl", 'event "idle"')
    assert kinds(tmp_path) == {"weapon.reload"}
    (tmp_path / "decls/ammo/mag.decl").unlink()
    assert kinds(tmp_path) == {"weapon.missing_decl", "weapon.ownership"}


def test_damage_identity_standalone_and_scalar(tmp_path):
    pack(tmp_path)
    write(tmp_path, "decls/projectile/child.decl", '{ edit = { electricDamageDecl = "decls/damage/shock"; } }')
    assert not kinds(tmp_path)
    write(tmp_path, "decls/damage/shock.decl", '{ edit = { } }')
    assert kinds(tmp_path) == {"weapon.damage_scale"}
    write(tmp_path, "decls/projectile/bolt.decl", '{ edit = { } }')
    assert kinds(tmp_path) == {"weapon.ownership"}
    write(tmp_path, "decls/damage/shock.decl", '{ edit = { damageParms = { nonInventoryDamage = true; } } }')
    assert not kinds(tmp_path)


def test_input_gate_distinguishes_accepted_and_refused_reloads(tmp_path):
    pack(tmp_path)
    body = '''on.player_input(function(ply, cmd)
        control.reload = true
        cmd:clear_button("RELOAD")
        ply:hands_play_action("reload")
    end)'''
    script = write(tmp_path, "scripts/lib/input.lua", body)
    assert kinds(tmp_path) == {"weapon.reload_input"}
    script.write_text(body.replace("control.reload = true", "control.reload = false"))
    assert not kinds(tmp_path)
    script.write_text(body.replace("ply:hands", 'cmd:set_button("RELOAD")\n        ply:hands'))
    assert not kinds(tmp_path)


def test_boost_projectile_and_charge_table(tmp_path):
    pack(tmp_path)
    write(tmp_path, "decls/throwable/item.decl", '''{ edit = {
        boostProjectileDecl = "decls/projectile/boost"; chargeDamageScaleTable = "decls/table/charge";
    } }''')
    write(tmp_path, "decls/projectile/boost.decl", '{ edit = { cylindricalDamageDecl = "decls/damage/high"; } }')
    write(tmp_path, "decls/damage/high.decl", '{ edit = { } }')
    write(tmp_path, "decls/table/charge.decl", '{ 0: 1, 1: 200 }')
    assert kinds(tmp_path) == {"weapon.damage_scale"}
    write(tmp_path, "decls/damage/high.decl", '{ edit = { damageParms = { maxDamageScalar = 200; } } }')
    assert not kinds(tmp_path)


def test_static_particle_requires_cooked_quad_stream(tmp_path):
    write(tmp_path, "particles/ejection.decl", '{ systemProperties = { staticData = "meshes/case.lwo"; } }')
    write(tmp_path, "meshes/case.bmodel", "wrong asset class")
    assert audit_fx(tmp_path)["findings"][0]["kind"] == "particle.static_model"
    mesh = tmp_path / "meshes/case.pmodel"
    header = PMODEL_MAGIC + struct.pack(">Ii", 1, 4)
    mesh.write_bytes(header + bytes(48))
    assert not audit_fx(tmp_path)["ok"]
    mesh.write_bytes(PMODEL_MAGIC + struct.pack(">Ii", 1, 152) + bytes(48 * 152))
    assert not audit_fx(tmp_path)["ok"]
    mesh.write_bytes(header + bytes(48 * 4))
    assert audit_fx(tmp_path)["ok"]


def test_staged_weapon_data_sets_only_the_required_authored_maximum(tmp_path):
    pack(tmp_path)
    weapon = tmp_path / "decls/weapon/alt.decl"
    weapon.write_text(weapon.read_text().replace("noAmmoCache", 'weaponData = "decls/weaponDataRailGun/rail"; noAmmoCache'))
    write(tmp_path, "decls/weaponDataRailGun/rail.decl", '''{ edit = {
        charge = { chargeDamageScaleTable = "decls/table/charge"; }
    } }''')
    write(tmp_path, "decls/table/charge.decl", "{ clamp min 0 max 1 { 0:1, 0.5:1200, 1:200 } }")
    damage = tmp_path / "decls/damage/shock.decl"
    before = damage.read_bytes()
    assert kinds(tmp_path) == {"weapon.damage_scale"}
    assert damage.read_bytes() == before
    emit_weapon_limits(tmp_path)
    assert "maxDamageScalar = 1200;" in damage.read_text()
    assert not kinds(tmp_path)
    after = damage.read_bytes()
    write(tmp_path, "decls/table/charge.decl", "{ 0:1, 1:200 }")
    emit_weapon_limits(tmp_path)
    assert damage.read_bytes() == after
