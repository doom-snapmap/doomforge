"""An Eternal hair material as a DOOM 2016 material on 2016's own hair programs.

Eternal (read in the install's renderProgResources ``hairnew``, ``prezdrawalphahair`` and ``hairshadow``, the
fragment modules decoded with the M15R SPIR-V reader; template ``template/hair``).  A material whose template's
passes draw with ``hairnew`` (opaque), ``prezdrawalphahair`` (the depth prepass) and ``hairshadow`` (the shadow) is a
hair card:

* every map is sampled at ``uv * tiling.xy`` (``tiling.zw`` is read by none of the three programs);
* the prepass kills a fragment when ``albedo.a < hairalphatestvalue * noise`` (a blue-noise texel: a dithered
  coverage of ``albedo.a / hairalphatestvalue``), the shadow when ``albedo.a < hairalphatestvalue``;
* the opaque pass lights ``albedo.rgb`` with the specular, normal and smoothness maps and the two-lobe anisotropic
  model of 2016's ``hair.inc``: the lobes' tangents shifted by ``hairanisospecularshift1/2 * mask``, their roughness
  ``1 - hairanisosmoothness1/2``, ``mask = saturate(shiftmask.x * hairspecularshiftscale)``, the diffuse wrapped by
  ``hairdiffusewrap``.  The images' formats decode in hardware (``FMT_*_SRGB`` colour sRGB, alpha and the BC4 masks
  linear).

DOOM 2016 (the installed program decls ``hairnew``, ``hairprez``, ``hairblending``, ``hairshadow`` and ``hair.inc``,
shipped in ``gameresources`` and ``snap_gameresources``; the six stock hair cards, Olivia's, write the four) is the
same program with constants where Eternal has maps: ``inputs.specular = hairParms.x``, ``inputs.smoothness =
hairParms.y``, a flat normal, ``mask = saturate(degamma(sparePowerMap(uv * tiling.xy).x) * 4)``, wrap
``hairParms.z``; ``hairprez`` and ``hairshadow`` kill below ``hairParms.w`` on ``degamma(sparediffusemap.a)``
(2016's ``tex2DDeGamma`` decodes all four channels in the program), and ``hairblending`` draws the card again,
blended by its alpha, where the prepass left no depth: 2016's way of drawing the partial coverage Eternal's dither
gives.

So the rule (checked on the 55 Eternal materials on ``template/hair``: every one inherits it directly, tiles its maps
by 1, overrides only Parms, but one adds a blend pass; read):

* ``sparediffusemap`` is ``hairalbedomap``; ``hairParms.w`` is ``hairalphatestvalue`` through 2016's degamma, so the
  opaque card covers exactly the texels Eternal's dither covers in full;
* ``sparepowermap`` is the shift mask re-encoded ``srgb(clamp(mask * hairspecularshiftscale / 4))``, so 2016's
  ``saturate(degamma(x) * 4)`` is Eternal's ``saturate(mask * scale)``;
* ``anisoSpecularParms`` is (shift1, shift2, smoothness1, smoothness2), ``hairParms.z`` the wrap;
* ``hairParms.x`` and ``.y`` are the specular and smoothness maps' means over the card's coverage (the albedo's
  alpha): 2016's program reads no specular, smoothness or normal map, and the drop is reported;
* ``tiling.xy`` scales only 2016's shift mask: a card whose Eternal tiling is not 1 is reported (none is);
* the pre-pass, the shadow and the blended edge are Snapmap+'s ``snapmapplus/hair/<program>`` (snapmap-plus
  ``modprog.c``, ``programs/shaders/hair.rp``): 2016's three with the death fade of its skin programs added, since
  no 2016 hair program reads ``deathfadeopacity`` and the card would stand whole over the dissolving body until its
  removal, where Eternal's pre-pass kills the card while the instance's ``deathfadeopacity`` is below 1 (the opaque
  ``hairnew`` draws only where the pre-pass left depth and stays 2016's).
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Eternal's hair passes, by the program each draws with (template/hair's Passes)
ETERNAL_PASSES = {"MATERIALPASS_OPAQUE": "hairnew", "MATERIALPASS_Z_PREPASS": "prezdrawalphahair",
                  "MATERIALPASS_SHADOW": "hairshadow"}
#: the hair card's programs: 2016's own as its hair cards write them, the three that clip with Snapmap+'s death fade
#: (snapmap-plus SH_MODPROG_HR_PREFIX) named in quotes as a material names any program
PROGRAM_LINES = ('stageprogram\t"snapmapplus/hair/hairblending"', 'zprepassprogram\t"snapmapplus/hair/hairprez"',
                 "ambientprogram\thairnew", 'shadowprogram\t"snapmapplus/hair/hairshadow"')
#: the standard maps 2016's hair cards set beside their spare maps (olivia_haircard)
STOCK_LINES = ('specularmap\t"textures/system/constant_color/black_noalpha"',
               'powermap\t"textures/system/constant_color/white"')
#: 2016's hair.inc: mask = saturate(degamma(sparePowerMap.x) * 4)
SHIFT_SCALE_2016 = 4.0
MAPS = ("hairalbedomap", "hairspecularmap", "hairnormalmap", "hairsmoothnessmap", "hairspecularshiftmaskmap")
CONSTANT = "textures/system/constant_color/"


def is_hair(passes: dict[str, str]) -> bool:
    """Whether a material's passes (pass name -> its program) are Eternal's hair passes."""
    return all((passes.get(p) or "").lower() == prog for p, prog in ETERNAL_PASSES.items())


def srgb_to_linear(v: float) -> float:
    """2016's SRGBlinear (global.inc), Eternal's hardware sRGB decode."""
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def linear_to_srgb(v: float) -> float:
    return v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


def constant(path: str) -> float | None:
    """The value of one of Eternal's constant images (``textures/system/constant_color/<name>``), None otherwise."""
    p = path.lower()
    if not p.startswith(CONSTANT):
        return None
    name = p[len(CONSTANT):].split(".")[0]
    if name.startswith("white"):
        return 1.0
    if name.startswith("black"):
        return 0.0
    return None


