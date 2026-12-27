"""DOOM Eternal's body kits: which of a model's surfaces the entity draws.

An Eternal md6Def's ``meshKits`` block may hold a ``Body`` group: kits that each name the surfaces of one body variant
of a shared mesh (a fodder mesh's ``Base`` = ``common_meshes blaster_meshes common_hair``, ``Shield`` =
``common_meshes shield_meshes``, ``Chaingunner`` = ``common_meshes chaingunner_meshes ...``). The entityDef that draws
the model picks one with ``renderModelInfo.showHideMeshInfo.bodyKit`` ("kit to show from the BODY kit group", Eternal's
reflection of ``idMD6Util::meshShowHideInfo_t``); every surface another kit of the group names and the picked kit does
not is hidden. An entityDef that names no kit draws the group's first kit: read from the data on three variants that
share one fodder mesh (25216728): the shielded variant's entityDef and its cut models write ``bodyKit "Shield"``, the
chaingun variant's ``"Chaingunner"``, while the plain variant's entityDef and its three cut models write none and show
the blaster rifle, the first kit (``Base``) [inferred: Eternal's default is the first kit; the engine's code was not read].

DOOM 2016 has no ``Body`` kit group (its idDeclMD6 holds five kit slots; an unknown group kind is a fatal parse,
doomforge.eternal.rules.animation.md6grammar), so the port carries the picked body only: the converted model leaves out
the surfaces of the other kits (``dropped``), and the md6Def's ``Body`` group is not written. A model without a
``Body`` group, or with an empty one, loses nothing. Checked on three demons (two with empty groups, one with three
kits). Grade: read (the data), inferred (the default kit).
"""

from __future__ import annotations

import re

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_eternal.eternal.read.md6def import md6_chain, mesh_kits_text, mesh_of

_BODY = re.compile(r"(?ms)^[ \t]*Body[ \t]+(\d+)[ \t]*\{(.*?)^[ \t]*\}")
_PAIR = re.compile(r'"([^"]+)"[ \t]*=[ \t]*"([^"]*)"')
_MESH = re.compile(r'init\s*\{[^}]*?\bmesh\s+"([^"]+)"', re.S)


def body_kits(md6def_text: str) -> dict[str, list[str]]:
    """The ``Body`` group of an Eternal md6Def's ``meshKits``: kit -> the surface names it shows, in the decl's
    order (empty when the md6Def has no such group or it is empty)."""
    m = _BODY.search(mesh_kits_text(md6def_text))
    if not m or int(m.group(1)) == 0:
        return {}
    return {kit: value.split() for kit, value in _PAIR.findall(m.group(2))}


def md6def_mesh(md6def_text: str) -> str | None:
    """The md6mesh an md6Def's ``init`` names."""
    m = _MESH.search(md6def_text)
    return m.group(1) if m else None


def picked(kits: dict[str, list[str]], body_kit: str | None) -> str | None:
    """The kit an entity shows: the one it names, else the group's first."""
    if not kits:
        return None
    if body_kit and body_kit in kits:
        return body_kit
    return next(iter(kits))


def dropped(surfaces, kits: dict[str, list[str]], kit: str | None) -> set[str]:
    """The surfaces (whole names: ``stem$n`` as the mesh has them, ``stem$n@wounds`` once the gore bakes have split
    them) the picked kit does not show and another kit of the group does: the model leaves them out."""
    if not kits or kit is None:
        return set()
    named = {s for members in kits.values() for s in members}
    shown = set(kits[kit])
    stem = lambda s: re.split(r"[$@]", s, 1)[0]          # noqa: E731
    return {s for s in surfaces if stem(s) in named and stem(s) not in shown}


def entity_body_kit(tree_of, entity: str) -> str | None:
    """``renderModelInfo.showHideMeshInfo.bodyKit`` of an entityDef as its inherit chain gives it."""
    from mounts.doom_eternal.eternal.rules.snapmap.contract import chain

    for _n, t in chain(tree_of, "entitydef", entity):
        v = t.scalar("edit", "renderModelInfo", "showHideMeshInfo", "bodyKit")
        if v is not None:
            return unquote(v) or None
    return None


def entity_model(tree_of, entity: str) -> str | None:
    """``renderModelInfo.model`` of an entityDef as its inherit chain gives it."""
    from mounts.doom_eternal.eternal.rules.snapmap.contract import chain

    for _n, t in chain(tree_of, "entitydef", entity):
        v = t.scalar("edit", "renderModelInfo", "model")
        if v is not None:
            return unquote(v) or None
    return None


def entity_scale(tree_of, entity: str) -> float:
    """Uniform ``renderModelInfo.scale`` of an entityDef across its inherit chain (default ``1.0``)."""
    import math
    from mounts.doom_eternal.eternal.rules.snapmap.contract import chain

    axes: dict[str, float] = {}
    for _n, t in chain(tree_of, "entitydef", entity):
        for axis in "xyz":
            if axis in axes:
                continue
            v = t.scalar("edit", "renderModelInfo", "scale", axis)
            if v is not None:
                f = float(v)
                if not math.isfinite(f) or f <= 0:
                    raise ValueError(f"Invalid renderModelInfo.scale.{axis} on {entity!r}: {v!r}")
                axes[axis] = f
        if len(axes) == 3:
            break
    vals = tuple(axes.get(a, 1.0) for a in "xyz")
    if max(vals) - min(vals) > 1e-4:
        raise ValueError(f"Non-uniform renderModelInfo.scale {vals} on {entity!r} is not supported")
    return vals[0]


