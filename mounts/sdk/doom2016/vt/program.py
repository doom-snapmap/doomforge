"""Snapmap+'s multilayer render program on the DOOM 2016 side: the board's square packing and the program's parameter keys written from a source-neutral layer spec (split from the Eternal multilayer module, DFC; moved verbatim)."""

from __future__ import annotations

import math
import numpy as np


SQUARE = 61440          # texels per side of a virtual-texture square (mega2.SQ_TEXELS): the real per-material limit


# engine-made images a decl names by an underscore name (no file in any archive): their constant value
BUILTIN = {"_black": (0.0, 0.0, 0.0, 1.0), "_white": (1.0, 1.0, 1.0, 1.0), "_flat": (0.5, 0.5, 1.0, 1.0)}


# what an absent slot reads (template/pbr and template/character name every slot; these are their constant images)
DEFAULTS = {"albedo": (1, 1, 1, 1), "specular": (0, 0, 0, 1), "normal": (0.5, 0.5, 1, 1), "smoothness": (1, 1, 1, 1),
            "cover": (1, 1, 1, 1), "bloommaskmap": (0, 0, 0, 1), "heightmap": (0.5, 0.5, 0.5, 1),
            "sssmask": (1, 1, 1, 1)}


# ------------------------------------------------------------------------------------------------ the layout
PAGE = 120          # level-0 texels per page side (mega2.PAGE)


