"""Build the non-placeable AI named by a behavior's customInfo.friendlyToSpawn.

One campaign pair observed. The helper has its own model and movement graph.
Its attack graph runs in the script runtime, as for the placing actor.
"""

from mounts.sdk.core.decl.decltext import Node, unquote
from mounts.sdk.doom2016.decls.movement import movement_graph
from mounts.sdk.doom2016.snapmap.stock import bind_scripted_combat
from mounts.doom_eternal.eternal.rules.animation.table import load_table

from . import aibuild, build as chassis, summon_fx
from .core import PREFIX, OutDecl, block, kv, length, q, validate


def _explosion_hook(ctx, explosion, behavior, edit):
    """Associate a behavior's explode hook only with its own death effect."""
    hooks = edit.find("soundInfo", "soundHooks")
    if not hooks or not explosion:
        return
    hook = next((h for h in hooks.children
                 if h.key.startswith("item[") and h.scalar("name") == '"explode"'), None)
    if not hook or not hook.scalar("soundEvent"):
        return
    entity = unquote(ctx.src.tree("explosion", explosion).scalar("edit", "fxEntityDef") or "")
    if entity and ctx.src.has("entitydef", entity):
        effect = unquote(ctx.src.tree("entitydef", entity).scalar("edit", "fxEffect") or "")
        if effect:
            key = f"edit.soundInfo.soundHooks.{hook.key}.soundEvent"
            ctx.detonation_hooks = {effect: ("aibehavior/" + behavior, key, hook.scalar("soundEvent"))}


