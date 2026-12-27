"""Bind source joints, directional pain selections and additive twitches to the target actor."""

import math
from dataclasses import dataclass

from mounts.sdk.core.decl.decltext import Node, parse, unquote, write as write_decl
from mounts.sdk.doom2016.anim.decltree import block, leaf, q, write
from mounts.sdk.doom2016.anim import vocab
from mounts.sdk.doom2016.decls import typeinfo
from mounts.sdk.doom2016.units import metres_to_units
from mounts.doom_dark_ages.darkages.read.presentation import edit as effective_edit, value as source_value


def array(node):
    if node is None:
        return []
    return [node.get(f"item[{i}]") for i in range(int(node.scalar("num", default="0")))]


def _tracking_weights(values, count):
    weights = [values.scalar(f"item[{i}]") if values else None for i in range(count)]
    given = [float(v) for v in weights if v is not None]
    if any(v < 0 or not math.isfinite(v) for v in given):
        raise ValueError("Invalid head tracking weight")
    total = sum(given)
    missing = weights.count(None)
    # The host accepts one unit of tracking influence across the entire joint chain.
    remainder = max(0., 1. - total) / missing if missing else 0.
    return [float(v) / max(1., total) if v is not None else remainder for v in weights]


@dataclass
class JointGroups:
    text: str
    unsupported: dict
    hit_anchors: dict[str, str]
    wound_damage: dict[str, set[str]]
    damaged_volumes: dict[str, str]
    twitch_groups: frozenset[str] = frozenset()


def joint_groups(model, damage=None, *, model_scale=1.0, root_joint=None):
    kinds = {"DAMAGE": "damageGroup", "PAIN": "painGroup", "TWITCH": "twitchGroup", "DEATH": "deathGroup",
             "HEADTRACKING": "headTrackingGroup", "FOCUS": "focusGroup", "ORIENTATION": "orientationGroup",
             "HITTEST": "hitTestGroup", "EYES": "eyeGroup", "TRACE": "traceGroup"}
    table = model.find("edit", "jointGroupCollection", "jointGroupsByType", "ptr")
    rows, unsupported = {}, {}
    for col in table.children if table else ():
        if not col.is_block:
            continue
        for group in array(col):
            kind = unquote(group.scalar("type", default='"JOINTGROUP_DAMAGE"')).removeprefix("JOINTGROUP_")
            name = group.scalar("groupName")
            if kind not in kinds:
                unsupported.setdefault(kind, []).append(unquote(name))
                continue
            row = block(kinds[kind], name)
            offsets, values = group.get("jointOffsets"), group.get("jointScalars")
            joints = array(group.get("joints"))
            if kind in ("HITTEST", "TRACE") and (not values or any(values.scalar(f"item[{i}]") is None for i in range(len(joints)))):
                unsupported.setdefault(kind + "_MISSING_RADII", []).append(unquote(name))
                continue
            weights = _tracking_weights(values, len(joints)) if kind == "HEADTRACKING" else ()
            for i, item in enumerate(joints):
                joint = unquote(item.value)
                if kind in ("HITTEST", "TRACE"):
                    offset = offsets.get(f"item[{i}]") if offsets else None
                    xyz = [metres_to_units(float(offset.scalar(axis, default="0"))) * model_scale if offset else 0 for axis in "xyz"]
                    radius = metres_to_units(float(values.scalar(f"item[{i}]"))) * model_scale
                    row.children.append(block(joint, children=[leaf("offset", "( " + " ".join(f"{v:.9g}" for v in xyz) + " )"),
                                                               leaf("radius", f"{radius:.9g}")]))
                elif kind == "HEADTRACKING":
                    row.children.append(block(joint, children=[leaf("weight", f"{weights[i]:.9g}")]))
                else:
                    row.children.append(leaf(joint))
            rows[row.key, row.name] = row
    kinds = ("damageGroup", "painGroup", "twitchGroup", "deathGroup")
    owners = {}
    for row in rows.values():
        if row.key in kinds:
            for joint in row.children:
                owners.setdefault((row.key, joint.key), set()).add(row.name)
    anchors, routes, wound_damage, damaged_volumes = {}, {}, {}, {}
    mappings = array(damage.get("hitTestGroupMappings")) if damage else []
    for mapping in mappings:
        hit = unquote(mapping.scalar("hitTestGroupName"))
        replacement = unquote(mapping.scalar("damagedHitTestGroupName"))
        if replacement:
            damaged_volumes[hit] = replacement
        if mapping.scalar("enableOnSpawn") == "false":
            rows.pop(("hitTestGroup", hit), None)
            unsupported.setdefault("HIT_VOLUME_DISABLED_ON_SPAWN", []).append(hit)
            continue
        volume = rows.get(("hitTestGroup", hit))
        if not volume:
            unsupported.setdefault("MAPPING_WITHOUT_HIT_VOLUME", []).append(hit)
            continue
        pain = unquote(mapping.scalar("painGroupName")) or hit
        targets = (unquote(mapping.scalar("damageGroupName")) or pain, pain,
                   unquote(mapping.scalar("twitchGroupName")) or hit, unquote(mapping.scalar("deathGroupName")) or hit)
        for i, sphere in enumerate(volume.children):
            joint = sphere.key
            key = (joint, targets)
            if key not in routes:
                target_joint = joint
                # The host returns the sphere's joint. Keep the original joint's independent location groups.
                if any(owners.get((kind, joint), set()) - {name} for kind, name in zip(kinds, targets)):
                    target_joint = f"df_hit_{hit}_{i}"
                    anchors[target_joint] = joint
                    for original in owners.get(("damageGroup", joint), set()) - {targets[0]}:
                        wound_damage.setdefault(original, set()).add(targets[0])
                for kind, name in zip(kinds, targets):
                    names = owners.setdefault((kind, target_joint), set())
                    if name not in names:
                        if (kind, name) not in rows:
                            rows[kind, name] = block(kind, q(name))
                        rows[kind, name].children.append(leaf(target_joint))
                        names.add(name)
                routes[key] = target_joint
            sphere.head[0] = routes[key]
    # Radius damage can report the skeleton root. Keep any source mapping
    # and use an existing body group only when no location owns the root.
    if root_joint and ("damageGroup", root_joint) not in owners:
        chest = rows.get(("damageGroup", "chest"))
        if chest is not None:
            chest.children.append(leaf(root_joint))
    twitch_names = frozenset(name for kind, name in rows if kind == "twitchGroup")
    return JointGroups("".join(write(row, 2) for row in rows.values()), unsupported, anchors, wound_damage, damaged_volumes, twitch_names)


