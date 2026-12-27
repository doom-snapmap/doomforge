"""A demon's decls, one builder per kind.

Every builder reads the Eternal decl(s) it converts from the demon's inventory,
writes the 2016 form, records each value in the conversion table, and lets the
key gate (``core.validate`` / ``core.check_keys``) remove anything build
13954591 does not write.  Names: every decl this mod carries is referenced as
``mods/{{salt}}/<name>``; the only stock names used are engine-generic bases
(listed in the report).
"""

from __future__ import annotations

from mounts.doom_eternal.eternal.rules.chassis.core import KEEP, LEN, LENGTH_RULE, MS2S, PREFIX, SOUND_EVENT_PREFIXES, TOKEN, Ctx, OutDecl, block, drop_rule, fix_lists, kv, length, ms_to_s, q, transform
from mounts.sdk.core.decl.decltext import Node, fmt, num, unquote
from mounts.doom_eternal.eternal.rules.model.rocket import MD6DEF as ROCKET_MD6

# ------------------------------------------------------------------ the plan
# The closure walk fills one list per builder.
PLAN_KEYS = ("damage", "projectiles", "projectile_ents", "ammo", "weapons", "fx_ents", "fx", "ribbons", "impacts",
             "targeting_extra")


def load_plan(recipe: dict, src=None, names=None) -> tuple[dict, dict | None]:
    """(plan, why): the recipe's ``decl_plan`` when it writes one (every key of :data:`PLAN_KEYS`, each a list of
    Eternal decl names; why None), else the plan read from the demon's closure (``chassis.plan.derive``: ``src`` its
    EternalDecls, ``names`` its chassis names; why: each decl's naming decl and key)."""
    plan = recipe.get("decl_plan")
    if plan is None and src is not None and names is not None:
        from mounts.doom_eternal.eternal.rules.chassis import plan as derived

        types = {t for (t, _n) in src.rows}
        walked, why = derived.derive(
            types, lambda t: [n for (tt, n) in src.rows if tt == t],
            lambda t, n: src.tree(t, n) if n and src.has(t, n) else None, names.eternal_entity, names.targeting,
            lambda t, n: src.text(t, n) if n and src.has(t, n) else None)
        return walked, {f"{t} {n}": v for (t, n), v in why.items()}
    if not isinstance(plan, dict) or any(not isinstance(plan.get(k), list) for k in PLAN_KEYS):
        raise ValueError(f"demon {recipe.get('demon')!r}: the emit recipe's decl_plan must list "
                         + ", ".join(PLAN_KEYS) + " (or be left out: the plan is then read from the closure)")
    return {k: list(plan[k]) for k in PLAN_KEYS}, None

# The names the converted decls take (the Eternal name where it is free of a 2016 meaning, the recipe's names for
# the entity and Toybox chain) and the animation layer's names (written with the same token) are the demon's:
# ``ctx.names`` (doomforge.eternal.rules.chassis.names), read from its Eternal entityDef and behaviour.

# 2016 engine-generic names the decls inherit or point at (no demon content).
STOCK = {
    ("entityDef", "ai/default"): "idAI2 chassis defaults (the recipe's chassis base)",
    ("entityDef", "func/fx"): "idEntityFx effect-emitter base",
    ("entityDef", "weapons/weaponent"): "the generic AI weapon entity 2016's AI weapons use",
    ("entityDef", "ai/misc/nodraw_dynamic"): "invisible dynamic entity (Eternal: func/dynamic)",
    ("aiBehavior", "behaviors/zion/default"): "generic demon behaviour defaults",
    ("aiThreatManagement", "threat/default"): "generic pain-threshold defaults",
    ("entityDamage", "zion/ai/default"): "generic AI damage groups and 2016 headshot scalars",
    ("aiPositioningParms", "default"): "generic positioning defaults",
    ("targeting", "default/ai"): "generic AI targeting points",
    ("targeting", "default"): "generic targeting base (Eternal's projectiles/grenade inherits the same name)",
}


