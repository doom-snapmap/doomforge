"""Translate Doom 3 ammo, damage and projectiles into private 2016 declarations.

All ordinary rounds in the base game's single-player defs have velocity.
Preserve travel and relative damage. Aim, collisions and player
attribution stay native.
"""
import math

from mounts.sdk.core.decl import decltext, inherit
from mounts.doom3.doom3.md5 import SCALE
from mounts.sdk.doom2016.snapmap.stock import StockText
from mounts.sdk.doom2016.weapon import family, pickup
from mounts.sdk.doom2016.weapon.decls import decl, nodes, write
from mounts.sdk.doom2016.weapon.view import stock_hands
from mounts.sdk.local_paths import resolve_local_path

# Nearest integer to the equal-weight geometric mean of the seven paired
# SnapMap/base monster health ratios (3.4472). Keep pellet and tier ratios exact.
DAMAGE_SCALE = 3

RIFLE = "weapon/player/coop/loadout/heavy_assault_rifle_mp_base"
DIRECT = "damage/zion/firearm/sp/heavy_rifle"
SPLASH = "damage/player/coop/loadout/rocket_launcher_mp_base_splash"


def hold_pose(kind, pellets, joint_attach):
    if joint_attach.casefold() == "pistol_attacher":
        return "WEAPONANIM_PISTOL"
    if pellets > 1 or kind == "bfg":
        return "WEAPONANIM_SHOTGUN"
    return "WEAPONANIM_" + {"saw": "CHAINSAW", "melee": "FISTS", "rotary": "CHAINGUN",
                            "rocket": "ROCKET_LAUNCHER"}.get(kind, "RIFLE")


def _donor(w):
    if w.constants.get("NUMPROJECTILES", 1) > 1:
        return "combat_shotgun"
    return {"rocket": "rocket_launcher", "grenade": "rocket_launcher", "bfg": "bfg",
            "plasma": "plasma_rifle", "soul": "plasma_rifle"}.get(w.kind, "heavy_assault_rifle")


def _presentation(donor):
    """Read host effects and crosshair independently of the donor's fire modes."""
    stock = StockText(stock_hands(resolve_local_path("DOOM_INSTALL"))[0])

    def tree(kind, name):
        path = f"{kind}/{name}".replace("\\", "/")
        return stock.tree(path) if stock.has(path) else None

    base = inherit.resolved(tree, "weapon", f"weapon/player/coop/loadout/{donor}_mp_base")
    return {key: decltext.unquote(base.scalar("edit", key)) for key in ("weaponFX", "thirdPersonWeaponFX", "reticle")}


def _damage(folder, path, data, *, scripted=False, power=1, precision=False):
    # A factor of one preserves each victim's own head group scale on
    # direct hits. Radius damage has no location bonus.
    _ = precision
    amount = DAMAGE_SCALE * int(data["damage"])
    area = "radius" in data
    parms = {"maxDamage": amount, "minDamage": 0 if area else amount,
             "headshotAddDamageScale": 0 if area else 1, "aiDamageMitigation": {"num": 0},
             "maxDamageScalar": power, "nonInventoryDamage": scripted}
    if area:
        parms.update(radius=float(data["radius"]) * SCALE, playerDamageScale=1,
                     selfDamageScale=float(data.get("attackerdamagescale", 1)))
    write(folder, path, decl(SPLASH if area else DIRECT, {"damageParms": parms}))


