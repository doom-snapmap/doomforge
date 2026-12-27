"""Extract an actor, its immediate dependencies, and its mounted model."""

import json

from mounts.sdk.core import cachefs, paths
from mounts.sdk.core.decl.decltext import parse, write
from mounts.sdk.core.extract import publish
from mounts.sdk.core.objects import ObjectStore
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.read.decls import decode_entity_def, decl_hash
from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton


def actor_inheritance(catalog, name, record=None):
    parents = {}
    chain = []
    seen = set()
    model = model_owner = codex = None
    while name:
        if name in seen:
            raise SourceError(f"Cyclic entityDef inheritance at {name}.")
        seen.add(name)
        actor = catalog.find("entityDef", name)
        if actor is None:
            raise SourceError(f"Could not resolve entityDef {name} in the mounted Dark Ages archives.")
        body = catalog.body(actor)
        if record is not None:
            record("entityDef", name, body)
        entity = decode_entity_def(body)
        chain.append(name)
        if model is None:
            model = entity.runtime_string("renderModelInfo", "model")
            if model is not None:
                model_owner = name
        if codex is None:
            key = entity.runtime_reference_hash("aiConstants", "aiDeathCodex")
            if key is not None:
                refs = actor.archive.dependencies_for(actor.entry)
                matches = {d.name for d in refs if d.asset_type == "collectibles" and decl_hash(d.asset_type, d.name) == key}
                if len(matches) > 1:
                    raise SourceError(f"Ambiguous codex reference on {name}.")
                codex = {"hash": f"{key:016x}", "name": next(iter(matches), None), "declared_by": name}
        if not entity.parent_hash:
            break
        if not parents:
            for (kind, _), asset in catalog.assets.items():
                if kind == "entitydef":
                    entry = asset.entry
                    path = entry.name
                    key = decl_hash(entry.asset_type, path)
                    if key in parents and parents[key] != path:
                        raise SourceError(f"Ambiguous entityDef hash for {path} and {parents[key]}.")
                    parents[key] = path
        name = parents.get(entity.parent_hash)
        if name is None:
            raise SourceError(f"Missing entityDef parent {entity.parent_hash:016x} for {chain[-1]}.")
    return chain, model, model_owner, codex


def model_binding(catalog, model):
    decl = catalog.find("modelSkinned", model)
    if decl is None:
        raise SourceError(f"Model binding {model} has no mounted modelSkinned declaration.")
    body = catalog.body(decl)
    tree = parse(body.decode("utf-8-sig"))
    if tree.scalar("inherit"):
        from mounts.doom_dark_ages.darkages.read.presentation import edit

        tree.children = [edit(catalog, "modelSkinned", model)]
        tree.children[0].key = "edit"
        body = write(tree).encode("utf-8")
    value = tree.scalar("edit", "model")
    return body, json.loads(value) if value else None


def extract_actor(catalog, name, store):
    assets = {}

    def record(kind, path, body=None):
        key = kind.casefold(), path.casefold()
        if key in assets:
            return assets[key]
        row = {"type": kind, "name": path}
        assets[key] = row
        match = catalog.find(kind, path)
        if match is None:
            row["status"] = "absent-from-mounted-archives"
            return row
        entry = match.entry
        row.update(archive=match.archive.path.name, index=entry.index, resource_type=entry.asset_type,
                   resource_name=entry.name, resource_version=entry.resource_version, stream_hash=f"{entry.stream_hash:016x}")
        row["references"] = [{"type": d.asset_type, "name": d.name} for d in match.archive.dependencies_for(entry)]
        if entry.compression not in (0, 2):
            row.update(status="unsupported-inline-encoding", compression=entry.compression)
            return row
        if body is None:
            body = catalog.body(match)
        row.update(status="extracted", **store.put(body))
        if entry.asset_type == "skeleton" and entry.resource_version == 29:
            rig = parse_skeleton(body)
            row["rig"] = {"joints": len(rig.joint_names), "roots": rig.parents.count(-1),
                          "channels": len(rig.channel_names), "groups": list(rig.group_names),
                          "max_inverse_bind_error": rig.max_inverse_bind_error()}
        return row

    chain, model, owner, codex = actor_inheritance(catalog, name, record)
    root = assets[("entitydef", name.casefold())]
    for ref in root["references"]:
        record(ref["type"], ref["name"])
    if codex and codex["name"]:
        record("collectibles", codex["name"])
    geometry = {"model": model, "declared_by": owner}
    if model:
        _, mesh = model_binding(catalog, model)
        record("modelSkinned", model)
        record("binarymd6def", model)
        if mesh:
            geometry["mesh"] = mesh
            mesh_row = record("baseModel", mesh)
            geometry["skeletons"] = []
            for ref in mesh_row.get("references", []):
                record(ref["type"], ref["name"])
                if ref["type"].casefold() == "skeleton":
                    geometry["skeletons"].append(ref["name"])
    return {"entity": name, "inheritance": chain, "death_codex": codex, "model_binding": geometry,
            "direct_reference_count": len(root["references"]), "assets": list(assets.values())}


def run(pkg, args, catalog) -> int:
    name = pkg.source.get("entity")
    if not isinstance(name, str) or not name:
        raise SourceError(f"{pkg.name} needs source.entity to select its Dark Ages gameplay actor.")
    final = paths.sources(pkg.id)
    manifest = "inventory.extract.json"
    with cachefs.build_lock(final), paths.work_directory() as tmp:
        work = tmp / "new"
        with paths.extracting(final, work):
            store = ObjectStore(paths.objects(pkg.id))
            result = extract_actor(catalog, name, store)
            report = {"schema": "mounts.doom_dark_ages.darkages.actor-sources.v1", "package": pkg.id,
                      "game": pkg.source["game"], "scope": pkg.source.get("resource_group", "common"), "archives": catalog.archives,
                      "decoder": catalog.decoder.identity.receipt(), **result}
            raw = work / manifest
            raw.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        publish(final, tmp, args.inventory)
    print(f"{pkg.name}: {result['direct_reference_count']} direct references, {store.written} distinct source objects.")
    unresolved = sum(row["status"] != "extracted" for row in result["assets"])
    if unresolved:
        print(f"Referenced assets without an extracted body: {unresolved} (see inventory).")
    print(f"Source inventory: {final / manifest}")
    if not args.no_convert:
        print("Dark Ages extraction currently produces source assets only.")
    return 0
