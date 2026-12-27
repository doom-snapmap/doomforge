"""Bind an execution helper's events to its own native wound kits and articulated figure."""

from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from mounts.sdk.core.decl.decltext import Node, parse, quote, unquote, write
from mounts.doom_dark_ages.darkages import animation, effects, gibs, gore, rig
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit, items
from mounts.doom_dark_ages.darkages.sync_assets import _source_events, _write, helper_stem, helper_tracks
from mounts.sdk.doom2016.anim.anim_tracks import retarget


def write_copy(folder, stem, entity, part, *, scope=""):
    prefix = scope + "/" if scope else ""
    from mounts.doom_dark_ages.darkages.brain import _lua
    helper = stem
    if part.get("separate_copy_entity"):
        helper += "_copy"
        _write(folder, "entities/" + helper + ".decl", entity)
    source = Path(__file__).resolve().parents[2] / "sdk/doom2016/lua/sync_wounds.lua"
    _write(folder, "scripts/lib/sync_wounds.lua", source.read_text(encoding="utf-8"))
    client_guard = 'if not (type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true) then\n'
    if part.get("copied_wounds"):
        wound_root = prefix + stem + "/"
        spec = {"wound_root": wound_root, "nodes": [wound_root + key for key in sorted(part["copied_wounds"])],
                "hides": {wound_root + key: meshes for key, meshes in part["copy_hides"].items() if meshes}}
        _write(folder, "scripts/" + stem.rsplit("/", 1)[-1] + "_wounds.lua",
               'api = 1\nlocal wounds = require("sync_wounds")\n' + client_guard +
               "  wounds.bind(" + _lua(prefix + helper) + ", " + _lua(spec) + ")\nend\n")
    if part.get("constraint_groups"):
        defs = [stem] if stem == helper else [stem, helper]
        _write(folder, "scripts/" + stem.rsplit("/", 1)[-1] + "_constraints.lua",
               'api = 1\n' + "".join('owns("entities/' + prefix + d + '")\n' for d in defs) +
               'local wounds = require("sync_wounds")\n' + client_guard +
               "".join("  wounds.bind_breaks(" + _lua(prefix + d) + ")\n" for d in defs) + "end\n")


def read_helper(catalog, source, tree, tracks, draws, copied_sources=()):
    container, wounds = effects._wounds(catalog, source)
    selected, commands, breaks = {}, {}, {}
    spawn_destructibles = set()
    for clip in tracks:
        for row in _source_events(tree, clip):
            if not row["enabled"]:
                continue
            if row["event"] == "ae_goreEnableByName":
                key = unquote(row["args"][0][1])
                flags = [value for _, value in row["args"][1:]]
                if len(flags) > 2 or any(value not in ("true", "false") for value in flags):
                    raise ValueError(f"Invalid gore spawn flags on {clip}/{key}")
                if flags[1:] == ["true"]:
                    raise ValueError(f"Unconverted wound spawn suppression on {clip}/{key}")
                if not flags or flags[0] == "false":
                    spawn_destructibles.add(key)
                matches = [v for n,v in wounds.items() if n.rsplit("/",1)[-1] == key]
                if len(matches) != 1:
                    raise ValueError(f"Expected one wound named {key} on {clip}")
                selected[key] = matches[0]
                commands[row["event_id"]] = ("ae_goreEnableByName", [("string", quote(key))])
            elif row["event"] == "ae_enableRagdollSync":
                commands[row["event_id"]] = ("ae_aFBeginSync", [])
            elif row["event"] == "ae_breakConstraintGroup":
                group, impulse = row["args"]
                if any(float(v) for v in impulse[1].strip("() ").split()):
                    raise ValueError(f"Unconverted ragdoll impulse on {clip}/{group[1]}")
                breaks[row["event_id"]] = unquote(group[1])
            elif row["event"] == "ae_startRagdoll":
                commands[row["event_id"]] = ("ae_aFStart", [])
    if not container and not commands and not breaks:
        return {}
    kits = effects._kits(tree).get(2, {})
    wanted = set(copied_sources)
    copies = {path.rsplit("/", 1)[-1]: wound for path, wound in wounds.items() if path in wanted}
    requested = dict.fromkeys(key for wound in (*selected.values(), *copies.values())
                              for key in gore._values(wound.get("visuals", {}).get("meshKits")))
    members = {k: [d.name for d in draws if d.name in kits.get(k, ()) or d.name.split("$",1)[0] in kits.get(k, ())]
               for k in requested}
    return {"gore_container": container["name"] if container else None,
            "event_commands": commands, "break_groups": breaks, "event_wounds": selected,
            "event_kits": members, "copied_wounds": copies, "spawn_destructibles": sorted(spawn_destructibles)}


