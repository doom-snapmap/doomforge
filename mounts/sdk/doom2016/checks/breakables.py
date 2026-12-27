"""Check a generator's breakable entities, native declaration text and cooked discrete models."""
from __future__ import annotations

from functools import cache
import re
import struct

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.checks.decl_refs import Names
from mounts.sdk.doom2016.checks.grammar import parse_text
from mounts.sdk.doom2016.model import dmodel


# The native breakable parser and its explosion, trail and decal readers (R-053).
_FIELD_NAMES = {
    "breakable": "model pieceNames useablePieces touchingBasePieces linearFriction impactParticle deathParticle "
                 "harmlessParticle angularFriction contactFriction linearFrictionWater angularFrictionWater bouncyness "
                 "dampeningDecay gravity worldCollisionOnly simplePointCollision crazyBounceChance maxSimulationTime "
                 "explosion trail armoredPieces healthPieces decal stopSpeed maxLinearVelocity maxAngularVelocity "
                 "noShadows clipMask damageSpheres",
    "explosion": "particle fx position radius impulse falloff angular delay activateAllDelay duration excludePieces",
    "trail": "particleTrail particleBounce particleDie glowQuadMaterial glowQuadSize fadeInDuration fadeOutDuration "
             "minTrailVelocity minBounceVelocity trailSpacing trailVelocityScale delay duration randomPercentage pieces",
    "decal": "maxSizeX maxSizeY minSizeX minSizeY lifetime fadetime fadeInEndTime decalSpacing minBounceVelocity "
             "splatterOnBounce splatterOnRest depth dripMinSizeX dripMinSizeY materials dripMaterials ceilingParticles "
             "floorParticleFromCeilingDrip floorDecalFromCeilingDrip floorDeclMinSizeX floorDeclMinSizeY pieces",
}
_KEYS = {k: set(v.lower().split()) for k, v in _FIELD_NAMES.items()}
_REFS = {k.lower(): t for t, fields in {
    "fx": ["fx"], "particle": ["impactParticle", "deathParticle", "harmlessParticle", "particle", "particleTrail",
                               "particleBounce", "particleDie", "ceilingParticles", "floorParticleFromCeilingDrip"],
    "material": ["glowQuadMaterial", "materials", "dripMaterials", "floorDecalFromCeilingDrip"],
}.items() for k in fields}


def _values(field):
    if not field.block:
        return field.head[1:]
    return [token for row in field.children for token in row.head]


def _required(root, key):
    fields = [node for node in root.children if node.key.lower() == key.lower()]
    if len(fields) != 1:
        raise ValueError(f"expected one {key} field")
    return fields[0]


def _check_text(text, names, hulls):
    body = parse_text(text)
    model = _required(body, "model")
    if len(model.head) != 2 or not unquote(model.head[1]).lower().endswith(".lwo"):
        raise ValueError("expected the generated .lwo model reference")
    count = hulls(unquote(model.head[1])[:-4])
    pieces = _required(body, "pieceNames")
    if not count or len(pieces.children) != count:
        raise ValueError(f"pieceNames must contain one entry for each of the {count} model hulls")
    for i, row in enumerate(pieces.children, 1):
        if len(row.head) != 2 or row.key != str(i) or not re.fullmatch(r'"[^"]+"', row.head[1]):
            raise ValueError(f"pieceNames row {i} must name model piece {i}")
    flags = _values(_required(body, "useablePieces"))
    if len(flags) != count or any(v not in ("0", "1") for v in flags):
        raise ValueError(f"useablePieces must contain {count} flags")
    blocks = [("breakable", body)]
    blocks.extend((n.key.lower(), n) for n in body.children if n.key.lower() in ("explosion", "trail", "decal"))
    for section, block in blocks:
        if not block.block:
            raise ValueError(f"expected a {section} block")
        for field in block.children:
            key = field.key.lower()
            if key not in _KEYS[section]:
                raise ValueError(f"unknown {section} field {field.key}")
            if key in ("pieces", "excludepieces"):
                if any(not v.isdecimal() or not 1 <= int(v) <= count for v in _values(field)):
                    raise ValueError(f"{section}.{field.key} refers outside model pieces 1..{count}")
            kind = _REFS.get(key)
            if kind:
                values = _values(field)
                if not values:
                    raise ValueError(f"empty {section}.{field.key} reference")
                for raw in values:
                    ref = unquote(raw)
                    if kind not in names.types(ref):
                        raise ValueError(f"{section}.{field.key} expects {kind} {ref}")