def plan(ctx: Ctx) -> None:
    if getattr(ctx, "recipe", {}).get("entity", {}).get("shield_component"):
        from . import shield

        shield.plan_damage(ctx)
    for n in ctx.plan["damage"]:
        ctx.carry("damage", n)
    for n in ctx.plan["projectiles"]:
        ctx.carry("projectile", n)
    for n in ctx.plan["projectile_ents"] + ctx.plan["fx_ents"]:
        ctx.carry("entitydef", n)
    for n in ctx.plan["ammo"]:
        ctx.carry("ammo", n)
    for n in ctx.plan["weapons"]:
        ctx.carry("weapon", n)
    for n in ctx.plan["fx"]:
        ctx.carry("fx", n)
    for n in ctx.plan["ribbons"]:
        ctx.carry("ribbon2", n)
    for n in ctx.plan["impacts"]:
        ctx.carry("impacteffect", n)
    N = ctx.names
    ctx.carry("entitydef", N.eternal_entity, N.entity)
    ctx.carry("aibehavior", N.behavior, N.host_behavior)
    ctx.carry("aidamagestategraph", N.damage_state_graph, N.threat)
    ctx.carry("entitydamage", N.entity_damage, N.entity_damage)
    ctx.carry("aimovementgraph", N.movement, N.movement)
    for t, name in (("aicomponent_waveblast", N.waveblast), ("aicomponent_lasertargeter", N.lasers),
                    ("aipositioningparms", N.positioning), ("targeting", N.targeting), ("explosion", N.explosion)):
        if name and (t, name) != ("targeting", "default"):
            ctx.carry(t, name)
    for n in ctx.plan["targeting_extra"]:
        ctx.carry("targeting", n)


# ------------------------------------------------------------------ references
CARRIED_TYPES = ("damage", "projectile", "entitydef", "ammo", "weapon", "fx", "particle", "ribbon2",
                 "impacteffect", "explosion", "aicomponent_waveblast", "aicomponent_lasertargeter",
                 "aipositioningparms", "targeting", "aibehavior", "entitydamage", "aimovementgraph", "actormodifier")


def resolver(ctx: Ctx):
    def resolve(text: str, path: str) -> str | None:
        if text.casefold().startswith(SOUND_EVENT_PREFIXES):
            return ctx.sound(text)
        hit = ctx.carried_ref(CARRIED_TYPES, text)
        if hit:
            return hit
        if text.startswith("animweb/" + ctx.names.animweb):
            return PREFIX + text[len("animweb/"):]
        if text == "md6def/" + ctx.names.md6:
            return PREFIX + ctx.names.md6
        return None
    return resolve


def _src(t: str, n: str) -> str:
    return f"{t}/{n}"


def overridden_parent_references(ctx: Ctx) -> None:
    """Explain missing references on an inherited template only if every directly used child overrides the key."""
    from mounts.sdk.core.ledger import untracked
    from mounts.doom_eternal.eternal.rules.chassis.plan import field_paths

    with untracked():
        for kind, names in (("weapon", ctx.plan["weapons"]), ("projectile", ctx.plan["projectiles"]),
                            ("impacteffect", ctx.plan["impacts"])):
            why = ctx.plan_why or {}
            if kind != "impacteffect" and not why:
                continue
            chains = []
            for name in names:
                if why.get(f"{kind} {name}", "").endswith(" inherit"):
                    continue
                chain = {}
                while name and name not in chain and ctx.src.has(kind, name):
                    tree = ctx.src.tree(kind, name)
                    chain[name] = tree
                    name = unquote(tree.scalar("inherit") or "")
                chains.append(chain)
            def overridden(name, path):
                readers = [chain for chain in chains if name in chain]
                return readers and all(next((owner for owner, tree in chain.items() if tree.find(*path)), None) != name
                                       for chain in readers)

            reason = "every directly used child overrides this inherited template reference"
            if kind == "impacteffect":
                # Impact tables inline the parent, so an overridden parent field has no output row of its own.
                for name, tree in {n: t for chain in chains for n, t in chain.items() if n not in names}.items():
                    for path, node in field_paths(tree):
                        if not node.is_block and overridden(name, path):
                            ctx.drop(name, "projectileImpactEffect", ".".join(path), None, f"{kind}/{name}", reason)
                continue
            for drop in ctx.dropped:
                if drop["type"] != kind or drop["reason"] != "names Eternal content this mod does not carry":
                    continue
                name = drop["decl"]
                if not why.get(f"{kind} {name}", "").endswith(" inherit"):
                    continue
                if overridden(name, drop["key"].split(".")):
                    drop["reason"] = reason


def _inherit(ctx: Ctx, root: Node, eternal_type: str, out_name: str, t16: str, src: str) -> None:
    """An ``inherit`` naming a carried decl is renamed; any other is removed
    (the builder states what replaces it)."""

    node = root.get("inherit")
    if node is None:
        return
    parent = unquote(node.value)
    if parent.startswith(PREFIX):
        return
    hit = ctx.carried_ref((eternal_type,), parent)
    if hit:
        node.value = q(hit)
        ctx.row(out_name, t16, "inherit", node.value, src, "inherit", q(parent), "reference renamed")
    else:
        root.children.remove(node)
        ctx.drop(out_name, t16, "inherit", q(parent), src, "parent is Eternal content this mod does not carry")


