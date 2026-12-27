"""The picture a particle effect makes: what each stage puts on screen (its colour through the post chain, its
brightness, the area of its quad) by DOOM Eternal's data against the emitted DOOM 2016 stage, and what the game's
frames of the effect show (coverage, luminance, saturation, hue, whites over time) against that reference.

The count, place and shading censuses (particles.py, census.py, shade.py) proved a stage spawned, sat inside its
bounds and added light. They could not say what the player sees: a stage whose quads have no area counts as drawn,
and a colour four times too light in green and blue still "adds light". This module judges the picture.

**The reference, per stage (static; no game run).**

- Colour. An Eternal ``idColor`` is sRGB in the decl text and linear in the game (``fxbuild.idcolor_linear``: the
  reflected type's own reader). The port's colour is what Snapmap+'s particle program takes from the 2016 vertex:
  the emitted baseColor times colorAttributes.brightness, clamped into the vertex's byte (2016's CPU, 0x1419AFCE0),
  linear.
- Gain: the factor on that colour at the particle's brightest (work/TFX/READS.md sections 2 and 4, read): legacy
  UNLIT (1 + 200 gp0) E; LIT (L + 200 gp0), L taken 1; EXPLOSION the gradient colour times E. NEW system without
  the light atlas: UNLIT (1 + k)^2 E, LIT (L + k)(1 + k), each times colorNEW.overbright, which Eternal keeps in
  float (the culling program's colour command).
- The colour on the display: DOOM 2016's post chain (postprocess.inc; the constants RenderPostProcess 0x14186C970
  writes): exposure x hdr, the filmic curve per channel ((x (A x + C B) + D E) / (x (A x + B) + D F) - E / F with
  A 0.22 highlights, B 0.3 midtones, C 0.1, D 0.2, E 0.01 shadows, F 0.3, divided by the curve at the white point),
  sRGB. DOOM Eternal's computepostprocess has the same curve (its SDR path) with its own environment defaults
  (midtones 0.5), so the same code gives both. A bright particle keeps its hue only while its largest channel is
  under the white point; the reference is taken there ("rim") and at 4 x that ("core").
- Area: the quad one particle draws, by each game's own rule. DOOM 2016 (0x1419B33C0): a POR_AIMED quad is size wide
  and aspectRatio x segmentLength long, and segmentLength is 0 unless the decl writes it; any other orientation is
  size by size x aspectRatio. Eternal NEW system (the culling program's size and velocity commands): size wide; a
  velocity-stretched particle is size x stretch x speed x 50 long.

Verdicts per stage: ``pale`` (the port's saturation at the rim under 0.85 of Eternal's), ``hue`` (over 15 degrees
apart), ``dim`` / ``bright`` (gain under half / over double), ``invisible`` (the port's quad has no area where
Eternal's has), ``small`` / ``large`` (area under a quarter / over four times), else ``agree``.

**The frames (measured).** A recording from a fixed view (frames with a clock, the inspector's events). The effect's
pixels are those that rose over the mean frame before the effect. Per frame: coverage (the fraction of the picture),
their mean rise, their saturation in bands of display brightness, their mean hue, the fraction that is white, and
``vivid``: the fraction of the picture that is bright and keeps its colour (value 0.8 or more, saturation 0.5 or
more: embers, fire, strands; a stage that draws nothing adds none).
Against the reference: the saturation Eternal's dominant colour has at each brightness over the room's colour
through 2016's chain. ``pale index`` = measured / reference saturation in the 0.5 to 0.9 band (1 = Eternal's; the
recording that drew the build-up with the text colours taken linear reads 0.75).

**Motion** (motion.py). Each NEW-system stage's flight simulated by Eternal's commands against the emitted stage's
(spread, rise, turn about the emitter's axis, bend, speed; verdicts ``straight``, ``wide``, ``narrow``, ``fast``,
``slow``, ``held``, ``low``, ``lopsided``), and from the frames the effect's size, the directions its streaks run in
and its spread about the emitter's axis (half-width and height over time), against what each side's
simulation would show through the recording's camera (``--eye``, ``--emitter``, world units; ``--motion-stage``
names the stage the frames' window shows, ``--motion-at`` the seconds after its birth the window's middle is).

    python -m doomforge.eternal.audit picture <demon> --mod <mod folder> --particle <2016 particle name> ...
        [--seq <frames dir> --events <events.json> --begin <fx.begin name>] [--out <dir>]
        [--eye x,y,z --emitter x,y,z --motion-stage N --motion-at S]
"""

from __future__ import annotations

