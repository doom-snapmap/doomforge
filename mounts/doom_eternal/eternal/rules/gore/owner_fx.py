"""Carry the owner-entity half of Eternal's wound fxToStart (25216728, 0x140c57251)."""
import json
import re
from collections import Counter, defaultdict

from mounts.sdk.core.decl.decltext import unquote, walk
from mounts.sdk.core.decl.inherit import resolved
from mounts.doom_eternal.eternal.read.gore import items, strings
from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX


# The idAI2 dispatcher handles these weapon-fire conditions according to the actor's current state.
WEAPON_STARTS = {"FX_WEAPON_START_FIRE", "FX_WEAPON_START_FIRE_CHARGED", "FX_WEAPON_START_FIRE_LEFT",
                 "FX_WEAPON_START_FIRE_RIGHT", "FX_WEAPON_START_FIRE_LEFT_ALT", "FX_WEAPON_START_FIRE_RIGHT_ALT",
                 "FX_WEAPON_START_FIRE_RIGHT_DAMAGED"}


def _source(src, kind, name):
    def get(k, n):
        if not src.has(k, n):
            raise ValueError(f"wound owner FX: unavailable source {k}/{n}")
        return src.tree(k, n)
    return resolved(get, kind, name)


def supported(src, entity, starts):
    cls = unquote(entity.scalar("class") or "")
    if cls in ("idActor", "idGoreEntity"):
        return
    if cls != "idAI2":
        raise ValueError(f"wound owner FX: unverified receiver {cls}")
    behavior = unquote(entity.scalar("edit", "aiEditable", "behaviors", "decl") or "")
    if not behavior:
        raise ValueError("wound owner FX: the source AI behavior is unavailable")
    tree = _source(src, "aibehavior", behavior)
    mapped = {unquote(row.scalar("fxCondition") or "") for row in items(tree.find("edit", "woundFXMappings"))
              if row.scalar("blocksStartEvent") != "false"}
    ignored = strings(entity.find("edit", "actorEditable", "entityDamageComponent", "bodyArmor", "ignoreFXConditions"))
    blocked = set(starts) & (mapped | set(ignored) | WEAPON_STARTS | {"FX_NONE"})
    if blocked:
        raise ValueError(f"wound owner FX: conditional source behavior for {', '.join(sorted(blocked))}")


def _actions(fx, conditions):
    return [(condition, event) for condition in conditions for event in items(fx.find("edit", "editEvents"))
            if event.scalar("enabled") != "false" and condition in strings(event.get("startCondition"))]


def carry(ctx, owners, wound_trees, wound_dir, conditions, clips):
    from mounts.doom_eternal.eternal.rules.gore import build as B

    routes = defaultdict(list)
    allocated = {}
    reserved = None
    for source, destination, graph in owners:
        host_graph = ctx.out["goreGraph", graph].root
        actual = sorted({unquote(node.value).removeprefix(PREFIX + wound_dir) for _, node in walk(host_graph)
                         if node.key == "areaWoundDecl" and unquote(node.value).startswith(PREFIX + wound_dir)})
        entity = None
        for leaf in actual:
            wound = wound_trees[leaf]
            starts = strings(wound.find("edit", "effects", "fxToStart"))
            if not starts:
                continue
            if entity is None:
                entity = _source(ctx.src, "entitydef", source)
            if unquote(entity.scalar("class") or "") == "idEntity":
                continue
            fx = unquote(entity.scalar("edit", "fxDecl") or "")
            if not fx:
                continue
            picked = _actions(_source(ctx.src, "fx", fx), starts)
            if not picked:
                continue
            if any(set(strings(row.get("stopCondition"))) - {"FX_NONE"} for _, row in picked):
                raise ValueError(f"wound owner FX: {source} {leaf} has an independent stop condition")
            used = tuple(dict.fromkeys(cond for cond, _ in picked))
            supported(ctx.src, entity, used)
            key = (fx, used)
            if key not in allocated:
                host = ctx.out.get(("fx", fx))
                if host is None:
                    raise ValueError(f"wound owner FX: {source} needs uncarried fx/{fx}")
                if reserved is None:
                    reserved = B._free_conditions(host.root, conditions, B._named_text(ctx, wound_trees, list(clips)))
                if not reserved:
                    raise ValueError(f"wound owner FX: no free cinematic condition for {source} {leaf}")
                trigger = reserved.pop(0)
                action_list = host.root.find("edit", "editEvents")
                previous = int(action_list.scalar("num"))
                B._carry_events(ctx, [(fx, row) for _, row in picked], trigger, fx, conditions | {trigger}, action_list)
                added = items(action_list)[previous:]
                names = Counter(unquote(row.scalar("name") or "") for _, row in picked)
                if names - Counter(unquote(row.scalar("name") or "") for row in added):
                    raise ValueError(f"wound owner FX: a source action of {fx} could not be carried")
                allocated[key] = trigger
            routes[destination].append({"wound": wound_dir + leaf, "condition": allocated[key], "fx": fx,
                                        "starts": list(used), "actions": [unquote(row.scalar("name") or "")
                                                                        for _, row in picked]})
    return dict(routes)