def _ballistics(folder, w, tile, model, sounds):
    projectile = f"decls/projectile/bullets/{tile}"
    damage = f"decls/damage/bullets/{tile}"
    power = int(w.constants.get("MAXPOWER", 1)) if w.kind == "bfg" else 1
    _damage(folder, damage, w.damage, power=power,
            precision=w.kind in ("bullet", "rotary", "plasma", "melee", "saw"))
    shots = int(w.constants.get("NUMPROJECTILES", 1))
    fields = {"damageDecl": damage, "splashDamageDecl": None, "altSplashDamageDecl": None,
              "spawnCount": shots, "useDartboardSpread": False,
              "fireSound": sounds.get(w.fields.get("snd_fire")),
              "loopingFireSound": None, "stopFireSound": None}
    if w.splash:
        _damage(folder, damage + "_splash", w.splash, power=power)
        fields.update(splashDamageDecl=damage + "_splash", splashDamageIgnoresDirectTarget=True)
    p = w.projectile
    speed = 0
    if not p:
        base = "projectile/player/coop/directional_melee"
        reach = float(w.fields["melee_distance"]) * SCALE
        fields.update(hitscan=True, maxRange=reach, optimalRange=reach)
        if w.kind == "saw":
            fields.update(loopingFireSound=sounds[w.fields["snd_attack"]],
                          stopFireSound=sounds[w.fields["snd_stopattack"]])
        else:
            fields["fireSound"] = sounds.get(w.damage.get("snd_miss"))
    else:
        grenade = w.kind == "grenade"
        bullet = w.kind in ("bullet", "rotary")
        source = "plasma_rifle" if bullet else _donor(w)
        suffix = "throwable/player/sp/frag_grenade" if grenade else f"player/coop/loadout/{source}_mp_base"
        base = "projectile/zion/player/sp/heavy_rifle" if bullet else "projectile/" + suffix
        entity = f"entities/projectile/{tile}"
        radius = abs(float(p["mins"].split()[0])) * SCALE
        ent = {"projectileDecl": projectile, "clipModelInfo": {"size": dict.fromkeys("xyz", radius * 2)}}
        if grenade or w.kind == "soul":
            ent["renderModelInfo"] = {"model": model["pickup"], "scale": dict.fromkeys("xyz", 1)}
            ent["startHidden"] = False
        if w.kind == "bfg":
            ent["dotUndeadDamageDecl"] = None
            ent["dotUndeadEventSound"] = None
        write(folder, entity, decl("projectile_ent/" + suffix, ent))
        # idProjectile::Launch uses the length of the velocity vector, along the shot axis.
        speed = math.hypot(*map(float, p["velocity"].split())) * SCALE
        if grenade:
            speed *= w.constants["MINPOWER"]
        if w.kind == "soul":
            speed = float(p["startingvelocity"]) * SCALE
        flight = {
            "entityDef": entity, "speed": speed, "launchAnim": "",
            "fireFromMuzzle": p.get("launchfrombarrel") == "1",
            "explodeOnImpact": p["detonate_on_world"] == "1",
            "explodeSound": sounds.get(p.get("snd_explode")), "flySound": sounds.get(p.get("snd_fly")),
            "whizBySound": None, "physicsProperties": {
                "noGravity": not float(p["gravity"]), "playerClipRadius": radius,
                "bounciness": float(p["bounce"]) if grenade else 0,
            },
            "grenadeInfo": {"minSpeed": speed, "maxSpeed": speed, "canDetonateWithAltTrigger": False},
        }
        if grenade:
            delay = round(float(p["fuse"]) * 1000)
            flight["grenadeInfo"].update(minDetonationDelay=delay, maxDetonationDelay=delay,
                                         bounceShortensDetonation=False, warningSound=None)
            flight["bounceSound"] = sounds.get(p.get("snd_bounce"))
            fields["fireSound"] = sounds.get(p.get("snd_throw"))
        if bullet:
            fields.update(fxDecl=None, maxImpactEffectsPerSurface=1)
        if w.kind == "soul":
            fields["fxDecl"] = None
        fields.update(hitscan=False, notHitscanInfo=flight, clientMinSpeed=speed, clientMaxSpeed=speed,
                      maxRange=speed * float(p["fuse"]))
    write(folder, projectile, decl(base, fields))
    if w.kind == "bfg":
        _damage(folder, damage + "_beam", w.other[p["def_damagefreq"].lower()], scripted=True, power=power)
        _damage(folder, damage + "_burst", w.damage, scripted=True, power=power)
        _damage(folder, damage + "_overload", w.other["damage_bfg_overcharge"], scripted=True)
    if w.kind == "grenade":
        _damage(folder, damage + "_inhand", w.other[p["def_splash_damage"].lower() + "_inhand"], scripted=True)
    return {"speed": speed, "pellets": shots, "damage": DAMAGE_SCALE * int(w.damage["damage"]), "projectile": projectile}


def _returns(folder, w, tile):
    """Use the seven RoE catch damage definitions with a fresh 2016 plasma carrier."""
    speed = 1000 * SCALE
    base = "player/coop/loadout/plasma_rifle_mp_base"
    for key, data in w.other.items():
        if not key.endswith("_catch"):
            continue
        name = f"{tile}/{key}"
        damage = f"decls/damage/bullets/{name}"
        projectile = f"decls/projectile/bullets/{name}"
        entity = f"entities/projectile/{name}"
        _damage(folder, damage, data, scripted=True)
        write(folder, entity, decl("projectile_ent/" + base, {"projectileDecl": projectile}))
        write(folder, projectile, decl("projectile/" + base, {
            "hitscan": False, "damageDecl": damage, "splashDamageDecl": None, "altSplashDamageDecl": None,
            "spawnCount": 1, "clientMinSpeed": speed, "clientMaxSpeed": speed,
            "notHitscanInfo": {"entityDef": entity, "speed": speed, "explodeOnImpact": True,
                               "physicsProperties": {"noGravity": True}}}))