import argparse
import bisect
import colorsys
import json
import math
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from mounts.sdk.core.decl.decltext import Node, num, parse, unquote
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.effects.brightness import eternal_gain, ramp_peak
from mounts.doom_eternal.eternal.rules.effects.fxbuild import idcolor_linear
from mounts.doom_eternal.eternal.rules.effects.motion import launch_speed

ENV_2016 = dict(shadows=1.0, midtones=1.0, highlights=1.0, white=1.0)      # env/default.decl, env/snapmap/base.decl
ENV_ETERNAL = dict(shadows=1.0, midtones=0.5, highlights=1.0, white=1.0)   # the executable's built-in env block
#: the weight of the blurred picture in the final one for bloom ratio r (toneMapParms.y): 2016 r / (1 + r)
#: (0x14186C970), Eternal 5 r / (1 + r) (FUN_141c9bdc0); both default r 0.03
BLOOM_WEIGHT = {"2016": lambda r: r / (1 + r), "eternal": lambda r: 5 * r / (1 + r)}

PALE, HUE_DEG, DIM, BRIGHT, SMALL, LARGE = 0.85, 15.0, 0.5, 2.0, 0.25, 4.0


def lin_to_srgb(x: float) -> float:
    x = max(x, 0.0)
    return x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055


def srgb_to_lin(x: float) -> float:
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


def filmic(x: float, shadows=1.0, midtones=1.0, highlights=1.0, white=1.0) -> float:
    """The two games' filmic curve on one exposed channel, 0..1 (see the module text)."""
    a, b, t = 0.22 * highlights, 0.3 * midtones, 0.01 * shadows
    cb, de = 0.03 * midtones, 0.002 * shadows

    def f(v):
        return (v * (a * v + cb) + de) / (v * (a * v + b) + 0.06) - t / 0.3
    return min(max(f(max(x, 0.0)) / f(white), 0.0), 1.0)


def display(hdr, exposure: float = 1.0, env: dict = ENV_2016) -> tuple:
    """A scene-linear colour on the display (sRGB 0..1) through a game's post chain."""
    return tuple(min(lin_to_srgb(filmic(c * exposure, **env)), 1.0) for c in hdr)


def bloom_display(scene, blurred, game, ratio=0.03, exposure=1.0):
    """Final SDR composite of scene and filtered bloom samples in the same linear HDR units."""
    if len(scene) != 3 or len(blurred) != 3 or not all(math.isfinite(v) and v >= 0
            for v in (*scene, *blurred, ratio, exposure)):
        raise ValueError("expected nonnegative finite RGB samples, exposure and bloom ratio")
    blend = BLOOM_WEIGHT[game](ratio)
    combined = [s / (1 + ratio) + b * blend for s, b in zip(scene, blurred)]
    return display(combined, exposure, ENV_2016 if game == "2016" else ENV_ETERNAL)


def bright_pass(rgb, game, threshold=None):
    """Bright-pass RGB after the five-tap downsample and before the spatial blur."""
    if game == "2016":
        value = sum(c * w for c, w in zip(rgb, (0.2126, 0.7152, 0.0722)))
        default = 0.0
    elif game == "eternal":
        value, default = max(rgb), 2.0
    else:
        raise ValueError("unknown post chain: " + game)
    x = min(1.0, max(0.0, value - (default if threshold is None else threshold)))
    return tuple(c * x * x * (3 - 2 * x) for c in rgb)


def undisplay(rgb, env: dict = ENV_2016) -> tuple:
    """The exposed scene-linear colour a display colour came from (the curve inverted by bisection)."""
    out = []
    for c in rgb:
        lo, hi = 0.0, env["white"]
        for _ in range(40):
            mid = (lo + hi) / 2
            if lin_to_srgb(filmic(mid, **env)) < c:
                lo = mid
            else:
                hi = mid
        out.append((lo + hi) / 2)
    return tuple(out)


def sat_hue(rgb) -> tuple[float, float, float]:
    """(saturation, hue in degrees, value) of a display colour (HSV)."""
    h, s, v = colorsys.rgb_to_hsv(*[min(max(c, 0.0), 1.0) for c in rgb])
    return s, h * 360.0, v


@dataclass
class Look:
    """What one stage puts on screen by one game's rule."""
    colour: tuple = (1.0, 1.0, 1.0)     # linear, as the shading multiplies it
    gain: float = 0.0                   # the factor on the colour at the particle's brightest
    mode: str = ""
    width: float = 0.0                  # units
    length: float = 0.0                 # units
    how: str = ""

    @property
    def area(self) -> float:
        return self.width * self.length

    def at(self, scale: float, env: dict = ENV_2016, over=(0.0, 0.0, 0.0)) -> tuple:
        """The display colour where the stage's largest exposed channel is ``scale`` x the white point."""
        m = max(self.colour) or 1.0
        k = scale * env["white"] / m
        return display([o + c * k for o, c in zip(over, self.colour)], 1.0, env)