def registration(routes, main):
    """Normal per-entity spawn registrations for the member's own script."""
    def string(s): return json.dumps(s, ensure_ascii=True)
    lines = []
    for owner, rows in sorted(routes.items()):
        indent = "  "
        # The host may be map-owned with this actor's behavior but a different
        # definition. Only the brain's own spawn hook sees both forms.
        listener = 'require("enemy").on_spawn' if owner == main else "on.spawn"
        lines.append(f"{indent}{listener}({string(owner)}, function(self)")
        for row in rows:
            lines.append(f"{indent}  assert(self:wound_effect({string(row['wound'])}, {string(row['condition'])}))")
        lines.append(indent + "end)")
    if not lines:
        return ""
    return '\n'.join(['if not (net and net.is_client and net.is_client()) then', *lines, 'end'])


def audit(src, decls, scripts, graphs, main, source_main, salt):
    """Check actual carried owners, graph membership, author script bindings, and owner FX condition contents."""
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.treatment import _events_on
    from mounts.doom_eternal.eternal.rules.gore.graph import wound_key

    own = f"mods/{salt}/"
    registrations = defaultdict(dict)
    for body in scripts.values():
        for match in re.finditer(r'[ \t]*(require\("enemy"\)\.on_spawn|on\.spawn)\("([^"]+)", '
                                 r'function\(self\)\n((?:[ \t]+assert\(self:wound_effect\([^\n]+\n)+)[ \t]*end\)', body):
            listener, owner, calls = match.groups()
            if (owner == main) != (listener == 'require("enemy").on_spawn'):
                continue
            for wound, condition in re.findall(r'wound_effect\("([^"]+)", "([^"]+)"\)', calls):
                registrations[owner][wound] = condition
    issues, count = [], 0
    for (kind, owner), text in decls.items():
        if kind != "entitydef":
            continue
        graph = re.search(r'goreGraph = "([^"]+)"', text)
        graph = graph[1].removeprefix("decls/goregraph/").removeprefix(own) if graph else ""
        if graph not in graphs:
            continue
        source = source_main if owner == main else owner
        if not src.has("entitydef", source):
            continue
        ent = _source(src, "entitydef", source)
        if unquote(ent.scalar("class") or "") == "idEntity":
            continue
        fx = unquote(ent.scalar("edit", "fxDecl") or "")
        container = unquote(ent.scalar("edit", "goreComponent", "goreContainer") or "")
        if not fx or not container:
            continue
        body_fx = _source(src, "fx", fx)
        host = re.search(r'fxDecl = "([^"]+)"', text)
        host = host[1].removeprefix("effects/").removeprefix(own) if host else ""
        out = parse(decls[("fx", host)]) if ("fx", host) in decls else None
        container = _source(src, "gorecontainer", container)
        by_leaf = {wound_key(n): n for n in strings(container.find("edit", "wounds"))}
        registered = dict(registrations.get(owner, {}))
        for wound in sorted(set(re.findall(r'areaWoundDecl = "([^"]+)"', graphs[graph]))):
            wound = wound.removeprefix(own).removeprefix("decls/gorewounds/")
            name = by_leaf.get(wound.split("/", 2)[-1])
            if not name:
                continue
            source_wound = _source(src, "gorewounds", name)
            starts = strings(source_wound.find("edit", "effects", "fxToStart"))
            actions = _actions(body_fx, starts)
            want = Counter(unquote(it.scalar("name") or "") for _, it in actions)
            if not want:
                continue
            count += 1
            try:
                supported(src, ent, [condition for condition, _ in actions])
            except ValueError as err:
                issues.append(f"{owner} {wound}: {err}")
            condition = registered.pop(wound, None)
            got = Counter(_events_on(out, condition)) if condition else Counter()
            if host != fx or not condition or want - got:
                issues.append(f"{owner} {wound} lacks its source owner action on {condition or 'its opening'}")
        issues.extend(f"{owner} {wound} registers an unrelated owner FX" for wound in registered)
    return issues, count