def _decl(catalog, kind, name):
    asset = catalog.find(kind, name)
    if not asset:
        raise ValueError(f"Missing {kind} {name}")
    return parse(catalog.body(asset).decode("utf-8-sig")).get("edit")


def _conditions(obj):
    return array(obj.get("requiredConditions")) if obj else []


def _collect_sets(graph, links, layers, report):
    nodes = {unquote(o.scalar("name")): o for n in array(graph.get("nodes")) if (o := n.get("object"))}
    starts = [name for name, obj in nodes.items() if obj.scalar("isDefault") == "true"]
    paths = [(name, None, frozenset()) for name in starts]
    selections = {}
    disabled = set()
    while paths:
        name, types, previous = paths.pop()
        if name in previous:
            report["unsupported"].append({"state": name, "reason": "cyclic pain selection"})
            continue
        obj = nodes[name]
        mask = set(unquote(obj.scalar("layersMask", default='""')).split())
        if (mask and not mask.intersection(layers)) or "DISABLED_STATE" in (obj.scalar("debugFlags") or ""):
            continue
        st = obj.find("stateType", "object")
        conditions = _conditions(st)
        for c in conditions:
            kind = unquote(c.scalar("className"))
            if kind == "idAIDamageStateCondition_RequestedPainType":
                requested = tuple(unquote(t.value) for t in array(c.find("object", "painTypes")))
                types = requested if types is None else tuple(t for t in types if t in requested)
                if not types:
                    break
            elif kind == "idAIDamageStateCondition_SelectPainAnim":
                if types is None:
                    report["unsupported"].append({"state": name, "reason": "selection has no restricted pain type"})
                    break
                for typ in types:
                    selections.setdefault(typ, []).extend(array(c.find("object", "animSets")))
                for snippet in array(st.get("onEnterSnippets")):
                    key = unquote(snippet.scalar("object", "blackboardKey"))
                    offset = snippet.scalar("object", "timeOffset")
                    if (unquote(snippet.scalar("className")) == "idAISnippet_DamageState_SetIsPainFromReflectedAttack"
                            and key and offset is not None):
                        op = {"state": name, "key": key, "within_ms": float(offset)}
                        for typ in types:
                            ops = report["reflected_hit_on_enter"].setdefault(typ, [])
                            if op not in ops:
                                ops.append(op)
                    else:
                        report["unsupported"].append({"state": name, "on_enter": source_value(snippet)})
            else:
                report["unsupported"].append({"state": name, "condition": kind})
                break
        else:
            outgoing = sorted((l for l in links if unquote(l.scalar("startNode")) == name),
                              key=lambda l: int(l.scalar("orderIndex", default="0")))
            for link in reversed(outgoing):
                label = unquote(link.scalar("name"))
                conditions = _conditions(link.find("transitionType", "object"))
                if "DISABLED_TRANSITION" in (link.scalar("debugFlags") or ""):
                    report["disabled_links"].append(label)
                    if conditions and all(unquote(c.scalar("className")) == "idAIDamageStateCondition_RequestedPainType"
                                          for c in conditions):
                        requested = set.intersection(*({unquote(t.value) for t in array(c.find("object", "painTypes"))}
                                                       for c in conditions))
                        disabled.update(requested if types is None else requested.intersection(types))
                    continue
                dest = unquote(link.scalar("endNode"))
                if dest not in nodes:
                    report["unsupported"].append({"link": label, "reason": "cross-FSM destination"})
                    continue
                if any(unquote(c.scalar("className")) != "idAIDamageStateCondition_RequestedPainType" for c in conditions):
                    report["unsupported"].append({"link": label, "reason": "unsupported transition condition"})
                    continue
                branch = types
                for c in conditions:
                    options = tuple(unquote(t.value) for t in array(c.find("object", "painTypes")))
                    branch = options if branch is None else tuple(t for t in branch if t in options)
                if branch is None or branch:
                    paths.append((dest, branch, previous | {name}))
    report["disabled_pain_types"] = sorted(disabled.difference(selections))
    return selections


