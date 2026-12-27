"""The Eternal rocket the demon fires, carried as this mod's own model (lane TY10).

Eternal's demon projectile entities draw ``md6def/objects/weapons/explosives/
rocket.md6`` (mesh ``md6/objects/weapons/explosives/rocket/assets/mesh/
rocket.md6mesh``, skeleton ``.../rocket.md6skl``, one surface on material
``models/weapons/ammo/rocket``).  This module extracts the mesh, skeleton,
material and images from the Eternal archives, converts the skeleton and LOD0
with the codecs the emitter uses (``convert_skeleton``,
``codecs.mesh.decode_lod0_with_materials`` / ``build_2016``,
``src.md6_codec``), and writes:

* ``decls/md6def/objects/weapons/explosives/rocket.md6.decl`` (2016 md6Def
  grammar; the exhaust tag converted metres -> units);
* the rocket material (``Effects.model_material``) and its images;
* with ``--salt``: ``binaries/`` the cooked skeleton and mesh at the salted
  paths (the binaries embed the salted skeleton and material names, so they
  can be written only once the salt is known).

Without ``--salt`` the binaries are written to ``<out>/rocket-binaries-pending``
for the record and the emit report lists the mesh as an unfilled reference:
the emitter must pass its salt to the generator (requested from the emitter
lane) for the token form to carry them.
"""

from __future__ import annotations

import re
from pathlib import Path

from mounts.sdk.core.decl.decltext import fmt, num, quote

MD6DEF = "objects/weapons/explosives/rocket.md6"
MESH = "md6/objects/weapons/explosives/rocket/assets/mesh/rocket.md6mesh"
SKELETON = "md6/objects/weapons/explosives/rocket/assets/mesh/rocket.md6skl"
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def md6def_text(eternal_text: str) -> str:
    """Eternal md6Def text -> 2016: mesh renamed to this mod's, tag
    translations metres -> units (rotations unchanged)."""

    text = eternal_text.replace(f'mesh "{MESH}"', 'mesh "mods/{{salt}}/' + MESH + '"')

    def trans(match: re.Match) -> str:
        vals = [num(v) for v in match.group(1).split()]
        return "trans ( " + " ".join(fmt(v * UNITS_PER_METRE) for v in vals) + " )"

    return re.sub(r"trans \(\s*([-0-9.e ]+?)\s*\)", trans, text)


def build(ctx, assets, salt: str | None) -> dict | None:
    """Carry the rocket when an emitted entity or its inherited template draws it."""
    target = quote(ctx.ref(MD6DEF))
    if not any(decl.t16 == "entityDef" and decl.root.scalar("edit", "renderModelInfo", "model") == target
               for decl in ctx.out.values()):
        return None

    from mounts.doom_eternal.eternal.rules.model import mesh as CM
    from mounts.doom_eternal.eternal.rules.model.convert import convert_skeleton
    from mounts.sdk.doom2016.modfolder.names import NameMap
    from mounts.sdk.doom2016.model import md6_codec as M

    eternal = assets.decl_text("md6def", "md6def/" + MD6DEF)
    model = assets.model(MESH)
    skel = assets.skeleton(SKELETON)
    if eternal is None or model is None or skel is None:
        raise ValueError("the Eternal rocket model is not in the archives")
    if model["mesh"]["skeleton"] != SKELETON:
        raise ValueError(f"rocket mesh names skeleton {model['mesh']['skeleton']}")
    material_refs = {m: ctx.effects.model_material(m) for m in model["mesh"]["materials"]}
    decls = {f"decls/md6def/{MD6DEF}.decl": md6def_text(eternal)}

    skl_out, check = convert_skeleton(assets.read(skel["body"]))
    if not (check["roundtrip"] and check["joint_count_match"] and check["joint_order_match"]):
        raise ValueError("rocket skeleton does not round-trip")
    meshes, bindings = CM.decode_lod0_with_materials(assets.read(model["streams"][0]["decoded"]),
                                                     assets.read(model["body"]))
    names = NameMap(salt or "tokensal")      # 8 characters: same lengths as any salt
    salted = {s: names.salted(m.decode("utf-8")).encode("utf-8") for s, m in bindings.items()}
    built, _bounds = CM.build_2016(meshes, names.salted(SKELETON).encode("utf-8"), next(iter(salted.values())),
                                   real_bindings=True, num_skl_joints=check["joints"], material_of=salted)
    mesh_body = M.serialize_mesh(built)
    parsed = M.parse_mesh(mesh_body)
    if M.serialize_mesh(parsed) != mesh_body or parsed.skeleton_name.decode() != names.salted(SKELETON):
        raise ValueError("rocket mesh does not round-trip with its salted skeleton name")
    binaries = {names.skeleton_path(SKELETON): skl_out, names.mesh_path(MESH): mesh_body}
    report = {
        "md6def": "mods/{{salt}}/" + MD6DEF,
        "mesh": MESH, "skeleton": SKELETON, "joints": check["joints"],
        "surfaces": len(bindings), "vertices": sum(len(getattr(m, "verts", []) or []) for m in meshes) or None,
        "materials": material_refs,
        "binaries": {p: len(b) for p, b in binaries.items()},
        "salted": bool(salt),
        "eternal_archives": {"mesh": model["archive"], "skeleton": skel["archive"]},
        "default_clip": f"cooked/anim/{SKELETON[:-len('.md6skl')]}/_default (the engine opens the skeleton's "
                        "_default clip; Eternal ships none for the rocket; the builder reports it, as for a demon's own)",
    }
    return {"decls": decls, "binaries": binaries if salt else {}, "pending": binaries if not salt else {},
            "report": report}


def write(result: dict, contrib: Path, out: Path, salt: str | None) -> None:
    for rel, text in result["decls"].items():
        if salt:
            text = text.replace("mods/{{salt}}/md6/", f"md6/mods/{salt}/").replace("{{salt}}", salt)
        path = contrib / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    for rel, body in result["binaries"].items():
        path = contrib / "binaries" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    pending = out / "rocket-binaries-pending"
    if result["pending"]:
        for rel, body in result["pending"].items():
            path = pending / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)


__all__ = ["build", "write", "MD6DEF", "MESH", "SKELETON"]
