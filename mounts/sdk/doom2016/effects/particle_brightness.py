"""How bright DOOM 2016's own particles are, by kind, read from the installed game; and the rank map that brings a
source game's particle brightness into that range.

**A stage's gain** is the factor DOOM 2016's particle shading puts on the stage's colour at the particle's brightest
(``uberParticles``, the program the material parse puts every transsortblend, particlesHighQ and explosionHighQ stage
on while ``decl_useTransparentUberShader`` is 1, its default; work/TFX/READS.md section 1, read):

- unlit: ``(1 + 10 gp0) x (emissiveMult when the material's emissive is 1, else the environment's particleMult)``
  (``color = albedo x texcoord1.x; color = lerp(color x emissiveMult, color x particleMult, 1 - emissive)``;
  emissiveMult is ``particleUberParms3.w``, the material's ``emissivemult`` (renderparm default 5); particleMult is
  the environment's, ``env/snapmap/base`` 0.15);
- lit: ``L + 10 gp0`` with the light L taken as 1 (``color = (diffuse_lighting + emissive) x albedo``, emissive the
  vertex's ``10 gp0``);
- gp0 is ``genericParm[0]``, packed into a byte (0 to 1) on the CPU (0x1419afce0, read).

An explosion or liquid stage (explosionHighQ, liquidHighQ) is not counted: its fire and blood are tinted by their own
gradients, not by a gain.

**The range** is that of the stages that give off light of their own: unlit stages on an emissive material
(:func:`glows`). A lit stage or a non-emissive unlit one shows the light that falls on it (a non-emissive unlit stage
is at most 1.65: ``11 x particleMult``), so its gain says nothing about how bright a glowing stage of its kind may
be; counting it would rank a source's glowing stages against dust and smoke and dim them where 2016 does not.

**A stage's kind** is the folder its material sits in below ``textures/effects/particles/`` (``sparks``, ``fire``,
``smoke``, ``misc``, ``electric``, ``weapons``, ``debris``, ``explosion``): the game files its particle materials by
what they draw.

**The rank map** (:func:`rank_map`): a source stage whose gain stands at rank p among its own game's stages of the
kind is drawn at most at the gain 2016's stages of the kind have at rank p. Where the two games' stages of a kind
agree (both games' sparks, fire and misc stages agree at their median: R-FX9) nothing changes; where the source runs
past anything 2016 draws (Eternal's sparks reach 100 times 2016's brightest), the stage takes 2016's own range of
its kind, in the source's order. The scene's units are the same in both games (R-FXB: one exposure rule, one tone
curve); what sets the range is the post chain, whose bloom the platform borrows from 2016 (docs/PLATFORM.md), and
2016's own stages are the range that bloom was made for. Source-neutral. Grade: read (the shading, the parse remap,
the byte), the range by the installed game's data.
"""

from __future__ import annotations

import bisect
import math
import re
from functools import lru_cache

from mounts.sdk.core.decl.decltext import Node, unquote

KIND_ROOT = "textures/effects/particles/"
MISC = "misc"
#: 2016 stage programs the material parse moves onto uberParticles, and the mode it gives each (TFX READS 1, read)
PROGRAM_MODES = {"transsortblend": 0, "transsortblendflow": 0, "particleshighq": 1, "particleshighqflow": 1,
                 "explosionhighq": 4, "liquidhighq": 2}
UNLIT, LIT = 0, 1
EMISSIVE_MULT_DEFAULT = 5.0          # renderparm emissivemult (alldecls renderparm/emissivemult.decl)
ENV = "env/snapmap/base"             # SnapMap's environment: particleMult
PARTICLE_MULT_DEFAULT = 0.15         # the built-in environment text (0x1428dd420) and env/snapmap/base


def kind(material: str) -> str:
    """The folder below ``textures/effects/particles/`` a 2016 particle material sits in (``misc`` outside it)."""
    m = unquote(material or "").lower().replace("\\", "/")
    if m.startswith(KIND_ROOT):
        rest = m[len(KIND_ROOT):].split("/")
        if len(rest) > 1 and rest[0]:
            return rest[0]
    return MISC


def _num(v, default: float) -> float:
    try:
        return float(unquote(v) if isinstance(v, str) else v)
    except (TypeError, ValueError):
        return default


def _key(text: str, key: str) -> list[float] | None:
    """A material text's ``key value`` or ``key { a, b, c, d }`` line as numbers."""
    m = re.search(r"^\s*%s\s+(\{[^}]*\}|\S+)" % re.escape(key), text, re.M | re.I)
    if not m:
        return None
    vals = [v for v in re.split(r"[\s,{}]+", m.group(1)) if v]
    out = []
    for v in vals:
        try:
            out.append(float(v))
        except ValueError:
            return None
    return out or None


def material_mode(material_text: str) -> int | None:
    """The uberParticles mode a 2016 particle material draws with (0 unlit, 1 lit, 2 liquid, 4 explosion), None
    for a material on another program."""
    m = re.search(r"^\s*stageprogram\s+(\S+)", material_text or "", re.M | re.I)
    prog = unquote(m.group(1)).lower() if m else ""
    if prog in PROGRAM_MODES:
        return PROGRAM_MODES[prog]
    if prog == "uberparticles":
        u = _key(material_text, "particleuberparms1")
        return int(u[0]) if u else UNLIT
    return None


