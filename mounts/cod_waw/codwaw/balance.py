"""Map T4 weapon families across all classes to the stock SnapMap loadout's scale."""

import math


def zoom_fov(weapon):
    """Preserve the source sight's projected magnification at the DOOM reference FOV.

    The T4 PC screenshot_off.cfg resets cg_fov to 65. DOOM's zoom getter
    scales the authored angle by g_fov / its 90-degree default. Checked on
    both retail PPSh variants; iron sights and optics use the same projection.
    """
    angle = weapon.number("adsZoomFov")
    if not 0 < angle < 180:
        raise ValueError(f"{weapon.name}: adsZoomFov must lie between 0 and 180")
    return math.degrees(2 * math.atan(math.tan(math.radians(angle / 2)) /
                                      math.tan(math.radians(65 / 2))))


def _weapon_cycle_seconds(weapon):
    fire = weapon.number("fireTime")
    bolt = weapon.fields.get("boltAction", "0") == "1"
    rechamber = weapon.number("rechamberTime") if bolt and weapon.fields.get("rechamberTime") else 0.0
    return fire + rechamber


def family_damage_scale(base):
    """Normalize a T4 weapon family onto DOOM 2016's SnapMap enemy HP scale.

    Full-auto bullet families match SnapMap HAR (40 dmg / 130 ms = 307.69 DPS),
    preserving Phase 1's verified PPSh-41 (15/9) and The Reaper (22/12) scale.
    Other classes anchor to their corresponding DOOM 2016 loadout equivalents:
    - Semi-auto pistols: 220 DPS (or 115 dmg hand-cannon tier for high-damage revolvers)
    - Semi-auto rifles: 320 DPS at effective semi-auto cadence
    - Bolt-action rifles: 200 dmg/shot (1-shot Imp body, crisp bolt feel)
    - Scoped snipers: 300 dmg/shot (Vortex/Gauss sniper tier)
    - Multi-pellet shotguns: 240 total close dmg (pump) / 280 total (double-barrel)
    - Explosive launchers & wonder weapons: direct + splash normalized separately
    """
    wtype = base.fields.get("weaponType", "bullet").lower()
    wclass = base.fields.get("weaponClass", "rifle").lower()
    ftype = base.fields.get("fireType", "Full Auto")
    shots = max(1, base.integer("shotCount")) if base.fields.get("shotCount") else 1
    seconds = base.number("fireTime")
    torso_mult = base.number("locTorsoUpper") if base.fields.get("locTorsoUpper") else 1.0
    if torso_mult <= 0:
        torso_mult = 1.0
    base_dmg = base.number("damage")
    torso = base_dmg * torso_mult

    if wtype == "gas":
        # M2 Flamethrower: base 60/tick at 0.2s (300 DPS) + burn DoT; PaP scales proportionally (90/tick).
        return 60.0 / max(1.0, base_dmg)

    if wtype == "projectile":
        # Projectiles use explosionInnerDamage / damage; anchor launchers to ~320 total, Ray Gun ~320.
        expl = base.number("explosionInnerDamage") if base.fields.get("explosionInnerDamage") else 0.0
        ref = max(base_dmg, expl, 1.0)
        return 260.0 / ref

    if not (seconds > 0 and torso > 0):
        raise ValueError(f"{base.name}: expected positive torso damage and interval")

    # Multi-pellet shotguns (e.g. shotCount == 8)
    if shots > 1:
        clip = base.integer("clipSize") if base.fields.get("clipSize") else 6
        target_total = 280.0 if clip <= 2 else 240.0
        return target_total / (shots * torso)

    # Scoped sniper rifles
    if base.fields.get("adsOverlayShader"):
        return 300.0 / torso

    # Bolt-action rifles
    if base.fields.get("boltAction") == "1":
        return 200.0 / torso

    # Full-auto single-bullet firearms (SMGs, ARs, LMGs) -- exact Phase 1 formula
    if ftype == "Full Auto":
        return (40.0 / 0.130) * seconds / torso

    # Semi-auto pistols & revolvers
    if wclass == "pistol":
        if base_dmg >= 500:
            # Heavy magnum revolver (.357 Magnum)
            return 115.0 / torso
        eff = max(seconds, 0.18)
        return (220.0 * eff) / torso

    # Semi-auto rifles (Gewehr 43, M1A1 Carbine, M1 Garand, SVT-40)
    eff = max(seconds, 0.16)
    return (320.0 * eff) / torso


def bullet_damage(weapon, scale):
    torso = weapon.number("locTorsoUpper") if weapon.fields.get("locTorsoUpper") else 1.0
    if torso <= 0:
        torso = 1.0
    near = max(1, round(weapon.number("damage") * torso * scale))
    raw_min = weapon.number("minDamage") if weapon.fields.get("minDamage") else 0.0
    far = max(1, round(raw_min * torso * scale)) if raw_min > 0 else near
    return {"maxDamage": near, "minDamage": far}


def projectile_damage(weapon, scale):
    """Return normalized (direct_damage, splash_max, splash_min) for a projectile weapon.

    Keyed purely on T4 WeaponDef data (no weapon names):
    - Electric arc wonder weapons author weaponType='projectile', damage <= 1, impactType='tank_shell'.
    - Rapid plasma wonder pistols author weaponClass='pistol', clipSize >= 15 (vs 6-round grenade pistols).
    - Rocket and grenade launchers scale proportionally from damage / explosionInnerDamage / explosionOuterDamage.
    """
    raw_dmg = weapon.number("damage") if weapon.fields.get("damage") else 0.0
    raw_in = weapon.number("explosionInnerDamage") if weapon.fields.get("explosionInnerDamage") else raw_dmg
    raw_out = weapon.number("explosionOuterDamage") if weapon.fields.get("explosionOuterDamage") else raw_in * 0.25
    wclass = weapon.fields.get("weaponClass", "").lower()
    clip = weapon.integer("clipSize") if weapon.fields.get("clipSize") else 1
    if weapon.fields.get("impactType") == "tank_shell" and raw_dmg <= 1:
        tier = 1.83 if clip >= 6 else 1.0
        return round(1200 * tier), round(450 * tier), round(150 * tier)
    if wclass == "pistol" and clip >= 15:
        tier = 1.45 if clip >= 30 else 1.0
        return round(180 * tier), round(140 * tier), round(45 * tier)
    direct = max(40, round(raw_dmg * scale * 0.45))
    splash_max = max(60, round(raw_in * scale * 0.85))
    splash_min = max(15, round(raw_out * scale * 0.85))
    return direct, splash_max, splash_min