# ------------------------------------------------------------------ damage
# A damage decl's lengths go by their reflected unit (idDamageParms' "{{ units = m }}": radius, radiusInner,
# volumeHeight, expansionSpeed, the falloff distances, traceExpansionRadius, the screen effects' radius; R-ST1). These
# rules name what the reflection does not: the pushback distances (no unit given; they move the player) and the knock
# impulses ("kg * m / s", carried as lengths: 2016's knockBack is units of push).
DAMAGE_RULES = [
    ("edit.damageParms.playerPushbackDistM*", LEN),
    ("edit.damageParms.knockBack", LEN), ("edit.damageParms.knockUp", LEN),
    ("edit.damageParms.ragdollImpulseMag", drop_rule(
        "Eternal impulse unit differs (0.0086 to 8.6 against 2016's 1 to 8000); 2016 default kept")),
    ("edit.damageParms.damageIcon", drop_rule("Eternal HUD icon texture; not carried")),
    ("edit.damageParms.damageSoundWhenLocalPlayerIsHit_Armor", drop_rule(
        "2016's damage feedback does not choose a separate local hit sound for armour")),
    ("edit.damageParms.drainCrucibleMeter", drop_rule("2016 has no player Crucible charge meter to drain")),
    ("edit.damageParms.damageDirAttackerToTarget", drop_rule(
        "2016 chooses its damage direction from the hit and has no attacker-to-target override")),
    ("edit.damageParms.declGoreBehavior", drop_rule("Eternal gore behaviour decl; gore is lane T6")),
    ("edit.pvpPlayerDamageScale*", drop_rule("multiplayer only")),
]


def _speed_modifier(ctx: Ctx, parms: Node) -> None:
    """Carry a timed on-hit speed change. The host uses the same millisecond clock."""
    name = unquote(parms.scalar("actorModifier") or "")
    if not name or ("actorModifier", name) in ctx.out or not ctx.src.has("actormodifier", name):
        return
    tree = ctx.src.tree("actormodifier", name)
    edit = tree.get("edit")
    if not edit or edit.scalar("trigger", "type") != '"TRIGGER_TYPE_ALWAYS_ON"':
        return
    actions = edit.get("actions")
    if not actions or actions.scalar("num") != "1":
        return
    action = actions.get("item[0]")
    if not action or action.scalar("attrib") != '"SPEED_MODIFICATION"' or action.scalar("value") is None:
        return
    if action.scalar("type") not in (None, '"ACTION_MODIFY_VALUE"') or edit.scalar("removeAfter") is None:
        return
    # The installed slowed_onhit writes the type explicitly. Eternal omits it.
    src = _src("actormodifier", name)
    from mounts.doom_eternal.eternal.rules.chassis.core import source_fields

    origins = source_fields(tree, src)
    if action.scalar("type") is None:
        action.children.insert(0, kv("type", q("ACTION_MODIFY_VALUE")))
    result = transform(ctx, tree, "actorModifier", name, src, [], origins=origins)
    for path in ("actions.item[0].attrib", "actions.item[0].type", "actions.item[0].value",
                 "trigger.type", "removeAfter", "removeOnDeath"):
        parts = path.split(".")
        if result.scalar("edit", *parts) != edit.scalar(*parts):
            raise ValueError(f"{src} lost {path} in the host modifier")
    ctx.carry("actormodifier", name)
    ctx.add(OutDecl("actorModifier", name, result, [src]))


