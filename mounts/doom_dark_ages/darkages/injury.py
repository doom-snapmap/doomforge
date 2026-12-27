"""Translate location damage from an actor's effective entityDamage declaration."""

from mounts.sdk.core.decl.decltext import unquote, write
from mounts.doom_dark_ages.darkages.brain import _items
from mounts.doom_dark_ages.darkages.effects import tags
from mounts.doom_dark_ages.darkages.projectiles import inherited
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.snapmap.stock import StockText


def write_damage_groups(catalog, stock, folder, actor, model, wounds):
    source = inherited(catalog, "entityDamage", actor.entity_damage)
    original = _items(source.get("damageGroups"))
    host = StockText(stock).merged("entitydamage/zion/ai/default")
    host_groups = {unquote(row.scalar("groupName")): row for row in _items(host.find("edit", "damageGroups"))}
    model_tags = tags(model)
    disabled_by_wound = {w["damageGroupWeakpointToDisable"].casefold() for w in wounds.values()
                         if w.get("damageGroupWeakpointToDisable")}
    target = block("damageGroups", kv("num", str(len(original))))
    ledger = {}
    for i, group in enumerate(original):
        name = unquote(group.scalar("groupName"))
        if not name or name in ledger:
            raise ValueError(f"Invalid damage group {name!r} on {actor.entity_damage}")
        row = block(f"item[{i}]", group.get("groupName").copy())
        for field in ("locationArmor", "maxHealthFraction", "affectsOverallHealth"):
            if value := group.get(field):
                row.children.append(value.copy())
        tag = unquote(group.scalar("tagName"))
        if tag in model_tags:
            row.children.append(group.get("tagName").copy())
        native = host_groups.get(name)
        # Stock weapon-specific scalars name damage declarations that the 2016 weapons actually fire.
        scalars = native.get("damageGroupScalarInfo") if native else None
        if scalars:
            row.children.append(scalars.copy())
        excluded = _items(group.get("ignoreWeakPointDamages"))
        if group.scalar("weakPoint") == "true" and not excluded and name.casefold() not in disabled_by_wound:
            row.set("softTarget", "true")
        target.children.append(row)
        ledger[name] = {"target_weapon_scalars": len(_items(scalars)), "source_tag": tag,
                        "tag_resolved": tag in model_tags, "source_scalars": len(_items(group.get("damageGroupScalarInfo"))),
                        "soft_target": row.scalar("softTarget") == "true"}
    path = folder / "decls/entitydamage/body.decl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(write(block("", block("edit", target))), encoding="utf-8", newline="\n")
    return ledger