def generic_parm0(stage: Node) -> float:
    """A stage's genericParm[0] at its larger end, as the CPU packs it (clamped into its byte, 0 to 1)."""
    slot = stage.find("genericParm", "genericParm", "genericParm[0]")
    if slot is None or not slot.is_block:
        return 0.0
    vals = [_num(slot.scalar(k), 0.0) for k in ("val0", "val1") if slot.scalar(k) is not None]
    return min(max(max(vals) if vals else 0.0, 0.0), 1.0)


def gain(stage: Node, material_text: str, particle_mult: float = PARTICLE_MULT_DEFAULT) -> tuple[int, float] | None:
    """(mode, the stage's peak gain) by 2016's shading, or None for a stage 2016 draws with a gradient (explosion,
    liquid) or another program."""
    mode = material_mode(material_text)
    if mode not in (UNLIT, LIT):
        return None
    term = 1.0 + 10.0 * generic_parm0(stage)
    if mode == LIT:
        return LIT, term
    emissive = (_key(material_text, "emissive") or [0.0])[0]
    u3 = _key(material_text, "particleuberparms3")
    mult = u3[3] if u3 and len(u3) > 3 else (_key(material_text, "emissivemult") or [EMISSIVE_MULT_DEFAULT])[0]
    return UNLIT, term * (mult * emissive + particle_mult * (1.0 - emissive))


def glows(material_text: str) -> bool:
    """Whether a 2016 particle material gives off light of its own: unlit, with ``emissive`` above 0."""
    return material_mode(material_text) == UNLIT and (_key(material_text, "emissive") or [0.0])[0] > 0.0


def particle_mult(st) -> float:
    """SnapMap's environment's particleMult (``st``: a doomforge.doom2016.snapmap.stock.StockText)."""
    if st.has(ENV):
        v = _key(st.text(ENV), "particleMult")
        if v:
            return v[0]
    return PARTICLE_MULT_DEFAULT


def stock_gains(st) -> dict[str, list[float]]:
    """kind -> the sorted peak gains of every stage of the installed game's particle decls that glows (``st``: a
    StockText over the installed game's decls). Raises ValueError when none is read."""
    pm = particle_mult(st)
    out: dict[str, list[float]] = {}
    texts: dict[str, str] = {}
    for name in st.names("particle"):
        try:
            tree = st.tree(f"particle/{name}")
        except Exception:
            continue
        stages = tree.find("edit", "stages")
        for it in (stages.children if stages is not None else []):
            if not it.is_block or not it.key.startswith("item["):
                continue
            mat = unquote(it.scalar("systemProperties", "material") or "")
            if not mat:
                continue
            if mat not in texts:
                texts[mat] = st.text(f"material/{mat}") if st.has(f"material/{mat}") else ""
            g = gain(it, texts[mat], pm) if glows(texts[mat]) else None
            if g is not None:
                out.setdefault(kind(mat), []).append(g[1])
    if not out:
        raise ValueError("no stock particle stage was read: the installed game's decls were not found")
    return {k: sorted(v) for k, v in out.items()}


@lru_cache(maxsize=4)
def stock(index) -> dict[str, list[float]]:
    """:func:`stock_gains` of the installed game (``index``: the stock decl index), once per index."""
    from mounts.sdk.doom2016.snapmap import stock as S

    return stock_gains(S.StockText(index))


def rank(value: float, sorted_values: list[float]) -> float:
    """The mid-rank of ``value`` in ``sorted_values`` as a fraction 0 to 1 (ties share the middle of their run)."""
    n = len(sorted_values)
    lo = bisect.bisect_left(sorted_values, value)
    hi = bisect.bisect_right(sorted_values, value)
    return min(1.0, max(0.0, (lo + hi) / 2.0 / n))


def at_rank(p: float, sorted_values: list[float]) -> float:
    """The value at rank ``p`` (0 to 1) of ``sorted_values``, interpolated between neighbours on a log scale."""
    n = len(sorted_values)
    x = min(max(p, 0.0), 1.0) * (n - 1)
    i = int(math.floor(x))
    j = min(i + 1, n - 1)
    a, b = sorted_values[i], sorted_values[j]
    if a <= 0.0 or b <= 0.0:
        return a + (b - a) * (x - i)
    return math.exp(math.log(a) + (math.log(b) - math.log(a)) * (x - i))


def rank_map(value: float, source: list[float], stock_values: list[float]) -> float:
    """The most a stage of gain ``value`` is drawn at: 2016's gain at the rank ``value`` has among ``source`` (its
    own game's stages of the kind), never more than ``value`` itself."""
    if value <= 0.0 or not source or not stock_values:
        return value
    return min(value, at_rank(rank(value, source), stock_values))


__all__ = ["KIND_ROOT", "LIT", "MISC", "UNLIT", "at_rank", "gain", "generic_parm0", "glows", "kind", "material_mode",
           "particle_mult", "rank", "rank_map", "stock", "stock_gains"]