def build_damage(ctx: Ctx) -> None:
    resolve = resolver(ctx)
    for name in ctx.plan["damage"]:
        src = _src("damage", name)
        tree = ctx.src.tree("damage", name)
        edit = tree.get("edit")
        # Eternal keeps min/max damage beside damageParms as {defaultValue}; 2016 inside damageParms
        if edit is not None:
            parms = edit.ensure("damageParms")
            _speed_modifier(ctx, parms)
            for key in ("minDamage", "maxDamage"):
                b = edit.get(key)
                if b is not None and b.is_block and b.scalar("defaultValue") is not None:
                    edit.children.remove(b)
                    parms.children.append(Node(key, b.scalar("defaultValue")))
            if name in ("damage/ai/melee_base", "damage/ai/melee_aoe_base", "damage/ai/range_single_base",
                        "damage/ai/range_splash_base") or "inherit" not in [c.key for c in tree.children]:
                if parms.get("playerDamageScale") is None:
                    parms.children.append(Node("playerDamageScale", "1"))
        root = transform(ctx, tree, "damage", name, src, DAMAGE_RULES, resolve, units="damage")
        if name in ctx.recipe.get("inventory_modifiers", ()):
            # Direct damage applies the modifier without the inventory entry
            # removed at expiry. The script grants it on applied damage.
            out_parms = root.find("edit", "damageParms")
            item = out_parms.get("actorModifier") if out_parms else None
            effect = unquote(tree.scalar("edit", "damageParms", "actorModifier") or "")
            if not item or ("actorModifier", effect) not in ctx.out:
                raise ValueError(f"{src} needs a carried timed speed modifier")
            out_parms.children.remove(item)
            for row in ctx.table:
                if row["decl"] == name and row["key"] == "edit.damageParms.actorModifier":
                    row["rule"] = "grant the on-hit item on applied damage so inventory owns expiry"
        if name in ctx.recipe.get("non_inventory_damage", ()):
            # An animated prop thrown through the SDK has no weapon ammo clip.
            root.ensure("edit").ensure("damageParms").set("nonInventoryDamage", "true")
            ctx.note("damage", name, "launched independently of the weapon inventory")
        _inherit(ctx, root, "damage", name, "damage", src)
        for row in ctx.table:
            if row["decl"] == name and row["key"].endswith("playerDamageScale") and row["eternal_value"] == "1":
                row["rule"] = "2016 form: Eternal's numbers are what the player takes; 2016's own AI decls write 4x with 0.25"
                row["eternal_value"] = None
                row["eternal_key"] = ""
        ctx.add(OutDecl("damage", name, root, [src]))


# ------------------------------------------------------------------ projectiles
def _ai_event(ctx: Ctx, value: str) -> str | None:
    if not ctx.src.has("aievent", value):
        return None
    if ("aiEvent", value) not in ctx.out:
        src = "aievent/" + value
        root = transform(ctx, ctx.src.tree("aievent", value), "aiEvent", value, src, [("edit.radius", LEN)])
        ctx.add(OutDecl("aiEvent", value, root, [src]))
    return PREFIX + value


def _loop_cadence(ctx: Ctx, projectile: str) -> tuple[str, str] | None:
    from mounts.sdk.core.decl.inherit import resolved
    from mounts.sdk.core.ledger import untracked

    def tree(t, n):
        return ctx.src.tree(t, n) if n and ctx.src.has(t, n) else None

    # Finding the gun that fires this round is not a conversion of every gun examined.
    matches = []
    with untracked():
        for name in ctx.plan["weapons"]:
            weapon = resolved(tree, "weapon", name)
            ammo = unquote(weapon.scalar("edit", "initialAmmoDecl") or "")
            cartridge = resolved(tree, "ammo", ammo)
            if cartridge and unquote(cartridge.scalar("edit", "projectileDecl") or "") == projectile:
                matches.append((name, weapon.scalar("edit", "firingInterval")))
    values = {ms for _, ms in matches}
    return matches[0] if len(values) == 1 and None not in values else None


