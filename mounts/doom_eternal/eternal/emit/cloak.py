"""Bind the cloak to the cooked actor after wound splitting and joint renames."""

from mounts.sdk.doom2016.anim import decltree as md
from mounts.sdk.doom2016.vt.refraction import refractive_skin
from mounts.doom_eternal.eternal.rules.animation import cloak
from mounts.sdk.doom2016.model import md6_codec

from .base import EmitError


def bind(emitter, selection):
    starts, source, entries = selection
    names = emitter.names
    recipe = emitter.recipe
    path = names.decl_path("md6def", recipe["entity"]["model"]).lower()
    decl = emitter.files[path]
    primary = md.parse_text(decl.body.decode())
    mesh = primary.find("init").find("mesh").name
    asset = emitter.files[names.mesh_path(mesh).lower()]
    body = md6_codec.parse_mesh(asset.body)
    pairs, variants = {}, {}
    for part in body.meshes:
        ordinary = part.material.decode()
        if ordinary in recipe["mesh_material_keep"]:
            continue
        name = ordinary.removeprefix(names.prefix)
        if not ordinary.startswith(names.prefix) or name.lower() not in emitter.vt_materials:
            raise EmitError(f"no board placement for cloaked surface {part.name!r}: {ordinary}")
        if name not in variants:
            base = emitter.files[names.decl_path("material", ordinary).lower()]
            text = refractive_skin(base.body.decode())
            variants[name] = "phase/" + name
            emitter._decl("material", variants[name], text, "vt")
        refractive = names.salted(variants[name])
        pair = ordinary, refractive
        if pairs.setdefault(part.name.decode(), pair) != pair:
            raise EmitError(f"{mesh}: one mesh name cannot switch between two different surfaces")
        part.material = refractive.encode()
    if not pairs:
        raise EmitError(f"{mesh}: no surfaces to cloak")
    entries = {clip: key for clip, key in entries.items() if names.anim_path(clip).lower() in emitter.files}
    events = cloak.bind_events(primary, source, names, starts, pairs, entries)
    decl.body = md.write(primary).encode()
    asset.body = md6_codec.serialize_mesh(body)
    emitter.report.setdefault("material_remaps", {})[asset.source] = {
        "entity": recipe["entity"]["entitydef"], "bindings": variants}
    emitter.report["cloak"] = {"switches": starts, "triggers": events, "entries": entries, "meshes": len(pairs),
                               "commands": sum(events.values()) * len(pairs)}
