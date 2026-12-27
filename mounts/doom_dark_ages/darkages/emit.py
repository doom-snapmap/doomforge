"""Build the source actor's intact appearance as a static SnapMap prop."""

import json

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.sdk.doom2016.modfolder import preview


def codex_portrait(catalog, codex):
    from mounts.doom_dark_ages.darkages.read.image import read_mip

    if not codex or not codex["name"]:
        return None
    asset = catalog.find("collectibles", codex["name"])
    if asset is None:
        return None
    decl = parse(catalog.body(asset).decode("utf-8-sig"))
    value = decl.scalar("edit", "collectible", "object", "codexImage")
    if not value:
        return None
    path = json.loads(value).casefold()
    candidates = [image for (kind, name), image in catalog.assets.items()
                  if kind == "image" and name.partition("$")[0] == path]
    if len(candidates) > 1:
        candidates = [image for image in candidates if "mtlkind=ui" in image.entry.name.casefold().split("$")]
    if len(candidates) != 1:
        raise SourceError(f"The source codex image {path} has {len(candidates)} matching UI images.")
    return read_mip(catalog, candidates[0], max_side=512)


def emit_editor_preview(adapter, pkg, destination):
    from mounts.doom_dark_ages.darkages.materials import write_body_materials
    from mounts.doom_dark_ages.darkages.model import build_editor_model
    from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_lod0

    entity = pkg.source.get("entity")
    if not isinstance(entity, str) or not entity:
        raise SourceError(f"{pkg.name} needs source.entity to select its Dark Ages gameplay actor.")
    with adapter.open_package(pkg) as catalog:
        _, model, _, codex = actor_inheritance(catalog, entity)
        if not model:
            raise SourceError(f"{entity} has no renderModelInfo.model.")
        definition, mesh = model_binding(catalog, model)
        asset = catalog.find("baseModel", mesh) if mesh else None
        if asset is None:
            raise SourceError(f"{model} has no mounted baseModel for its preview.")
        surfaces = default_surfaces(load_lod0(catalog, asset), definition.decode("utf-8-sig"))
        if not surfaces:
            raise SourceError(f"{model} has no visible surfaces in its default mesh kit.")

        def build(folder, salt):
            materials = write_body_materials(catalog, surfaces, folder, salt)
            return build_editor_model(surfaces, materials)

        return preview.emit(pkg, destination, build, codex_portrait(catalog, codex))
