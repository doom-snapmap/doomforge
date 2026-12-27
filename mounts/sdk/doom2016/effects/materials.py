"""DOOM 2016 effect materials: the uber particle programs and their constants, the material tail, the light materials and the index of the installed game's own effect materials (split from the Eternal effect rules, DFC; moved verbatim)."""

from __future__ import annotations

import collections
import json
import re
from pathlib import Path


TAIL = (
    "lightprojatlasscalebias\t0.000000\n"
    "lightfalloffatlasscalebias\t0.000000\n"
    "decalsatlasalbedoscalebias\t0.000000\n"
    "decalsatlasspecularscalebias\t0.000000\n"
    "decalsatlasnormalscalebias\t0.000000\n"
    "virtualtexturefeedbackfloat\t{ 1.000000, 2048.000000, 245760.000000, 16.000000 }\n"
    "physicalfilterparms\tphysicalvmtrfilterparms\n"
    "minlodmap\t_black\n"
    "pagetablemap\t_vmtrpagetable\n"
    "physicalmappingsmap\t_physicalvmtrmappings\n"
    "physicalpagesmaparray0\t_physicalvmtrpages0\n"
    "physicalpagesmaparray1\t_physicalvmtrpages0\n"
    "physicalpagesmap4\t_black\n"
    "physicalpagesprtmap4\t_black\n"
)


_TAIL_KEYS = [line.split("\t")[0] for line in TAIL.splitlines()]


UBER_PROGRAM = {0: "transsortblend", 1: "particleshighq", 2: "liquidhighq", 3: "liquidhighq", 4: "explosionhighq"}


# Keys a 2016 uber particle program writes beside the image that have no
# Eternal counterpart: the program's own constants (the value 2016's own
# materials of that program write most often; StockMaterials.common).
PROGRAM_CONSTANTS = {
    "transsortblend": ("particleuberparms2", "particleuberparms3"),
    "particleshighq": ("particleuberparms2", "particleuberparms3"),
    "liquidhighq": ("particleuberparms2", "particleuberparms3", "constantopacity", "constantspec", "constantsmoothness"),
    "explosionhighq": ("particleuberparms2", "particleuberparms3", "color2", "color3", "smokebrightness", "emissivemult"),
}


# Materials 2016's engine owns: generic light falloff projections (2016 lights sample only the
# engine light atlas; see the module report).
LIGHT_MATERIALS = {"lights/gaus", "lights/defaultpointlight", "lights/gaus_flicker_01",
                   "lights/analytical/point/point_p50"}


def _f(v: float) -> str:
    return f"{v:.6f}"


def _v4(vals) -> str:
    return "{ " + ", ".join(_f(v) for v in vals) + " }"


