"""Eternal's ``emissive`` render program as a DOOM 2016 material on the stock program ``distortedclouds``.

Eternal (renderProgResource ``emissive``, fragment module decoded in M15R; template ``template/emissive``, one
MATERIALPASS_BLEND pass, ``alphablendingmode`` 3)::

    flow = (flowmap(uv * flowTiling + t * flowSpeed).xy * 2 - 1) * flowStrength          (when flowTiling > 0)
    m1   = tiledmask (uv * k1 + t * s1 + flow);   m1.rgb *= surfaceemissivecolor
    m2   = tiledmask2(uv * k2 + t * s2 + flow);   m2.rgb *= surfaceemissivecolor2         (when k2 > 0)
    rgb  = surfaceemissivescale * mix(m1.rgb, m2.rgb, m2.a) * Color.rgb
    a    = emissivemask((uv + flow) * kO + t * sO).a * (usetiledmaskalpha ? m1.a : 1) * (usetiledmaskalpha2 ? m2.a : 1)
    a    = saturate(a);  rgb *= a                       -> blend ONE, ONE_MINUS_SRC_ALPHA:  dst * (1 - a) + rgb

``Color.w`` (the fx item's fade) is read by no live branch: the surface is drawn at full strength for as long as the
model is shown.  The two colours are ``srgb`` render parms (authored sRGB, linear in the program); the images'
formats are linear ones (FMT_BC7 = 23, FMT_BC3 = 11: the executable's own enum table), so their texels are used as
stored.

2016 ``distortedclouds`` (installed program decl; four installed sky materials)::

    flow  = (flowVariation(corner * tiling2.xy + time * tiling2.zw).xy * 2 - 1) * 0.025
    uv'   = (dot(uv1, sMatrix), dot(uv1, tMatrix))                    the texture matrix; uv1 = (u, v, 0, 1)
    cloud = degamma(transMap (uv' + flow * tiling.xy + (time * tiling.z, time.y * tiling.w)))
    mask  = degamma(transMap1(uv' + flow))
    cloud *= color2;  cloud.rgb += factor.x * cloud.rgb * mask.rgb         (color2: an `srgba` parm, linear here)
    a     = cloud.a * mask.a * saturate(depth difference / depthFalloff)
    a     = saturate(a);  rgb *= a      (PREMULTIPLY_ALPHA_BLENDED)   -> blend GL_ONE GL_ONE_MINUS_SRC_ALPHA

That is Eternal's mode 3 (the same macro, the same blend), with the emission scaled in the fragment program (so a scale
of 10 is not clamped as a vertex colour is), one image that scrolls by ``tiling.z`` over the texture matrix and one
that moves with the texture matrix alone.  The fragment program reads no ``$color``: like Eternal's, the picture does
not depend on the fx item's fade.

A layer whose coordinate is ``uv * k + t * s`` shows a fixed pattern moving at ``s / k`` in uv units a second.  The
bake therefore needs two images when the layers have at most two such velocities: S (``transMap``) holds the first
tiled mask (the colour), M (``transMap1``) the opacity mask; the second tiled mask goes into whichever of the two
moves at its own velocity.  Both are drawn over a whole number of uv units so that every layer repeats a whole number
of times (the demon's blade: the second mask tiles 0.8, so five units), and the texture matrix scales uv to it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from mounts.sdk.doom2016.effects.distortedclouds import (  # noqa: F401 - moved to the writer (DFC); re-exported for this module's users
    Bake,
    FLOW_UNIT,
    PROGRAM,
    SORT_ADJUST,
    _INV_X,
    _INV_Y,
    degamma_approx,
    degamma_inverse,
    linear_to_srgb,
    material_lines,
    sample,
    srgb_to_linear,
)

EPS = 1.0 / 256.0              # color2 when M's colour carries the second mask's mix (see bake)
MAX_PERIOD = 8


@dataclass
class Layer:
    """One sampled image of Eternal's material: its texels (h, w, 4) in 0..1, its tiling and speed per axis."""

    image: np.ndarray
    tiling: tuple = (1.0, 1.0)
    speed: tuple = (0.0, 0.0)
    colour: tuple = (1.0, 1.0, 1.0)          # linear; multiplies the layer's rgb (the tiled masks)
    use_alpha: bool = True                   # its alpha multiplies the opacity

    def velocity(self) -> tuple:
        return tuple(self.speed[i] / self.tiling[i] if self.tiling[i] else 0.0 for i in range(2))

    def at(self, u, v, t=0.0) -> np.ndarray:
        return sample(self.image, np.asarray(u) * self.tiling[0] + t * self.speed[0],
                      np.asarray(v) * self.tiling[1] + t * self.speed[1])


def eternal_output(opacity: Layer, first: Layer, second: Layer | None, scale: float, u, v, t=0.0):
    """Eternal's program without the flow map and the fog: (rgb before the premultiply, alpha)."""

    m1 = first.at(u, v, t)
    rgb = m1[..., :3] * np.asarray(first.colour)
    a = opacity.at(u, v, t)[..., 3]
    if first.use_alpha:
        a = a * m1[..., 3]
    if second is not None:
        m2 = second.at(u, v, t)
        rgb = rgb * (1 - m2[..., 3:4]) + m2[..., :3] * np.asarray(second.colour) * m2[..., 3:4]
        if second.use_alpha:
            a = a * m2[..., 3]
    return scale * rgb, np.clip(a, 0.0, 1.0)