def build(ctx):
    table = ctx.recipe.get("animlayer_table")
    companions = load_table(table, ctx.demon).get("companions") if table else None
    if not companions:
        return
    owner = ctx.src.tree("aibehavior", ctx.names.behavior)
    name = unquote(owner.scalar("edit", "customInfo", "friendlyToSpawn") or "")
    src = "entitydef/" + name
    actor = aibuild._resolved(ctx, "entitydef", name).get("edit")
    behavior = unquote(actor.scalar("aiEditable", "behaviors", "decl"))
    b = aibuild._resolved(ctx, "aibehavior", behavior).get("edit")
    model = unquote(actor.scalar("renderModelInfo", "model"))
    web = unquote(b.scalar("animation", "animWebs", "animWebs[0]"))
    if companions.get(model) != web:
        raise ValueError(f"{src} needs companion model {model} and animWeb {web}")
    model, web = model.removeprefix("md6def/"), web.removeprefix("animweb/")
    ctx.companion_animation = {model, web}
    movement = unquote(b.scalar("movementBehaviors", "movementGraph"))
    fx = unquote(actor.scalar("fxDecl"))
    explosion = unquote(actor.scalar("aiEditable", "death", "explosionDecl") or "")

    def emit(kind, key, tree, source):
        validate(ctx, tree, kind, key, source)
        ctx.add(OutDecl(kind, key, tree, [source], "summoned AI"))

    if explosion and ("explosion", explosion) not in ctx.out:
        ctx.carry("explosion", explosion)
        chassis.build_explosion(ctx, explosion)
    _explosion_hook(ctx, explosion, behavior, b)
    summon_fx.build(ctx, name, actor, model)
    if ("aiMovementGraph", movement) not in ctx.out:
        graph = ctx.src.tree("aimovementgraph", movement).get("edit")
        emit("aiMovementGraph", movement, movement_graph(graph), "aimovementgraph/" + movement)
    ai = Node("", children=[
        kv("inherit", q(ctx.stock_ref("aiBehavior", "behaviors/zion/default"))),
        block("edit", block("movementBehaviors", kv("movementGraph", q(PREFIX + movement)))),
    ])
    # Even "" overrides the host's weapon prefix. The native initializer
    # looks up <prefix>relaxed/idle before the helper can issue an order.
    prefix = b.scalar("defaultWeaponPrefix")
    if prefix is not None:
        ai.get("edit").set("defaultWeaponPrefix", prefix)
        key = "edit.defaultWeaponPrefix"
        ctx.row(behavior, "aiBehavior", key, prefix, "aibehavior/" + behavior, key, prefix,
                "the summoned actor's initial relaxed animation prefix")
    death = block("death")
    for field, host in (("fadeOutAfterDeathDelay_Seconds", "fadeOutTime"),
                        ("removeAfterFadeOutDelay_Seconds", "removeTime")):
        value = actor.scalar("aiEditable", "death", field, "value")
        if value is not None:
            death.children.append(kv(host, str(round(float(value) * 1000))))
    if explosion:
        death.children.append(kv("explosionDecl", q(PREFIX + explosion)))
    size = actor.find("clipModelInfo", "size")
    joints = actor.find("actorEditable", "radiusDamageJoints")
    render = aibuild.actor_render(actor, model)
    for field in ("scale", "color"):
        value = actor.find("renderModelInfo", field)
        if value:
            render.children.append(value.copy())
    edit = block("edit",
                 render,
                 block("clipModelInfo", block("size", *[kv(k, length(size.scalar(k))) for k in "xyz"])),
                 kv("fxDecl", q(PREFIX + fx)),
                 block("actorConstants", actor.find("actorConstants", "painInfo").copy()),
                 block("actorEditable", joints.copy()),
                 block("aiConstants", block("animation", block("animWebs", kv("animWebs[0]", q(PREFIX + web))))),
                 block("aiEditable", death, block("behaviors", kv("decl", q(PREFIX + behavior)))),
                 actor.get("aiHealth").copy())
    # The host adds the killed AI's codex entry even for a temporary summon.
    # A companion without its own entry belongs to the summoner's encounter.
    if ctx.names.codex and not unquote(actor.scalar("aiConstants", "aiDeathCodex") or ""):
        edit.get("aiConstants").set("aiDeathCodex", q(PREFIX + ctx.names.codex))
    if not actor.scalar("aiEditable", "death", "declTwitchPain"):
        # The stock fallback schedules an additive hit reaction even on a
        # companion with no twitch poses. Give it its own reaction table.
        threat = "threat/" + name.rsplit("/", 1)[-1]
        reactions = block("defaultMapping", block("table", block("reactions", kv("num", 0))))
        emit("aiThreatManagement", threat,
             Node("", children=[block("edit", reactions, block("mappings", kv("num", 0)))]), src)
        edit.get("aiConstants").children.append(block(
            "threatManagementDecls", kv("num", 1),
            block("item[0]", kv("decl", q(PREFIX + threat)), kv("name", q("default")))))
    component = actor.find("actorEditable", "entityDamageComponent")
    damage = unquote(component.scalar("entityDamage") or "") if component else ""
    if damage and ctx.src.has("entitydamage", damage):
        if ("entityDamage", damage) not in ctx.out:
            ctx.carry("entitydamage", damage)
            aibuild.build_entity_damage(ctx, damage)
        edit.get("actorEditable").children.append(
            block("entityDamageComponent", kv("entityDamage", q(PREFIX + damage))))
        key = "edit.actorEditable.entityDamageComponent.entityDamage"
        ctx.row(name, "entityDef", key, q(PREFIX + damage), src, key, q(damage),
                "use the summoned model's own damage groups")
    memory = actor.find("aiEditable", "tempMemoryData")
    if memory:
        edit.get("aiEditable").children.append(memory.copy())
        key = "edit.aiEditable.tempMemoryData"
        ctx.row(name, "entityDef", key, None, src, key, None, "copied initial memory of the summoned actor")
    bind_scripted_combat(edit, actor, ai.get("edit"))
    emit("aiBehavior", behavior, ai, "aibehavior/" + behavior)
    root = Node("", children=[kv("inherit", q(ctx.stock_ref("entityDef", "ai/default"))),
                              block("editorVars", kv("placeable", "false"), eq=False), edit])
    emit("entityDef", name, root, src)
    ctx.note("summoned actor", f"{ctx.names.behavior} customInfo.friendlyToSpawn", name)