class StockMaterials:
    """The installed game's effect materials, by program: which keys each
    program's materials write and the most common value of each."""

    SCHEMA = "doomforge.stock-effect-materials.v1"

    def __init__(self, stock, cache: Path):
        self.keys: dict[str, collections.Counter] = {}
        self.values: dict[str, dict[str, str]] = {}
        self.direct: dict[str, list[str]] = {}
        from mounts.sdk.core.cachefs import read_json

        doc = read_json(cache) if cache.is_file() else None
        if doc:
            if doc.get("schema") == self.SCHEMA:
                self.keys = {p: collections.Counter(c) for p, c in doc["keys"].items()}
                self.values, self.direct = doc["values"], doc["direct"]
                return
        vals: dict[str, dict[str, collections.Counter]] = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
        seen = set()
        for row in stock.rows:
            if row.type != "material" or row.name in seen:
                continue
            if not row.name.startswith(("textures/effects/", "textures/ribbons/", "models/")):
                continue
            seen.add(row.name)
            try:
                text = stock.read(row.path).decode("utf-8", "replace")
            except Exception:
                continue
            d = dict(line.split("\t", 1) for line in text.splitlines() if "\t" in line)
            prog = d.get("stageprogram") or d.get("ambientprogram") or "-"
            self.keys.setdefault(prog, collections.Counter()).update(d.keys())
            for k, v in d.items():
                vals[prog][k][v] += 1
            tm = d.get("transmap") or d.get("texturemap")
            if tm and not tm.startswith("_") and "transatlasmap" not in d:
                self.direct.setdefault(prog, []).append(row.name)
        self.values = {p: {k: c.most_common(1)[0][0] for k, c in kc.items()} for p, kc in vals.items()}
        from mounts.sdk.core.cachefs import atomic_write_text

        atomic_write_text(cache, json.dumps({"schema": self.SCHEMA, "keys": {p: dict(c) for p, c in self.keys.items()},
                                             "values": self.values, "direct": self.direct}, indent=1))

    def check(self, text: str) -> list[str]:
        d = [line.split("\t", 1)[0] for line in text.splitlines() if "\t" in line]
        prog = next((line.split("\t", 1)[1] for line in text.splitlines()
                     if line.startswith(("stageprogram\t", "ambientprogram\t"))), "-").strip('"')
        known = (set(self.keys.get(prog) or ()) | set(self.keys.get(self.PROGRAM_INHERITS.get(prog, "")) or ())
                 | set(self.PROGRAM_STOCK_KEYS.get(prog, ())))
        if not known:
            return [f"program {prog} is used by no installed material"]
        # an expression register (temp1, temp2 ...) belongs to the material system, not to a program: stock
        # materials of many programs write them (tv_static: `temp2 time * temp1`, spidermastermind: `temp6 color2.xyzx`)
        reads = self.PROGRAM_READS.get(prog, ())
        return [f"{prog}: key {k} is written by no installed material of this program"
                for k in d if k not in known and not re.fullmatch(r"temp\d+", k)
                and k.split(".", 1)[0] not in reads]

    # Render parms a stock program's own source reads although no installed material of it writes them (read in
    # the installed program decls).  basicBlendTwoSide inherits basicBlend: its vertex program takes the texture
    # coordinate through $sMatrix and $tMatrix and its colour is `$color * $colorscale.x * $factor.x * $color2 *
    # vertex colour`, blended GL_SRC_ALPHA GL_ONE_MINUS_SRC_ALPHA, two sided.
    PROGRAM_READS = {"basicblendtwoside": ("color2", "factor", "smatrix", "tmatrix"),
                     # distortedclouds: its fragment program scales the emission by $factor.x and its vertex program takes
                     # the texture coordinate through $sMatrix and $tMatrix (installed program decl)
                     "distortedclouds": ("factor", "smatrix", "tmatrix")}
    # a program whose installed materials lie outside the census (SnapMap's own two) is checked by its parent's
    PROGRAM_INHERITS = {"basicblendtwoside": "basicblend"}
    # a program whose installed materials lie outside the census's folders: the keys they write (distortedclouds:
    # four sky materials, textures/skies/dlc2/molten/molten_lava_glow and three more; work/M16/stockmat.py)
    PROGRAM_STOCK_KEYS = {"distortedclouds": ("stageprogram", "transmap", "transmap1", "flowvariation", "tiling", "tiling2",
                                              "color2", "depthfalloff", "noshadows", "stagesortadjust", "fogfactor")
                          + tuple(_TAIL_KEYS)}


# A particle stage's shading is a look (doomforge.doom2016.graphics: ``look particle``): the material names the stage's
# image (transmap, texanimdims) and the fields of the shading, and Snapmap+ draws it with the game's own program or,
# when the game's cannot, with its particle shading. The fields (the product's docs/graphics-sdk.md):
#   lighting  unlit, lit or explosion      glow  the emissive multiplier      glowmask  the stage's emissive sheet
#   glowmaskcolour / glowmaskstrength  the emissive mask's colour and multiplier (lit)
#   gradient  the explosion's two colours along the mask      nearfade { begin, end }  softdistance  depthoffset (units)
#   litscale  the scale of the light a lit stage takes (1; a NEW-system stage Eternal lights per vertex: 1 + its emissive)
# A field that holds its default is not written.
PARTICLE_LOOK = "look:particle"        # the handle of these materials in the checks (no program is named)
StockMaterials.PROGRAM_INHERITS[PARTICLE_LOOK] = "transsortblend"
StockMaterials.PROGRAM_STOCK_KEYS[PARTICLE_LOOK] = ("stageprogram", "transmap", "texanimdims") + tuple(_TAIL_KEYS)