def _period(tilings) -> int:
    for p in range(1, MAX_PERIOD + 1):
        if all(abs(k * p - round(k * p)) < 1e-3 and round(k * p) >= 1 for k in tilings):
            return p
    return 1


def _same(a, b) -> bool:
    return all(abs(x - y) < 1e-6 for x, y in zip(a, b))


def bake(opacity: Layer, first: Layer, second: Layer | None, scale: float, *, width: int = 512, height: int = 512) -> Bake:
    """The two images and the material numbers.  `width` is the size of one uv unit's worth when the period is 1;
    a longer period is drawn over the next power of two up to four times that."""

    notes = []
    v_o, v_1 = opacity.velocity(), first.velocity()
    second_in = None
    if second is not None:
        v_2 = second.velocity()
        if _same(v_2, v_1):
            second_in = "scroll"
        elif _same(v_2, v_o):
            second_in = "still"
        else:
            second_in = "scroll"
            notes.append("the second tiled mask moves at %s uv a second, neither the first's %s nor the opacity mask's %s: "
                         "it is drawn with the first and moves with it (the program has two moving images)"
                         % (tuple(round(x, 4) for x in v_2), tuple(round(x, 4) for x in v_1), tuple(round(x, 4) for x in v_o)))
    layers = [opacity, first] + ([second] if second is not None else [])
    p = _period([layer.tiling[0] for layer in layers])
    q = _period([layer.tiling[1] for layer in layers])
    for axis, per in (("u", p), ("v", q)):
        ks = [layer.tiling[0 if axis == "u" else 1] for layer in layers]
        if any(abs(k * per - round(k * per)) >= 1e-3 or round(k * per) < 1 for k in ks):
            notes.append(f"tilings {ks} along {axis} have no common period up to {MAX_PERIOD} units: drawn over one unit, "
                         "a layer's last repeat is cut at the seam")
    w = min(width * 4, 1 << max(0, math.ceil(math.log2(width * p))))
    h = min(height * 4, 1 << max(0, math.ceil(math.log2(height * q))))
    uu, vv = np.meshgrid((np.arange(w) + 0.5) / w * p, (np.arange(h) + 0.5) / h * q)
    m1 = first.at(uu, vv)
    t1c = m1[..., :3] * np.asarray(first.colour)
    o = opacity.at(uu, vv)
    s_rgb, s_a = t1c, (m1[..., 3] if first.use_alpha else np.ones_like(m1[..., 3]))
    m_rgb, m_a = np.ones_like(t1c), o[..., 3]
    color2, factor = (1.0, 1.0, 1.0, 1.0), scale - 1.0
    if scale < 1.0:
        color2, factor = (scale, scale, scale, 1.0), 0.0
    if second is not None:
        m2 = second.at(uu, vv)
        t2c = m2[..., :3] * np.asarray(second.colour)
        e = m2[..., 3:4]
        if second_in == "scroll":
            s_rgb = t1c * (1 - e) + t2c * e
            if second.use_alpha:
                s_a = s_a * m2[..., 3]
        else:
            # M's colour scales S's: rgb = S.rgb * (eps + eps * factor * M.rgb).  The mix of the two tinted layers is
            # written as the first layer times m = (1 - e) + e * t2c / (c1 * mean of the first layer's own texels):
            # exact where the second mask is absent, and where it is present up to the first layer's variation
            # about its mean (the second layer moves against the first and cannot be divided by it texel for texel).
            mean1 = max(float(first.image[..., :3].mean()), 1e-3)
            c1 = np.asarray(first.colour, dtype=np.float64)
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = np.where(c1 > 1e-6, t2c / (np.maximum(c1, 1e-6) * mean1), 0.0)
            if np.any((c1 <= 1e-6) & (np.asarray(second.colour) > 1e-6)):
                notes.append("a channel the first colour does not have cannot take the second colour (it scales the first layer)")
            m = (1 - e) + e * ratio
            m_max = max(1.0, float(m.max()))
            m_rgb = m / m_max
            color2, factor = (EPS, EPS, EPS, 1.0), (scale * m_max - EPS) / EPS
            if second.use_alpha:
                m_a = m_a * m2[..., 3]
            notes.append("the second tiled mask moves with the opacity mask (the same %s uv a second): its colour is "
                         "mixed in through the still image's rgb as a factor on the first layer (first layer mean %.3f)"
                         % (tuple(round(x, 4) for x in v_o), mean1))
    s = np.clip(np.concatenate([s_rgb, s_a[..., None]], axis=2), 0.0, 1.0)
    m_img = np.clip(np.concatenate([m_rgb, m_a[..., None]], axis=2), 0.0, 1.0)
    matrix_speed = (v_o[0] / p, v_o[1] / q)
    scroll_speed = ((v_1[0] - v_o[0]) / p, (v_1[1] - v_o[1]) / q)
    if abs(scroll_speed[1]) > 1e-9:
        notes.append("the colour layer's own speed along v (%.4f) is not carried: the program moves it along v by its "
                     "second clock (time.y), which is not the material's time" % scroll_speed[1])
        scroll_speed = (scroll_speed[0], 0.0)
    return Bake(scroll=s, still=m_img, period=(p, q), matrix_speed=matrix_speed, scroll_speed=scroll_speed,
                color2=color2, factor=factor, second_in=second_in, notes=notes)


__all__ = ["PROGRAM", "Layer", "Bake", "bake", "eternal_output", "material_lines", "srgb_to_linear", "linear_to_srgb", "degamma_approx",
           "degamma_inverse", "sample"]
