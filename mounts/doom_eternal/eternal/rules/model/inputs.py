"""Resolve a port's model inputs from its selected entity and model declarations."""
from mounts.sdk.core import package, paths
from mounts.doom_eternal.eternal.read.decls import EternalDecls
from mounts.doom_eternal.eternal.read.md6def import md6_chain, mesh_of
from mounts.doom_eternal.eternal.rules.animation.table import load_table
from mounts.doom_eternal.eternal.rules.model.kits import entity_model


def _selected_models(recipe, tree):
    demon = recipe["demon"]
    entity = package.load(demon).source["entity"]
    primary = entity_model(tree, entity)
    if not primary:
        raise ValueError(f"{demon}: source entity {entity} names no model")
    models = [primary]
    if recipe.get("animlayer_table"):
        table = load_table(paths.resolve(recipe["animlayer_table"], demon), demon)
        models.extend(table.need("md6def_sources"))
    return list(dict.fromkeys(models))


def model_inputs(recipe, inventory, src=None):
    if {"meshes", "skeletons", "md6defs", "mesh_material_keep"} <= recipe.keys():
        return recipe
    out = dict(recipe)
    out.setdefault("mesh_material_keep", ["_emptyname", "textures/common/nodraw"])
    if {"meshes", "skeletons", "md6defs"} <= out.keys():
        return out
    if src is None and ("md6defs" not in out or "skeletons" not in out):
        src = EternalDecls(inventory)
    demon = out["demon"]
    if "md6defs" not in out:
        models = _selected_models(out, lambda t, n: src.tree(t, n) if src.has(t, n) else None)

        def read(name):
            return src.text("md6def", name) if src.has("md6def", name) else None

        defs = {}
        for name in models:
            mesh = mesh_of(md6_chain(read, name))
            if not mesh:
                raise ValueError(f"{demon}: source model {name} names no mesh in the closure")
            dest = out["entity"]["model"] if name == models[0] else name.removeprefix("md6def/")
            if dest in defs:
                raise ValueError(f"{demon}: both {defs[dest]['source']} and {name} select output model {dest}")
            defs[dest] = {"mesh": mesh, "source": name}
        if "meshes" in out:
            selected = {m.lower() for m in out["meshes"]}
            for name, row in defs.items():
                if row["mesh"].lower() not in selected:
                    raise ValueError(f"{demon}: model {name} needs mesh {row['mesh']} outside the selected meshes")
        out["md6defs"] = defs
    if "meshes" not in out:
        out["meshes"] = list(dict.fromkeys(row["mesh"] for row in out["md6defs"].values()))
    if "skeletons" not in out:
        by_name = {a["name"].lower(): a for a in src.assets if a.get("mesh")}
        skeletons = []
        for mesh in out["meshes"]:
            row = by_name.get(mesh.lower())
            if not row or not row["mesh"].get("skeleton"):
                raise ValueError(f"{demon}: no skeleton for mesh {mesh} in the closure")
            skeletons.append(row["mesh"]["skeleton"])
        out["skeletons"] = list(dict.fromkeys(skeletons))
    return out


def gore_models(recipe, gore):
    """Resolve legacy short model keys once. Gore containers then match the full source declaration."""
    carried = set()
    selected = None
    for target, row in recipe.get("md6defs", {}).items():
        name = row.get("source") or target
        if "source" in row or "/" in name:
            carried.add(name.lower().removeprefix("md6def/"))
            continue
        candidates = [n for n in gore.names("md6def") if n.rsplit("/", 1)[-1].lower() == target.lower()]
        mesh = row["mesh"].lower()
        matched = [n for n in candidates if (mesh_of(gore.md6def_chain(n)) or "").lower() == mesh]
        if target == recipe["entity"]["model"] or len(matched) > 1:
            if selected is None:
                selected = _selected_models(recipe, lambda t, n: gore.decl(t, n) if gore.has_decl(t, n) else None)
            if target == recipe["entity"]["model"]:
                matched = [selected[0]] if (mesh_of(gore.md6def_chain(selected[0])) or "").lower() == mesh else []
            else:
                matched = [n for n in matched if n in selected] or matched
        if len(matched) > 1:
            raise ValueError(f"{recipe['demon']}: model {target} matches multiple source declarations: {matched}")
        carried.update(n.lower().removeprefix("md6def/") for n in matched)
    return carried