def _cap_groups(defaults, draws, part):
    visible = {d.name for d in defaults}
    by_kit = part["event_kits"]
    event_kits = {k for w in part["event_wounds"].values() for k in gore._values(w["visuals"].get("meshKits"))}
    events, copied = [], defaultdict(list)
    for draw in draws:
        if draw.name in visible:
            continue
        keys = tuple(sorted(k for k, names in by_kit.items() if draw.name in names))
        if event_kits.intersection(keys):
            events.append((draw, keys))
        elif keys:
            copied[keys].append(draw)
    return events, copied


def transfer_caps(catalog, executions, source_wounds):
    entities, clips, copy_models = helper_tracks(c for ex in executions for c in ex["casts"])
    for model in sorted(copy_models):
        decl, path = model_binding(catalog, model)
        text = decl.decode("utf-8-sig")
        _, draws = load_rigged_lod0(catalog, catalog.find("baseModel", path))
        source = actor_edit(catalog, actor_inheritance(catalog, entities[model])[0])
        part = read_helper(catalog, source, parse(text), sorted(clips[model]), draws, source_wounds)
        if part.get("copied_wounds"):
            _, groups = _cap_groups(default_surfaces(draws, text), draws, part)
            for caps in groups.values():
                yield from caps


def copied_model(model, defaults, draws, part, source_skin, refs):
    from mounts.doom_dark_ages.darkages.render_parts import packed_groups

    by_kit = part["event_kits"]
    allowed = {k for w in part["copied_wounds"].values() for k in gore._values(w["visuals"].get("meshKits"))
               if by_kit.get(k)}
    groups = defaultdict(list)
    for draw in defaults:
        for piece, mask in source_skin.select(draw, allowed):
            groups[piece.material, mask].append(piece)
    result, hides, provenance = [], defaultdict(list), {}
    for (_, mask), pieces in groups.items():
        for draw, sources in packed_groups(pieces):
            result.append(draw)
            for key in mask:
                hides[key].append(draw.name)
            provenance[draw.name] = sources

    events, switched = _cap_groups(defaults, draws, part)
    targets = defaultdict(list)
    for draw, keys in events:
        result.append(draw)
        for key in keys:
            targets[key].append(draw.name)
    caps = [d for ds in switched.values() for d in ds]
    cap_ref = None
    if caps:
        tiles, cap_ref = refs.tiles, refs[gore.CAP_MATERIAL]
        for material, extent in gore.cap_repeat(caps).items():
            if (material not in tiles or not np.all(tiles[material].repeat >= extent) or
                    not refs.covers(material, [d for d in caps if d.material == material], packed=True)):
                raise ValueError(f"Missing shared wound texture coverage for {model}: {material}")
        for i, (keys, members) in enumerate(switched.items()):
            name = f"wound_transfer_{i}"
            result.append(gore.merge_cap_draws(name, members, tiles))
            provenance[name] = [d.name for d in members]
            for key in keys:
                targets[key].append(name)
    part["event_kits"] = dict(targets)
    part["copy_hides"] = {w: sorted({n for k in gore._values(src["visuals"].get("meshKits")) for n in hides[k]})
                          for w, src in part["copied_wounds"].items()}
    part["copied_skin_triangles"] = {w: sum(len(d.indices)//3 for d in result if d.name in names)
                                      for w, names in part["copy_hides"].items()}
    part["source_pieces"] = provenance
    return tuple(result), cap_ref


def _bind_breaks(catalog, tree, ragdoll, skeleton, part):
    requested = part.get("break_groups")
    if not requested:
        return
    tag = ragdoll.constraints
    native_names = {n.casefold(): n for n in skeleton.joint_names}
    lookup = {}
    for row in tag.objects("hknpConstraintCinfo"):
        child, = tag.read(row, "Q", "bodyA")
        source = tag.string(row, "name")
        if source in lookup:
            raise ValueError(f"Ambiguous ragdoll constraint {source}")
        lookup[source] = native_names[ragdoll.bodies[child][0]]
    components = items(edit(catalog, "rigs", unquote(tree.scalar("edit", "rigDecl"))).get("components"))
    groups = {}
    for node in components:
        if unquote(node.scalar("className")) != "idRigRagdollComponent":
            continue
        table = node.find("object", "constraintGroups")
        for group in table.children if table else ():
            groups[unquote(group.key)] = [lookup[unquote(n.value)] for n in items(group)]
    for event, group in requested.items():
        if not groups.get(group):
            raise ValueError(f"Missing execution constraint group {group}")
        part["event_commands"][event] = [("ae_notify", [("string", quote("afbreak:" + joint))])
                                         for joint in groups[group]]
    part["constraint_groups"] = {key: groups[key] for key in sorted(set(requested.values()))}


def write_helper(catalog, folder, salt, name, tree, skeleton, tracks, part, *, stem=None, visual_only=False):
    stem = stem or helper_stem(name)
    graph, nodes, links = gore.wound_graph("event_group")
    fields = {}
    for key, src in {**part.get("copied_wounds", {}), **part["event_wounds"]}.items():
        file = "decls/gorewounds/" + stem + "/" + key
        wound = Node("", children=[])
        content = wound.ensure("edit")
        flags = ["WOUND_FLAGS_NON_DAMAGE_TRIGGERED"]
        if "WOUND_FLAGS_ALLOW_WHEN_ALIVE" in src.get("woundFlags", "").split():
            flags.append("WOUND_FLAGS_ALLOW_WHEN_ALIVE")
        content.set("woundFlags", quote(" ".join(flags)))
        visuals = src.get("visuals", {})
        output = content.ensure("visuals")
        gore._list(output, "meshKits", [kit for kit in gore._values(visuals.get("meshKits")) if part["event_kits"].get(kit)])
        fired_here = key in part["event_wounds"]
        if fired_here and not visual_only and (tag := visuals.get("goreSpray", {}).get("tagJoint")):
            output.ensure("goreSpray").set("tagJoint", quote(tag))
        if key in part["spawn_destructibles"] and any(row.get("decl") for row in gore._values(src.get("destructibles"))):
            raise ValueError(f"Unconverted execution wound destructible in {name}/{key}")
        for field in ("totalDamageRequiredToGore", "frameDamageRequiredToGore"):
            content.ensure("damageRequirements").set(field, "0")
        gore.wound_node(nodes, links, key, file, False)
        _write(folder, file + ".decl", write(wound))
    if nodes.children:
        path = "decls/goregraph/" + stem
        _write(folder, path + ".decl", write(graph))
        fields["goreComponent"] = {"goreGraph": path}
    if not visual_only and any(cmd[0] == "ae_aFStart" for cmd in part["event_commands"].values()):
        r = gibs.read_ragdoll(catalog, tree)
        if not r:
            raise ValueError(f"The execution model {name} needs a sourced figure")
        _bind_breaks(catalog, tree, r, skeleton, part)
        path = "decls/articulatedfigure/" + stem
        text, constraints = gibs._figure(r, skeleton, "meshes/" + stem + ".md6", folder=folder)
        _write(folder, path + ".decl", text)
        target = f"md6/mods/{salt}/{stem}.md6skl"
        clip = tracks[0]
        asset = catalog.find("anim", clip) or catalog.level_assets("anim", {clip})[clip.casefold()]
        base = animation.cook_animation(catalog, clip, target, rig.skeleton_crc(skeleton), asset=asset,
                                        joint_projection=({}, {}))
        pose = "animations/" + stem + "_bind"
        _write(folder, pose + ".bmd6anim", retarget(base, {}, target.encode(), rig.skeleton_crc(skeleton)))
        fields["afProperties"] = {"articulatedFigure": path}
        part.update(ragdoll_pose=pose + ".md6anim", ragdoll={"resource": r.resource, "bodies": len(r.bodies),
                                                               "constraints": len(constraints), "gravity_factor": r.gravity_factor})
    fields.setdefault("fadeAndRemoval", {
        "fadeAfterMS": 4000,
        "removeAfterMS": 1000,
        "fxCondition": "FX_START_DEATH_2",
    })
    part.update(entity_fields=fields, entity_class="idGoreEntity",
                kits=gore.md6_gore_kits(None, SimpleNamespace(kits=part["event_kits"])))