def _object(parent, key, klass, fields):
    row = Node(key, children=[])
    parent.children.append(row)
    wrapper = row.ensure("object")
    wrapper.set("className", q(klass))
    inner = wrapper.ensure("object")
    for k, v in fields.items():
        inner.set(k, v)
    return row, inner


def _pain_cycles(sets, source_web, nodes):
    from mounts.doom_dark_ages.darkages.animation import _destination

    def edges(name):
        outgoing = nodes[name].find("edges")
        return [_destination(name, edge) for edge in outgoing.all("edge")] if outgoing else []

    def is_idle(name, sub=""):
        if name not in nodes:
            return False
        if "AW_CF_IDLE_CYCLE" in nodes[name].find("props").value("customFlags", "").split():
            return True
        group, _, leaf = name.rpartition("/")
        return leaf == "idle" and group != sub and group in ("hands_combat", "hands_relaxed", "combat", "relaxed")

    cycles = []
    for selection in sets:
        if not selection.get("destCycleAnim") or selection.scalar("enabled") == "false":
            continue
        loop = unquote(selection.scalar("destCycleAnim")).removeprefix(source_web + "/")
        if loop not in nodes:
            continue
        sub = loop.rpartition("/")[0]
        exits = [name for name in edges(loop) if name in nodes and name.rpartition("/")[0] == sub
                 and any(is_idle(dest, sub) for dest in edges(name))]
        for row in array(selection.get("anims")):
            enter = unquote(row.scalar("webNode", default='""')).removeprefix(source_web + "/")
            if enter not in nodes or loop not in edges(enter):
                continue
            cycles.append({"enter": enter, "loop": loop, "exit": exits[0] if len(exits) == 1 else None,
                           "exit_candidates": exits, "loop_destinations": edges(loop),
                           "release_destinations": [n for n in edges(exits[0]) if is_idle(n, sub)] if len(exits) == 1 else [],
                           "context_flags": unquote(row.scalar("contextFlags", default='""')).split(),
                           "set_context_flags": unquote(selection.scalar("contextFlags", default='""')).split(),
                           "pain_flags": unquote(selection.scalar("painFlags", default='""')).split(),
                           "damage_directions": unquote(selection.scalar("numDamageDirs", default='""')),
                           "source_row": source_value(row)})
    return cycles