def _lamp(folder, w, tile):
    # A moving light pool at the traced contact complements the model's source beam.
    condition = {"num": 1, "item[0]": "FX_NONE"}
    light = {"name": "beam", "type": "FX_LIGHT", "duration": 100, "looping": True,
             "startCondition": condition, "stopCondition": condition,
             "originType": "FX_ORG_TRACK_POS", "rotationType": "FX_ROT_TRACK_AXIS",
             "color": dict(zip("xyzw", [*map(float, w.fields["flashcolor"].split()), 1])),
             "lightParms": {"radius": dict.fromkeys("xyz", float(w.fields["flashradius"]) * SCALE / 2),
                            "intensity": 1, "lightMtr": "lights/biground1"}}
    if w.kind == "grabber":
        light["color"] = dict(x=.1, y=.8, z=1, w=1)
        light["lightParms"]["radius"] = dict.fromkeys("xyz", float(w.fields["light_barrel_upper_radius"]) * SCALE)
    doc = decltext.Node("", children=nodes({"edit": {"editEvents": {"num": 1, "item[0]": light}}}))
    write(folder, "effects/" + tile, decltext.write(doc))
    write(folder, "entities/" + tile + "_lamp", decl("func/fx", {"fxEffect": "effects/" + tile}))


def emit(folder, pkg, w, model, sounds):
    tile = pkg.target["tile"]
    if w.kind in ("grabber", "artifact"):
        # The real action is scripted. Leave the native event inert, including
        # during teardown when input filters can no longer see the player.
        proj = f"decls/projectile/bullets/{tile}"
        _damage(folder, f"decls/damage/bullets/{tile}", {"damage": 0}, scripted=True)
        write(folder, proj, decl("projectile/player/coop/directional_melee", {
            "damageDecl": f"decls/damage/bullets/{tile}", "spawnCount": 1, "maxRange": 1,
            "hitscan": True, "fireSound": None}))
        ballistics = {"speed": 0, "pellets": 0, "damage": 0, "projectile": proj}
    else:
        ballistics = _ballistics(folder, w, tile, model, sounds)
    if w.kind == "artifact":
        path = folder / f"environments/{tile}_helltime.decl"
        path.parent.mkdir(exist_ok=True)
        path.write_text("""{
    type environment
    saturation 0.45
    tint { 1.0, 0.76, 0.58 }
    vignette 0.63
    vignettecolour { 0.24, 0, 0 }
    fringe 0.08
    bloom 1.2
    blend 0.3
}
""",
                        encoding="ascii")
    if w.kind == "grabber":
        _returns(folder, w, tile)
    if w.kind in ("melee", "grabber") and w.fields.get("flashpointlight") == "0":
        _lamp(folder, w, tile)
    ammo = "decls/ammo/ammo/player/" + tile
    donor = _donor(w)
    mag = w.clip or w.maximum or 1
    segment = "RELOADRATE" in w.constants
    # Clip-less weapons draw from the native pool. A cube uses a scripted counter.
    free = w.kind in ("melee", "saw", "soul", "grabber", "artifact")
    start_reserve = min(w.maximum, max(w.pickup, w.clip * 2)) if w.clip else (w.pickup or 1)
    ammo_fields = {"count": start_reserve, "maxCount": w.maximum or 1, "sharedAmmoPoolDecl": None,
                   "stackable": True, "singular": False, "projectileDecl": ballistics["projectile"],
                   "lowAmmoWarningCount": int(w.fields.get("lowammo", 0))}
    write(folder, ammo, decl(f"ammo/player/coop/loadout/{donor}_mp_base", ammo_fields))
    title, info = tile + "_name", tile + "_desc"
    inventory = "decls/weapon/weapon/player/" + tile
    icon = "materials/hud_" + tile
    prop = f"decls/propitem/weapon/coop/{tile}"
    drop = f"entities/coop/pickup/{tile}_drop"
    static = f"entities/coop/pickup/{tile}_one_use"
    spawner = f"entities/snapmaps/pickups/weapons/{tile}"
    inspector = f"decls/{family.MOD_LIST_TYPE}/{tile}"
    mask = family.extended_family_value(tile)
    spread = float(w.fields.get("spread", 0))
    ms = model["fire_ms"]
    edit = {
        "displayName": "#str_" + title, "description": "#str_" + info, "snapWeaponFamily": mask,
        "icon": icon, "quickIcon": icon, "iconDetails": icon, "entityDef": drop,
        "handsModelMD6": model["view"], "thirdPersonMD6": model["world"], "upgradeModel": model["view"],
        "weaponAnimSet": hold_pose(w.kind, ballistics["pellets"], w.fields.get("joint_attach", "")),
        "thirdPersonAttachTag": "right_hand",
        "handsFovScale": 1, "showHideMeshesOnSpawn": False, "subweb_normal": tile,
        "collapsibleBulletJointData": {"numCollapsibleBulletJoints": 0},
        "initialAmmoDecl": ammo, "noAmmoCache": not w.clip, "infiniteAmmo": free, "canStartEmpty": False,
        "validAmmoClips": {"num": 1, "item[0]": {"validAmmoDecl": ammo, "clipSize": mag,
                           "ammoPerReload": int(w.constants.get("RELOADRATE", mag)),
                           "ammoPerShot": 0 if free else int(w.constants.get("REQUIRED", 1))}},
        "usePrimaryFireButton": True, "initialBurstMode": "BURSTMODE_FULLAUTO",
        "hasShootAgainState": bool(w.view.takes("punch_right")) or len(w.view.takes(w.fire)) > 1,
        "shotsPerShootAnim": 1, "shootAnimAliasName": "shoot", "shootDelayAnimAliasName": "",
        "firingInterval": ms, "otherFireModeFiringInterval": ms, "singleTapFire": False,
        "hasLoopingShootState": False, "ignoreFiringInterval": False, "scaleShootAnimToFiringInterval": "CENTER_PROJECTILES" not in w.constants,
        "secondaryFireDecl": None, "zoomMode": "ZOOM_NONE", "additiveOffsetZoomAnim": None,
        "hasIntroBringup": False, "hasIntroAccentBringup": False,
        "hasReloadFromEmpty": bool(w.clip) and not segment, "hasReloadOut": segment,
        "hasReloadOutFromEmpty": segment, "fireBreaksReload": segment,
        "desiredBringupDurationSecs": model["raise_s"], "desiredBringdownDurationSecs": model["lower_s"],
        "desiredReloadDurationSecs": 0,
        "recoilAngles": dict(zip(("pitch", "yaw", "roll"), map(float, w.fields.get("recoilangles", "0 0 0").split()))),
        "spreadParams": {"spread": spread, "spreadBaseCrouch": spread, "spreadBaseZoom": spread,
                         "spreadBaseZoomCrouch": spread, "spreadIncreasedByMovement": 0,
                         "spreadIncreasedByAiming": 0, "spreadAdditionPerShot": 0,
                         "spreadAdditionPerShotMoving": 0, "spreadAdditionMax": 0},
    }
    # The host reapplies meshesToHide every frame, including after the HUD
    # callback. Leave animated visibility to the equipped weapon script.
    edit["showHideMeshInfo"] = {"meshesToHide": {"num": 0}, "meshesToShow": {"num": 0}}
    # Suppress the inherited assault rifle kick on weapons without recoil.
    kick = abs(float(w.fields.get("recoilangles", "0").split()[0]))
    edit["weaponFeedBack"] = {"useNewKickSystem": True, "kickPitch": {
        "kick": kick, "maxKick": kick, "recoveryMS": int(w.fields.get("recoiltime", 0))},
        **{axis: {"kick": 0, "maxKick": 0} for axis in ("kickRoll", "kickYaw", "kickFov")}}
    if w.kind in ("melee", "saw", "soul", "grenade", "grabber", "artifact"):
        edit.update(weaponFX=None, thirdPersonWeaponFX=None)
    elif donor != "heavy_assault_rifle":
        edit.update(_presentation(donor))
    if w.kind == "rotary":
        speed = 60 * w.fps / w.constants["FIRE_SKIPFRAMES"]
        edit["animatedSpinnyThing"] = {"additiveAnim": "spin", "minDegsPerSecond": 0,
                                       "maxDegsPerSecond": speed,
                                       "degsPerSecondDecay": speed / w.constants["BARREL_DECCEL_TIME"]}
    write(folder, inventory, decl(RIFLE, edit))
    grants = {"inventoryDecl": inventory}
    if w.pickup:
        add = {"num": 1, "item[0]": {"decl": ammo, "count": w.pickup, "forceCount": True}}
        grants.update(additionalInventoryDecl=add, alternateInventoryDecl=add)
    write(folder, prop, decl("weapon/coop/base", grants))
    write(folder, static, pickup.pickup_entitydef_decl(model["pickup"], prop))
    write(folder, drop, pickup.pickup_entitydef_decl(model["pickup"], prop, dropped=True))
    label = "#str_" + title
    write(folder, spawner, pickup.spawner_entitydef_decl(label, static, drop, prop, model["pickup"]))
    write(folder, inspector, family.weapon_family_inspector_decl(mask))
    template = f"editor/templates/weapons/{tile}"
    portrait = f"materials/portrait_{tile}"
    write(folder, template, pickup.toybox_weapon_decl(spawner, label, "#str_" + info, portrait, model["pickup"],
                                                     placeable=True, weapon_mod_inspector=inspector))
    row = {"entity": spawner, "title": title, "description": info, "template": template + ".decl", "icon": portrait}
    return row, {**ballistics, "clip": w.clip, "capacity": w.maximum, "pickup_ammo": w.pickup,
                 "spread": spread, "family": mask, "kind": w.kind}
