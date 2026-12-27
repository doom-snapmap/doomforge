"""Cook source projectile render models independently of collision and particle geometry."""

from dataclasses import replace
from hashlib import sha256
import json

from mounts.sdk.core.decl.decltext import quote, unquote
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.materials import write_body_materials
from mounts.doom_dark_ages.darkages.model import build_editor_model
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.doom_dark_ages.darkages.read.static_model import lod0
from mounts.doom_dark_ages.darkages.sync_materials import _image, _store_image


def write(catalog, folder, salt, source, graphs):
    name = unquote(source.scalar("renderModelInfo", "model", default='""'))
    if not name or name == "NULL":
        return {"source_model": None}
    remaps = {unquote(r.scalar("from", default='""')): unquote(r.scalar("to", default='""'))
              for r in items(source.find("renderModelInfo", "materialRemap"))}
    graph_remaps, parms = {}, {}
    for graph in graphs:
        for op in graph["operations"]:
            if op["phase"] == "travel":
                graph_remaps.update(op.get("remap", {}))
                parms.update(op.get("render_parms", {}))
    def resolved(material):
        return graph_remaps.get(material, remaps.get(material, remaps.get("", material)))

    result = {"source_model": name, "material_remaps": remaps, "graph_remaps": graph_remaps, "render_parameters": parms}
    if not catalog.find("modelSkinned", name):
        asset = catalog.find("model", name.removesuffix(".idasset") + ".lwo") if name.endswith(".idasset") else None
        if asset:
            mats = [r.name for r in asset.archive.dependencies_for(asset.entry) if r.asset_type == "material2"]
            result["source_materials"] = mats
            result["hidden"] = bool(mats) and all(resolved(m) == "textures/common/nodraw" for m in mats)
            if result["hidden"]:
                return result
            mesh = asset.entry.name
            default = lod0(catalog, asset)
        else:
            result["unsupported"] = "unresolved render model"
            return result
    else:
        definition, mesh = model_binding(catalog, name)
        _, surfaces = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        default = default_surfaces(surfaces, definition.decode("utf-8-sig"))
    if not salt:
        raise ValueError(f"Writing physical projectile model {name} requires its package salt")
    # Projectile declaration binds a render model without starting a skeletal animation.
    if any(source.get(k) for k in ("animWeb", "initialAnim")):
        raise ValueError(f"Projectile {name} needs an animated model")
    signature = json.dumps([name, parms, graph_remaps, remaps], sort_keys=True, separators=(",", ":"))
    family = "projectile_" + sha256(signature.encode()).hexdigest()[:12]
    draws = [replace(s, material=resolved(s.material)) for s in default]
    draws = [s for s in draws if s.material != "textures/common/nodraw"]
    if not draws:
        return {**result, "hidden": True}
    mapping, layers = {}, []
    materials = {}
    for mat in sorted({s.material for s in draws}):
        decl = edit(catalog, "material2", mat)
        opaque = unquote(decl.scalar("Passes", "MATERIALPASS_OPAQUE", "prog", default='""'))
        blend = unquote(decl.scalar("Passes", "MATERIALPASS_BLEND", "prog", default='""'))
        if blend != "emissive" or (opaque and decl.find("RenderLayers", "item[0]", "parms", "albedo")):
            layers.extend(s for s in draws if s.material == mat)
            materials[mat] = {"source_program": opaque or blend}
            continue
        p = decl.get("Parms")
        image, original = _image(catalog, p, "surfaceemissivemask")
        texture = _store_image(folder, image, [original, "projectile-emission"])
        color = [float(p.scalar("surfaceemissivecolor", k, default="1")) for k in "xyz"]
        if p.scalar("enableinstanceemissivecolor") == "1" and "instanceemissivecolor" in parms:
            color = parms["instanceemissivecolor"][:3]
        gain = parms.get("instanceemissivescale") if parms.get("overridematerialemissivescale") else None
        gain = float(p.scalar("surfaceemissivescale", default="1")) if gain is None else gain
        stem = family + "/emission_" + sha256(mat.encode()).hexdigest()[:10]
        out = folder / ("materials/" + stem + ".decl")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("{\nstageprogram\tbasicemissivetwosidescroll\ntransmap\t" + quote(texture) +
                       "\ncolor2\t{ %g, %g, %g, 1 }\nfactor\t%g\nscrollspeed\t{ 0, 0, 0, 0 }\n}\n" % (*color, gain), encoding="utf-8")
        mapping[mat] = f"mods/{salt}/{stem}"
        materials[mat] = {"source_program": blend, "target_program": "basicemissivetwosidescroll", "image": original,
                          "color": color, "gain": gain, "untranslated": "source tiled-mask modulation and flow displacement"}
    if layers:
        mapping.update(write_body_materials(catalog, layers, folder, salt, family=family, projectile=True))
    stem = "meshes/projectiles/" + family
    out = folder / (stem + ".bmodel")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(build_editor_model(draws, mapping))
    result.update(target=stem + ".lwo", mesh=mesh, triangles=sum(len(s.indices) // 3 for s in draws),
                  draws=[s.name for s in draws], materials=materials)
    return result