def build_projectiles(ctx: Ctx) -> None:
    resolve = resolver(ctx)
    for name in ctx.plan["projectiles"]:
        src = _src("projectile", name)
        tree = ctx.src.tree("projectile", name)
        edit = tree.get("edit")
        sound_keys = {"fireSoundStart": "fireSound", "fireSoundLoopStart": "loopingFireSound", "fireSoundStop": "stopFireSound"}
        cadence = _loop_cadence(ctx, name) if edit is not None and edit.get("fireSoundLoopStart") is not None else None
        renamed = {}
        # Some DLC projectiles wrap an otherwise ordinary scalar override
        # in a defaultValue block. A block fails the host's scalar key check
        # and silently leaves the projectile flying at its parent's speed.
        speed = edit.find("notHitscanInfo", "speed") if edit else None
        if speed is not None and speed.is_block and [n.key for n in speed.children] == ["defaultValue"]:
            value = speed.scalar("defaultValue")
            if num(value) is None:
                raise ValueError(f"{src}: expected a numeric projectile speed")
            speed.value, speed.children = value, None
            renamed["edit.notHitscanInfo.speed"] = "edit.notHitscanInfo.speed.defaultValue"
        for old, new in sound_keys.items():
            node = edit.get(old) if edit is not None else None
            if node is not None:
                node.key = new
                renamed["edit." + new] = "edit." + old
        ribbon_list = edit.find("tracerInfo", "ribbon2Decls") if edit is not None else None
        if ribbon_list is not None:
            ribbon_list.key = "ribbonDecls"
        rules = [
            ("edit.tracerInfo.tracerMtr", ("ref", lambda v, _: ctx.effects.ribbon(v)
                                           if ctx.src.has("material2", v) else None)),
            ("edit.thirdPersonMD6", drop_rule("the Eternal rocket model is not carried (the entityDef draws it)")),
            ("edit.explosionTailSounds", drop_rule("Eternal-only explosion tail table")),
            ("edit.notHitscanInfo.physicsProperties.massProperties*", drop_rule("no 2016 key")),
            ("edit.notHitscanInfo.physicsProperties.motionProperties*", drop_rule("no 2016 key")),
            ("edit.notHitscanInfo.launchMuzzleHoldFrames", drop_rule("2016 launches immediately; the projectile has no muzzle hold")),
            ("edit.notHitscanInfo.removeAtMaxRange", drop_rule("2016 uses the projectile's maxRange for its flight limit")),
            ("edit.notHitscanInfo.clientStuckTimeoutMS", drop_rule("2016 owns projectile replication and has no stuck-client timeout")),
        ]
        for key in ("aiEventDecl", "playerAIEventDecl", "notHitscanInfo.bounceAIEventDecl"):
            rules.append(("edit." + key, ("ref", lambda v, _: _ai_event(ctx, v))))
        # every length the projectile writes by its reflected unit (speed, whizByDist, optimalRange, maxRange,
        # passThroughFriendliesMaxDistance, the tracer's height, length and speed, a grenade's speeds: idDeclProjectile's
        # "{{ units = m }}" comments); R-SO1's gate found them carried as metres
        before_rows, before_drops = len(ctx.table), len(ctx.dropped)
        root = transform(ctx, tree, "projectile", name, src, rules, resolve, units="projectile")
        for row in ctx.table[before_rows:]:
            if row["eternal_key"] in renamed:
                row["eternal_key"] = renamed[row["eternal_key"]]
            if row["eternal_key"].startswith("edit.tracerInfo.ribbonDecls.") and ribbon_list is not None:
                row["eternal_key"] = row["eternal_key"].replace(".ribbonDecls.", ".ribbon2Decls.", 1)
        for drop in ctx.dropped[before_drops:]:
            if drop["key"] in renamed:
                drop["key"] = renamed[drop["key"]]
        if cadence and root.find("edit", "loopingFireSound") is not None:
            weapon, ms = cadence
            root.ensure("edit").set("loopingFireSoundExpectedFiringIntervalMS", ms)
            ctx.row(name, "projectile", "edit.loopingFireSoundExpectedFiringIntervalMS", ms, "weapon/" + weapon,
                    "edit.firingInterval", ms, "source weapon's firing interval for the 2016 firing loop")
        _inherit(ctx, root, "projectile", name, "projectile", src)
        if name == "projectile/base/rocket":
            e = root.ensure("edit")
            # The brain steers every rocket the demon fires (TY4b sections 2-3); a long range keeps the engine
            # from ending the flight first.  Eternal: removeAtMaxRange with the weapon's 100 m.
            e.children.append(kv("maxRange", length("100")))
            ctx.row(name, "projectile", "edit.maxRange", e.get("maxRange").value,
                    "weapon/" + (ctx.names.inventory[0] if ctx.names.inventory else ""),
                    "edit.aiInfo.maxRange", "100", LENGTH_RULE + "; Eternal's weapon range")
        ctx.add(OutDecl("projectile", name, root, [src]))


def _projectile_models(recipe: dict) -> dict[str, str]:
    """Only the animation contribution's declared models can back a projectile."""
    from mounts.sdk.core import paths
    from mounts.doom_eternal.eternal.rules.animation.table import load_table

    if not recipe.get("animlayer_table"):
        return {}
    demon = recipe["demon"]
    table = load_table(paths.resolve(recipe["animlayer_table"], demon), demon)
    return {name: name.removeprefix("md6def/") for name in table.need("md6def_sources")
            if name.startswith("md6def/")}


