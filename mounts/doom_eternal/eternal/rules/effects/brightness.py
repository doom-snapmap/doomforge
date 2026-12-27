"""A particle stage's brightness, carried from DOOM Eternal into DOOM 2016's range of its kind (R-FX9).

**What Eternal draws (read).** DOOM Eternal puts both of a NEW-system stage's brightness terms on the screen,
independently: ``colorNEW.overbright`` is written raw into the culling program's colour command (the stage compile
FUN_14192c2a0 reads the scalar at stage+0xb28 and pushes command 1 ``{1, overbright}`` with the gradient colour,
FUN_14196a0c0; ``gpuparticleculling`` multiplies the particle's r g b by it, alpha untouched, and stores the colour
over its largest channel with that channel as a float); ``systemPropertiesNEW.emissive`` k is copied raw into the
stage's instance record (FUN_141966a40 -> FUN_141c26300, member 7), which ``uberparticles``' vertex stage adds to the
light (``(1 + k)`` for an unlit stage, ``Lv + k`` for a lit one, when the light atlas is off) and its fragment stage
multiplies once more (``(1 + k)`` x emissiveMultiplier for an unlit stage). Neither is folded into the other. An unlit
NEW stage without the light atlas is therefore ``(1 + k)^2 x emissiveMultiplier x overbright`` times its colour; a
legacy stage ``(1 + 200 gp0) x emissiveMultiplier`` (gp0 in a byte, so 201 at most). :func:`eternal_gain` is that
formula; Snapmap+'s particle program draws the same number (doomforge.eternal.audit.picture judges them equal).

**What differs is the range, not the units.** Both games' post chains take the scene in the same units (R-FXB: one
exposure rule, one tone curve), and the platform borrows 2016's bloom (docs/PLATFORM.md). Over every particle stage
of both games (R-FX9's census: 10,439 Eternal stages its uber program draws, 6,665 of the installed 2016's) the two
agree at the median of each kind (sparks 20 against 24, fire 21 against 20) and part above it: Eternal's sparks reach
600 at the 90th percentile and 51,005 at the top, 2016's 88 at both. 2016 draws its brightest stages for its own
bloom; an Eternal stage past that range blooms across the screen (a grenade explosion's sparks at 6,050 carried
about 98 % of a light budget 160 times a stock rocket explosion's: R-AR4, R-FX9).

**The rule.** A stage's kind is the folder its Eternal material sits in below ``effect/`` (``spark``, ``fire``,
``smoke``, ``misc``, ``lightning``, ``weapon``, ``debris``), which is the folder 2016 files the same kind in below
``textures/effects/particles/`` (``sparks``, ``electric``, ``weapons`` by name; :data:`KINDS`). Its Eternal gain is
ranked among Eternal's own stages of the kind that glow (unlit, or lit with a light of their own: a gain over 1),
and the stage is drawn at most at the gain 2016's glowing stages of the kind (unlit on an emissive material) have at
that rank
(doomforge.doom2016.effects.particle_brightness.rank_map): the brightness term the port writes (the program's
emissive multiplier for an unlit stage, its lit scale for a lit one) is scaled down by the ratio. A stage no brighter
than 2016's of its rank keeps Eternal's number. An explosion stage (its fire tinted by its gradients) is not ranked.
A kind with fewer than :data:`MIN_STAGES` stages in either game is ranked among every stage of its game. Keyed on
the stage's own data (its material's folder, its brightness terms) for every demon; checked on both ported demons'
program stages (R-FX9). Grades: read (both games' shading), the range by both games' data; the look against
Eternal's is the owner's.
"""

from __future__ import annotations

from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import Node, unquote
from mounts.sdk.doom2016.effects import particle_brightness as PB

ROOT = "effect/"
#: an Eternal material folder below effect/ -> the 2016 folder below textures/effects/particles/ of the same kind
KINDS = {"spark": "sparks", "lightning": "electric", "weapon": "weapons"}
ALL = "all"
MIN_STAGES = 30
TABLE = "particle_gains"
SCHEMA = 2                  # 2: glowing stages only