LIGHTING = {0: "unlit", 1: "lit", 4: "explosion"}


def particle_base_lines(transmap: str, texanimdims: tuple | None) -> list[str]:
    """The stage material's own lines: its image, its flipbook and the material tail."""
    lines = [f"transmap	{transmap}"]
    if texanimdims and any(texanimdims):
        lines.append(f"texanimdims	{_v4([texanimdims[0], texanimdims[1], 0, 0])}")
    return lines + TAIL.splitlines()


def particle_look(mode: int, emissive_mult: float, mask_mult: float, depth_offset: float, near_begin: float,
                  near_end: float, soft: float, colour: tuple, colour2: tuple, emissive_map: str | None,
                  lit_scale: float = 1.0, *, glowmaskcolour2: tuple | None = None, farfade: tuple | None = None):
    """The ParticleLook of one stage's shading (lengths in units, colours as the shading uses them): the emissive
    mask's colour (lit) or the explosion's two gradient colours (``colour``, ``colour2``). The components the
    stage's mode does not read (an unlit stage's colours, a stage with no fade's distances) are not written."""
    from mounts.sdk.doom2016.graphics.looks import ParticleLook

    if int(mode) not in LIGHTING:
        raise ValueError(f"particle shading mode {mode} has no lighting (0 unlit, 1 lit, 4 explosion)")

    def r(x):       # the vectors were written with six decimals; a look says the same numbers
        return round(float(x), 6) + 0.0

    look = ParticleLook(lighting=LIGHTING[int(mode)], glow=r(emissive_mult), glowmask=emissive_map or None,
                        glowmaskstrength=r(mask_mult), depthoffset=r(depth_offset), litscale=r(lit_scale))
    if int(mode) == 4:
        look.gradient = tuple(r(x) for x in list(colour[:3]) + list(colour2[:3]))
    else:
        look.glowmaskcolour = tuple(r(x) for x in colour[:3])
    if int(mode) == 1 and mask_mult and glowmaskcolour2 is not None:
        look.glowmaskcolour2 = tuple(r(x) for x in glowmaskcolour2)
    if farfade and r(farfade[1]) > r(farfade[0]):
        look.farfade = tuple(r(x) for x in farfade)
    if r(near_begin) > r(near_end):
        look.nearfade = (r(near_begin), r(near_end))
    if r(soft) > 1e-3:
        look.softdistance = r(soft)
    return look


def particle_program_lines(transmap: str, mode: int, emissive_mult: float, mask_mult: float, depth_offset: float,
                           near_begin: float, near_end: float, soft: float, colour: tuple, colour2: tuple,
                           emissive_map: str | None, texanimdims: tuple | None, lit_scale: float = 1.0, *,
                           glowmaskcolour2: tuple | None = None, farfade: tuple | None = None, erosion=False,
                           colourramp: str | None = None, colourrampspace: str = "linear") -> list[str]:
    """The lines of a ``look particle`` material for one stage's shading (``particle_look``), with the stage's own
    lines (``particle_base_lines``) and the material tail."""
    from mounts.sdk.doom2016.graphics import particle_material_lines

    look = particle_look(mode, emissive_mult, mask_mult, depth_offset, near_begin, near_end, soft, colour, colour2,
                         emissive_map, lit_scale, glowmaskcolour2=glowmaskcolour2, farfade=farfade)
    if erosion:
        look.erosion = "yes"
    look.colourramp = colourramp
    look.colourrampspace = colourrampspace
    return particle_material_lines(look, particle_base_lines(transmap, texanimdims))


def particle_check_text(lines: list[str]) -> str:
    """A look particle material's text as ``StockMaterials.check`` reads it: the stock keys of its base lines (the
    look's own keys are the SDK's, checked by the product's compiler)."""
    tail = TAIL.splitlines()
    keep = [ln for ln in lines if ln.split("\t", 1)[0] in ("transmap", "texanimdims") or ln in tail]
    return '{\nstageprogram\t"%s"\n%s\n}\n' % (PARTICLE_LOOK, "\n".join(keep))