def build_projectile_ents(ctx: Ctx) -> None:
    resolve = resolver(ctx)
    models = _projectile_models(getattr(ctx, "recipe", {}))
    ctx.projectile_models = set()
    for name in ctx.plan["projectile_ents"]:
        src = _src("entitydef", name)
        tree = ctx.src.tree("entitydef", name)
        edit = tree.get("edit")
        model = edit.find("renderModelInfo", "model") if edit is not None else None
        if model is not None:
            old = unquote(model.value)
            if old == "md6def/" + ROCKET_MD6:
                model.value = q(PREFIX + ROCKET_MD6)
                ctx.note("rocket model", f"{old} (Eternal rocket md6Def)",
                         "this mod's own rocket: the Eternal mesh, skeleton, material and images converted (rocket.py)")
            elif old in models:
                model.value = q(PREFIX + models[old])
                ctx.projectile_models.add(models[old])
                ctx.note("projectile model", old, "the source model supplied by the animation layer")
            elif old:
                edit.get("renderModelInfo").remove("model")
                ctx.drop(name, "entityDef", "edit.renderModelInfo.model", q(old), src,
                         "the animation layer does not carry the template's projectile model")
        seek = edit.find("seekParms") if edit is not None else None
        if seek is not None:
            can = seek.get("canSeek")
            if can is not None:
                can.value = "false"
        rules = [
            ("edit.clipModelInfo.size.*", LEN),
            ("edit.clipModelInfo.offset.*", LEN),
            ("edit.renderModelInfo.model", KEEP),
            ("edit.seekParms.canSeek", ("set", "false",
                                        "engine seeking off: the brain steers the velocity (TY4b 2-3; Eternal true)")),
            ("edit.targetingDecl", ("ref", lambda t, p: ctx.carried_ref(("targeting",), t))),
            ("editorVars.*", KEEP),
        ]
        if model is not None and unquote(model.value) == "" and \
                unquote(edit.scalar("clipModelInfo", "type") or "") == "CLIPMODEL_RENDERMODEL" and \
                edit.find("clipModelInfo", "size") is not None:
            rules.append(("edit.clipModelInfo.type", ("set", q("CLIPMODEL_BOX"),
                           "the projectile explicitly clears its model, use its declared collision dimensions")))
        root = transform(ctx, tree, "entityDef", name, src, rules, resolve)
        _inherit(ctx, root, "entitydef", name, "entityDef", src)
        ctx.add(OutDecl("entityDef", name, root, [src]))
    ctx.note("rocket flight", "barrage and combo rockets corkscrew about the fixed launch line (helix chase "
             "point F ahead, radius R, rate W); rain rockets follow Catmull-Rom splines; engine seek 9999",
             "projectile entities fly straight with engine seeking off; the brain sets each rocket's velocity "
             "every frame from the TY4b laws (values in the conversion table under the lasertargeter rows)")


def build_ammo(ctx: Ctx) -> None:
    resolve = resolver(ctx)
    for name in ctx.plan["ammo"]:
        src = _src("ammo", name)
        rules = [
            ("edit.icon", drop_rule("the player's ammo HUD icon is not displayed for an AI weapon")),
            ("edit.sharedAmmoPoolDecl", drop_rule("AI weapons have infinite ammo; they do not draw from the player's shared cell pool")),
        ]
        root = transform(ctx, ctx.src.tree("ammo", name), "ammo", name, src, rules, resolve)
        _inherit(ctx, root, "ammo", name, "ammo", src)
        ctx.add(OutDecl("ammo", name, root, [src]))