def _scal(node: Node | None, *path, default=None):
    cur = node
    for p in path:
        cur = cur.get(p) if cur is not None and cur.is_block else None
    if cur is None:
        return default
    if not cur.is_block:
        v = num(cur.value)
        return default if v is None else v
    if cur.scalar("baseValue") is not None:
        return num(cur.scalar("baseValue"))
    vals = [abs(num(cur.scalar(k)) or 0.0) for k in ("val0", "val1") if cur.scalar(k) is not None]
    return max(vals) if vals else default              # a parm over life: its larger end


def _trail(kind: str) -> bool:
    return kind == "POR_TRAIL"


def _idcolor(node: Node | None, default=(1.0, 1.0, 1.0)) -> tuple:
    if node is None:
        return default
    return tuple(idcolor_linear(num(node.scalar(ch)) if node.scalar(ch) is not None else d) for ch, d in zip("rgb", default))


def _mesh(sp: Node | None) -> bool:
    """A stage that draws a model per particle (its size is the model's scale): the quad's area is not judged."""
    return sp is not None and (sp.get("staticData") is not None or sp.scalar("staticData") is not None)


def eternal_look(st: Node, mode: int) -> Look:
    """One Eternal stage (its decl node, colours still as text) by Eternal's rule; ``mode`` is the shader's mode
    (0 unlit, 1 lit, 4 explosion: the stage's or its material's, as the port's material variant states it)."""
    m = UNITS_PER_METRE
    new = (st.scalar("newSystem") or "") == "true"
    if new:
        sp = st.get("systemPropertiesNEW")
        r = st.get("renderingNEW")
        col = st.find("colorNEW", "color", "initialColor")
        if col is None:
            g = st.find("colorNEW", "color", "gradient")
            stops = [c for c in (g.children if g is not None else []) if c.is_block and c.get("color") is not None]
            col = stops[0].get("color") if stops else None
        gain = eternal_gain(st, mode)
        size = _scal(st, "sizeNEW", "size", default=0.02) * ramp_peak(st.find("sizeNEW", "size"))   # the reset's 0.02 m
        length = size
        align = unquote(sp.scalar("alignment") or "") if sp is not None else ""
        how = "NEW"
        if align == "PALIGN_TYPE_VELOCITY_STRETCH":
            spd = launch_speed(st)                         # every velocity the stage adds at birth (motion.py)
            stretch = _scal(st, "sizeNEW", "stretch", default=1.0)
            length = size * stretch * spd * 50.0
            how = "NEW, stretched by its velocity (%g m/s mean)" % spd
        return Look(_idcolor(col), gain, ("unlit", "lit", "", "", "explosion")[mode], size * m, length * m, how)
    r = st.get("rendering")
    ca = st.get("colorAttributes")
    gain = eternal_gain(st, mode)
    col = _idcolor(ca.find("color", "initialColor") if ca is not None else None)
    if mode not in (0, 1):
        col = _idcolor(r.get("explosionGradient3") if r is not None else None, (0.0, 0.0, 0.0))
    size = _scal(st, "size", "size", "size[0]", default=0.1016)        # the stage reset's 4 units, in metres
    aspect = _scal(st, "size", "aspectRatio", default=1.0)
    o = st.get("orientation")
    kind = unquote(o.scalar("type") or "") if o is not None else ""
    if kind == "POR_AIMED":
        length = aspect * (num(o.scalar("segmentLength")) or 0.0)
    elif _trail(kind) or _mesh(st.get("systemProperties")):
        size = length = 0.0                            # a trail's quads follow its path, a mesh has its own size
    else:
        length = size * aspect
    return Look(col, gain, ("unlit", "lit", "", "", "explosion")[mode], size * m, length * m, "legacy " + (kind or "POR_VIEW"))


def _parm(text: str, key: str) -> list[float] | None:
    from mounts.doom_eternal.eternal.audit.particleparms import particle_parm

    return particle_parm(text, key)


