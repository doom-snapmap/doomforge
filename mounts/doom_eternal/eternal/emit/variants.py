"""Bind a shared mesh and its inherited MD6 definitions to the skin baked into this member.

The source applies a remap per instance. In the host the draw surfaces (and
sometimes the wound cuts) already differ in the cooked model. Bind these
resources together after the model stages and before sharing the pack files.
An IK bake can change a shared skeleton and every clip that uses it. The
player's sync additions and unchanged game rigs keep their shared names.
"""

import re
from dataclasses import replace

from mounts.doom_eternal.eternal.read.md6def import md6_chain, mesh_of
from mounts.doom_eternal.eternal.rules.model.kits import skin_prefix
from .base import EmitError


# A short FK graph name can also identify a motion graph and a faction.
# Bind only references of the right type. The sync module stores the local
# helper graph name without a salt, unlike the cooked entity declaration.
_REFS = {"fkgraph": "fkgraph", "animweb": "animweb", "animwebs": "animweb", "aideathcodex": "codex",
         "fxdecl": "fx",
         "goregraph": "goregraph", "graph": "goregraph", "articulatedfigure": "articulatedfigure"}
_FIELD = re.compile(rb'\b(' + b"|".join(k.encode() for k in _REFS)
                    + rb')(?:\[\d+\])?"?\s*[:=]\s*"([\w./$-]+)"', re.I)
_WEB_NODE = re.compile(rb'\b(?:webNode|webPath|syncAnim|entranceAnimPath|thirdPersonFallbackAnim|item\[\d+\])'
                       rb'\s*=\s*"([\w./$-]+)"', re.I)
_SYNC_BODY = re.compile(rb'\bclass\s*=\s*"id(?:Sync|Gore)Entity"', re.I)
_HELPER_KEY = re.compile(rb'\[\s*"([\w./$-]+)"\s*\]\s*=\s*\{\s*graph\s*=')


def _bind_rig(member, prefix, names, paths):
    """Keep the sampled knee plane and additive reference of this particular bake."""
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container, serialize_2016
    from mounts.sdk.doom2016.model import md6_codec

    if not member.report.get("leg_rig", {}).get("carried"):
        return
    base = member.recipe["skeletons"][0]
    base_path = member.names.skeleton_path(base)
    if not dict.__contains__(member.files, base_path):
        raise EmitError(f"no local skeleton for baked skin {base}")
    root = member.names.prefix
    old = member.names.salted(base)
    new = old.replace(root, root + prefix, 1)
    names[old.lower()] = new
    paths[base_path] = member.names.skeleton_path(new)
    for key, asset in member.files.items():
        if asset.kind == "mesh":
            model = md6_codec.parse_mesh(asset.body)
            if model.skeleton_name == old.encode():
                model.skeleton_name = new.encode()
                member.files[key] = replace(asset, body=md6_codec.serialize_mesh(model))
        elif asset.kind == "anim":
            clip = parse_container(asset.body)
            if clip["skel"] != old.encode():
                continue
            path = member.names.salted(asset.source)
            target = path.replace(root, root + prefix, 1)
            if key != member.names.anim_path(path):
                raise EmitError(f"clip {asset.source} is stored at {key}")
            names[path.lower()] = target
            paths[key] = member.names.anim_path(target)
            body = serialize_2016(clip["ts_anim"], clip["ts_skel"], new.encode(), clip["tb"],
                                  clip["nb"], clip["blob"], clip["trailing"])
            member.files[key] = replace(asset, body=body)