def kind(material: str) -> str:
    """The 2016 kind of an Eternal particle material: its folder below ``effect/``, named as 2016 names it."""
    m = unquote(material or "").lower().replace("\\", "/")
    if m.startswith(ROOT):
        rest = m[len(ROOT):].split("/")
        if len(rest) > 1 and rest[0]:
            return KINDS.get(rest[0], rest[0])
    return PB.MISC


def _num(node: Node | None, default: float) -> float:
    try:
        return float(unquote(node.value)) if node is not None and not node.is_block else default
    except (TypeError, ValueError):
        return default


def _scalar(node: Node | None, default: float) -> float:
    """An idParticleScalar's base value (or a plain value)."""
    if node is None:
        return default
    if not node.is_block:
        return _num(node, default)
    return _num(node.get("baseValue"), default)


def ramp_peak(node: Node | None) -> float:
    """The largest factor a scalar's linear ramp over life reaches (Eternal's modifiers are factors on the base
    value), 1 without one."""
    mods = node.get("modifiers") if node is not None and node.is_block else None
    for m in (mods.children if mods is not None else []):
        if m.is_block and unquote(m.scalar("className") or "") == "idParticleScalarModifierLinearRamp":
            return max(abs(_num(m.find("object", "initialValue"), 0.0)), abs(_num(m.find("object", "finalValue"), 0.0)))
    return 1.0


def eternal_gain(stage: Node, mode: int) -> float:
    """The factor DOOM Eternal puts on an unlit (``mode`` 0) or lit (1) stage's colour at the particle's brightest
    (the light taken as 1), or an explosion stage's (4) emissive multiplier (see the module text)."""
    if (stage.scalar("newSystem") or "") == "true":
        sp, r = stage.get("systemPropertiesNEW"), stage.get("renderingNEW")
        k = _scalar(sp.get("emissive") if sp is not None else None, 0.0)
        e = _scalar(r.get("emissiveMultiplier") if r is not None else None, 1.0)
        over_node = stage.find("colorNEW", "overbright")
        over = _scalar(over_node, 1.0) * ramp_peak(over_node)
        atlas = (r.scalar("useLightAtlas") if r is not None else None) == "true"
        if mode == 0:
            return ((1 + k) ** 2 if not atlas else (1 + k)) * e * over
        if mode == 1:
            return ((1 + k) ** 2 if not atlas else (1 + k)) * over
        return e
    r = stage.get("rendering")
    e = _scalar(r.get("emissiveMultiplier") if r is not None else None, 0.0)
    term = 1 + 200 * PB.generic_parm0(stage)
    if mode == 0:
        return term * e
    if mode == 1:
        return term
    return e


def port_gain(stage: Node, shading: dict) -> float:
    """The gain Snapmap+'s particle program draws an emitted 2016 stage at (unlit ``(1 + 200 gp0) E``, lit
    ``(L + 200 gp0) x lit scale`` with L 1), gp0 the stage's packed genericParm[0]."""
    term = 1 + 200 * PB.generic_parm0(stage)
    return term * (shading["emissive_mult"] if shading["mode"] == 0 else shading["lit_scale"])


# ------------------------------------------------------------------ the census of Eternal's own stages
def _materials(game):
    """Eternal's material2 merge (Effects._merged, its one owner) over the game's decls, for a walk outside one
    demon's closure: the object fxbuild.stage_shading reads as ``ctx.effects``."""
    from mounts.doom_eternal.eternal.rules.effects.effects import Effects

    texts: dict[tuple[str, str], str | None] = {}

    def decl_text(folder: str, name: str) -> str | None:
        if (folder, name) not in texts:
            texts[(folder, name)] = game.decl(folder, name, keep=False)
        return texts[(folder, name)]

    view = Effects.__new__(Effects)
    view.assets = SimpleNamespace(decl_text=decl_text)
    return view