def port_look(st: Node, material_text: str) -> Look | None:
    """One emitted DOOM 2016 stage (its decl node) as Snapmap+'s particle program draws it; None when 2016's own
    program does."""
    ep = _parm(material_text, "eternalparticle")
    if ep is None:
        return None
    c2 = _parm(material_text, "eternalparticlecolor2") or [0.0, 0.0, 0.0, 1.0]
    mode = int(ep[0])
    ca = st.get("colorAttributes")
    base = [_scal(ca, "baseColor", "baseColor[%d]" % i, default=1.0) for i in range(3)]
    bright = _scal(ca, "brightness", default=1.0)
    colour = tuple(min(max(c * bright, 0.0), 1.0) for c in base)       # the CPU's byte
    gp0 = min(_scal(st, "genericParm", "genericParm", "genericParm[0]", default=0.0), 1.0)
    if mode == 0:
        gain = (1 + 200 * gp0) * ep[1]
    elif mode == 1:
        gain = (1 + 200 * gp0) * c2[3]
    else:
        gain, colour = ep[1], tuple(c2[:3])
    size = _scal(st, "size", "size", "size[0]", default=4.0)            # the stage reset's 4 units
    aspect = _scal(st, "size", "aspectRatio", default=1.0)
    o = st.get("orientation")
    kind = unquote(o.scalar("type") or "") if o is not None else ""
    if kind == "POR_AIMED":
        length = aspect * (num(o.scalar("segmentLength") or "0") or 0.0)
    elif _trail(kind) or _mesh(st.get("systemProperties")):
        size = length = 0.0
    else:
        length = size * aspect
    return Look(colour, gain, ("unlit", "lit", "", "", "explosion")[mode], size, length, "2016 " + (kind or "POR_VIEW"))


@dataclass
class StageRow:
    particle: str
    stage: int
    name: str = ""
    mode: str = ""
    eternal_rgb: tuple = ()          # display colour at the rim, 2016's chain
    port_rgb: tuple = ()
    eternal_own: tuple = ()          # Eternal's colour at the rim through Eternal's own curve
    sat: tuple = ()                  # (Eternal, port) saturation at the rim
    core_sat: tuple = ()             # at 4 x the white point
    hue: tuple = ()                  # (Eternal, port) degrees
    gain: tuple = ()                 # (Eternal, port)
    area: tuple = ()                 # (Eternal, port) units^2
    verdict: str = ""
    why: list = field(default_factory=list)
    bloom: dict = field(default_factory=dict)


def judge(e: Look, p: Look) -> tuple[str, list]:
    why = []
    se, he, _ = sat_hue(e.at(1.0))
    sp_, hp, _ = sat_hue(p.at(1.0))
    if se > 0.05 and sp_ < PALE * se:
        why.append("pale: saturation %.2f against Eternal's %.2f" % (sp_, se))
    if se > 0.05 and sp_ > 0.05:
        d = abs(he - hp)
        d = min(d, 360 - d)
        if d > HUE_DEG:
            why.append("hue: %.0f degrees from Eternal's" % d)
    if e.gain > 0:
        g = p.gain / e.gain
        if g < DIM:
            why.append("dim: %.2f of Eternal's gain" % g)
        elif g > BRIGHT:
            why.append("bright: %.2f of Eternal's gain" % g)
    if e.area > 0:
        if p.area <= 1e-9:
            why.append("invisible: the 2016 quad has no area (%s)" % p.how)
        else:
            a = p.area / e.area
            if a < SMALL:
                why.append("small: %.2f of Eternal's area" % a)
            elif a > LARGE:
                why.append("large: %.1f of Eternal's area" % a)
    return ("agree" if not why else why[0].split(":")[0]), why


@lru_cache(maxsize=1)
def native_gpu_parameters():
    schema = Path(__file__).resolve().parents[4] / "reference/idlib_schema.json"
    structs = json.loads(schema.read_bytes())["structs"]
    return {group["name"]: [field["name"] for field in structs[group["type"].replace("::","_")]["fields"]]
            for group in structs["idParticleStage"]["fields"] if group["name"].endswith("GPU")}


def native_gpu_rows(particle: str, tree: Node) -> list[dict]:
    """Every explicitly stored native GPU stage field and its enclosing declaration bounds."""
    def fields(node):
        if node is None:
            return None
        if node.is_block:
            return {c.key: fields(c) for c in node.children}
        try:
            return json.loads(node.value)
        except ValueError:
            return node.value

    stages = tree.find("edit", "stages")
    rows = []
    for st in (stages.children if stages else ()):
        if not re.fullmatch(r"item\[\d+\]", st.key) or st.scalar("gpuStage") != "true":
            continue
        implicit = {group:[key for key in keys if st.find(group, key) is None]
                    for group, keys in native_gpu_parameters().items()}
        rows.append({"particle": particle, "stage": int(st.key[5:-1]), "fields": fields(st),
                     "particle_bounds": fields(tree.find("edit", "bounds")), "implicit_parameters": implicit})
    return rows