def _pain_graph(graph, links, layers, source_web, web_nodes):
    root = Node("", children=[])
    subgraphs = root.ensure("edit").ensure("subGraphs")
    report = {"disabled_links": [], "unsupported": [], "native": {}, "cycles": {}, "cycle_hosts": {},
              "reflected_hit_on_enter": {}}
    selections = _collect_sets(graph, links, layers, report)
    for typ, sets in selections.items():
        if cycles := _pain_cycles(sets, source_web, web_nodes):
            report["cycles"][typ] = cycles
        if typ not in typeinfo.enum_with("PAIN_NONE"):
            if typ == "PAIN_DAZE" and cycles and all(row["exit"] and row["release_destinations"] for row in cycles):
                report["cycle_hosts"][typ] = "Doomforge source daze meter and Enemy SDK animation cycle"
                continue
            report["unsupported"].append({"pain_type": typ, "reason": "absent from target painType_t",
                                          "selections": [source_value(s) for s in sets]})
            continue
        choices, loop_subweb = [], ""
        for i, item in enumerate(sets):
            where = {"pain_type": typ, "set": i}
            if item.scalar("enabled") == "false":
                continue
            cycle = unquote(item.scalar("destCycleAnim", default='""')).removeprefix(source_web + "/")
            if cycle:
                # 2016 resolves the literal stun_loop leaf inside the pain group's selected subweb.
                sub, _, leaf = cycle.rpartition("/")
                if (typ != "PAIN_STUN_LOOP" or leaf != "stun_loop" or not sub or (loop_subweb and loop_subweb != sub)
                        or not any(r["loop"] == cycle and r["exit"] and r["release_destinations"] for r in cycles)):
                    report["unsupported"].append({**where, "cycle": cycle, "selection": source_value(item)})
                    continue
                loop_subweb = sub
            rows = array(item.get("anims"))
            missing = [unquote(a.scalar("webNode", default='""')) for a in rows
                       if unquote(a.scalar("webNode", default='""')).removeprefix(source_web + "/") not in web_nodes]
            if (not rows and not unquote(item.scalar("motionDir"))) or missing:
                report["unsupported"].append({**where, "missing_web_selections": missing, "selection": source_value(item)})
                continue
            flags = unquote(item.scalar("painFlags", default='""')).split()
            ignore_motion = "PAINFLAG_IGNORE_MOVING" in flags
            flags = [f for f in flags if f not in ("PAINFLAG_IGNORE_MOVING", "PAINFLAG_IGNORE_OPTIONAL_STRING")]
            if cycle:
                flags = [f for f in flags if f != "PAINFLAG_LOOPING_PAIN"]
            extras = set(flags) - vocab.enum_names()
            if extras:
                report["unsupported"].append({**where, "unknown_pain_flags": sorted(extras), "selection": source_value(item)})
                continue
            choices.append((i, item, rows, flags, ignore_motion))
        if not choices:
            continue
        # subwebName restricts which current animation may enter pain. Each webNode names its destination.
        sg, _ = _object(subgraphs, "subGraph", "idDeclAIPainSubGraph",
                        {"name": q(typ.lower()), "painType": q(typ), "subwebName": q(""), "enabled": "true"})
        if loop_subweb:
            report["cycle_hosts"][typ] = "DOOM 2016 native stun_loop in " + loop_subweb
        nodes, target_links = sg.ensure("nodes"), sg.ensure("links")
        names, aliases_by_source = [], {}
        for i, item, rows, flags, ignore_motion in choices:
            name = f"{typ.lower()}_{i}"
            names.append(name)
            node, inner = _object(nodes, "node", "idDeclAIPainNode",
                               {"name": q(name), "internalOnly": "false", "subgraphProxy": "false",
                                "enabled": "true", "fallbackOnly": "false"})
            for key, default in (("motionDir", '""'), ("painFlags", '""'), ("contextFlags", '""'),
                                 ("numDamageDirs", '"DAMAGE_DIR_FRONT_BACK_LEFT_RIGHT"'), ("ignoreAnimTranslation", "false")):
                inner.set(key, item.scalar(key, default=default))
            inner.set("painFlags", q(" ".join(flags)))
            anims = inner.ensure("anims")
            anims.set("num", str(len(rows)))
            for j, row in enumerate(rows):
                a = anims.ensure(f"item[{j}]")
                path = unquote(row.scalar("webNode")).removeprefix(source_web + "/")
                a.set("webNode", q("decls/animweb/body/" + path))
                for key, default in (("stateName", '""'), ("painFlags", '""'), ("contextFlags", '""'),
                                     ("animIndex", "-1"), ("damageDir", '"DAMAGEDIR_FRONT"'), ("optionalString", '""')):
                    a.set(key, row.scalar(key, default=default))
            # The host looks for the exact motion first, then "front" for every moving direction.
            directions = (("stationary", '""'), ("moving", '"front"')) if ignore_motion else ()
            if "PAINFLAG_MOVING" in flags and inner.scalar("motionDir") == '""':
                directions = (("moving", '"front"'),)
            for suffix, motion in directions if rows else ():
                if inner.scalar("motionDir") == motion:
                    continue
                alias = node.copy()
                candidate = alias.find("object", "object")
                candidate.set("name", q(f"{name}_{suffix}"))
                candidate.set("motionDir", motion)
                aliases_by_source.setdefault(name, []).append(alias)
        for aliases in aliases_by_source.values():
            nodes.children.extend(aliases)
        for i, name in enumerate(names):
            aliases = [unquote(a.scalar("object", "object", "name")) for a in aliases_by_source.get(name, ())]
            for start in (name, *aliases):
                linkset = target_links.ensure(start)
                if i + 1 == len(names):
                    continue
                dest = names[i + 1]
                row, _ = _object(linkset, "link", "idDeclAIPainLink",
                                 {"name": q(start + "_to_" + dest), "enabled": "true",
                                  "rejectReason": '"PAINREJECT_TAGS PAINREJECT_TRANSLATION PAINREJECT_NO_NODE"'})
                row.set("startNode", q(start))
                row.set("endNode", q(dest))
        report["native"][typ] = names
    return root, report