def _check_geometry(model):
    count = len(model.hulls)
    if len(model.hull_materials) != count or len(model.transforms) != count:
        raise ValueError("expected one collision material and transform per hull")
    for piece, hull in enumerate(model.hulls):
        if any(vertex >= len(hull.verts) for edge in hull.edges for vertex in edge):
            raise ValueError(f"hull {piece} edge refers outside its vertices")
        if any((edge & 0x7f) >= len(hull.edges) for polygon in hull.polys for edge in polygon):
            raise ValueError(f"hull {piece} polygon refers outside its edges")

    # The generator splits materials into separate models and renumbers each one's pieces.
    if len(model.surfaces) != 1:
        raise ValueError("expected one render surface per generated model")
    surface = model.surfaces[0]
    if surface.first_piece != 0 or surface.num_pieces != count:
        raise ValueError(f"surface piece range must start at zero and cover all {count} hulls")
    if len(surface.indices) % 3 or any(i >= len(surface.verts) for i in surface.indices):
        raise ValueError("surface triangles have incomplete or out-of-range vertex indices")
    if len(model.remaps) != count:
        raise ValueError("expected one vertex remap per piece")
    if count > 256:
        raise ValueError("render piece indices must fit in a vertex colour byte")
    start = 0
    for piece, remap in enumerate(model.remaps):
        if remap.surface != 0 or remap.first_vert != start or not start <= remap.last_vert < len(surface.verts):
            raise ValueError(f"piece {piece} has an invalid surface or vertex remap range")
        end = remap.last_vert + 1
        colour = bytes([piece]) * 4
        for i in range(start, end):
            vertex = surface.verts[i]
            if vertex.color != colour:
                raise ValueError(f"vertex {i} must reference piece {piece}")
            if vertex.weights != dmodel.VERTEX_TAIL_WEIGHTS:
                raise ValueError(f"vertex {i} must be rigidly bound to piece {piece}")
        start = end
    if start != len(surface.verts):
        raise ValueError("piece remaps do not cover the surface vertices")


def check(decls, view, expected, owned_models, stock_types):
    names = Names(decls, view.salt, stock_types)
    findings = []
    prefix = f"mods/{view.salt}/"

    @cache
    def hulls(model):
        request = "generated/discreteanimation/" + model + ".dmodel"
        if request.lower() not in owned_models:
            raise ValueError(f"discrete model is outside this member's contributions: {request}")
        path = view.path(request)
        if not path:
            raise ValueError(f"missing discrete model {request}")
        try:
            decoded = dmodel.parse(path.read_bytes())
            _check_geometry(decoded)
            return len(decoded.hulls)
        except (ValueError, OSError, struct.error) as exc:
            raise ValueError(f"unreadable discrete model {request}: {exc}") from exc

    for name in sorted(expected):
        try:
            entity = parse(decls.get(("entitydef", name), "{}"))
            model = unquote(entity.scalar("edit", "renderModelInfo", "model") or "")
            if unquote(entity.scalar("class") or "") != "idBreakable" or model != prefix + name + ".break":
                raise ValueError(f"expected idBreakable entity with model {prefix}{name}.break")
            text = decls.get(("breakable", name))
            if not text:
                raise ValueError("missing generated breakable declaration")
            _check_text(text, names, hulls)
        except ValueError as exc:
            findings.append(f"{name}: {exc}")
    return {"declarations": len(expected), "models": hulls.cache_info().currsize, "findings": findings}