def build_weapons(ctx: Ctx) -> None:
    """Eternal ``aiInfo`` -> 2016's per-skill ``skillSettings`` (all five
    skills the same, as Eternal has one value) and per-accuracy ``spread``."""

    resolve = resolver(ctx)
    for name in ctx.plan["weapons"]:
        src = _src("weapon", name)
        tree = ctx.src.tree("weapon", name)
        edit = tree.get("edit")
        ai = edit.get("aiInfo")
        extra: list[Node] = []
        if ai is not None:
            edit.children.remove(ai)
            for key in ("minOptimalRange", "maxOptimalRange", "maxRange"):
                v = ai.scalar(key)
                if v is not None:
                    extra.append(kv(key, length(v)))
                    ctx.row(name, "weapon", f"edit.{key}", length(v), src, f"edit.aiInfo.{key}", v,
                            LENGTH_RULE)
            keys = ("minRepullTriggerInterval", "maxRepullTriggerInterval", "minBurstDuration", "maxBurstDuration",
                    "minShotDelay", "maxShotDelay")
            vals = [(k, ai.scalar(k)) for k in keys if ai.scalar(k) is not None]
            if vals:
                skills = block("skillSettings")
                for i in range(5):
                    s = block(f"skillSettings[{i}]", *[kv(k, v) for k, v in vals])
                    skills.children.append(s)
                    for k, v in vals:
                        ctx.row(name, "weapon", f"edit.skillSettings.skillSettings[{i}].{k}", v, src,
                                f"edit.aiInfo.{k}", v, "copied (milliseconds both); one Eternal value for every 2016 skill")
                extra.append(skills)
            for key in ("gunfireEventDecl", "reloadEventDecl"):
                value = unquote(ai.scalar(key) or "")
                event = _ai_event(ctx, value) if value else None
                if event:
                    extra.append(kv(key, q(event)))
                    ctx.row(name, "weapon", "edit." + key, q(event), src, "edit.aiInfo." + key, q(value),
                            "converted AI perception event with its radius in host units")
                elif value:
                    ctx.drop(name, "weapon", "edit.aiInfo." + key, q(value), src,
                             "the source closure has no AI perception event with this name; the weapon posts none")
            reload_ms = ai.scalar("reloadInterval")
            if reload_ms is not None:
                extra.append(kv("reloadInterval", reload_ms))
                ctx.row(name, "weapon", "edit.reloadInterval", reload_ms, src, "edit.aiInfo.reloadInterval", reload_ms,
                        "copied (milliseconds both)")
            tables = ai.get("weaponAccuracyList")
            if tables is not None:
                from mounts.doom_eternal.eternal.rules.effects.fxbuild import table_text

                curves = block("weaponAccuracyList")
                for entry in tables.children:
                    curve = unquote(entry.value or "")
                    if not curve or not ctx.src.has("table", curve):
                        continue
                    if not hasattr(ctx, "raw_decls"):
                        ctx.raw_decls = {}
                    ctx.raw_decls["table", curve] = table_text(ctx.src.text("table", curve))
                    curves.children.append(kv(entry.key, q(PREFIX + curve)))
                    ctx.row(name, "weapon", "edit.weaponAccuracyList." + entry.key, q(PREFIX + curve), src,
                            "edit.aiInfo.weaponAccuracyList." + entry.key, entry.value, "converted accuracy table")
                if curves.children:
                    extra.append(curves)
            settings = ai.get("accuracySettings")
            if settings is not None:
                acc = block("accuracySettings")
                for i in range(7):
                    slot = block(f"accuracySettings[{i}]")
                    for path in ("spread", "wanderingAim.fireKick", "wanderingAim.maxDivergence",
                                 "wanderingAim.firingConvergenceRate", "wanderingAim.notFiringWanderRate",
                                 "wanderingAim.aimCorrectionDelay", "wanderingAim.aimCorrectionDuration"):
                        parts = path.split(".")
                        value = settings.scalar(*parts)
                        if value is not None:
                            dst = slot if len(parts) == 1 else slot.ensure(parts[0])
                            dst.children.append(kv(parts[-1], value))
                            ctx.row(name, "weapon", f"edit.accuracySettings.{slot.key}.{path}", value, src,
                                    f"edit.aiInfo.accuracySettings.{path}", value, "copied into each accuracy setting")
                    if slot.children:
                        acc.children.append(slot)
                if acc.children:
                    extra.append(acc)
        rules = [
            # the weapon's own md6 (Eternal's empty sync-entity mesh with its muzzle tags); the
            # animation layer converts its md6Def and the recipe carries its mesh and skeleton, so the
            # attachment has its third-person model (TL1: "item ... has no third person model")
            ("edit.thirdPersonMD6", ("ref", lambda t, p: PREFIX + ctx.names.weapon_md6
                                     if ctx.names.weapon_md6 and t == "md6def/" + ctx.names.weapon_md6 else None)),
            ("edit.weaponEntityDef", ("ref", lambda t, p: ctx.stock_ref("entityDef", "weapons/weaponent"))),
            ("edit.woundFXConditionOverrides*", drop_rule("no 2016 key; the damaged weapon (item 3) carries "
                                                          "its own fx condition use")),
        ]
        root = transform(ctx, tree, "weapon", name, src, rules, resolve)
        e = root.ensure("edit")
        e.children.extend(extra)
        attachment_fx = e.scalar("thirdPersonWeaponFX") or e.scalar("weaponFX")
        if attachment_fx and not e.scalar("thirdPersonMD6") and ctx.names.weapon_md6:
            from mounts.sdk.core.decl.inherit import resolved

            def owner(t, n):
                return ctx.src.tree(t, n) if n and ctx.src.has(t, n) else None

            inherited = resolved(owner, "weapon", name)
            model = unquote(inherited.scalar("edit", "thirdPersonMD6") or "")
            if model == "md6def/" + ctx.names.weapon_md6:
                # The child replaces the muzzle FX on its parent's attachment.
                # Keep the emitting weapon and its actual model together.
                value = q(PREFIX + ctx.names.weapon_md6)
                e.children.append(kv("thirdPersonMD6", value))
                ctx.row(name, "weapon", "edit.thirdPersonMD6", value, src,
                        "edit.thirdPersonMD6", q(model), "preserve the inherited muzzle FX attachment")
        # the brain's trigger bursts and weapon_ready read 2016's fire control (TB2): explicit on every weapon
        old = e.get("usesFireControl")
        if old is not None:
            e.children.remove(old)
        e.children.append(kv("usesFireControl", "true"))
        ctx.row(name, "weapon", "edit.usesFireControl", "true", "", "", None,
                "set: the brain's trigger bursts and weapon_ready depend on 2016's fire control (TB2)")
        if root.get("inherit") is None:
            # the 2016 AI weapon form (as the shipped AI weapons write it): infinite ammo, a rocket clip
            for key, value, why in (("itemUse", '"INVENTORY_USE_WEAPON"', "2016 AI weapon form"),
                                    ("infiniteAmmo", "true", "2016 AI weapon form (Eternal AI weapons never run dry)")):
                e.children.append(kv(key, value))
                ctx.row(name, "weapon", f"edit.{key}", value, "", "", None, why)
            clips = e.find("validAmmoClips", "item[0]")
            if clips is not None:
                for key, value in (("clipType", '"AMMOCLIP_ROCKET"'), ("clipSize", "-1"), ("ammoPerShot", "0")):
                    clips.children.append(kv(key, value))
                    ctx.row(name, "weapon", f"edit.validAmmoClips.item[0].{key}", value, "", "", None, "2016 AI weapon form")
        _inherit(ctx, root, "weapon", name, "weapon", src)
        ctx.add(OutDecl("weapon", name, root, [src]))