def _damage_response(source, catalog):
    named = [(unquote(row.scalar("damageDecl")), float(row.scalar("alpha", default="1")))
             for row in array(source.get("damageDeclMappings")) if row.scalar("damageDecl")]
    parents = {}
    if named:
        for path in catalog.decl_names():
            if path.startswith("damage/"):
                name = path.removeprefix("damage/").removesuffix(".decl")
                text = catalog.body(catalog.find("damage", name)).decode("utf-8-sig")
                parents[name] = unquote(parse(text).scalar("inherit"))
    rows = []
    for name in sorted(parents.keys() | {n for n, _ in named}):
        lineage = set()
        parent = name
        while parent and parent not in lineage:
            lineage.add(parent)
            parent = parents.get(parent)
        for target, multiplier in named:
            if target in lineage:
                rows.append([name, multiplier])
                break
    previous = -1
    for row in array(source.get("damageAlphaMappings")):
        limit = float(row.scalar("maxDamage", default="0"))
        if limit > previous:
            rows.append([limit, float(row.scalar("alpha", default="1"))])
            previous = limit
    return rows


def _twitch(source, aliases, catalog, twitch_groups=()):
    root = Node("", children=[])
    edit = root.ensure("edit")
    report = {"unresolved_aliases": [], "unmapped_settings": [], "native_joint_rows": 0}
    info = source.get("info")
    expected_groups = sorted(set(twitch_groups))
    for k in ("defaultPains", "heavyPains", "staggerVulnerablePains"):
        if not source.get(k):
            continue
        target = source.get(k).copy()
        for section in array(target):
            for direction in array(section.get("damageDirectionGroups")):
                groups = direction.get("jointGroups")
                copied = []
                for joint in array(groups):
                    name = unquote(joint.scalar("aliasName", default='""'))
                    if name not in aliases or joint.get("aliasNames"):
                        report["unresolved_aliases"].append(name)
                        continue
                    joint.remove("info")
                    for old, new in (("blendInMilliseconds", "blendInMs"), ("blendOutMilliseconds", "blendOutMs")):
                        if info and not joint.get(new) and info.scalar(old) is not None:
                            joint.set(new, info.scalar(old))
                    if not joint.get("blendInMs") and joint.scalar("blendOutMs") == "0":
                        joint.set("blendInMs", "50")
                        joint.set("blendOutMs", "100")
                    joint.key = f"item[{len(copied)}]"
                    copied.append(joint)
                if copied and expected_groups:
                    present = {unquote(j.scalar("jointGroupName", default='""')) for j in copied}
                    by_name = {unquote(j.scalar("jointGroupName", default='""')): j for j in copied}
                    for group in expected_groups:
                        if group in present:
                            continue
                        # Match an alias leaf carrying the group name (e.g. .../back for twitchGroup "back"),
                        # else fall back to a torso row or the first valid row.
                        match = next(
                            (j for j in copied
                             if (leaf := unquote(j.scalar("aliasName", default='""')).rsplit("/", 1)[-1]) == group
                             or leaf.startswith(group + "_")),
                            None,
                        ) or by_name.get("spine") or by_name.get("chest") or copied[0]
                        cloned = match.copy()
                        cloned.set("jointGroupName", q(group))
                        cloned.key = f"item[{len(copied)}]"
                        copied.append(cloned)
                        present.add(group)
                groups.children = [Node("num", str(len(copied))), *copied]
                report["native_joint_rows"] += len(copied)
        edit.children.append(target)
    for k in ("maxAlpha", "twitchDelayTime"):
        value = (info.scalar(k) if info and k == "maxAlpha" else None) or source.scalar(k)
        if value is not None:
            edit.set(k, value)
    response = _damage_response(source, catalog)
    if response:
        report["damage_response"] = response
    handled = {c.key for c in edit.children} | {"info", "damageAlphaMappings", "damageDeclMappings"}
    report["unmapped_settings"] = [k.key for k in source.children if k.key not in handled]
    if info:
        report["unmapped_settings"].extend("info." + c.key for c in info.children
                                           if c.key not in {"blendInMilliseconds", "blendOutMilliseconds", "maxAlpha"})
    reasons = {
        "info.maxPlaying": "The native 2016 pain animator refuses a second twitch while the first plays",
        "info.backoffAlpha": "The source applies this bound to overlapping twitches on the same alias",
        "info.maxCurrentAlpha": "The source limits the next weight when active twitches already reach this threshold",
    }
    report["unmapped_detail"] = {
        path: {"source": source_value(source.find(*path.split("."))),
               "reason": reasons.get(path, "No verified 2016 twitch field")}
        for path in report["unmapped_settings"]}
    return root, report


