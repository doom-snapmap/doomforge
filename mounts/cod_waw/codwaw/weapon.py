"""Translate a T4 weapon (bullet, shotgun, sniper, projectile, wonder, or flame) into native 2016 declarations."""

from mounts.cod_waw.codwaw.balance import bullet_damage, projectile_damage, zoom_fov
from mounts.cod_waw.codwaw.gunplay import weapon_fields
from mounts.cod_waw.codwaw.melee import COOP_RIFLE
from mounts.cod_waw.codwaw.movement import movement_fields
from mounts.cod_waw.codwaw.sound import weapon_sound_pair
from mounts.cod_waw.codwaw.spread import hip_spread
from mounts.cod_waw.codwaw.pickup import reserve_ammo_fields, reserve_pickup_fields
from mounts.sdk.doom2016.weapon.decls import (
    decl as _decl,
    write as _write,
)
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.doom2016.weapon import family, pickup


def hold_pose(wclass):
    return "WEAPONANIM_" + {"pistol": "PISTOL", "spread": "SHOTGUN", "gas": "CHAINGUN",
                            "rocketlauncher": "ROCKET_LAUNCHER"}.get(wclass, "RIFLE")


def _ammo_base(weapon):
    wtype = weapon.fields.get("weaponType", "bullet").lower()
    wclass = weapon.fields.get("weaponClass", "").lower()
    shots = weapon.integer("shotCount") if weapon.fields.get("shotCount") else 1
    if wtype == "projectile":
        if wclass in ("rocketlauncher", "grenade") or weapon.fields.get("impactType") == "rifle_grenade":
            return "ammo/player/coop/loadout/rocket_launcher_mp_base"
        return "ammo/player/coop/loadout/plasma_rifle_mp_base"
    if shots > 1 or wclass == "spread":
        return "ammo/player/coop/loadout/combat_shotgun_mp_base"
    return "ammo/player/coop/loadout/heavy_assault_rifle_mp_base"


def _heat_fields(weapon, sounds):
    """Map T4 overheatWeapon parameters onto native idDeclWeapon::heatInfo."""
    oh_rate = weapon.number("overheatRate") if weapon.fields.get("overheatRate") else 30.0
    cd_rate = weapon.number("cooldownRate") if weapon.fields.get("cooldownRate") else 9.0
    end_val = weapon.number("overheatEndVal") if weapon.fields.get("overheatEndVal") else 60.0
    # Continuous flame stream fires at 100 ms ticks (10 Hz); scale heat so base overheats
    # in ~3.4s and cools smoothly in ~2.6s (PaP ~4.8s fire, ~2.0s cool).
    heat_inc = max(0.012, min(0.06, (oh_rate / 100.0) * 0.056))
    heat_dec = max(0.22, min(0.65, (cd_rate / 100.0) * 3.7))
    recov = max(0.0, min(0.85, end_val / 100.0))
    upgraded = "upgraded" in weapon.name.lower()
    return {
        "heatIncrement": heat_inc,
        "heatDecrement": heat_dec,
        "maxHeatPercent": 1.0,
        "coolingDelayMS": 180 if upgraded else 200,
        "overheatDelayMS": 750 if upgraded else 900,
        "coolDuringOverheatDelay": True,
        "overheatRecoveryPercent": recov,
        "glowIncrement": 0.03,
        "glowDecrement": 0.04,
        "maxGlow": 1.0,
        "showHeatBar": False,
        "removeHeatOnEquip": True,
    }