def build_explosion(ctx: Ctx, name: str | None = None) -> None:
    if name is None:
        name = ctx.names.explosion
    if not name:
        if ctx.src.has("explosion", "ai/default"):
            ctx.drop("", "explosion", "", None, "explosion/ai/default",
                     "the demon selects no explosion; the shared default's death damage and fire effect never run")
        return
    resolve = resolver(ctx)
    src = _src("explosion", name)
    # fireRadius and every other length by idDeclExplosion's reflected unit
    root = transform(ctx, ctx.src.tree("explosion", name), "explosion", name, src, [], resolve, units="explosion")
    ctx.add(OutDecl("explosion", name, root, [src]))


def build_fx_entities(ctx: Ctx) -> None:
    resolve = resolver(ctx)
    for name in ctx.plan["fx_ents"]:
        src = _src("entitydef", name)
        tree = ctx.src.tree("entitydef", name)
        rules = [("editorVars.*", KEEP),
                 ("edit.clipModelInfo.size.*", LEN), ("edit.clipModelInfo.offset.*", LEN),
                 ("inherit", ("ref", lambda t, p: ctx.stock_ref("entityDef", "func/fx") if t == "func/fx"
                              else ctx.carried_ref(("entitydef",), t)))]
        root = transform(ctx, tree, "entityDef", name, src, rules, resolve)
        ctx.add(OutDecl("entityDef", name, root, [src]))


def build_targeting_extra(ctx: Ctx) -> None:
    """Eternal's projectile targeting decls the rockets name, carried as this
    mod's own (inherit chain renamed; the root's generic base kept)."""

    resolve = resolver(ctx)
    for name in ctx.plan["targeting_extra"]:
        src = _src("targeting", name)
        tree = ctx.src.tree("targeting", name)
        rules = [("edit.targetPoints.item[].*", KEEP)]   # as the demon's own targeting (TY9): Eternal writes these in game units
        root = transform(ctx, tree, "targeting", name, src, rules, resolve)
        inh = root.get("inherit")
        if inh is not None:
            parent = unquote(inh.value)
            hit = ctx.carried_ref(("targeting",), parent)
            if hit:
                inh.value = q(hit)
            elif ctx.stock.has_name(parent, "targeting"):
                inh.value = q(ctx.stock_ref("targeting", parent))
            else:
                root.children.remove(inh)
        ctx.add(OutDecl("targeting", name, root, [src], "projectile aim target"))