def round_up(n):
    """Texels rounded up to whole pages: a rectangle starts on a page and its slot is whole pages anyway."""
    return -(-int(math.ceil(n)) // PAGE) * PAGE


def pack(lay):
    """Place every ``blend`` material and every ``place`` one (largest first) at the lowest, then leftmost, page-aligned position of the
    first square (the layout's own, then 1 to 16) where its slot overlaps nothing; other materials keep their
    rectangles in the layout's square. Sets the row's ``rect`` x, y and ``square``."""
    from mounts.sdk.doom2016.vt import board as bake
    home = lay["square"]
    placed = {}
    for m in bake.owners(lay):
        if not (m.get("blend") or m.get("place")):
            placed.setdefault(m.get("square", home), []).append(bake.slot(m))
    order = [home] + [n for n in range(1, 17) if n != home]
    for m in sorted((m for m in bake.owners(lay) if m.get("blend") or m.get("place")),
                    key=lambda r: -r["rect"][2] * r["rect"][3]):
        w, h = round_up(m["rect"][2]), round_up(m["rect"][3])
        for sq in order:
            rects = placed.get(sq, [])
            xs = sorted({0} | {x + rw for x, _y, rw, _h in rects})
            ys = sorted({0} | {y + rh for _x, y, _w, rh in rects})
            spot = None
            for y in ys:
                for x in xs:
                    if x + w > SQUARE or y + h > SQUARE:
                        continue
                    if all(not (x < a + c and a < x + w and y < b + d and b < y + h) for a, b, c, d in rects):
                        spot = (x, y)
                        break
                if spot:
                    break
            if spot:
                m["rect"] = [spot[0], spot[1], m["rect"][2], m["rect"][3]]
                m["square"] = sq
                placed.setdefault(sq, []).append((spot[0], spot[1], w, h))
                break
        else:
            raise ValueError("%s: no square has room for a %d x %d board" % (m["name"], w, h))
    return lay


# ------------------------------------------------------------------------------------------------ the draw-time program
# Snapmap+'s multilayer render programs (snapmap-plus src/backend/modprog.h: snapmapplus/multilayer/skinvmtr and
# .../skinvmtrwounds) draw the blend at draw time: the board carries layer 0 only (packedspec 0: plane 1 holds its
# specular rgb), the material names the program and carries the layer images, and the program evaluates the rule
# above per fragment (and the ember below for an isember material). The parameter and texture keys are the program's
# (modprog.c SH_MODPROG_ML_PARMS / SH_MODPROG_ML_TEXTURES); their meaning is shaders/multilayer.frag's.
PROGRAM_PARMS = ("layerstilingfactor", "multiblendlayerscale", "multiblendheightmapscale", "multiblendsoftness",
                 "multiblendalbedoscale", "multiblendnormalscale", "multiblendspecularscale",
                 "multiblendsmoothnessscale", "multiblendemissivescale", "blendheightmapscale", "blendlayer0tiling",
                 "blendlayer0emissive", "blendlayer1tiling", "blendlayer2tiling", "blendlayer3tiling",
                 "blendlayer4tiling", "blendlayer1specular", "blendlayer2specular", "blendlayer3specular",
                 "blendlayer4specular", "blendlayer1emissive", "blendlayer2emissive", "blendlayer3emissive",
                 "blendlayer4emissive", "multilayerember", "multilayerembertiling", "multilayerembernoise",
                 "multilayeremberhot")


PROGRAM_TEXTURES = ("layerblendmask", "blendlayer0heightmap") + tuple(
    "blendlayer%d%smap" % (i, k) for i in range(1, 5) for k in ("albedo", "normal", "smoothness", "height")) + (
    "multilayerextramap0", "multilayerextramap1")


PROGRAM_SLOTS = {"albedo": "albedo", "normal": "normal", "smoothness": "smoothness", "height": "heightmap"}


class ProgramRefused(ValueError):
    """A material the multilayer program cannot draw as Eternal does (the sentence says why)."""


def _builtin(res):
    return isinstance(res, str) and res.startswith("builtin:")


def program_parms(spec, images, escale, notes=None):
    """-> (vectors {parm: [x, y, z, w]}, textures {key: image resource name or ("const", [r, g, b, a])}): what a
    program material writes for its multilayer spec (surface_spec) on the board's emissive scale ``escale``.
    A material is never refused for what its data asks: a blend layer that scales its albedo or specular image
    (the program reads a layer image as it is) and an ember whose burnt tile is one colour (the program reads a
    constant as no tile) are drawn without that term, with one sentence in ``notes``; of DOOM Eternal's 190
    multilayer and ember monster materials none asks either. ProgramRefused is left for a caller's own mistake (an
    emissive scale that is not layer 0's).

    The program binds two images beyond the blend's own (DOOM 2016 binds 32 textures a program and the blend's 20
    bring the wound program to 32). A material that names more is not refused: the two that matter most keep an
    image (the ember's burnt tile, the ember's layer-0 emissive, the wound cap's blood, then the layers' emissive
    and specular images in layer order) and each of the others is drawn as its mean colour; ``notes`` (a list)
    gets one sentence per image packed that way. Of DOOM Eternal's 156 multilayer monster materials none names
    more than two."""
    wanted = []
    first = []
    out = _program_parms(spec, images, escale, None, wanted, first)
    ranked = sorted(dict.fromkeys(wanted))            # (rank, order of first claim, image), each image once
    seen, order = set(), []
    for rank, at, res in ranked:
        if res not in seen:
            seen.add(res)
            order.append(res)
    if len(order) <= 2:
        if notes is not None:
            notes.extend(first)
        return out
    return _program_parms(spec, images, escale, set(order[:2]), [], notes)


def _program_parms(spec, images, escale, keep, wanted, notes):
    B = spec["base"]
    layers = spec.get("layers") or [None] * 4
    name = spec["material"]
    vec = {}
    tex = {}

    def const(res):
        if res is None:
            return None
        if _builtin(res):
            return np.asarray(BUILTIN[res[len("builtin:"):]], np.float64)
        return images.const(res)

    def image_or_const(res, default):
        c = const(res)
        if res and c is None:
            return res
        return ("const", [float(x) for x in (c if c is not None else default)])

    def v4(x):
        return [float(c) for c in list(x)[:4]]

    ls = list(spec["layerscale"])
    for i, L in enumerate(layers):
        if L is None:
            ls[i] = 0.0                     # no layer: the evaluator skips its channel
    mask = spec.get("mask")
    if mask and not _builtin(mask) and images.meta(mask).get("format") == 54:
        ls[3] = 0.0                         # FMT_BC1_ZERO_ALPHA: no fourth layer (the evaluator reads alpha 0)
    vec["layerstilingfactor"] = v4(spec["tiling"])
    vec["multiblendlayerscale"] = v4(ls)
    vec["multiblendheightmapscale"] = v4(spec["hscale"])
    vec["multiblendsoftness"] = v4(spec["soft"])
    vec["multiblendalbedoscale"] = v4(spec["s_albedo"])
    vec["multiblendnormalscale"] = v4(spec["s_normal"])
    vec["multiblendspecularscale"] = v4(spec["s_spec"])
    vec["multiblendsmoothnessscale"] = v4(spec["s_smooth"])
    vec["multiblendemissivescale"] = v4(spec["s_emissive"])
    vec["blendheightmapscale"] = [float(spec["blendheightmapscale"]), 0.0, 0.0, 0.0]
    vec["blendlayer0tiling"] = [float(B["tiling"][0]), float(B["tiling"][1]), float(B["scroll"][0]),
                                float(B["scroll"][1])]
    col0 = np.asarray(B["emissive_colour"], np.float64)
    hue0 = col0 / max(float(col0.max()), 1e-9)
    vec["blendlayer0emissive"] = [float(hue0[0]), float(hue0[1]), float(hue0[2]), 0.0]
    s0 = max(float(B["emissive_scale"]), 1e-9)
    extra = []

    def claim(res, why, rank):
        """The extra image slot (1 or 2) of ``res``, or None when it is one of the images packed to a colour."""
        wanted.append((rank, len(wanted), res))
        if keep is not None and res not in keep:
            if notes is not None:
                notes.append("%s: %s is drawn as its mean colour (the program binds two extra images and "
                             "the material names more)" % (name, why))
            return None
        if res not in extra:
            extra.append(res)
        return float(extra.index(res) + 1) if extra.index(res) < 2 else None

    def mean(res, default):
        """An image's mean colour (its smallest mip), for an image packed to a colour."""
        try:
            return np.asarray(images.mips(res)[-1], np.float64).reshape(-1, 4).mean(0)
        except Exception:                                    # noqa: BLE001 - an unreadable image is its default
            return np.asarray(default, np.float64)

    for i, L in enumerate(layers):
        k = i + 1
        vec["blendlayer%dtiling" % k] = ([float(L["tiling"][0]), float(L["tiling"][1]), float(L["scroll"][0]),
                                          float(L["scroll"][1])] if L else [1.0, 1.0, 0.0, 0.0])
        if L is None:
            vec["blendlayer%dspecular" % k] = [0.0] * 4
            vec["blendlayer%demissive" % k] = [0.0] * 4
            for slot, src in PROGRAM_SLOTS.items():
                tex["blendlayer%d%smap" % (k, slot)] = ("const", [float(x) for x in DEFAULTS[src]])
            continue
        lres = L["res"]
        for scale, bias, what in ((L["albedo_scale"], L["albedo_bias"], "albedo"),
                                  (L["spec_scale"], L["spec_bias"], "specular")):
            if (float(scale), float(bias)) != (1.0, 0.0) and lres.get(what) and const(lres.get(what)) is None:
                if notes is not None:
                    notes.append("%s: blend layer %d scales its %s image (%s x + %s); the program reads the image "
                                 "as it is" % (name, k, what, scale, bias))
        for slot, src in PROGRAM_SLOTS.items():
            tex["blendlayer%d%smap" % (k, slot)] = image_or_const(lres.get(src), DEFAULTS[src])
        sp = lres.get("specular")
        if spec["s_spec"][i] == 0:
            vec["blendlayer%dspecular" % k] = [0.0] * 4       # the program reads no specular from this layer
        elif sp and const(sp) is None:
            slot = claim(sp, "layer %d specular" % k, 4)
            if slot is None:
                c = mean(sp, DEFAULTS["specular"])
                vec["blendlayer%dspecular" % k] = [float(x) for x in c[:3] * float(L["spec_scale"]) +
                                                   float(L["spec_bias"])] + [0.0]
            else:
                vec["blendlayer%dspecular" % k] = [1.0, 1.0, 1.0, slot]
        else:
            c = const(sp) if sp else None
            c = np.asarray(c if c is not None else DEFAULTS["specular"], np.float64)
            vec["blendlayer%dspecular" % k] = [float(x) for x in c[:3] * float(L["spec_scale"]) +
                                               float(L["spec_bias"])] + [0.0]
        bm = lres.get("bloommaskmap")
        colour = np.asarray(L["emissive_colour"], np.float64) * float(L["emissive_scale"]) / escale
        if float(L["emissive_scale"]) == 0.0 or not colour.any():
            vec["blendlayer%demissive" % k] = [0.0] * 4
        elif spec["s_emissive"][i] != 0 and bm and const(bm) is None:
            slot = claim(bm, "layer %d emissive" % k, 3)
            if slot is None:
                vec["blendlayer%demissive" % k] = [float(x) for x in mean(bm, DEFAULTS["bloommaskmap"])[:3] *
                                                   colour] + [0.0]
            else:
                vec["blendlayer%demissive" % k] = [float(x) for x in colour] + [slot]
        else:
            c = const(bm) if bm else None
            c = np.asarray(c if c is not None else DEFAULTS["bloommaskmap"], np.float64)
            vec["blendlayer%demissive" % k] = [float(x) for x in c[:3] * colour] + [0.0]
    tex["layerblendmask"] = image_or_const(mask, (0.0, 0.0, 0.0, 0.0))
    tex["blendlayer0heightmap"] = image_or_const(B["res"].get("heightmap"), DEFAULTS["heightmap"])
    E = spec.get("ember")
    if E:
        e0 = B["res"].get("bloommaskmap")
        e0slot = 0.0
        if e0 and const(e0) is None and float(B["emissive_scale"]) != 0.0:
            e0slot = claim(e0, "layer 0 emissive, read by the ember", 1)
            if e0slot is None:
                e0slot = 0.0                                 # packed away: the ember reads no layer-0 emissive
            else:
                vec["blendlayer0emissive"][3] = float(col0.max()) * float(B["emissive_scale"]) / escale
        slots = []
        for res, why, rank in ((E.get("burnt"), "burnt tile", 0), (E.get("capblood"), "wound cap blood", 2)):
            if res and const(res) is None:
                slots.append(claim(res, why, rank) or 0.0)
            elif res and why == "burnt tile":
                if notes is not None:
                    notes.append("%s: the ember's burnt tile is one colour, which the program reads as no tile" % name)
                slots.append(0.0)
            else:
                slots.append(0.0)
        vec["multilayerember"] = [1.0, e0slot, slots[0], slots[1]]
        vec["multilayerembertiling"] = [float(E["tiling"][0]), float(E["tiling"][1]), 0.0, 0.0]
        vec["multilayerembernoise"] = [float(x) for x in E["noise_tiling"]]
        vec["multilayeremberhot"] = [float(x) / escale for x in E["colour"]] + [0.0]
    else:
        vec["multilayerember"] = [0.0] * 4
        vec["multilayerembertiling"] = [4.0, 4.0, 0.0, 0.0]
        vec["multilayerembernoise"] = [1.0, 4.0, 0.7, 0.4]
        vec["multilayeremberhot"] = [1.0, 0.07, 0.0, 0.0]
        if float(B["emissive_scale"]) > 0.0 and abs(escale - s0) > 1e-6 * max(1.0, s0):
            # layer 0's emissive comes from the pages' mask, relative to its own surfaceemissivescale
            raise ProgramRefused("%s: emissive scale %g is not layer 0's %g" % (name, escale, s0))
    for k in range(2):
        tex["multilayerextramap%d" % k] = extra[k] if k < len(extra) else ("const", [float(x) for x in DEFAULTS["specular"]])
    assert set(vec) == set(PROGRAM_PARMS) and set(tex) == set(PROGRAM_TEXTURES)
    return vec, tex


# ------------------------------------------------------------------------------------------------ the look
def layered_look(vec, tex, present, image_of, wounds=False, notes=None):
    """-> the LayeredLook (doomforge.doom2016.graphics) that says what ``program_parms``' vectors and textures say:
    each vector component back to the look field it was made from (the Graphics SDK's mapping, inverted).

    ``present``: which of the four layers the spec has (an absent layer writes no field). ``image_of(res)`` is the
    caller's resource name for an image or a constant image, ``("const", [r, g, b, a])``; a constant that a field
    can hold as a value or colour is written as one. A vector's last component names the extra image it reads
    (1 or 2, ``multilayerextramap0`` or ``1``); the role is the vector it is in: a layer's specular and glow, the
    ember's burnt tile (``burn``), its layer 0 emissive (``burnglow``) and the wound cap's blood (``burnblood``)."""
    from mounts.sdk.doom2016.graphics.looks import Layer, LayeredLook

    def isconst(t):
        return isinstance(t, (list, tuple)) and bool(t) and t[0] == "const"

    def scalar(t):
        return float(t[1][0]) if isconst(t) else image_of(t)

    def colour(t):
        return tuple(float(x) for x in t[1][:3]) if isconst(t) else image_of(t)

    def extra(slot):
        return tex["multilayerextramap%d" % (int(slot) - 1)]

    def note(sentence):
        if notes is not None:
            notes.append(sentence)

    look = LayeredLook(wounds=bool(wounds))
    mask = tex["layerblendmask"]
    look.layermask = None if isconst(mask) and not any(mask[1]) else image_of(mask)
    for i in range(4):
        if not present[i]:
            continue
        k = i + 1
        sp, em = vec["blendlayer%dspecular" % k], vec["blendlayer%demissive" % k]
        normal = tex["blendlayer%dnormalmap" % k]
        flat = isconst(normal) and [float(x) for x in normal[1]] == [0.5, 0.5, 1.0, 1.0]
        look.layers[i] = Layer(
            colour=colour(tex["blendlayer%dalbedomap" % k]),
            normal=None if flat else image_of(normal),
            smoothness=scalar(tex["blendlayer%dsmoothnessmap" % k]),
            height=scalar(tex["blendlayer%dheightmap" % k]),
            specular=image_of(extra(sp[3])) if sp[3] else tuple(float(x) for x in sp[:3]),
            glow=image_of(extra(em[3])) if em[3] else tuple(float(x) for x in em[:3]),
            repeat=float(vec["layerstilingfactor"][i]),
            tiling=tuple(float(x) for x in vec["blendlayer%dtiling" % k][:2]),
            scroll=tuple(float(x) for x in vec["blendlayer%dtiling" % k][2:4]),
            coverage=float(vec["multiblendlayerscale"][i]),
            heightblend=float(vec["multiblendheightmapscale"][i]),
            softness=float(vec["multiblendsoftness"][i]),
            weights=tuple(float(vec[n][i]) for n in ("multiblendalbedoscale", "multiblendnormalscale",
                                                     "multiblendspecularscale", "multiblendsmoothnessscale",
                                                     "multiblendemissivescale")))
        for what, v in (("specular", sp), ("glow", em)):
            if v[3] and [float(x) for x in v[:3]] != [1.0, 1.0, 1.0]:
                note("layer %d %s: an image with the colour factor %s; the look takes the image alone" %
                     (k, what, tuple(v[:3])))
    look.baseheight = scalar(tex["blendlayer0heightmap"])
    look.baseheightblend = float(vec["blendheightmapscale"][0])
    look.basetiling = tuple(float(x) for x in vec["blendlayer0tiling"][:2])
    look.basescroll = tuple(float(x) for x in vec["blendlayer0tiling"][2:4])
    look.baseglow = tuple(float(x) for x in vec["blendlayer0emissive"][:3])
    ember = vec["multilayerember"]
    if ember[0] == 1.0:
        if ember[2]:
            look.burn = image_of(extra(ember[2]))
        else:
            note("the burn has no burnt tile (one colour): written with the constant image")
            look.burn = image_of(tex["multilayerextramap0"])
        look.burnglow = image_of(extra(ember[1])) if ember[1] else None
        look.burnblood = image_of(extra(ember[3])) if ember[3] else None
        look.burntiling = tuple(float(x) for x in vec["multilayerembertiling"][:2])
        look.burnnoise = tuple(float(x) for x in vec["multilayerembernoise"])
        look.burnheat = tuple(float(x) for x in vec["multilayeremberhot"][:3])
    return look


def program_look(spec, images, escale, image_of, wounds=False, notes=None):
    """The LayeredLook of a multilayer spec: ``program_parms``' description of the draw, written as a look."""
    vec, tex = program_parms(spec, images, escale, notes)
    present = [L is not None for L in (spec.get("layers") or [None] * 4)]
    return layered_look(vec, tex, present, image_of, wounds, notes)
