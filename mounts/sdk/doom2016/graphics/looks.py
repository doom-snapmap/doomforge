"""The two looks of the Graphics SDK that need more than the game's own material keys, and their writer.

``LayeredLook`` (``type layered``: a surface of up to four tiled layers over the material's own pages) and
``ParticleLook`` (``type particle``: a particle stage's shading). The fields, their spelling and their defaults are
the product's ``docs/graphics-sdk.md``; a value is an image (its resource name, a string), a number or a tuple.
``layered_material_lines`` and ``particle_material_lines`` write the material's lines: ``look <kind>``, the base
material's own lines, then only the fields that differ from the defaults.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union

Image = str
Value = Union[Image, float, tuple]


# ------------------------------------------------------------------------------------------------ the fields
@dataclass
class Layer:
    """One tiled layer of a layered look (``layer<i>...``). A layer with no ``colour`` is not there."""

    colour: Union[Image, tuple, None] = None          # layer<i>: an image or { r, g, b }
    normal: Union[Image, None] = None                 # layer<i>normal (none: flat)
    smoothness: Union[Image, float] = 0.5
    height: Union[Image, float] = 0.5
    specular: Union[Image, tuple] = (0.0, 0.0, 0.0)
    glow: Union[Image, tuple] = (0.0, 0.0, 0.0)
    repeat: float = 1.0
    tiling: tuple = (1.0, 1.0)
    scroll: tuple = (0.0, 0.0)
    coverage: float = 1.0
    heightblend: float = 1.0
    softness: float = 0.25
    weights: tuple = (1.0, 1.0, 1.0, 1.0, 1.0)         # colour, normal, specular, smoothness, glow


def _four_layers() -> list:
    return [Layer() for _ in range(4)]


@dataclass
class LayeredLook:
    wounds: bool = False
    layermask: Union[Image, None] = None
    layers: list = field(default_factory=_four_layers)
    baseheight: Union[Image, float] = 0.5
    baseheightblend: float = 1.0
    basetiling: tuple = (1.0, 1.0)
    basescroll: tuple = (0.0, 0.0)
    baseglow: tuple = (1.0, 1.0, 1.0)
    burn: Union[Image, None] = None
    burnglow: Union[Image, None] = None
    burnblood: Union[Image, None] = None
    burntiling: tuple = (4.0, 4.0)
    burnnoise: tuple = (1.0, 4.0, 0.7, 0.4)             # tiling, speed, threshold, flicker
    burnheat: tuple = (1.0, 0.07, 0.0)


@dataclass
class ParticleLook:
    lighting: str = "unlit"                             # unlit, lit, explosion
    glow: float = 1.0
    glowmask: Union[Image, None] = None
    glowmaskcolour: tuple = (1.0, 1.0, 1.0)
    glowmaskcolour2: Union[tuple, None] = None
    glowmaskstrength: float = 0.0
    gradient: tuple = (1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
    nearfade: Union[tuple, None] = None                 # { begin, end }
    farfade: Union[tuple, None] = None
    softdistance: Union[float, None] = None
    depthoffset: float = 0.0
    litscale: float = 1.0
    erosion: str = "no"
    colourramp: Union[Image, None] = None
    colourrampspace: str = "linear"
    coverage: Union[tuple, None] = None
    viewanglefade: float = 1.0


# ------------------------------------------------------------------------------------------------ writing
def _num(x) -> str:
    s = "%.9g" % (float(x) + 0.0)
    return "0" if s == "-0" else s


def _text(v) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, (tuple, list)):
        return "{ %s }" % ", ".join(_num(x) for x in v)
    return _num(v)


def _same(a, b) -> bool:
    if isinstance(a, str) or isinstance(b, str) or a is None or b is None:
        return a == b
    ta = tuple(a) if isinstance(a, (tuple, list)) else (a,)
    tb = tuple(b) if isinstance(b, (tuple, list)) else (b,)
    return len(ta) == len(tb) and all(float(x) == float(y) for x, y in zip(ta, tb))


def _differing(look, default, names, prefix="") -> list[str]:
    """``key<TAB>value`` for each field of ``names`` that is set and differs from ``default``'s."""
    out = []
    for name in names:
        v, d = getattr(look, name), getattr(default, name)
        if v is not None and not _same(v, d):
            out.append("%s%s\t%s" % (prefix, name, _text(v)))
    return out


LAYER_FIELDS = ("colour", "normal", "smoothness", "height", "specular", "glow", "repeat", "tiling", "scroll",
                "coverage", "heightblend", "softness", "weights")
BASE_FIELDS = ("baseheight", "baseheightblend", "basetiling", "basescroll", "baseglow", "burn", "burnglow",
               "burnblood", "burntiling", "burnnoise", "burnheat")
PARTICLE_FIELDS = ("lighting", "glow", "glowmask", "glowmaskcolour", "glowmaskcolour2", "glowmaskstrength", "gradient", "nearfade", "farfade",
                   "softdistance", "depthoffset", "litscale", "erosion", "colourramp", "colourrampspace", "coverage", "viewanglefade")


def layered_material_lines(look: LayeredLook, base_lines) -> list[str]:
    """The lines of a ``type layered`` material: the type key, the base material's own lines, then each field that
    differs from the default, in the SDK's spelling."""
    default, dlayer = LayeredLook(), Layer()
    out = ["type\tlayered"] + list(base_lines)
    if look.wounds:
        out.append("wounds\tyes")
    if look.layermask is not None:
        out.append("layermask\t%s" % look.layermask)
    for i, layer in enumerate(look.layers, 1):
        for name in LAYER_FIELDS:
            v, d = getattr(layer, name), getattr(dlayer, name)
            if v is None or (name != "colour" and _same(v, d)):
                continue
            out.append("layer%d%s\t%s" % (i, "" if name == "colour" else name, _text(v)))
    out += _differing(look, default, BASE_FIELDS)
    return out


def particle_material_lines(look: ParticleLook, base_lines) -> list[str]:
    """The lines of a ``type particle`` material: the type key, the base material's own lines, then each field that
    differs from the default."""
    return ["type\tparticle"] + list(base_lines) + _differing(look, ParticleLook(), PARTICLE_FIELDS)


# ------------------------------------------------------------------------------------------------ reading
def _fields(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            out.setdefault(k.strip(), v.strip())
    return out


def _parse(v: str):
    v = v.strip()
    if v.startswith("{"):
        return tuple(float(x) for x in v.strip("{} ").split(","))
    try:
        return float(v)
    except ValueError:
        return v


def parse_particle_look(text: str) -> ParticleLook | None:
    """The ``ParticleLook`` a material text writes, or None when the text is not a ``type particle`` material."""
    f = _fields(text)
    if f.get("type") != "particle":
        return None
    look = ParticleLook()
    for name in PARTICLE_FIELDS:
        if name in f:
            setattr(look, name, f[name] if name in ("lighting", "glowmask", "colourramp", "colourrampspace") else _parse(f[name]))
    return look


__all__ = ["Layer", "LayeredLook", "ParticleLook", "layered_material_lines", "particle_material_lines",
           "parse_particle_look"]