def bind_skin(member):
    prefix = skin_prefix(member.owner)
    root = member.names.prefix
    names = {}
    paths = {}
    _bind_rig(member, prefix, names, paths)
    # Removing an armor surface changes cut meshes even when the material
    # on every remaining surface is identical to its parent's.
    for mesh in dict.fromkeys((*member.report["material_remaps"], *member.report.get("missing_armor", {}))):
        old = member.names.salted(mesh)
        new = old.replace(root, root + prefix, 1)
        names[old.lower()] = new
        paths[member.names.mesh_path(mesh)] = member.names.mesh_path(new)

    primary = member.names.salted(member.recipe["entity"]["model"])
    # A shared sync coordinator names the combatant as a participant and
    # its helpers bind that combatant's cut meshes, physics and wound graphs.
    # Keep already distinct entity names. Rebind exact shared names both in
    # the declarations and in the relative-keyed helper table used at spawn.
    helpers = {}
    for key, carried in member.files.items():
        if not key.startswith("generated/decls/entitydef/") or key not in getattr(member.files, "base", {}):
            continue
        if not _SYNC_BODY.search(carried.body):
            continue
        name = key.removeprefix("generated/decls/entitydef/").removesuffix(".decl")
        if not name.startswith(root):
            continue
        local = name.removeprefix(root)
        helpers[local] = prefix + local
        names[name] = root + prefix + local
        paths[key] = member.names.decl_path("entitydef", names[name])

    def helper_key(match):
        name = match[1].decode()
        return match[0].replace(match[1], helpers.get(name, name).encode())

    models = {path.removeprefix("generated/decls/md6def/").removesuffix(".decl"): carried.body.decode()
              for path, carried in member.files.items() if path.startswith("generated/decls/md6def/")}
    for model in models:
        if model == primary or model.endswith("_snapeditor.md6"):
            continue
        mesh = mesh_of(md6_chain(models.get, model))
        if mesh and mesh.lower() in names:
            new = model.replace(root, root + prefix, 1)
            names[model.lower()] = new
            paths[member.names.decl_path("md6def", model)] = member.names.decl_path("md6def", new)

    # A cut graph can share an Eternal FX name with a differently equipped
    # body. Each kit prunes its own effects. Leave unrelated FX shared.
    gore_fx = {match[2].decode().lower() for c in member.files.values()
               if c.path.startswith("generated/decls/goregraph/")
               for match in _FIELD.finditer(c.body) if match[1].lower() == b"fxdecl"}
    graphs = {}
    for carried in member.files.values():
        if carried.kind != "decl" or not carried.path.startswith("generated/decls/"):
            continue
        kind, _, name = carried.path.removeprefix("generated/decls/").removesuffix(".decl").partition("/")
        if kind not in _REFS.values() or not name.startswith(root):
            continue
        if kind == "fx" and name.lower() not in gore_fx:
            continue
        if kind == "animweb" and name.endswith("_snapeditor"):
            continue
        local = name.removeprefix(root)
        if kind == "goregraph" and local == "ai/" + member.owner:
            continue
        target = root + prefix + local
        graphs.setdefault(kind, {})[name.lower()] = target
        paths[carried.path.lower()] = member.names.decl_path(kind, target)

    def graph_ref(match):
        field, name = (g.decode().lower() for g in match.groups())
        kind = _REFS[field]
        salted = name.startswith(root)
        value = graphs.get(kind, {}).get(name if salted else root + name)
        if not value:
            return match[0]
        return match[0][:match.start(2) - match.start()] + (value if salted else value[len(root):]).encode() + b'"'

    def web_node(match):
        # A web node is a path *under* the web. Other fields may share
        # the same directory (notably a child model's entityDef).
        name = match[1].decode()
        for web, target in graphs.get("animweb", {}).items():
            if name.lower().startswith(web + "/"):
                return match[0].replace(match[1], (target + name[len(web):]).encode())
        return match[0]

    token = re.compile(rb"(?<![\w./$-])(?:md6/)?" + re.escape(root.encode()) + rb"[\w./$-]+", re.I)

    def rewrite(match):
        name = match[0].decode()
        return names.get(name.lower(), name).encode()

    for old, carried in list(member.files.items()):
        path = paths.get(old, carried.path)
        body = carried.body
        if carried.kind in ("edit", "decl", "script"):
            body = token.sub(rewrite, body)
            if helpers and carried.kind == "script":
                body = _HELPER_KEY.sub(helper_key, body)
            if graphs and (carried.kind == "script" or "/decls/entitydef/" in path or "/decls/goregraph/" in path):
                body = _FIELD.sub(graph_ref, body)
            if graphs.get("animweb") and path.startswith(("generated/decls/entitydef/", "generated/decls/aibehavior/",
                                                          "generated/decls/aipaingraph/", "generated/decls/fkgraph/")):
                body = _WEB_NODE.sub(web_node, body)
        if old != path.lower():
            if path.lower() in member.files:
                raise EmitError(f"duplicate model variant {path}")
            del member.files[old]
        if body is not carried.body or path != carried.path:
            member.files[path.lower()] = replace(carried, path=path, body=body)
    for suffix in (".sync-expected.json", ".gore-expected.json"):
        path = member.side.with_name(member.side.name + suffix)
        if path.is_file():
            path.write_bytes(_FIELD.sub(graph_ref, token.sub(rewrite, path.read_bytes())))
    member.report["skin_bindings"] = names
    member.report["skin_graphs"] = graphs