def write_reactions(catalog, behavior, source_web, web_nodes, folder, aliases, twitch_name, pain_fsm, *, twitch_groups=()):
    b = _decl(catalog, "aiBehavior", behavior)
    name = unquote(b.scalar("damageBehaviors", "painGraphFSMName", default='""'))
    config = unquote(b.scalar("aiFSMManagerDeclLayersConfig", default='""'))
    report = {"pain_graph": None, "twitch_pain": None}
    if name:
        matches = []
        candidates = [pain_fsm] if pain_fsm else sorted(n[len("aifsmmanager/"):-5] for n in catalog.decl_names()
                                                        if n.startswith("aifsmmanager/pain_graphs/"))
        for asset_name in candidates:
            source = _decl(catalog, "aiFSMManager", asset_name)
            for g in array(source.get("subGraphs")):
                if g and g.scalar("object", "name") == q(name):
                    matches.append((asset_name, source, g.get("object")))
        if len(matches) != 1:
            raise ValueError(f"Expected one source pain FSM {name}, found {[m[0] for m in matches]}")
        asset_name, source, graph = matches[0]
        configs = [c for c in array(source.get("layersConfigs")) if c.scalar("name") == q(config)]
        if len(configs) != 1:
            raise ValueError(f"Unknown pain layer config {config} on {asset_name}")
        layers = unquote(configs[0].scalar("layersMask")).split()
        root, details = _pain_graph(graph, [l.get("object") for l in array(source.get("links"))], layers, source_web, web_nodes)
        report["pain_selection"] = {"source": asset_name, "layers": layers, **details}
        if details["native"]:
            path = folder / "decls/aipaingraph/body.decl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(write_decl(root), encoding="utf-8")
            report["pain_graph"] = "decls/aipaingraph/body"
    if twitch_name:
        root, report["twitch_selection"] = _twitch(effective_edit(catalog, "twitchPain", twitch_name), aliases, catalog,
                                                   twitch_groups=twitch_groups)
        if report["twitch_selection"]["native_joint_rows"]:
            path = folder / "decls/twitchpain/body.decl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(write_decl(root), encoding="utf-8")
            report["twitch_pain"] = "decls/twitchpain/body"
    return report