def entity_paths(tile, weapon):
    """Author paths for every entity owned by a weapon entry."""
    paths = {"drop": f"coop/pickup/{tile}_drop", "static": f"coop/pickup/{tile}_one_use",
             "spawner": f"snapmaps/pickups/weapons/{tile}"}
    kind = weapon.fields.get("weaponType", "").lower()
    if kind == "gas":
        cold = "upgraded" in weapon.name.lower() or "mastered" in tile.lower()
        base = "waw/flame_burn_cold" if cold else "waw/flame_burn"
        for size in ("small", "medium", "large"):
            paths["burn_fx_" + size] = f"{base}_{size}_fx"
    if kind == "projectile":
        paths["projectile"] = f"projectile/waw/{tile}"
        if weapon.fields.get("impactType") == "tank_shell" and weapon.number("damage") <= 1:
            paths["ribbon"] = "waw/tesla_arc_ribbon"
            if weapon.integer("clipSize") >= 6:
                paths["shock_fx"] = "waw/tesla_shock_red_fx"
    return paths


def write_variant(folder, weapon, tile, model, sounds, effects, *, icon, family_id, placeable, damage_scale,
                  portrait="materials/portrait"):
    get = weapon.number
    integer = weapon.integer
    ms = weapon.milliseconds
    fields = weapon.fields
    wtype = fields.get("weaponType", "bullet").lower()
    if wtype not in ("bullet", "projectile", "gas"):
        raise ValueError(f"{weapon.name} uses unsupported weaponType {fields.get('weaponType')}")
    wclass = fields.get("weaponClass", "").lower()
    shots = integer("shotCount") if fields.get("shotCount") else 1
    segmented = fields.get("segmentedReload") == "1" and bool(fields.get("reloadStartAnim")) and bool(fields.get("reloadEndAnim"))
    scoped = bool(fields.get("adsOverlayShader"))
    is_tesla = wtype == "projectile" and fields.get("impactType") == "tank_shell" and get("damage") <= 1

    title = f"waw_{tile}_name"
    description = f"waw_{tile}_desc"
    inventory = f"decls/weapon/weapon/player/{tile}"
    ammo = f"decls/ammo/ammo/player/{tile}"
    projectile = f"decls/projectile/bullets/{tile}"
    damage = f"decls/damage/bullets/{tile}"
    reticle = "decls/weaponreticle/iron_sights"
    prop = f"decls/propitem/weapon/coop/{tile}"
    entities = {k: "entities/" + path for k, path in entity_paths(tile, weapon).items()}
    drop, static, spawner = entities["drop"], entities["static"], entities["spawner"]
    inspector = f"decls/{family.MOD_LIST_TYPE}/{family_id}"
    mask = family.extended_family_value(family_id)
    mag = max(1, integer("clipSize"))
    spread_fields, _ = hip_spread(weapon)
    fire_snd_pair = weapon_sound_pair(fields, "fireSoundPlayer")
    fire_sound = sounds.get(fire_snd_pair)

    _write(folder, reticle, _decl("weaponreticle/sp/default", {
        "showZoom": False, "zoomStyle": "RETICLE_ZOOM_STYLE_NONE",
        "showReticleWhileZoomed": False, "showReticleIndicatorsWhileZoomed": False,
        "showZoomedReticleSpread": False, "showAmmo": False,
    }))

    extra_weapon = {}
    if wtype == "bullet":
        torso_mult = get("locTorsoUpper") if fields.get("locTorsoUpper") else 1.0
        if torso_mult <= 0:
            torso_mult = 1.0
        head_mult = get("locHead") if fields.get("locHead") else torso_mult
        _write(folder, damage, _decl("damage/zion/firearm/sp/heavy_rifle", {
            "damageParms": {
                **bullet_damage(weapon, damage_scale),
                "startFalloffDistance": metres_to_units(get("maxDamageRange") * 0.0254),
                "endFalloffDistance": metres_to_units(get("minDamageRange") * 0.0254),
                # The victim's head group already supplies its own damageScale.
                "headshotAddDamageScale": max(1.0, head_mult / torso_mult - 1.0),
                "aiDamageMitigation": {"num": 0},
            },
        }))
        proj_edit = {
            "damageDecl": damage,
            "fireSound": fire_sound,
            **effects.get("projectile", {}),
        }
        if shots > 1:
            proj_edit.update(spawnCount=shots, spawnNumCircles=2, useDartboardSpread=True,
                             maxImpactEffectsPerSurface=1)
        _write(folder, projectile, _decl("projectile/zion/player/sp/heavy_rifle", proj_edit))
    elif wtype == "projectile":
        direct_dmg, splash_max, splash_min = projectile_damage(weapon, damage_scale)
        is_rocket = wclass in ("rocketlauncher", "grenade") or fields.get("impactType") == "rifle_grenade"
        is_grenade = (wclass == "grenade"
                      or (fields.get("projExplosion") == "grenade" and fields.get("impactType") == "rifle_grenade")
                      or (fields.get("projectileSpeedUp") and get("projectileSpeedUp") > 0))
        splash_decl = f"decls/damage/bullets/{tile}_splash"
        proj_ent = entities["projectile"]
        raw_rad = get("explosionRadius") if fields.get("explosionRadius") else 128.0
        radius_u = max(72.0, metres_to_units(raw_rad * 0.0254))
        impact_dmg = 5 if is_tesla else direct_dmg
        _write(folder, damage, _decl("damage/zion/firearm/sp/heavy_rifle", {
            "damageParms": {
                "maxDamage": impact_dmg,
                "minDamage": impact_dmg,
                "headshotAddDamageScale": 1.0,
                "aiDamageMitigation": {"num": 0},
            },
        }))
        # Match DOOM 2016 stock Frag (~32 HP) / Rocket (~48 HP) point-blank self-damage
        # explicitly (rocket_launcher_mp_base_splash inherits playerDamageScale = 0.114286).
        if wclass == "rocketlauncher":
            target_self_hp = 48.0
        elif is_grenade:
            target_self_hp = 32.0
        elif is_tesla:
            target_self_hp = 36.0
        else:
            target_self_hp = 30.0
        if is_tesla:
            # Non-lethal AI impact splash so chained demons visibly electrocute before chain_decl kills them,
            # while still shocking the player for 36 HP at point-blank range.
            _write(folder, splash_decl, _decl("damage/player/coop/loadout/rocket_launcher_mp_base_splash", {
                "damageParms": {
                    "maxDamage": 36,
                    "minDamage": 18,
                    "radius": radius_u,
                    "playerDamageScale": 1.0,
                    "selfDamageScale": 1.0,
                    "aiDamageMitigation": {
                        "num": 1,
                        "item[0]": {
                            "monsterType": "AI_MONSTER_GENERIC",
                            "maxDamage": 5,
                            "damageScalar": 0.05,
                            "damagePerFrame": False,
                        },
                    },
                },
            }))
        else:
            player_scale = round(min(1.0, target_self_hp / max(1.0, float(splash_max))), 6)
            _write(folder, splash_decl, _decl("damage/player/coop/loadout/rocket_launcher_mp_base_splash", {
                "damageParms": {
                    "maxDamage": splash_max,
                    "minDamage": splash_min,
                    "radius": radius_u,
                    "playerDamageScale": player_scale,
                    "selfDamageScale": 1.0,
                    "aiDamageMitigation": {"num": 0},
                },
            }))
        ent_base = ("projectile_ent/player/coop/loadout/rocket_launcher_mp_base" if is_rocket
                    else "projectile_ent/player/coop/loadout/plasma_rifle_mp_base")
        ent_edit = {"projectileDecl": projectile}
        if model.get("projectile_model") and is_rocket:
            ent_edit["renderModelInfo"] = {"model": model["projectile_model"]}
        _write(folder, proj_ent, _decl(ent_base, ent_edit))
        raw_spd = get("projectileSpeed") if fields.get("projectileSpeed") else 1000.0
        # Preserve authentic CoD:WaW projectile velocities (Ray Gun 4267 / X2 5600,
        # Wunderwaffe 3000, Panzerschreck/Bazooka 2800), with natural grenade arc speed
        # for PaP Colt (C-3000 b1at-ch35) and M7 Launcher.
        speed_u = max(700.0, metres_to_units(raw_spd * 0.0254))
        if is_grenade and wclass == "pistol":
            speed_u = 1450.0
        elif is_grenade:
            speed_u = min(speed_u, 2200.0)
        exp_snd_key = fields.get("projExplosionSound", "")
        exp_snd = sounds.get(exp_snd_key) if exp_snd_key else None
        not_hitscan = {
            "entityDef": proj_ent,
            "speed": speed_u,
            "explodeOnImpact": True,
            "clientAuthoritative": True,
            "launchAnim": "",
            "physicsProperties": {
                "noGravity": not is_grenade,
                "playerClipRadius": 8,
            },
        }
        if exp_snd:
            not_hitscan["explodeSound"] = exp_snd
        if is_grenade:
            not_hitscan["adjustFireAngle"] = -7 if wclass == "pistol" else -5
        proj_base = ("projectile/player/coop/loadout/rocket_launcher_mp_base" if is_rocket
                     else "projectile/player/coop/loadout/plasma_rifle_mp_base")
        proj_edit = {
            "hitscan": False,
            "damageDecl": damage,
            "splashDamageDecl": splash_decl,
            "splashDamageIgnoresDirectTarget": True,
            "fireSound": fire_sound,
            "loopingFireSound": None,
            "stopFireSound": None,
            "flySound": None,
            "whizBySound": None,
            "notHitscanInfo": not_hitscan,
            **{k: v for k, v in effects.get("projectile", {}).items() if k != "tracerInfo"},
        }
        if effects.get("projectileFX"):
            proj_edit["fxDecl"] = effects["projectileFX"]
        _write(folder, projectile, _decl(proj_base, proj_edit))
        if is_tesla:
            # Chain-shock damage decl + mod-owned ribbon emitter + crimson shock FX for DG-3 JZ.
            if "upgraded" in weapon.name.lower() or "mastered" in tile.lower():
                from mounts.cod_waw.codwaw.effects import write_tesla_shock_effect
                write_tesla_shock_effect(folder, upgraded=True)
            chain_decl = f"decls/damage/bullets/{tile}_chain"
            _write(folder, chain_decl, _decl("damage/zion/firearm/sp/heavy_rifle", {
                "damageParms": {
                    # The host script applies arcs separately from the inventory projectile.
                    "nonInventoryDamage": True,
                    "maxDamage": direct_dmg,
                    "minDamage": direct_dmg,
                    "headshotAddDamageScale": 0.0,
                    "aiDamageMitigation": {"num": 0},
                },
            }))
            _write(folder, entities["ribbon"], _decl("func/ribbonemitter", {
                "declRibbon": "lightning_3rd_charged",
                "startOff": False,
            }))
    else:
        # gas (M2 Flamethrower / FIW Nitrogen Cooled): full-fidelity CoD:WaW quinn_flame continuous
        # billowing cone + seamless Wwise loopingFireSound + overheat + native FX_HURT_TRIGGER fire
        # damage hazards + glowing world scorch decals + native idFireManager demon ignition & burn DoT.
        upgraded_gas = "upgraded" in weapon.name.lower() or "mastered" in tile.lower()
        flame_dmg = bullet_damage(weapon, damage_scale)
        tick_dmg = max(18, round(flame_dmg["maxDamage"] * 0.36))
        per_ray_dmg = max(6, round(tick_dmg / 3.0))
        burn_decl = f"decls/damage/bullets/{tile}_burn"
        hazard_decl = f"decls/damage/bullets/{tile}_hazard"
        _write(folder, damage, _decl("damage/zion/firearm/sp/heavy_rifle", {
            "damageParms": {
                "damageTypes": "DAMAGETYPE_FIRE",
                "damageSource": "DAMAGESRC_FIRE",
                "handsHitReactionType": "HANDSHITREACTION_FIRE",
                "burning": True,
                "maxDamage": per_ray_dmg,
                "minDamage": per_ray_dmg,
                "headshotAddDamageScale": 0.0,
                "aiDamageMitigation": {"num": 0},
            },
        }))
        _write(folder, burn_decl, _decl("damage/zion/firearm/sp/heavy_rifle", {
            "damageParms": {
                "damageTypes": "DAMAGETYPE_FIRE",
                "damageSource": "DAMAGESRC_FIRE",
                "handsHitReactionType": "HANDSHITREACTION_FIRE",
                "burning": True,
                "maxDamage": 64 if upgraded_gas else 42,
                "minDamage": 64 if upgraded_gas else 42,
                "headshotAddDamageScale": 0.0,
                "aiDamageMitigation": {"num": 0},
            },
        }))
        _write(folder, hazard_decl, _decl("damage/hazard/fire_continuous", {
            "damageParms": {
                "damageTypes": "DAMAGETYPE_FIRE",
                "damageSource": "DAMAGESRC_FIRE",
                "handsHitReactionType": "HANDSHITREACTION_FIRE",
                "burning": True,
                "maxDamage": 44 if upgraded_gas else 28,
                "minDamage": 44 if upgraded_gas else 28,
                "playerDamageScale": 0.0,
                "minRetriggerTimeInSeconds": {"value": 0.45},
                "aiDamageMitigation": {"num": 0},
            },
        }))
        from mounts.cod_waw.codwaw.effects import write_burn_effects
        write_burn_effects(folder, upgraded=upgraded_gas)
        flame_loop = fire_sound or sounds.get(("weap_flamethrower_fireloop", "weap_flamethrower_fireloop_3p"))
        _write(folder, projectile, _decl("projectile/zion/player/sp/heavy_rifle", {
            "hitscan": True,
            "hitScanPassThroughEnemies": True,
            "spawnCount": 9,
            "spawnNumCircles": 2,
            "useDartboardSpread": True,
            "maxImpactEffectsPerSurface": 0,
            "maxRange": 720.0,
            "damageDecl": damage,
            "splashDamageDecl": None,
            "fxDecl": None,
            "fireSound": None,
            "loopingFireSound": flame_loop,
            "stopFireSound": None,
            "flySound": None,
            "whizBySound": None,
            "ribbonEffect": False,
            "tracerInfo": {"tracers": 0, "doRandomTracers": False, "ribbonDecls": {"num": 0}},
            **{k: v for k, v in effects.get("projectile", {}).items() if k != "tracerInfo"},
        }))
        spread_fields = {**spread_fields, "spread": 6.5, "spreadBaseCrouch": 5.5, "spreadBaseZoom": 4.8, "spreadBaseZoomCrouch": 4.2}
        extra_weapon["infiniteAmmo"] = True
        extra_weapon["noAmmoCache"] = True
        extra_weapon["firingInterval"] = 100
        extra_weapon["heatInfo"] = _heat_fields(weapon, sounds)

    _write(folder, ammo, _decl(_ammo_base(weapon), {
        **reserve_ammo_fields(weapon),
        "projectileDecl": projectile,
        "lowAmmoWarningCount": round(mag * get("lowAmmoWarningThreshold")),
    }))
    ref = "#str_" + title
    zoom_edit = {
        "hasBlendedZoom": True, "zoomShootState": "",
        "zoomedFOV": 85.0 if wtype == "gas" else zoom_fov(weapon), "zoomTime": ms("adsTransInTime"),
        "zoomBlendTime": ms("adsTransInTime"), "hideHandsOnZoom": False,
        "hideReticleWhenHandsAreHidden": False,
        "scopeGuiNum": "SCOPE_NONE", "showCrosshair": False, "canZoomWhileJumping": True,
    }
    if scoped:
        zoom_edit["hideHandsOnZoomDelay"] = ms("adsTransInTime")
    seg_add = max(1, integer("reloadStartAdd")) if (segmented and fields.get("reloadStartAdd")) else 1
    weapon_edit = {
        "displayName": ref,
        "description": "#str_" + description,
        "snapWeaponFamily": mask,
        "icon": icon, "quickIcon": icon, "iconDetails": icon,
        "entityDef": drop,
        "handsModelMD6": model["view"], "thirdPersonMD6": model["world"],
        "weaponAnimSet": hold_pose(wclass), "thirdPersonAttachTag": "right_hand",
        "upgradeModel": model["view"], "handsFovScale": 1,
        "showHideMeshesOnSpawn": False,
        "collapsibleBulletJointData": {"numCollapsibleBulletJoints": 0},
        "subweb_normal": model["subweb"],
        "initialAmmoDecl": ammo, "noAmmoCache": False, "canStartEmpty": False,
        "validAmmoClips": {"num": 1, "item[0]": {
            "validAmmoDecl": ammo, "clipSize": mag,
            "ammoPerReload": seg_add if segmented else mag,
            "ammoPerShot": 0 if wtype == "gas" else 1}},
        **weapon_fields(weapon),
        "burstInfo": {f"burstInfo[{mode}]": {"canInterruptBurst": True} for mode in (0, 1)},
        "secondaryFireDecl": None,
        "hasIntroBringup": False, "hasIntroAccentBringup": False,
        "hasReloadFromEmpty": (not segmented) and (wtype != "gas"),
        "hasReloadOut": segmented,
        "hasReloadOutFromEmpty": segmented,
        "fireBreaksReload": True,
        "desiredBringupDurationSecs": get("raiseTime"), "desiredBringdownDurationSecs": get("dropTime"),
        "desiredReloadDurationSecs": 0,
        **movement_fields(weapon),
        "additiveOffsetZoomAnim": None,
        # Disable HAR's un-attenuated weaponBob (+-0.4 deg yaw / +-0.5 deg pitch)
        # and recenter=0 handLag/weaponLag so iron sights stay dead center in ADS
        # while retaining handsBobCycle walk bob (0.07 alpha in zoom) and mild look sway.
        "weaponBob": {"enable": False},
        "weaponLag": {"enable": False},
        "handLag": {"clamp": 0, "scale": 0, "retain": 0, "recenter": 1},
        "handRotation": {"clamp": 0, "scale": 0, "retain": 0},
        "additiveWeaponLagScale": 0.25,
        "additiveWeaponLagAlpha": 0.25,
        "zoomMode": "ZOOM_WEAPON",
        "reticle": reticle, "reticleWhenZoomed": reticle,
        "ironSightZoom": zoom_edit,
        "zoomInSound": None, "zoomOutSound": None,
        "spreadParams": spread_fields,
        **effects.get("weapon", {}),
        **extra_weapon,
    }
    _write(folder, inventory, _decl(COOP_RIFLE, weapon_edit))
    _write(folder, prop, _decl("weapon/coop/base", reserve_pickup_fields(weapon, inventory, ammo)))
    _write(folder, static, pickup.pickup_entitydef_decl(model["pickup"], prop))
    _write(folder, drop, pickup.pickup_entitydef_decl(model["pickup"], prop, dropped=True))
    _write(folder, spawner, pickup.spawner_entitydef_decl(ref, static, drop, prop, model["pickup"]))
    _write(folder, inspector, family.weapon_family_inspector_decl(mask))
    template = f"editor/templates/weapons/{tile}"
    _write(folder, template, pickup.toybox_weapon_decl(
        spawner, ref, "#str_" + description, portrait, model["pickup"],
        placeable=placeable, weapon_mod_inspector=inspector))
    return {"entity": spawner, "title": title, "description": description,
            "template": template + ".decl", "icon": icon}