def shift_mask_values(values, scale: float) -> list[int]:
    """The shift mask's texels (0..255, Eternal's linear BC4) re-encoded for 2016's ``saturate(degamma(x) * 4)``."""
    out = []
    for v in values:
        x = min(1.0, max(0.0, v / 255.0 * scale / SHIFT_SCALE_2016))
        out.append(int(round(linear_to_srgb(x) * 255.0)))
    return out


def coverage_mean(values, weights) -> float | None:
    """The mean of ``values`` weighted by ``weights`` (the card's coverage), None when nothing is covered."""
    total = sum(weights)
    if total <= 0:
        return None
    return sum(v * w for v, w in zip(values, weights)) / total


@dataclass
class HairLook:
    """A hair card in 2016's terms: the numbers of its material; its two images are named by the stage."""
    alpha_test: float                       # Eternal's hairalphatestvalue
    wrap: float
    shift: tuple[float, float]
    smoothness_lobes: tuple[float, float]
    tiling: tuple[float, float]
    specular: float = 0.04
    smoothness: float = 0.5
    dropped: list[str] = field(default_factory=list)

    def lines(self, albedo: str, mask: str) -> list[str]:
        """The material's lines (the stage adds the virtual-texture tail every 2016 material carries)."""
        w = srgb_to_linear(self.alpha_test)
        return ["{", *PROGRAM_LINES, *STOCK_LINES,
                "hairparms\t{ %.6f, %.6f, %.6f, %.6f }" % (self.specular, self.smoothness, self.wrap, w),
                "anisospecularparms\t{ %.6f, %.6f, %.6f, %.6f }" % (self.shift + self.smoothness_lobes),
                "tiling\t{ %.6f, %.6f, 0.000000, 0.000000 }" % self.tiling,
                f"sparepowermap\t{mask}", f"sparediffusemap\t{albedo}"]


def look(parms: dict[str, str]) -> HairLook:
    """The numbers of a hair card from its resolved Parms (key -> value, the material's own over its template's)."""
    f = lambda k: float(parms[k])          # noqa: E731
    out = HairLook(alpha_test=f("hairalphatestvalue"), wrap=f("hairdiffusewrap"),
                   shift=(f("hairanisospecularshift1"), f("hairanisospecularshift2")),
                   smoothness_lobes=(f("hairanisosmoothness1"), f("hairanisosmoothness2")),
                   tiling=(f("tiling.x"), f("tiling.y")))
    if out.tiling != (1.0, 1.0):
        out.dropped.append(f"Eternal tiles every map of the card by {out.tiling}; 2016's hair program tiles only "
                           "the shift mask, so the colour and the alpha test are drawn untiled")
    return out


__all__ = ["ETERNAL_PASSES", "HairLook", "MAPS", "PROGRAM_LINES", "SHIFT_SCALE_2016", "constant", "coverage_mean",
           "is_hair", "linear_to_srgb", "look", "shift_mask_values", "srgb_to_linear"]
