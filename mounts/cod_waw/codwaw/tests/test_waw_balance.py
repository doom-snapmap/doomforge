from math import radians, tan

import pytest

from mounts.cod_waw.codwaw.balance import bullet_damage, family_damage_scale, projectile_damage, zoom_fov
from mounts.cod_waw.codwaw.read.weapon import WeaponDef


def weapon(damage=100, minimum=60, interval=".048", fov=55, pellets=1, **extra):
    fields = {"damage": str(damage), "minDamage": str(minimum),
              "locTorsoUpper": "1", "fireTime": interval,
              "adsZoomFov": str(fov), "shotCount": str(pellets),
              "weaponType": "bullet", "weaponClass": "smg", "fireType": "Full Auto"}
    fields.update(extra)
    return WeaponDef("test", fields)


def test_family_keeps_variant_damage_and_faster_cadence():
    base = weapon()
    scale = family_damage_scale(base)
    assert bullet_damage(base, scale) == {"maxDamage": 15, "minDamage": 9}
    assert bullet_damage(weapon(150, 80, ".038"), scale) == {"maxDamage": 22, "minDamage": 12}
    slower = weapon(interval=".080")
    assert bullet_damage(slower, family_damage_scale(slower))["maxDamage"] == 25


def test_non_auto_classes_normalize_cleanly():
    # 8-pellet pump shotgun (clip 6 -> 240 total -> 30 per pellet)
    shotgun = weapon(damage=160, minimum=15, interval=".283", pellets=8,
                     weaponClass="spread", fireType="Single Shot", clipSize="6")
    sg_scale = family_damage_scale(shotgun)
    assert bullet_damage(shotgun, sg_scale)["maxDamage"] == 30
    # Bolt-action rifle -> 200 dmg
    bolt = weapon(damage=100, minimum=100, interval=".3", weaponClass="rifle",
                  fireType="Single Shot", boltAction="1")
    assert bullet_damage(bolt, family_damage_scale(bolt))["maxDamage"] == 200
    # Scoped sniper -> 300 dmg
    sniper = weapon(damage=1000, minimum=1000, interval=".8", weaponClass="rifle",
                    fireType="Single Shot", adsOverlayShader="scope_overlay_mp")
    assert bullet_damage(sniper, family_damage_scale(sniper))["maxDamage"] == 300
    # Semi-auto heavy revolver -> 115 dmg
    magnum = weapon(damage=1000, minimum=300, interval=".32", weaponClass="pistol", fireType="Single Shot")
    assert bullet_damage(magnum, family_damage_scale(magnum))["maxDamage"] == 115
    # Gas flamethrower -> 60 base, 90 upgraded
    flame = weapon(damage=30, minimum=0, interval=".2", pellets=0, weaponType="gas", weaponClass="gas")
    f_scale = family_damage_scale(flame)
    assert bullet_damage(flame, f_scale)["maxDamage"] == 60
    assert bullet_damage(weapon(damage=45, minimum=0, interval=".2", pellets=0, weaponType="gas", weaponClass="gas"), f_scale)["maxDamage"] == 90
    # Electric arc wonder weapon
    tesla = weapon(damage=1, minimum=0, interval="1", pellets=0, weaponType="projectile",
                   weaponClass="mg", impactType="tank_shell", clipSize="3")
    assert projectile_damage(tesla, family_damage_scale(tesla)) == (1200, 450, 150)


@pytest.mark.parametrize("source_angle", [15, 30, 55, 65])
def test_sight_magnification_in_target_projection(source_angle):
    target = zoom_fov(weapon(fov=source_angle))
    assert tan(radians(90 / 2)) / tan(radians(target / 2)) == pytest.approx(
        tan(radians(65 / 2)) / tan(radians(source_angle / 2)))
