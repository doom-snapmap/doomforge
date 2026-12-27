"""Single-use effects for helpers spawned directly from an animation event."""

import re

from mounts.sdk.core.decl.decltext import Node, parse, unquote

from .core import PREFIX, OutDecl, block, kv, q, validate


def _burst(ctx, name, source, rows):
    """Use a distinct entity from the placeable's teleport, even for the same source spawn class."""
    effect = "summoned/" + name
    entity = "fx/" + effect
    events = block("editEvents", kv("num", str(len(rows))), *rows)
    ctx.summon_bursts[effect] = (source, Node("", children=[block("edit", events)]))
    ctx.carry("fx", effect)
    tree = Node("", children=[
        kv("inherit", q(ctx.stock_ref("entityDef", "func/fx"))),
        block("editorVars", kv("placeable", "false"), eq=False),
        block("edit", kv("fxEffect", q(PREFIX + effect))),
    ])
    validate(ctx, tree, "entityDef", entity, source)
    ctx.add(OutDecl("entityDef", entity, tree, [source], "summon effect"))
    return entity


def _spawn(ctx, definition):
    entity = ctx.src.tree("entitydef", definition)
    name = unquote(entity.scalar("edit", "fxEffect") or "")
    if not name:
        raise ValueError(f"{definition} has no spawn effect")
    tree = parse(ctx.effects.assets.decl_text("fx", name))
    rows = []
    for item in tree.find("edit", "editEvents").children:
        if not item.is_block or item.scalar("enabled") == "false" or item.scalar("type") != '"FX_PARTICLE"':
            continue
        start = item.get("startCondition")
        conditions = {unquote(c.value) for c in start.children if c.key.startswith("item[")} if start else {"FX_NONE"}
        if not conditions.intersection({"FX_NONE", "FX_SPAWN_START", "FX_TELEPORT_ENTER"}):
            continue
        # A direct summon has no telegraph interval. Both phases begin on arrival.
        # Keep the durations and fades. Other summoning systems and cinematics own their own conditions.
        for field in ("startCondition", "stopCondition"):
            item.remove(field)
            item.children.append(block(field, kv("num", "1"), kv("item[0]", q("FX_NONE"))))
        rows.append(item)
    if not rows:
        raise ValueError(f"{name} has no direct spawn particles")
    return _burst(ctx, name, "fx/" + name, rows)


def _impact(ctx, weapon):
    name = "impacteffect/projectiles/weapons/" + weapon
    edit = parse(ctx.effects.assets.decl_text("impacteffect", name)).find("edit", "flaming")
    return _impact_particle(ctx, edit, name, "impacts/flaming/" + weapon)


def _impact_particle(ctx, edit, name, burst):
    particle = unquote(edit.scalar("particleImpact", "item[0]"))
    # Impact tables use idColor components. A particle action takes the linear vec4.
    tint = block("color", *[kv(axis, edit.scalar("particleColorTint", channel) or "1")
                            for axis, channel in zip("xyzw", "rgba")])
    row = block("item[0]", kv("name", q("impact")), kv("type", q("FX_PARTICLE")), tint,
                block("startCondition", kv("num", "1"), kv("item[0]", q("FX_NONE"))),
                block("particleParms", kv("declPrt", q(particle))))
    return _burst(ctx, burst, "impacteffect/" + name, [row])


def build_contacts(ctx, names):
    """A model trace has no projectile to start its impact particle."""
    if not names:
        return
    if not hasattr(ctx, "summon_bursts"):
        ctx.summon_bursts = {}
    for name in names:
        effect = ctx.src.tree("impacteffect", name).find("edit", "defaultEffect")
        if not effect or not effect.scalar("particleImpact", "item[0]"):
            raise ValueError(f"{name}: no contact particle in defaultEffect")
        _impact_particle(ctx, effect, name, name)


def all_flamed(md6):
    """The damage callback represents a whole hit. Never apply this to a mixed hit-group model."""
    groups = re.split(r'\bhitTestGroup\s+"[^"]+"\s*\{', md6)[1:]
    return bool(groups) and all(re.match(r"\s*args\s*\{[^}]*\bsurfType\s+Flamed\b", g) for g in groups)


def build(ctx, name, actor, model):
    effects = {}
    ctx.summon_bursts = {}
    definition = unquote(actor.scalar("aiEditable", "spawnSettings", "spawnFXEntityDef") or "")
    if definition:
        effects["spawn"] = _spawn(ctx, definition)
        ctx.row(name, "entityDef", "summon.spawn", effects["spawn"], "entitydef/" + name,
                "edit.aiEditable.spawnSettings.spawnFXEntityDef", q(definition),
                "start the source arrival particles when the summoned character binds")
    if all_flamed(ctx.src.text("md6def", "md6def/" + model)):
        effects["shots"] = {w: _impact(ctx, w) for w in ("heavy_cannon", "shotgun", "double_barrel", "gauss_rifle")}
    if effects:
        ctx.summon_effects = {"definition": name, **effects}
