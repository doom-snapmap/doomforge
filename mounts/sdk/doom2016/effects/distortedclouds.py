"""DOOM 2016's distortedclouds program as an emissive surface: its degamma, its two-image bake and the material text that names it (split from the Eternal emissive rules, DFC; moved verbatim)."""

from __future__ import annotations

from dataclasses import dataclass, field
import numpy as np


PROGRAM = "distortedclouds"


FLOW_UNIT = 0.025              # the program's own flow strength, in texture coordinates


SORT_ADJUST = 180.0            # sortBackgroundFar (470) + 180 = sortTrans (650): where 2016's own fx models sort


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c: float) -> float:
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def degamma_approx(x):
    """2016's SRGBlinearApprox (global.inc), applied by tex2DDeGammaApprox to all four channels."""

    x = np.asarray(x, dtype=np.float64)
    return x * (x * (x * 0.305306011 + 0.682171111) + 0.012522878)


_INV_X = np.linspace(0.0, 1.0, 4097)


_INV_Y = degamma_approx(_INV_X)


def degamma_inverse(y):
    """The stored value whose degamma_approx is `y` (clipped to 0..1)."""

    return np.interp(np.clip(np.asarray(y, dtype=np.float64), 0.0, float(_INV_Y[-1])), _INV_Y, _INV_X)


def sample(img: np.ndarray, cx, cy) -> np.ndarray:
    """`img` (h, w, c) at texture coordinates cx, cy (arrays, in repeats), bilinear, wrapping."""

    h, w = img.shape[:2]
    x = (np.asarray(cx, dtype=np.float64) * w - 0.5) % w
    y = (np.asarray(cy, dtype=np.float64) * h - 0.5) % h
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    x1, y1 = (x0 + 1) % w, (y0 + 1) % h
    return (img[y0, x0] * (1 - fx) * (1 - fy) + img[y0, x1] * fx * (1 - fy)
            + img[y1, x0] * (1 - fx) * fy + img[y1, x1] * fx * fy)


@dataclass
class Bake:
    scroll: np.ndarray                 # S: (h, w, 4) the values the fragment program must read (after its degamma)
    still: np.ndarray                  # M
    period: tuple                      # uv units the two images span (P, Q)
    matrix_speed: tuple                # texture matrix translation per second, in texture coordinates
    scroll_speed: tuple                # tiling.zw: S's own translation per second on top of the matrix
    color2: tuple                      # linear, as the program must receive it
    factor: float
    second_in: str | None              # "scroll", "still" or None
    notes: list = field(default_factory=list)

    def stored(self, which: str) -> np.ndarray:
        """The texels to cook: what `degamma_approx` turns back into the values above."""

        return degamma_inverse(getattr(self, which)).astype(np.float32)

    def output(self, u, v, t=0.0, quantized: bool = False):
        """The 2016 program on this bake, without flow, fog and depth falloff: (rgb before the premultiply, alpha)."""

        def tex(which, cx, cy):
            img = getattr(self, which)
            if quantized:
                img = degamma_approx(np.round(self.stored(which) * 255.0) / 255.0)
            return sample(img, cx, cy)
        p, q = self.period
        mx = np.asarray(u) / p + t * self.matrix_speed[0]
        my = np.asarray(v) / q + t * self.matrix_speed[1]
        cloud = tex("scroll", mx + t * self.scroll_speed[0], my + t * self.scroll_speed[1]) * np.asarray(self.color2)
        mask = tex("still", mx, my)
        rgb = cloud[..., :3] + self.factor * cloud[..., :3] * mask[..., :3]
        return rgb, np.clip(cloud[..., 3] * mask[..., 3], 0.0, 1.0)


def material_lines(b: Bake, scroll_image: str, still_image: str, flow_image: str, *, flow_tiling=(0.0, 0.0),
                   flow_speed=(0.0, 0.0), flow_strength=(0.0, 0.0), edge_falloff: float = 0.0) -> list[str]:
    """The decl lines of the 2016 material (the caller adds the common tail)."""
    return surface_lines(scroll_image, still_image, flow_image, period=b.period, matrix_speed=b.matrix_speed,
                         scroll_speed=b.scroll_speed[0], color2=b.color2, factor=b.factor, flow_tiling=flow_tiling,
                         flow_speed=flow_speed, flow_strength=flow_strength, edge_falloff=edge_falloff)


def surface_lines(scroll_image, still_image, flow_image, *, period, matrix_speed, scroll_speed, color2, factor,
                  flow_tiling=(0.0, 0.0), flow_speed=(0.0, 0.0), flow_strength=(0.0, 0.0),
                  edge_falloff=0.0, transpose_uv=False):
    """Write the stock uniforms for two cooked images, optionally stored on swapped UV axes."""

    def f(x):
        return f"{x:.6f}"

    def v4(vals):
        return "{ " + ", ".join(f(x) for x in vals) + " }"
    p, q = period
    lines = [f"stageprogram\t{PROGRAM}", f"transmap\t{scroll_image}", f"transmap1\t{still_image}", f"flowvariation\t{flow_image}",
             "tiling\t" + v4([flow_strength[0] / FLOW_UNIT / p, flow_strength[1] / FLOW_UNIT / q, scroll_speed, 0.0]),
             "tiling2\t" + v4([flow_tiling[0], flow_tiling[1], flow_speed[0], flow_speed[1]]),
             # color2 is an `srgba` render parm in 2016 (its renderParm decl): the engine turns the material's value
             # from sRGB to linear, so the linear number the program must get is written as its sRGB value
             "color2\t" + v4([linear_to_srgb(c) for c in color2[:3]] + [color2[3]]), "factor\t" + f(factor),
             # Eternal's edgefalloff is a depth distance over which the surface fades into what it cuts; 0 is none
             "depthfalloff\t" + f(edge_falloff if edge_falloff > 0 else 0.01),
             "noshadows\t" + f(1.0), "stagesortadjust\t" + v4([SORT_ADJUST, 0.0, 0.0, 0.0]), "fogfactor\t" + f(1.0)]
    n = 1
    for key, scale_at, per, speed in (("smatrix", int(transpose_uv), p, matrix_speed[0]),
                                      ("tmatrix", int(not transpose_uv), q, matrix_speed[1])):
        if per != 1 or transpose_uv:
            row = [0.0, 0.0, 0.0, 0.0]
            row[scale_at] = 1.0 / per
            lines.append(f"{key}\t" + v4(row))
        if abs(speed) > 1e-9:
            lines += [f"temp{n}\t" + f(speed), f"{key}.w\ttime * temp{n}"]
            n += 1
    return lines