def eternal_gains(game) -> dict:
    """kind -> the sorted gains of every glowing stage (unlit, or lit with a gain over 1) of DOOM Eternal's particle
    decls that its uber program draws (``game``: doomforge.eternal.read.game.EternalGame)."""
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.rules.effects import fxbuild

    ctx = SimpleNamespace(effects=_materials(game))
    out: dict[str, list[float]] = {}
    for name in game.names("particle"):
        text = game.decl("particle", name, keep=False)
        if not text:
            continue
        try:
            stages = parse(text).find("edit", "stages")
        except Exception:
            continue
        for st in (stages.children if stages is not None else []):
            if not st.is_block or not st.key.startswith("item["):
                continue
            try:
                shading = fxbuild.stage_shading(ctx, st)
            except KeyError:
                continue
            if shading is None or shading["mode"] not in (0, 1):
                continue
            g = eternal_gain(st, shading["mode"])
            if shading["mode"] == 0 or g > 1.0:          # glows: unlit, or lit with a light of its own
                out.setdefault(kind(shading["material"]), []).append(g)
    if not out:
        raise ValueError("no DOOM Eternal particle stage was read: the install was not found")
    return {"schema": SCHEMA, "kinds": {k: sorted(v) for k, v in out.items()}}


def _pooled(table: dict[str, list[float]]) -> dict[str, list[float]]:
    out = dict(table)
    out[ALL] = sorted(g for v in table.values() for g in v)
    return out


class Calibration:
    """Both games' gains per kind, and the most a stage of a kind and Eternal gain is drawn at."""

    def __init__(self, eternal: dict[str, list[float]], stock: dict[str, list[float]]):
        self.eternal, self.stock = _pooled(eternal), _pooled(stock)

    def ranked_in(self, k: str) -> tuple[str, list[float], list[float]]:
        """(the kind a stage of kind ``k`` is ranked in, Eternal's gains of it, 2016's): its own, or every stage
        when either game has fewer than MIN_STAGES of it."""
        e, s = self.eternal.get(k, []), self.stock.get(k, [])
        if len(e) < MIN_STAGES or len(s) < MIN_STAGES:
            return ALL, self.eternal[ALL], self.stock[ALL]
        return k, e, s

    def target(self, gain: float, k: str) -> tuple[float, str, float]:
        """(the most a stage of Eternal gain ``gain`` and kind ``k`` is drawn at, the kind it was ranked in, its
        rank there)."""
        used, e, s = self.ranked_in(k)
        return PB.rank_map(gain, e, s), used, PB.rank(gain, e)


def calibration(stock_index, game=None) -> Calibration:
    """The calibration from the installed games: 2016's stock stages (``stock_index``) and Eternal's, through
    ``game`` (default the shared doomforge.eternal.read.game.GAME; its table is kept in its cache)."""
    from mounts.doom_eternal.eternal.read import game as G

    g = game if game is not None else G.GAME
    doc = g.table(TABLE, eternal_gains)
    if doc.get("schema") != SCHEMA:
        raise ValueError(f"{TABLE}: schema {doc.get('schema')} is not {SCHEMA}: delete the cached table")
    return Calibration(doc["kinds"], PB.stock(stock_index))


def apply(cal: Calibration, eternal_stage: Node, stage: Node, shading: dict) -> str | None:
    """Scale the port's brightness term so the emitted ``stage`` is drawn at most at 2016's gain of its kind and
    Eternal rank (``eternal_stage``: the stage as Eternal's decl writes it). Returns the sentence for the emit's notes,
    None when nothing changes."""
    mode = shading["mode"]
    if mode not in (0, 1):
        return None
    g_eternal = eternal_gain(eternal_stage, mode)
    g_port = port_gain(stage, shading)
    if g_eternal <= 0.0 or g_port <= 0.0:
        return None
    target, used, at = cal.target(g_eternal, kind(shading["material"]))
    factor = min(1.0, target / g_port)
    if factor >= 1.0:
        return None
    shading["emissive_mult" if mode == 0 else "lit_scale"] *= factor
    return (f"brightness {g_port:.4g} drawn at {g_port * factor:.4g}: Eternal's {g_eternal:.4g} ranks {at:.3f} "
            f"among Eternal's {used} stages, and 2016's {used} stages of that rank are drawn at {target:.4g}")


__all__ = ["ALL", "Calibration", "KINDS", "MIN_STAGES", "apply", "calibration", "eternal_gain", "eternal_gains",
           "kind", "port_gain", "ramp_peak"]
