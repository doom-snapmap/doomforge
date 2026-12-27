"""Read emitter-space particle strands and bind their coordinate frame to the source rig."""

from hashlib import sha256
from itertools import combinations

import numpy as np
from PIL import Image

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.particle_stage import green_erosion, modifiers, rgba
from mounts.doom_dark_ages.darkages.read.image import image_info, read_mips
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.units import metres_to_units


def linked_duration(stage):
    rb = stage.get("ribbon")
    return (rb.scalar("activationMode") == '"PRIBBON_KNOT_ACTIVATION_LINK_CYCLES"'
            and rb.scalar("revealMode") == '"PRIBBON_REVEAL_MODE_DURATION"')


def texture(catalog, params, stage, folder):
    from mounts.doom_dark_ages.darkages.particles import _source_image, _texture_map

    name = unquote(params.scalar("particletexturemap", "filePath", default='""'))
    fmt = unquote(params.scalar("particletexturemap", "options", "format", default='""')).lower().removeprefix("fmt_")
    source = _source_image(catalog, name, fmt)
    if source is None:
        return None
    rotation = unquote(stage.scalar("texture", "rotation", default='""'))
    if rotation not in ("", "PTEXTURE_ROTATE_90_CW"):
        return None
    if stage.find("color", "erosion") and not green_erosion(stage):
        return None
    peak = float(stage.scalar("color", "erosion", "factor", "baseValue", default="1"))
    if not 0 < peak <= 1:
        return None
    if not rotation and peak == 1:
        return _texture_map(catalog, params, folder, ribbon=True)
    key = sha256(f"{source.entry.name}|{rotation}|{peak}".encode()).hexdigest()[:16]
    ref = "images/presentation/ribbon_" + key
    dest = folder / (ref + ".bimage")
    if not dest.is_file():
        _, size, _ = image_info(catalog, source)
        width, height = size[::-1] if rotation else size
        cooked = bimage.Bimage(width=width, height=height)
        for src in read_mips(catalog, source, max(size)):
            luminance, green = src.getchannel("R"), np.asarray(src.getchannel("G")) / 255.
            mask = Image.fromarray(np.rint(255*np.clip((green + peak-1)/peak, 0, 1)).astype(np.uint8))
            target = Image.merge("RGBA", (luminance, luminance, luminance, mask))
            if rotation:
                target = target.transpose(Image.Transpose.ROTATE_270)
            data = bimage.encode_mip(list(target.get_flattened_data()), *target.size, cooked.fmt)
            cooked.mips.append(bimage.BimageMip(len(cooked.mips), 0, *target.size, data))
            if max(src.size) <= 4:
                break
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(bimage.serialize(cooked))
    return ref+".tga"


def _scalar(node, default):
    if node and node.get("modifiers"):
        raise ValueError("particle strand needs a fixed motion parameter")
    return float(node.scalar("baseValue", default=str(default))) if node else default


