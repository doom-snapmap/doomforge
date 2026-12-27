"""Visible shield attachments. The script owns damage filtering and the lifetime."""

from mounts.sdk.core.decl.decltext import Node, unquote

from .core import OutDecl, PREFIX, block, kv, q, validate


def _impacts(ctx, edit, definition):
    rows = edit.get("impactMappings")
    if rows is None:
        return
    for row in rows.children:
        if not row.is_block or not row.scalar("fxEntDef"):
            continue
        entity = unquote(row.scalar("fxEntDef"))
        effect = unquote(ctx.src.tree("entitydef", entity).find("edit").scalar("fxEffect"))
        for key, kind, name, via in (
            ("fx_ents", "entitydef", entity, f"entitydef {definition} impactMappings"),
            ("fx", "fx", effect, f"entitydef {entity} fxEffect"),
        ):
            if name not in ctx.plan[key]:
                ctx.carry(kind, name)
                ctx.plan[key].append(name)
                if ctx.plan_why is not None:
                    ctx.plan_why[f"{kind} {name}"] = via


def plan_damage(ctx):
    """A shield receives player shots, but the overload is damage it deals.

    Receiver components are deliberately outside the weapon reference
    walk. Carry just this outgoing field and its own damage ancestors.
    """
    name = ctx.recipe["entity"]["shield_component"]
    definitions = ctx.src.tree("aicomponent_shield", name).find("edit", "shieldDefinitions")
    for row in definitions.children:
        if not row.is_block:
            continue
        damage = unquote(row.scalar("shieldExplodeDamage") or "")
        if not damage or damage == "NULL":
            continue
        if damage not in ctx.recipe.get("non_inventory_damage", ()):
            raise ValueError(f"shield overload {damage} needs non_inventory_damage")
        via = f"aicomponent_shield {name} shieldExplodeDamage"
        while damage and damage not in ctx.plan["damage"]:
            if not ctx.src.has("damage", damage):
                raise ValueError(f"{via} needs missing damage {damage}")
            ctx.plan["damage"].append(damage)
            if ctx.plan_why is not None:
                ctx.plan_why[f"damage {damage}"] = via
            via = f"damage {damage} inherit"
            damage = unquote(ctx.src.tree("damage", damage).scalar("inherit") or "")


def build(ctx):
    name = ctx.recipe.get("entity", {}).get("shield_component")
    if not name:
        return
    definitions = ctx.src.tree("aicomponent_shield", name).find("edit", "shieldDefinitions")
    for item in definitions.children:
        if not item.key.startswith("item["):
            continue
        definition = unquote(item.scalar("shieldDecl"))
        edit = ctx.src.tree("entitydef", definition).find("edit")
        _impacts(ctx, edit, definition)
        model = edit.get("renderModelInfo")
        # A shot clip with a nodraw remap is collision only.
        remaps = model.get("materialRemap")
        if remaps and any(unquote(r.scalar("to") or "") == "textures/common/nodraw"
                          for r in remaps.children if r.is_block):
            continue
        lwo = unquote(model.scalar("model"))
        colors = item.get("shieldColorTable")
        tiers = [entry for entry in colors.children if entry.key.startswith("item[")] if colors else []
        base = ctx.stock_ref("entityDef", "func/dynamic")
        source = "entitydef/" + definition
        # The last tier is the shield at full charge. Keep that definition under
        # its source name. Each lower charge uses its own bound model on all peers.
        for index in (range(len(tiers)) if tiers else [-1]):
            dest = definition if index == len(tiers) - 1 else f"{definition}_tier_{index}"
            rec = (ctx.effects.fx_model(lwo, shield=item, variant=definition, tier=index)
                   if tiers else ctx.effects.fx_model(lwo))
            if "skip" in rec:
                raise ValueError(f"{definition} attachment {lwo}: {rec['skip']}")
            tree = Node("", children=[
                kv("inherit", q(base)),
                block("editorVars", kv("placeable", "false"), eq=False),
                block("edit", block("renderModelInfo", kv("model", q(PREFIX + rec["out"])))),
            ])
            validate(ctx, tree, "entityDef", dest, source)
            ctx.add(OutDecl("entityDef", dest, tree, [source, "aicomponent_shield/" + name],
                            "shield attachment"))
