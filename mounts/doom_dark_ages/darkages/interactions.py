"""Resolve the source player requirements and the actor's SnapMap loot bindings."""

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write
from mounts.doom_dark_ages.darkages.read.presentation import edit, items, value
from mounts.doom_dark_ages.darkages.sync_contract import bind_victim_tracks, read_casts


def bind_native_contact(stock, host, actor, folder, selector_refs):
    """Give the native contact handler its registered reverse execution without any selectable attacks."""
    graph = unquote(host.scalar("edit", "aiEditable", "behaviors", "attackGraph"))
    if not graph or graph == "NULL":
        return None
    source = stock.merged("attackgraph/" + graph)
    selector = unquote(source.scalar("edit", "object", "syncHit"))
    target = selector_refs.get(selector)
    if not target:
        return None
    interaction = stock.merged("syncinteractions/" + selector)
    if unquote(interaction.scalar("edit", "syncType")) != "SYNC_AI_ON_PLAYER":
        return None
    ref = "decls/attackgraph/contact"
    body = Node("", children=[])
    body.ensure("edit").ensure("object").set("syncHit", quote(target))
    path = folder / (ref + ".decl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(write(body), encoding="utf-8", newline="\n")
    actor.get("edit").ensure("aiEditable").ensure("behaviors").set("attackGraph", quote(ref))
    return {"graph": ref, "donor_graph": graph, "source_selector": selector, "sync_hit": target}


def read_executions(catalog, source):
    executions = []
    for group in items(source.find("aiConstants", "syncMelee", "syncGroups")):
        for row in items(group.get("syncInteractions")) if group else ():
            if not row or not row.value:
                continue
            name = unquote(row.value)
            sync = edit(catalog, "syncInteractions", name)
            executions.append({
                "interaction": name, "equipment": unquote(sync.scalar("playerRequirements", "requiredEquipt")),
                "filters": unquote(sync.scalar("syncFilter", default="")).split(),
                "eligibility": {key: value(field) for key in ("syncInputs", "syncFlags", "playerRequirements",
                                "aiRequirements", "validation") if (field := sync.get(key))},
                "animation_states": [value(anim) for anim in items(sync.find("animations", "anims")) if anim],
            })
    read_casts(catalog, source, executions)
    return executions


def player_interactions(catalog, source, target, folder=None, motion=None, executions=None):
    if executions is None:
        executions = read_executions(catalog, source)
    bind_victim_tracks(source, executions, folder, motion)
    loot = {}
    component = unquote(source.scalar("lootDropComponent", "lootDropDataDecl"))
    if component:
        table = edit(catalog, "lootDropComponent", component).get("droppableItems")
        for i, row in enumerate(items(table)):
            if row and row.value:
                name = unquote(row.value)
                rule = edit(catalog, "lootDrop", name)
                loot[i] = {"rule": name, "type": unquote(rule.scalar("itemType")),
                           "restrictions": unquote(rule.scalar("dropRestriction", default="")).split()}
    stock_drops = target.find("edit", "lootDropComponent", "droppableItems")
    return {"executions": executions, "source_loot_component": component, "source_loot": loot,
            "snapmap_loot": [unquote(item.value) for item in items(stock_drops) if item]}