def recipe(stage, scale):
    rb, props = stage.get("ribbon"), stage.get("systemProperties")
    if (rb.scalar("activationMode", default='"PRIBBON_KNOT_ACTIVATION_DELAYED"') != '"PRIBBON_KNOT_ACTIVATION_DELAYED"'
            or rb.scalar("revealMode") != '"PRIBBON_REVEAL_MODE_DURATION"'
            or props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"'
            or props.scalar("spawnMode") != '"PSPAWN_MODE_INSTANT"' or props.scalar("cycles") != "1"
            or props.scalar("expireAtEndOfCycle") == "true"):
        raise ValueError("unsupported motion frame or reveal clock on independently moving knots")
    extra = {c.key for c in stage.children} - {
        "estSpawnBounds", "systemProperties", "offsets", "ribbon", "ribbonNoise", "velocitySphere", "color", "size", "texture"}
    if extra or any(rb.get(key) for key in ("branchingOptions", "shape", "twistRate", "angleOffset", "orientationDirection")):
        raise ValueError("unsupported particle strand geometry or motion modules")
    population = _scalar(props.get("cpuSpawnRate"), 1.)
    knots, subdivisions = int(rb.scalar("numKnots", default="1")), int(rb.scalar("subDivisions", default="1"))
    reveal = float(rb.scalar("maxRevealDuration", default="3"))
    life = _scalar(props.get("lifeTime"), 1.)
    if not (population.is_integer() and 1 <= population <= 32 and 2 <= knots <= 128
            and 1 <= subdivisions <= 32 and life > 0 and reveal > 0):
        raise ValueError("unsupported particle strand count, subdivisions or duration")
    offsets = np.zeros(3)
    for offset in items(stage.find("offsets", "offsets")):
        if set(c.key for c in offset.children) - set("xyz"):
            raise ValueError("particle strand offset has a separate coordinate frame")
        offsets += [_scalar(offset.get(k), 0.) for k in "xyz"]
    grad = items(stage.find("color", "color", "colorGradient", "points"))
    base = rgba(stage.find("color", "color", "initialColor"))
    colours = [[float(p.scalar("t", default="0")), (base*rgba(p.get("color"))).tolist()] for p in grad]
    if not colours:
        colours = [[0., base.tolist()]]
    opacity = stage.find("color", "opacity")
    fades = [0., 0.]
    for kind, shape in modifiers(opacity):
        if kind != "idParticleScalarModifierFadeInOut" or not shape or shape.get("functionOf"):
            raise ValueError("unsupported particle strand opacity clock")
        fades = [float(shape.scalar(key, default="0")) for key in ("fadeIn", "fadeOut")]
    return {"kind": "particle_knots", "strands": int(population), "knots": knots, "subdivisions": subdivisions,
            "smooth": rb.scalar("catmullRomSmoothing") == "true", "life": life, "reveal": reveal,
            "speed": metres_to_units(_scalar(stage.find("velocitySphere", "radius"), 0.))*scale,
            "gain": _scalar(stage.find("color", "overbright"), 1.),
            "offset": offsets.tolist(), "colours": colours, "fade_in": fades[0], "fade_out": fades[1],
            "fade_power": 1, "taper": [0, 0]}


def bind(spec, action, tags):
    if spec.get("kind") == "emitter_target":
        sources, targets = action["tags"] or [""], action["target_tags"]
        if len(sources) == 1:
            sources = sources * len(targets)
        if len(sources) != len(targets):
            raise ValueError("Emitter target bindings have different source and target counts")
        return [dict(spec, tags=[a,b]) for a,b in zip(sources,targets)]
    if spec.get("kind") in ("spatial_strip","spatial_model"):
        if not action["tags"]:
            raise ValueError("source ribbon needs its emitter attachment")
        return [dict(spec,tags=[anchor],graph_offset=(np.asarray(action["offset"])*metres_to_units(1.)).tolist(),
                     tint=action["color"]) for anchor in action["tags"]]
    if spec.get("kind") != "particle_knots":
        return [spec]
    attached = []
    for anchor in action["tags"]:
        joint, origin, quat = tags[anchor]
        others = [(name, np.asarray(p)-origin) for name, (parent, p, _) in tags.items() if parent == joint and name != anchor]
        pair = max(combinations(others, 2), key=lambda ab: np.linalg.norm(np.cross(ab[0][1], ab[1][1])), default=None)
        if pair is None or np.linalg.norm(z := np.cross(pair[0][1], pair[1][1])) < 1.e-6:
            raise ValueError(f"Cannot measure the moving coordinate frame on tag {anchor}")
        x, z = pair[0][1]/np.linalg.norm(pair[0][1]), z/np.linalg.norm(z)
        # Three co-rigid source tags preserve hand roll through the public position-only tag API.
        axes = np.array([x, np.cross(z, x), z]) @ quat_matrix(quat)
        offset = np.asarray(action["offset"]) + np.asarray(spec["offset"])*action["scale"][0]
        for strand in range(spec["strands"]):
            attached.append({**spec, "strand": strand, "tags": [anchor, pair[0][0], pair[1][0]],
                             "offset": (axes @ offset * metres_to_units(1.)).tolist()})
    return attached
