"""Build and bind the physical pieces of a Dark Ages wound at its source tag."""
from hashlib import sha256
import json

import numpy as np

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write
from mounts.doom_dark_ages.darkages.gore import merge_cap_draws
from mounts.doom_dark_ages.darkages.read.presentation import items, value
from mounts.sdk.doom2016.model import dmodel
from mounts.sdk.doom2016.model.fragments import Piece, build_dmodel, quat_matrix, support_hull


class WoundFragments:
    def __init__(self, models, folder, salt, tags, skeleton, tiles, sounds):
        self.models, self.folder, self.salt, self.tags, self.tiles = models, folder, salt, tags, tiles
        self.inverse_bind = dict(zip(skeleton.joint_names, np.asarray(skeleton.inverse_bind).reshape(-1, 3, 4), strict=True))
        self.sounds = set(sounds)
        self.receipt = {}

    def _store(self, path, content):
        target = self.folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def _write(self, name, tag, timing):
        model = self.models[name]
        parent, _, quaternion = self.tags[tag]
        rotation = np.linalg.solve(self.inverse_bind[parent][:, :3], quat_matrix(quaternion))
        pieces = []
        for i, frag in enumerate(model.pieces):
            draw = merge_cap_draws(frag.name, frag.draws, self.tiles)
            verts = list(zip(draw.positions, draw.uvs, draw.normals, draw.tangents, draw.tangent_sign, strict=True))
            collision = support_hull(frag.collision if len(frag.collision) >= 4 else draw.positions)
            pieces.append(Piece(frag.name, i, "body/wound_caps", frag.sphere, verts, draw.indices.tolist(), collision))
        fallback = unquote(model.settings.scalar("globalAttribs", "impactTable", default=""))
        overrides = {unquote(row.scalar("name")): unquote(row.scalar("attributes", "impactTable", default=""))
                     for row in items(model.settings.get("pieces")) if row and row.get("name")}
        collision = {p.name: "textures/common/collision/collision_" +
                     ("metal" if "metal" in (overrides.get(p.name) or fallback) else "flesh") for p in pieces}
        mesh, _ = build_dmodel(pieces, rotation, {"body/wound_caps": f"mods/{self.salt}/body/wound_caps"}, collision)
        if len(mesh.surfaces) != 1:
            raise ValueError(f"Expected one native draw for {name}")
        key = sha256(json.dumps([name, tag, timing], sort_keys=True).encode()).hexdigest()[:16]
        path = "fragments/" + key
        encoded = dmodel.emit(mesh)
        self._store("meshes/" + path + ".dmodel", encoded)
        lines = ["{", f"\tmodel meshes/{path}.lwo", "\tpieceNames {",
                 *(f"\t\t{i+1} {quote(p.name)}" for i, p in enumerate(pieces)), "\t}",
                 "\tuseablePieces { " + " ".join("1" for _ in pieces) + " }", "\tworldCollisionOnly true"]
        speed = model.settings.scalar("globalAttribs", "motionProperties", "maxAngularSpeed")
        if speed is not None:
            lines.append(f"\tmaxAngularVelocity {speed}")
        lines += ["}", ""]
        self._store("decls/breakable/" + path + ".decl", "\n".join(lines))
        tree = Node("", children=[])
        tree.set("class", '"idBreakable"')
        e = tree.ensure("edit")
        e.ensure("renderModelInfo").set("model", quote("entities/" + path + ".break"))
        e.ensure("clipModelInfo").set("type", '"CLIPMODEL_BOX"')
        sound = unquote(model.settings.scalar("soundOnActivate", default=""))
        if sound in self.sounds:
            e.set("soundExplosion", quote("sounds/" + sound))
        for field, source, default in (("fadeTime", "fadeTime", 2500.0), ("fadeDelay", "burnawayDelay", 3500.0)):
            ms = float(timing[source]) if source in timing else default
            e.set(field, str(ms / 1000.0))
        self._store("entities/" + path + ".decl", write(tree))
        return {"target": "entities/" + path, "source": name, "model": model.source, "tag": tag,
                "pieces": [p.name for p in pieces], "hulls": len(mesh.hulls),
                "source_collision_vertices": sum(len(p.collision) for p in model.pieces),
                "collision": "source hull for small meshes, twelve source support planes for detailed meshes",
                "source_triangles": sum(len(p.indices)//3 for p in pieces),
                "motion_properties": value(model.settings.get("globalAttribs")) if model.settings.get("globalAttribs") else {},
                "activation": value(model.settings.get("activateAllInteractions")) if model.settings.get("activateAllInteractions") else {},
                "target_motion": "native hit impulse", "sound": sound if sound in self.sounds else None, "fade": timing}

    def bind(self, parent, records):
        rows = []
        for source in records:
            name, tag = source.get("decl"), source.get("fxTagName")
            if not name:
                continue
            timing = source.get("fadeRemovalParms", {})
            key = json.dumps([name, tag, timing], sort_keys=True)
            if key not in self.receipt:
                self.receipt[key] = (self._write(name, tag, timing) if tag in self.tags else
                                     {"source": name, "tag": tag, "status": "missing source tag"})
            info = self.receipt[key]
            if "target" in info:
                rows.append(info)
        if rows:
            table = parent.ensure("spawnBreakables")
            table.set("num", str(len(rows)))
            for i, row in enumerate(rows):
                entry = table.ensure(f"item[{i}]")
                entry.set("fxTagJoint", quote(row["tag"]))
                entry.set("entityDef", quote(row["target"]))
        return rows