def material_remap(tree_of, entity: str) -> dict[str, str]:
    """Take the nearest renderModelInfo table, including an explicit empty override."""
    from mounts.doom_eternal.eternal.rules.snapmap.contract import chain

    for _, tree in chain(tree_of, "entitydef", entity):
        table = tree.find("edit", "renderModelInfo", "materialRemap")
        if table is None:
            continue
        mapping = {}
        for i in range(int(table.scalar("num") or 0)):
            row = table.get(f"item[{i}]")
            src, dst = (unquote(row.scalar(k) or "") for k in ("from", "to"))
            if not src or not dst or src.lower() in mapping:
                raise ValueError(f"{entity}: invalid materialRemap item[{i}]")
            mapping[src.lower()] = dst
        return mapping
    return {}


def absent_armor(tree_of, entity, replacements):
    """Resolve mesh names the actor always spawns without, including mapped cut pieces.

    A partial chance needs a runtime choice. Only replace an exact surface from
    a guaranteed missing damage group. A cut can have its own surface names.
    """
    from mounts.sdk.core.decl.inherit import effective_items, resolved

    if not replacements:
        return set()
    actor = resolved(tree_of, "entitydef", entity)
    chances = actor.find("edit", "aiEditable", "spawnSettings", "chanceMissingArmor")
    missing = {unquote(row.scalar("damageGroup") or "") for row in effective_items(chances)
               if float(row.scalar("missingChance") or 0) == 100}
    ref = unquote(actor.scalar("edit", "actorEditable", "entityDamageComponent", "entityDamage") or "")
    damage = resolved(tree_of, "entitydamage", ref)
    groups = effective_items(damage.find("edit", "damageGroups")) if damage else ()
    hidden = {unquote(m.value) for row in groups if unquote(row.scalar("groupName") or "") in missing
              and float(row.scalar("locationArmor") or 0) == 0 for m in effective_items(row.get("hideMeshes"))}
    if not hidden or hidden != replacements.keys():
        raise ValueError(f"{entity}: missing armor surfaces differ from spawn definition {sorted(hidden)}")
    return hidden | {piece for variants in replacements.values() for piece in variants}


def skin_prefix(package_id):
    """A path component safe in both an MD6 declaration and its cooked model name."""
    from mounts.sdk.doom2016.modfolder.names import cooked

    return f"skins/{cooked(package_id)}/"


def mesh_kits(decls, entity="", *, remaps=None) -> dict[str, tuple[dict[str, list[str]], str | None, list[str]]]:
    """Per md6mesh of a closure (``decls``: EternalDecls): its md6Def's Body kits, the kit the closure's entityDefs
    pick for it, and those entityDefs. On a shared mesh the package's selected entity takes priority, then a
    placeable entity (``editorVars.placeable``)."""
    tree_of = lambda t, n: decls.tree(t, n) if n and decls.has(t, n) else None   # noqa: E731
    out: dict[str, tuple[dict[str, list[str]], str | None, list[str]]] = {}
    def read(name):
        return decls._read("md6def", name) if decls.has("md6def", name) else None

    by_md6 = {}
    for name in decls.names("md6def"):
        chain = md6_chain(read, name)
        # Each group inherits independently. A child may replace Gore while
        # still selecting its grandparent's Body. An explicit Body 0 clears it.
        kits = next((body_kits(text) for _, text in chain if _BODY.search(mesh_kits_text(text))), {})
        mesh = mesh_of(chain)
        if mesh:
            by_md6[name.lower()] = (mesh.lower(), kits)
    if not by_md6:
        return out
    users: dict[str, list[tuple[bool, str, str, str | None]]] = {}
    for ent in decls.names("entitydef"):
        model = entity_model(tree_of, ent)
        if model and model.lower() in by_md6:
            tree = tree_of("entitydef", ent)
            placeable = unquote(tree.scalar("editorVars", "placeable") or "") == "true" if tree is not None else False
            mesh, _ = by_md6[model.lower()]
            users.setdefault(mesh, []).append((placeable, ent, model.lower(), entity_body_kit(tree_of, ent)))
    # A cut body and its parent may both name the same mesh. Select the one
    # with the actor's skin, even when its model is inherited from the parent.
    skin = material_remap(tree_of, entity) if entity else {}

    def priority(row):
        placeable, name, _, _ = row
        matches = len(skin.items() & material_remap(tree_of, name).items()) if skin else 0
        return name != entity, -matches, not placeable, name

    defaults = {}
    for mesh, kits in by_md6.values():
        if kits:
            defaults.setdefault(mesh, kits)
    for mesh in sorted(defaults.keys() | users.keys()):
        kits = defaults.get(mesh)
        rows = sorted(users.get(mesh, []), key=priority)
        if rows:
            _, kits = by_md6[rows[0][2]]
            if remaps is not None:
                mapping = material_remap(tree_of, rows[0][1])
                if mapping:
                    remaps[mesh] = (rows[0][1], mapping)
        if not kits:
            continue
        kit = picked(kits, rows[0][3] if rows else None)
        out[mesh] = (kits, kit, [r[1] for r in rows])
    return out


__all__ = ["body_kits", "md6def_mesh", "picked", "dropped", "entity_body_kit", "entity_model", "mesh_kits",
           "material_remap"]