def static_rows(mod: Path, particle: str, eternal_tree: Node | None, gpu_rows=None) -> list[StageRow]:
    """Every stage of one emitted particle that Snapmap+'s program draws, against Eternal's stage of the same index."""
    from mounts.sdk.doom2016.modfolder.authoring import EngineView
    view = EngineView(mod)
    text = view.text(f"generated/decls/particle/mods/{view.salt}/{particle}.decl")
    if text is None:
        raise FileNotFoundError(f"{mod}: no particle {particle}")
    est = eternal_tree.find("edit", "stages") if eternal_tree is not None else None
    enodes = {int(c.key[5:-1]): c for c in (est.children if est is not None else []) if c.is_block and c.key.startswith("item[")}
    rows = []
    port_tree = parse(text)
    if gpu_rows is not None:
        gpu_rows.extend(native_gpu_rows(particle, port_tree))
    pst = port_tree.find("edit", "stages")
    for st in (pst.children if pst is not None else []):
        if not (st.is_block and st.key.startswith("item[")):
            continue
        idx = int(st.key[5:-1])
        if idx not in enodes or st.scalar("gpuStage") == "true" or st.scalar("systemProperties", "isLight") == "true":
            continue                                   # a split copy (appended past Eternal's stages) or a light
        mat = unquote(st.scalar("systemProperties", "material") or "")
        p = port_look(st, (view.text(f"generated/decls/material/{mat}.decl") if mat else None) or "")
        if p is None:
            continue
        mode = {"unlit": 0, "lit": 1, "explosion": 4}[p.mode]
        e = eternal_look(enodes[idx], mode)
        verdict, why = judge(e, p)
        row = StageRow(particle, idx, unquote(st.scalar("stageName") or ""), p.mode,
                             tuple(round(c, 3) for c in e.at(1.0)), tuple(round(c, 3) for c in p.at(1.0)),
                             tuple(round(c, 3) for c in e.at(1.0, ENV_ETERNAL)),
                             (round(sat_hue(e.at(1.0))[0], 3), round(sat_hue(p.at(1.0))[0], 3)),
                             (round(sat_hue(e.at(4.0))[0], 3), round(sat_hue(p.at(4.0))[0], 3)),
                             (round(sat_hue(e.at(1.0))[1], 1), round(sat_hue(p.at(1.0))[1], 1)),
                             (round(e.gain, 3), round(p.gain, 3)), (round(e.area, 3), round(p.area, 3)), verdict, why)
        # A constant patch supplies all five taps and a unit-gain blur. A halo needs spatial HDR samples.
        for game, look in (("eternal", e), ("2016", p)):
            scene = tuple(c * look.gain for c in look.colour)
            bright = bright_pass(scene, game)
            row.bloom[game] = {"bright_pass": bright, "uniform_patch_srgb": bloom_display(scene, bright, game),
                               "no_bloom_srgb": bloom_display(scene, bright, game, ratio=0)}
        rows.append(row)
    return rows


def table(rows: list[StageRow]) -> str:
    out = ["| particle | stage | mode | Eternal rim rgb | port rim rgb | saturation E / port (core) | hue E / port | "
           "gain E / port | area E / port (units^2) | verdict |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append("| %s | %d %s | %s | %s | %s | %.2f / %.2f (%.2f / %.2f) | %.0f / %.0f | %g / %g | %g / %g | %s |" % (
            r.particle.split("/")[-1], r.stage, r.name, r.mode, " ".join("%.2f" % c for c in r.eternal_rgb),
            " ".join("%.2f" % c for c in r.port_rgb), r.sat[0], r.sat[1], r.core_sat[0], r.core_sat[1], r.hue[0], r.hue[1],
            r.gain[0], r.gain[1], r.area[0], r.area[1], "; ".join(r.why) if r.why else "agree"))
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------------- the frames

BANDS = ((0.3, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 1.01))


def reference_saturation(colour, room_display, env: dict = ENV_2016) -> list[float | None]:
    """The saturation a particle colour has, added over the room's colour, in each band of display brightness."""
    room = undisplay(room_display, env)
    hits = [[] for _ in BANDS]
    for i in range(160):
        s = 0.005 * (1.06 ** i)
        d = display([r + s * c for r, c in zip(room, colour)], 1.0, env)
        sat, _, v = sat_hue(d)
        for b, (lo, hi) in enumerate(BANDS):
            if lo <= v < hi:
                hits[b].append(sat)
    return [sum(h) / len(h) if h else None for h in hits]


