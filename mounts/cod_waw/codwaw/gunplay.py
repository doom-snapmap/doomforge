"""Translate T4 automatic-fire timing and independent view and model kick data."""
from math import isfinite



def kick_recipe(weapon):
    """Source velocities are degrees/s. Gun and view recover under different rules."""
    def number(key):
        value = weapon.number(key)
        if not isfinite(value):
            raise ValueError(f"{weapon.name}: non-finite {key}")
        return value

    result = {"max_pitch": number("gunMaxPitch"), "max_yaw": number("gunMaxYaw"), "interval": number("fireTime")}
    for pose in ("hip", "ads"):
        values = {}
        for field, name in (("GunKickPitchMin", "gp0"), ("GunKickPitchMax", "gp1"),
                            ("GunKickYawMin", "gy0"), ("GunKickYawMax", "gy1"),
                            ("ViewKickPitchMin", "vp0"), ("ViewKickPitchMax", "vp1"),
                            ("ViewKickYawMin", "vy0"), ("ViewKickYawMax", "vy1"),
                            ("ViewKickCenterSpeed", "center"), ("GunKickAccel", "accel"),
                            ("GunKickSpeedMax", "max_speed"), ("GunKickSpeedDecay", "decay"),
                            ("GunKickStaticDecay", "drag"), ("GunKickReducedKickBullets", "reduced_bullets"),
                            ("GunKickReducedKickPercent", "reduced_percent")):
            values[name] = number(pose + field)
        result[pose] = values
    return result


def kick_lua(weapon):
    def render(values):
        return "{" + ",".join(f"{k}={render(v) if isinstance(v, dict) else format(v, '.12g')}"
                              for k, v in values.items()) + "}"
    return render(kick_recipe(weapon))


def uses_looping_cycle(weapon):
    """True for rapid full-auto weapons that use a continuous tiled shootstate loop."""
    return weapon.fields.get("fireType") == "Full Auto" and weapon.number("fireTime") < 0.25


def is_bolt_action(weapon):
    """True when the source weapon cycles a bolt/pump rechamber clip after each shot."""
    return weapon.fields.get("boltAction") == "1" and bool(weapon.fields.get("rechamberAnim"))


def total_fire_interval_ms(weapon):
    """Total per-shot cycle interval in milliseconds (fireTime + bolt/pump rechamberTime)."""
    interval = weapon.milliseconds("fireTime")
    if is_bolt_action(weapon) and weapon.fields.get("rechamberTime"):
        interval += weapon.milliseconds("rechamberTime")
    return interval


def weapon_fields(weapon):
    """Return native edit fields shared by the base and zoom weapon variants."""
    ftype = weapon.fields.get("fireType", "Full Auto")
    if ftype not in ("Full Auto", "Single Shot"):
        raise ValueError(f"{weapon.name}: unsupported fireType {ftype!r}")
    interval = total_fire_interval_ms(weapon)
    if interval <= 0:
        raise ValueError(f"{weapon.name}: fire interval must be positive")
    # The local presentation samples each source range per shot. Silence both
    # native envelopes so their constant impulses cannot double the response.
    silent = {"useNewKickSystem": True, **{k: {"kick": 0, "maxKick": 0}
              for k in ("kickYaw", "kickPitch", "kickRoll", "kickFov")}}
    base = {
        "usePrimaryFireButton": True,
        "hasShootAgainState": False,
        "shotsPerShootAnim": 1,
        "shootAnimAliasName": "shoot",
        "shootDelayAnimAliasName": "",
        "firingInterval": interval,
        "otherFireModeFiringInterval": interval,
        "recoilAngles": {"pitch": 0, "yaw": 0, "roll": 0},
        "hasWeaponFeedBackADS": True,
        "weaponFeedBack": silent,
        "weaponFeedBackADS": silent,
    }
    if uses_looping_cycle(weapon):
        clip = max(1, weapon.integer("clipSize"))
        return {
            **base,
            "initialBurstMode": "BURSTMODE_FULLAUTO",
            "singleTapFire": False,
            "singleTapFireADS": False,
            "hasLoopingShootState": True,
            "shotsPerLoopingShootAnim": clip,
            "ignoreFiringInterval": True,
            "scaleShootAnimToFiringInterval": False,
        }
    single_tap = ftype == "Single Shot"
    return {
        **base,
        # Never emit BURSTMODE_NONE (-1): idWeapon::NeedsShootDelay (VK 0xf23e30) indexes
        # burstInfo[burstMode] without guarding -1, dereferencing weaponDecl + 0x540 (crash).
        # Semi-auto trigger release is enforced natively by singleTapFire / singleTapFireADS.
        "initialBurstMode": "BURSTMODE_FULLAUTO",
        "singleTapFire": single_tap,
        "singleTapFireADS": single_tap,
        "allowShotQueueing": single_tap,
        "hasLoopingShootState": False,
        "ignoreFiringInterval": False,
        "scaleShootAnimToFiringInterval": True,
    }
