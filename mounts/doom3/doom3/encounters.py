"""Translate expansion script actions that the retail attack names do not cover.

The MD5 commands supply the cue, side and damage name. AI scripts supply rates
and distances. Standalone arena adaptations (cycles in place of map triggers,
attack ordering and pursuit distances) are choices, not retail constants.
"""
from .md5 import SCALE


def projectile_names(fields):
    if "def_guided" in fields and "def_nonguided" in fields:
        return [fields["def_guided"].lower()]
    return sorted({v.lower() for k, v in fields.items() if k.startswith("def_projectile") and v})


def combat(spec, model, clips, fps, fields, constants, shots, melee, radius, helper, speeds, gravities=()):
    attacks = spec["attacks"]
    spec["expansion"] = True
    c = constants
    if fields.get("skin_xray"):
        spec["spawn"] = "@RAW:d3.xray"

    def row(kind, name, maximum, cooldown, *, minimum=0, frames=None, **options):
        rate = fps[name]
        length = clips[name][1]
        hits = frames or [1]
        if not all(1 <= n <= length for n in hits):
            raise ValueError(f"Hit outside {name} ({length} frames): {hits}")
        return dict(kind=kind, animation="hands_combat/" + name, fps=rate, frames=hits,
                    duration=round(max(length/rate, (hits[-1]-1)/rate + .18), 4),
                    min_range=minimum, range=maximum, cooldown=cooldown, **options)

    def cue(name, command):
        return [f for f, op, arg in model.anims[name].commands if arg == command or op == command]

    def volley(name, cooldown, minimum=100, maximum=1400, **opts):
        cmds = [(f, arg.lower()) for f, op, arg in model.anims[name].commands if op == "launch_missile"]
        if not cmds:
            raise ValueError(f"No missile commands on {name}")
        extra = dict(opts)
        if gravities and gravities[0] > 0 and speeds and speeds[0] > 0:
            extra.setdefault("speed", speeds[0])
            extra.setdefault("gravity", gravities[0])
        return row("projectile", name, maximum, cooldown, minimum=minimum, reach=maximum+200,
                   frames=[f for f, _ in cmds], tags=["d3_" + joint for _, joint in cmds],
                   decl=shots[0], **extra)

    def contact(name, reach, cooldown, **opts):
        commands = [(f, arg.lower()) for f, op, arg in model.anims[name].commands if op == "melee"]
        damage, amount = melee(commands[0][1])
        return row("melee", name, reach, cooldown, frames=[f for f, _ in commands],
                   damage=damage, amount=amount, reach=reach+24, **opts)

    def rush(kind, name, damage, speed, minimum, maximum, cooldown, hit, reach, **opts):
        decl, amount = melee(damage)
        action = row(kind, name, maximum, cooldown, damage=decl, amount=amount, reach=reach,
                     minimum=minimum, frames=[hit], **opts)
        action["speed"] = speed*SCALE
        return action

    if "VULGAR_LEAP_SPEED" in c or "TRITE_LEAP_SPEED" in c:
        prefix = "VULGAR" if "VULGAR_LEAP_SPEED" in c else "TRITE"
        leap = next(a for a in attacks if a["kind"] == "leap")
        attacks.remove(leap)
        attacks.insert(0, leap)
        leap.update(speed=c[prefix+"_LEAP_SPEED"]*SCALE, height=c[prefix+"_LEAP_MAXHEIGHT"]*SCALE,
                    min_range=c[prefix+"_LEAP_RANGE_MIN"]*SCALE, range=c[prefix+"_LEAP_RANGE_MAX"]*SCALE,
                    cooldown=c[prefix+"_LEAP_RATE"], frame=clips["jump_start"][1])
        spec["standoff"] = 48
    if "LOSTSOUL_CHARGE_SPEED" in c and "charge1" in clips:
        spec.update(orbit=44, fly_offset=24, flame="forgotten_one_fire")
        for name in ("charge1", "charge2"):
            attacks.insert(0, rush("dive", name, "melee_lostsoul_charge", c["LOSTSOUL_CHARGE_SPEED"],
                                   c["LOSTSOUL_CHARGE_RANGE_MIN"]*SCALE, c["LOSTSOUL_CHARGE_RANGE_MAX"]*SCALE,
                                   c["LOSTSOUL_ATTACK_RATE"], clips[name][1]-1, 120))
    if "def_guided" in fields and "def_nonguided" in fields:
        attacks[:] = [row("projectile", "fire", 1400, 2, tag="muzzle", decl=shots[0], reach=1600)]
    if "HELLTIME_DODGE_RATE" in c:
        delay = c["HELLTIME_ATTACK_RATE"]
        spec.update(standoff=180, blink_delay=c["HELLTIME_DODGE_RATE"],
                    evade=("evade_left" in clips and "evade_right" in clips),
                    teleport=("helltime_teleport" in clips and "helltime_teleport_end" in clips))
        attacks[:] = [
            contact("helltime_attack", 145, delay), contact("melee1", 150, delay),
            contact("melee2", 150, delay),
            volley("attack1", delay), volley("attack2", delay),
            volley("attack3", delay*3), volley("helltime_rangeattack1", delay),
            volley("helltime_rangeattack2", delay),
        ]
    elif "HUNTER_BERSERK_DURATION" in c:
        spec.update(cycle=dict(active=c["HUNTER_BERSERK_DURATION"], rest=c["HUNTER_NORMAL_DURATION"],
                               enter="berzerk_summon", leave="berzerk_2_norm"))
        active = "@RAW:d3.powered"
        charge_damage = "melee_hunter_berserk_chargeattack"
        attacks[:] = [
            contact("berzerk_hit2", 165, .5, when=active),
            rush("charge", "berzerk_charge", charge_damage, c["HUNTER_CHARGE_SPEED"],
                 150, 500, 2, 19, 175, when=active),
            rush("leap", "berzerk_leap_start", charge_damage, c["BERSERK_LEAP_SPEED"],
                 c["BERSERK_LEAP_RANGE_MIN"]*SCALE, 1200, c["BERSERK_LEAP_RATE"], 25, 180,
                 height=72, when=active),
            contact("melee1", 160, .5),
            volley("ranged1", c["BERSERK_RANGE_ATTACK_RATE"], when="@RAW:d3.exposed"),
        ]
        spec["standoff"] = 90
    elif "INVUL_ATTACK_RATE_INVUL" in c:
        # No map pylons. A full survival interval alternates with a complete
        # vulnerable attack sequence and shutdown, even after target switches.
        spec["cycle"] = dict(active=c["SURVIVAL_MODE_TIME"], rest=3*c["INVUL_ATTACK_RATE_NORMAL"],
                             enter="invuln_summon", leave="invuln_shutdown", electric=True)
        spec["shield"] = dict(half_angle=180, scale=.1, when="@RAW:d3.powered")
        active = "@RAW:d3.powered"
        attacks[:] = [
            row("shockwave", "invuln_shockwave1", 340, c["INVUL_ATTACK_RATE_INVUL"],
                frames=cue("invuln_shockwave1", "trigger_fx"),
                damage=radius("hunter_invulnerability_pound_attack", 340), when=active),
            contact("invuln_melee1", 146, .8, when=active),
            volley("electricwall_attack1", c["INVUL_ATTACK_RATE_INVUL"], when=active),
            contact("invuln_melee_attack1", 146, .8, when=active),
            contact("melee_attack1", 146, .8),
            volley("missile_low", c["INVUL_ATTACK_RATE_INVUL"], when=active),
            volley("missile_high", c["INVUL_ATTACK_RATE_INVUL"], when=active),
            volley("range_attack3", c["INVUL_ATTACK_RATE_NORMAL"]),
            volley("range_attack1", c["INVUL_ATTACK_RATE_NORMAL"]),
            volley("range_attack2", c["INVUL_ATTACK_RATE_NORMAL"]),
        ]
    elif "MALEDICT_FLAME_WALL_NUM" in c:
        if not helper:
            raise ValueError("This aerial boss needs its summoned actor in the pack")
        spec.update(fly_offset=112, orbit=110, standoff=340, clearance=24, phases=[dict(below=.5)])
        delay = c["MALEDICT_ATTACK_RATE"]
        burn = radius("damage_maledictfirewall", c["MALEDICT_FLAME_WALL_SEPERATION"]*SCALE)
        attacks[:] = [
            row("custom", "perch", 1500, 16, phase=2, reach=1700,
                frames=[cue("perch", "asteroid_attack")[0] + i*12 for i in range(8)],
                execute=f'@RAW:d3.meteors("{shots[1]}")'),
            volley("attack_a", delay, 0, phase=1),
            row("summon", "forgotten", 1300, 16, minimum=180, decl=helper, tag="summon",
                frames=cue("forgotten", "forgotten_spawn"), when="@RAW:d3.can_summon"),
            row("dive", "charge", 520, delay, damage=burn, amount=13, reach=175,
                speed=640, frames=cue("charge", "flame_wall")),
            row("custom", "swoop_horiz", 1250, 6, frames=cue("swoop_horiz", "flame_wall"),
                execute=f'@RAW:d3.fire_line("{burn}", {c["MALEDICT_FLAME_WALL_NUM"]:g}, '
                        f'{c["MALEDICT_FLAME_WALL_SEPERATION"]*SCALE:g}, "maledict_fire")'),
            row("custom", "swoop_vert", 1250, 6, frames=cue("swoop_vert", "flame_wall"),
                execute=f'@RAW:d3.fire_line("{burn}", {c["MALEDICT_FLAME_WALL_NUM"]:g}, '
                        f'{c["MALEDICT_FLAME_WALL_SEPERATION"]*SCALE:g}, "maledict_fire")'),
            volley("attack_a1", delay, 0, phase=2),
        ]
    elif "GUARDIAN2_NUM_PROJECTILES" in c or "GUARDIAN_NUM_PROJECTILES" in c:
        prefix = "GUARDIAN2_" if "GUARDIAN2_NUM_PROJECTILES" in c else "GUARDIAN_"
        pound = radius(fields["def_poundgrounddamage"].lower(), 180)
        delay = c[prefix+"RANGE_ATTACK_DELAY"]
        maximum = c[prefix+"RANGE_ATTACK_RANGE"]*SCALE
        count = int(c[prefix+"NUM_PROJECTILES"])
        attacks[:] = [a for a in attacks if a["kind"] == "summon"]
        for i, side in enumerate(("right", "left"), 1):
            name = "range_attack" + str(i)
            attacks.append(row("custom", name, maximum, delay, frames=cue(name, "pound_attack_"+side),
                               execute=f'@RAW:d3.pound("{pound}", "{shots[0]}", "d3_{side[0]}hand", {count})'))
            attacks.append(rush("charge", "run_attack_"+side, fields.get("def_charge", "damage_guardianCharge").lower(),
                                520, c[prefix+"CHARGE_ATTACK_RANGE"]*SCALE, max(1600, maximum), 2,
                                min(19, clips["run_attack_"+side][1]), 240))
        if "GUARDIAN2_ARTILLERY_PROJECTILES" in c:
            start, = cue("spawn_seeker", "artillery_strike")
            step = fps["spawn_seeker"] // 4
            attacks.append(row("custom", "spawn_seeker", maximum, delay,
                               execute=f'@RAW:d3.artillery("{shots[0]}", {speeds[0]:g})',
                               frames=[start + i*step for i in range(int(c["GUARDIAN2_ARTILLERY_PROJECTILES"]))]))
        for name in ("melee_attack", "walk_attack_left", "walk_attack_right"):
            attacks.append(contact(name, float(fields["melee_range"])*SCALE, .8))
        spec["standoff"] = 155
    elif shots and "range_attack1" in clips:
        for i, attack in enumerate(attacks):
            if attack["kind"] != "projectile":
                continue
            name = attack["animation"].split("/")[-1]
            if cue(name, "launch_missile"):
                attacks[i] = volley(name, c.get("VULGAR_ATTACK_RATE", attack["cooldown"]),
                                    attack["min_range"], attack["range"])
    if not attacks:
        raise ValueError("No attack bindings for " + fields["model"])