def measure_frames(seq: Path, events: list[dict], begin: str, span_ms: float = 4000.0, rise: float = 0.08,
                   hud_rows: float = 0.86) -> dict:
    """The effect's pixels over time in one recording (see the module text). Frames are ``w<wall ms>.jpg`` with
    ``clock.json`` pairing wall and game ms; the effect starts at the first fx.begin named ``begin``."""
    import numpy as np
    from PIL import Image
    t0 = next(e["t"] for e in events if e.get("kind") == "fx.begin" and e.get("name") == begin)
    ck = json.loads((seq / "clock.json").read_text(encoding="utf-8"))["clock"]
    wall = [c[0] for c in ck]

    def game_ms(w):
        i = min(max(bisect.bisect_left(wall, w), 1), len(wall) - 1)
        (w0, g0), (w1, g1) = ck[i - 1], ck[i]
        return g0 + (w - w0) * (g1 - g0) / max(1, w1 - w0)

    files = sorted(f for f in seq.iterdir() if f.suffix == ".jpg")
    ts = [game_ms(int(f.stem[1:])) - t0 for f in files]
    pre = [i for i, t in enumerate(ts) if -600 < t < -50][-3:]
    if not pre:
        raise SystemExit("no frame before the effect in %s" % seq)
    load = lambda f: np.asarray(Image.open(f).convert("RGB"), float) / 255
    ref = np.mean([load(files[i]) for i in pre], axis=0)
    rows_n = int(ref.shape[0] * hud_rows)
    ref = ref[:rows_n]
    room = tuple(float(v) for v in np.median(ref.reshape(-1, 3), axis=0))
    frames = []
    for i, t in enumerate(ts):
        if not 0 <= t <= span_ms:
            continue
        a = load(files[i])[:rows_n]
        up = (a - ref).max(-1)
        m = up > rise
        n = int(m.sum())
        row = {"t": round(t), "coverage": round(n / m.size, 5)}
        if n >= 30:
            px = a[m]
            mx, mn = px.max(-1), px.min(-1)
            sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
            row["rise"] = round(float(up[m].mean()), 4)
            row["luminance"] = round(float((px @ np.array([0.2126, 0.7152, 0.0722])).mean()), 4)
            row["bands"] = [round(float(sat[(mx >= lo) & (mx < hi)].mean()), 3) if ((mx >= lo) & (mx < hi)).sum() > 20 else None
                            for lo, hi in BANDS]
            mid = (mx >= 0.5) & (mx < 0.9) & (sat > 0.1)
            if mid.sum() > 20:
                mean = px[mid].mean(0)
                row["hue"] = round(sat_hue(tuple(float(c) for c in mean))[1], 1)
            row["white"] = round(float(((mx > 0.97) & (sat < 0.08)).mean()), 4)
            # of the whole picture: the effect's pixels that are bright and keep their colour (embers, fire, strands)
            row["vivid"] = round(float(((mx >= 0.8) & (sat >= 0.5)).sum()) / m.size, 5)
        frames.append(row)
    return {"room": [round(c, 3) for c in room], "frames": frames}


def pale_index(measured: dict, colour, env: dict = ENV_2016) -> dict:
    """Measured saturation over the reference's, in the 0.5 to 0.9 bands, over the recording's frames."""
    ref = reference_saturation(colour, measured["room"], env)
    num_, den = 0.0, 0.0
    for f in measured["frames"]:
        for b in (1, 2):
            v = (f.get("bands") or [None] * 4)[b]
            if v is not None and ref[b]:
                num_ += v
                den += ref[b]
    cover = [f["coverage"] for f in measured["frames"]]
    white = [f.get("white", 0.0) for f in measured["frames"] if "white" in f]
    vivid = [f.get("vivid", 0.0) for f in measured["frames"]]
    return {"reference_bands": [None if r is None else round(r, 3) for r in ref],
            "pale_index": round(num_ / den, 3) if den else None,
            "coverage_peak": round(max(cover), 4) if cover else 0.0,
            "coverage_mean": round(sum(cover) / len(cover), 4) if cover else 0.0,
            "white_mean": round(sum(white) / len(white), 4) if white else 0.0,
            "vivid_peak": round(max(vivid), 5) if vivid else 0.0,
            "vivid_mean": round(sum(vivid) / len(vivid), 5) if vivid else 0.0}


def dominant_colour(rows: list[StageRow], looks: dict) -> tuple:
    """Eternal's colour weighted by each stage's gain: what the effect's light is made of."""
    tot, acc = 0.0, [0.0, 0.0, 0.0]
    for key, e in looks.items():
        w = max(e.gain, 0.0)
        tot += w
        for i in range(3):
            acc[i] += w * e.colour[i]
    return tuple(a / tot for a in acc) if tot else (1.0, 1.0, 1.0)


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    import sys
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["measure"]:
        from mounts.doom_eternal.eternal.audit.picture_frames import main as measure
        return measure(args[1:])
    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit picture", description=__doc__.split("\n")[0])
    ap.add_argument("demon")
    ap.add_argument("--mod", required=True, type=Path)
    ap.add_argument("--particle", action="append", required=True, help="the emitted particle's name below mods/<salt>/")
    ap.add_argument("--recipe", type=Path, default=None)
    ap.add_argument("--seq", type=Path, default=None)
    ap.add_argument("--events", type=Path, default=None)
    ap.add_argument("--begin", default="particle_startup")
    ap.add_argument("--span", type=float, default=4000.0)
    ap.add_argument("--from", dest="start", type=float, default=0.0, help="ms after --begin where the window starts")
    ap.add_argument("--out", type=output_arg, default=None)
    ap.add_argument("--no-motion", action="store_true", help="leave the motion rows out")
    ap.add_argument("--eye", default=None, help="the recording's camera, world units x,y,z")
    ap.add_argument("--emitter", default=None, help="the effect's emitter, world units x,y,z")
    ap.add_argument("--motion-stage", type=int, default=None, help="the stage the frames' window shows")
    ap.add_argument("--motion-at", type=float, default=None, help="seconds after that stage's birth at the window's middle")
    ap.add_argument("--fx-scale", type=float, default=1.0, help="the emitter's scale: the fx item's size")
    ap.add_argument("--yaw", type=float, default=None, help="the camera's yaw in degrees; left out, it faces the emitter")
    ap.add_argument("--stage-delay", type=float, default=0.0, help="seconds from --begin to the motion stage's birth")
    ap.add_argument("--emitter-axis", default=None, help="the emitter's x, y, z in the world, nine numbers (fx.item's axis)")
    ap.add_argument("--trace", type=Path, default=None,
                    help="Snapmap+'s backend log with 'sh_particles trace N' lines of the recording: the motion stage's "
                         "drawn places read from the game, judged against Eternal's flight")
    ap.add_argument("--trace-from", type=int, default=0, help="the backend log's first line of the recording")
    a = ap.parse_args(argv)
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.read.decls import EternalDecls
    recipe = a.recipe or Path(__file__).resolve().parents[2] / "packages" / "demons" / a.demon / "emit.json"
    rec = json.loads(Path(recipe).read_text(encoding="utf-8"))
    decls = EternalDecls(P.resolve(rec.get("inventory", "sources:inventory.json"), a.demon))
    rows, looks, gpu_rows = [], {}, []
    for prt in a.particle:
        tree = decls.tree("particle", prt) if decls.has("particle", prt) else None
        got = static_rows(a.mod, prt, tree, gpu_rows)
        rows += got
        est = tree.find("edit", "stages") if tree is not None else None
        for r in got:
            node = next(c for c in est.children if c.is_block and c.key == "item[%d]" % r.stage)
            looks[(prt, r.stage)] = eternal_look(node, {"unlit": 0, "lit": 1, "explosion": 4}[r.mode])
    text = table(rows)
    print(text)
    verdicts: dict = {}
    for r in rows:
        verdicts[r.verdict] = verdicts.get(r.verdict, 0) + 1
    print("verdicts:", verdicts)
    result = {"stages": [asdict(r) for r in rows], "verdicts": verdicts, "native_gpu_stages": gpu_rows}
    if gpu_rows:
        print("native GPU stages:", len(gpu_rows))
    mrows, trees = [], {}
    if not a.no_motion:
        from mounts.doom_eternal.eternal.audit import motion as MO
        from mounts.sdk.doom2016.modfolder.authoring import EngineView
        view = EngineView(a.mod)
        salt = view.salt
        for prt in a.particle:
            if not decls.has("particle", prt):
                continue
            port = parse(view.text(f"generated/decls/particle/mods/{salt}/{prt}.decl"))
            trees[prt] = (decls.tree("particle", prt), port)
            mrows += MO.motion_rows(prt, trees[prt][0], port, scale=a.fx_scale)
        if mrows:
            mtext = MO.table(mrows)
            print(mtext)
            text += "\n\n" + mtext
            mverdicts: dict = {}
            for r in mrows:
                mverdicts[r.verdict] = mverdicts.get(r.verdict, 0) + 1
            print("motion verdicts:", mverdicts)
            result["motion"] = [asdict(r) for r in mrows]
            result["motion_verdicts"] = mverdicts
    if a.seq and a.events:
        ev = json.loads(a.events.read_text(encoding="utf-8"))
        meas = measure_frames(a.seq, ev, a.begin, a.span)
        meas["frames"] = [f for f in meas["frames"] if f["t"] >= a.start]
        dom = dominant_colour(rows, looks)
        idx = pale_index(meas, dom)
        result["frames"] = meas
        result["composite"] = dict(idx, dominant_colour=[round(c, 4) for c in dom])
        print("frames: room %s, Eternal's dominant colour %s" % (meas["room"], [round(c, 3) for c in dom]))
        print("  reference saturation by band %s" % idx["reference_bands"])
        print("  pale index %s (1 = Eternal's), coverage peak %.1f%% mean %.1f%%, white %.1f%%, vivid peak %.2f%% mean %.2f%%" % (
            idx["pale_index"], idx["coverage_peak"] * 100, idx["coverage_mean"] * 100, idx["white_mean"] * 100,
            idx["vivid_peak"] * 100, idx["vivid_mean"] * 100))
        if not a.no_motion:
            from mounts.doom_eternal.eternal.audit import motion as MO
            fm = MO.measure_frames(a.seq, ev, a.begin, a.start, a.span)
            result["frames_motion"] = fm
            print("  motion in the frames: size peak %.3f of the picture's height, swirl %s, directions %s" % (
                fm["size_peak"], fm["swirl_mean"], fm["directions"]))
            if a.eye and a.emitter and a.motion_stage is not None and a.motion_at is not None and trees:
                eye = [float(v) / UNITS_PER_METRE for v in a.eye.split(",")]
                emit = [float(v) / UNITS_PER_METRE for v in a.emitter.split(",")]
                etree, ptree = trees[a.particle[-1]]
                key = "item[%d]" % a.motion_stage
                enode = next(c for c in etree.find("edit", "stages").children if c.is_block and c.key == key)
                pnode = next(c for c in ptree.find("edit", "stages").children if c.is_block and c.key == key)
                ef = MO.eternal_flight(enode, 512, scale=a.fx_scale)
                pf = MO.port_flight(pnode, ef.span, 512, scale=a.fx_scale)
                axis = [float(v) for v in a.emitter_axis.split(",")] if a.emitter_axis else None
                pe = MO.predicted(ef, eye, emit, a.motion_at, axis)
                pp = MO.predicted(pf, eye, emit, a.motion_at, axis)
                # the spread: longer flights (to the stage's longest life) so every frame of the window has particles
                el = MO.eternal_flight(enode, 512, span=10.0, scale=a.fx_scale)
                pl = MO.port_flight(pnode, 10.0, 512, scale=a.fx_scale)
                tint = looks.get((a.particle[-1], a.motion_stage))
                sv = MO.spread_verdict(MO.frames_spread(a.seq, ev, a.begin, a.start, a.span, eye, emit, a.yaw,
                                                        colour=tint.colour if tint is not None else None),
                                       el, pl, eye, emit, a.yaw, a.stage_delay, axis)
                if sv.get("directions"):
                    fm = dict(fm, directions=sv["directions"])      # the particles' own, not every lit pixel's
                    result["frames_motion"] = fm
                    print("  the particles' directions: %s" % fm["directions"])
                result["frames_spread"] = sv
                if a.trace is not None:
                    sp = pnode.get("systemProperties")
                    count = int(sp.scalar("totalParticles") or 0) if sp is not None else 0
                    life = float(sp.scalar("particleLife", "val1") or 0) if sp is not None else 0.0
                    with open(a.trace, encoding="utf-8", errors="replace") as fh:
                        lines = [ln for i, ln in enumerate(fh) if i >= a.trace_from]
                    tv = MO.trace_spread_verdict(MO.trace_flight(lines, count, life), el, pl, eye, emit, a.yaw, axis,
                                                 until=(a.start + a.span) / 1000.0)
                    result["trace_spread"] = tv
                    for r in tv["rows"]:
                        e, q = r["eternal"] or {}, r["port"] or {}
                        print("  traced %4.2f s (%d): half-width %.2f m, height %.2f m | Eternal %s, %s | the emitted "
                              "stage %s, %s" % (r["age"], r["n"], r["width"], r["height"], e.get("width"), e.get("height"),
                                                q.get("width"), q.get("height")))
                    print("TRACE verdict: " + tv["verdict"])
                for r in sv["rows"]:
                    print("  %5d ms: half-width %.2f m, height %.2f m | Eternal %.2f, %.2f | the emitted stage %.2f, %.2f" % (
                        r["t"], r["width"], r["height"], r["eternal"]["width"], r["eternal"]["height"],
                        r["port"]["width"], r["port"]["height"]))
                print("  " + sv["verdict"])
                result["frames_motion"]["predicted"] = {"eternal": pe, "port": pp}
                print("  predicted through this camera %.2f s after the stage's birth: Eternal size %s directions %s; the "
                      "emitted stage size %s directions %s" % (a.motion_at, pe.get("size"), pe.get("directions"),
                                                               pp.get("size"), pp.get("directions")))
                said = MO.frames_verdict(fm, pe, pp)
                result["frames_motion"]["verdict"] = said
                print("  " + said)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "picture.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        (a.out / "picture.md").write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
