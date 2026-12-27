"""DOOM 2016's world-wide limit on sorted particle stages, and a mod's weight on it against stock's. Source-neutral.

The limit (13954591, read on both renderers): ``idRenderModelEffects`` (the model named ``global_particles``; one per
game world, built by ``idGameLocal::LoadMap`` through its effects library, VK FUN_14164ebc0 / GL FUN_14164f760) keeps a
ring of 4,096 live particle instances and sorts them each frame into ``sortedParticleStages[1024]``, one slot per
distinct ``idParticleStage`` (the key is the stage's own address in its decl: VK FUN_1419b7180 / GL FUN_1419ab450
return ``decl.stages + index x 0x6e0``). A new distinct stage when 1,024 slots are taken raises the fatal
``Error6("MAX_SORTED_PARTICLE_STAGES")`` (VK FUN_1415ea930 / GL FUN_1415ebb00, at count > 0x3ff; the slots are
+0xec8, the count +0x4ec8). So every instance of one decl stage shares one slot, however many demons play it; a slot is
freed when its last instance is past its stage's ``maxParticleLife`` after its start and time offset (the same
function's second pass, then compaction). Past 4,096 live instances the add is refused without an error.

The add (VK FUN_1415ea440 / GL FUN_1415eb620) puts one instance per stage of the decl that has a cycle, a CPU
``systemProperties.material``, a positive particle life and is not hidden. Only some particles go through it; every
other particle is drawn by an ``idRenderModelParticle`` of its own and never sorted:

- an fx event's particle (``particleParms``) is sorted only with ``useSmokeSystem = true``: both fx handlers branch on
  the action's +0x20d (``fxParticleParms_t.useSmokeSystem``, VK FUN_1416f0240 and FUN_1417a9a00, GL FUN_1416f0bc0 and
  FUN_1417aadc0); without it the event takes a model from ``idFXResourceManager::GetParticleFxModel`` (VK
  FUN_141729dc0, 1,024 models, out of slots is a warning);
- an impact effect's ``particleImpact`` is sorted only when its slot sets ``useSmokeSystem`` (``idGameLocal::
  ImpactEffect`` VK FUN_140ee7bc0 / GL FUN_140ee70e0 at the slot's +0xa1; otherwise ``idEffectsModelManager``, VK
  FUN_1417f7b60); stock sets it on no slot;
- a breakable's particles are always sorted: its explosions' ``particle`` and each trail's ``particleTrail`` (one per
  ``trailSpacing``), ``particleBounce`` and ``particleDie`` (VK FUN_14175f8f0 / GL FUN_141760760); its settings'
  impact, death and harmless particles are counted here too (not traced);
- a particle game code reads from a decl key (an actor's water particles, a weak point's, a pickup's, an AI
  behaviour's ``bfgDeathParticle``, a wave blast's, a placed emitter's: ``idParticleEmitter`` in smoke-system mode
  adds its particle every ``smokeSystemRate`` frames, VK FUN_1409587F0) is counted as sorted: about twenty game
  functions call the add. A decl in another grammar counts every particle it names as sorted.
  The model's 32-entry trail ring drains into the add too (VK FUN_1415eafa0); no defined function fills it.

A mod's **weight** (:func:`weight`) is the number of distinct stages its decls can put on the list, everything it has
counted live at once; an **effect** (:func:`effects`) is what one referring decl (a breakable, an fx decl, an entity)
puts on it when it plays. The **stock baseline** (:class:`Baseline`) is read from the installed game: the whole game's
weight (every stock particle a sorted route reaches), each stock SnapMap demon's kit (:func:`kit`), and per kind (the
referring decl's type) the population of stock effect weights. The check (:func:`check`) judges each effect against
stock's of its kind by the stock checks' own rule (``stock_population.judge``: a far effect fails) and the mod's
weight against the heaviest stock demon's kit once per demon it carries (a pack's members), and reports the world's headroom: the limit less the whole stock
game's weight, and how many mods of this weight fit in it.

R-PS1, 2026-11-23, checked on the three ported demons: 23, 32 and 33 sorted stages (of 459, 267 and 318 particle
stages), against stock kits of 16 to 42 and the whole stock game's 393; their heaviest effects 7, 16 and 12 against
stock's heaviest breakable 13 (138 stock breakables, median 2). Grade: read on both renderers (the limit, the key,
the add, the fx, impact and breakable routes); inferred for the settings particles and the code keys (counted, not
traced).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

from mounts.sdk.core.decl.decltext import DeclSyntaxError, Node, num, parse, unquote

MAX_SORTED_PARTICLE_STAGES = 1024
#: The game removes a demon shown past 24 active AI (MAX_ACTIVE_AIS, VK FUN_1403d39b0; R-SC1 1.6): the most demons, and so
#: the most distinct ported demons, alive at once.
MAX_ACTIVE_AIS = 24

SORTED = "sorted"           # through idRenderModelEffects: a slot of the 1,024
OWN = "own model"           # an idRenderModelParticle of its own: never sorted

SCHEMA = "doomforge.sorted-stages.v4"
CACHE_NAME = "sorted-stages.v4.json"
ANY_KIND = "<any>"          # the population of every stock effect, for a kind with too few stock effects to judge by
UNPARSED = "<unparsed>"     # the key of a reference read from a decl in another grammar

_BREAKABLE_KEYS = re.compile(r"\b(particle|particleTrail|particleBounce|particleDie|impactParticle|deathParticle|"
                             r"harmlessParticle)\s+(\S+)")
_PATH_TOKEN = re.compile(r"[A-Za-z0-9_\-]+(?:/[A-Za-z0-9_\-.]+)+")


def particle_name(value: str | None) -> str:
    """A reference as the particle's decl name: unquoted, lower case, without a mod's ``mods/<salt>/`` or the
    authoring layout's ``particles/``."""
    n = (unquote(value or "") or "").strip().lower()
    n = re.sub(r"^mods/[^/]+/", "", n)
    return n[len("particles/"):] if n.startswith("particles/") else n


def _walk(node: Node, path: str = ""):
    for c in node.children:
        p = f"{path}.{c.key}" if path else c.key
        yield p, c
        if c.is_block:
            yield from _walk(c, p)


def _flag(block: Node | None, key: str) -> bool:
    return block is not None and (unquote(block.scalar(key) or "") or "").lower() == "true"


def _is_fx_key(path: str) -> bool:
    """A key that names an fx decl (``fxDecl``, ``fxEffect``), which may share a particle's name."""
    last = path.rsplit(".", 1)[-1].lower()
    return "fx" in last and "particle" not in last and "prt" not in last


def routes(decls: Mapping[tuple[str, str], str]) -> dict[str, set[tuple[str, str, str, str]]]:
    """{particle name: {(route, decl type, key, referring decl)}} for every reference a decl set makes to a particle of
    the set. ``decls`` is {(decl type, name): text}; the route is SORTED or OWN by the rules of the module docstring."""
    names = {particle_name(n) for (t, n) in decls if t.lower() == "particle"}
    out: dict[str, set] = {}

    def add(v: str, route: str, t: str, key: str, ref: str) -> None:
        if v in names:
            out.setdefault(v, set()).add((route, t, key, ref))

    for (t, n), text in decls.items():
        t = t.lower()
        if t == "particle":
            continue
        if t == "breakable":                       # its own line grammar
            for key, val in _BREAKABLE_KEYS.findall(text):
                add(particle_name(val), SORTED, t, key, n)
            continue
        try:
            root = parse(text)
        except DeclSyntaxError:
            # another grammar (an articulated figure's, a line format): every particle it names counts as sorted
            for tok in _PATH_TOKEN.findall(text):
                add(particle_name(tok), SORTED, t, UNPARSED, n)
            continue
        for p, c in _walk(root):
            if c.is_block or c.value is None:
                continue
            v = particle_name(c.value)
            if v not in names:
                continue
            g = re.sub(r"\[\d+\]", "[]", p)
            if t == "fx" and g.endswith("particleParms.declPrt"):
                parms = root.find(*p.split(".")[:-1])
                add(v, SORTED if _flag(parms, "useSmokeSystem") else OWN, t, g, n)
            elif t == "projectileimpacteffect" and ".particleImpact" in g:
                slot = root.find(*p.split(".particleImpact")[0].split("."))
                add(v, SORTED if _flag(slot, "useSmokeSystem") else OWN, t, g, n)
            elif not _is_fx_key(g):
                add(v, SORTED, t, g, n)            # a key game code reads (counted: not traced)
    return out


def counted(stage: Node) -> bool:
    """A stage the add puts on the list: a CPU material and a positive particle life (the hidden flag is the engine's
    own, never written in a decl)."""
    sp = stage.get("systemProperties")
    if sp is None or not (unquote(sp.scalar("material") or "") or ""):
        return False
    pl = sp.get("particleLife")
    if pl is None:
        return True
    life = [num(pl.scalar(k) or "") for k in ("val0", "val1")] if pl.is_block else [num(pl.value)]
    life = [x for x in life if x is not None]
    return not life or max(life) > 0


def stages(text: str) -> int:
    """The counted stages of one particle decl (one it cannot parse: every stage block it holds)."""
    try:
        root = parse(text)
    except DeclSyntaxError:
        return len(re.findall(r"\bsystemProperties\b", text))
    st = root.find("edit", "stages")
    return sum(1 for c in (st.children if st is not None and st.is_block else ())
               if c.is_block and c.key.startswith("item[") and counted(c))


def sorted_particles(decls: Mapping[tuple[str, str], str]) -> dict[str, dict]:
    """{particle: {"stages": n, "via": [(decl type, key, referring decl)]}} for every particle of the set a sorted route
    reaches."""
    texts = {particle_name(n): v for (t, n), v in decls.items() if t.lower() == "particle"}
    out = {}
    for name, refs in routes(decls).items():
        via = sorted((t, k, r) for route, t, k, r in refs if route == SORTED)
        if via:
            out[name] = {"stages": stages(texts[name]), "via": via}
    return out


def weight(decls: Mapping[tuple[str, str], str]) -> int:
    """The distinct stages a decl set can have on the list at once."""
    return sum(p["stages"] for p in sorted_particles(decls).values())


def kit(decls: Mapping[tuple[str, str], str], entitydef: str) -> dict[tuple[str, str], str]:
    """A stock demon's own decls: its entityDef's inherit chain and every other decl those texts reach (any path-like
    token names a decl), transitively. No other entityDef is followed: a glory kill's, a pickup's or a gore piece's
    entityDef (a wound table every demon shares names each demon's pieces) belongs to the player, the drop or another
    demon. A port is weighed whole (its folder holds only its own decls), so this is the stricter count of the two."""
    by_name: dict[str, list[tuple[str, str]]] = {}
    for key in decls:
        by_name.setdefault(key[1].lower(), []).append(key)
        by_name.setdefault(particle_name(key[1]), []).append(key)
    chain, e = [], entitydef.lower()
    while ("entitydef", e) in decls and ("entitydef", e) not in chain:
        chain.append(("entitydef", e))
        try:
            e = (unquote(parse(decls[("entitydef", e)]).scalar("inherit")) or "").lower()
        except DeclSyntaxError:
            break
    seen: set[tuple[str, str]] = set()
    todo = list(chain)
    while todo:
        k = todo.pop()
        if k in seen:
            continue
        seen.add(k)
        for tok in _PATH_TOKEN.findall(decls[k]):
            for hit in by_name.get(tok.lower(), []) + by_name.get(particle_name(tok), []):
                if hit not in seen and hit[0] != "entitydef":
                    todo.append(hit)
    return {k: decls[k] for k in seen}


def effects(decls: Mapping[tuple[str, str], str]) -> dict[tuple[str, str], dict[str, int]]:
    """{(decl type, referring decl): {particle: its counted stages}}: what one effect (a breakable, an fx decl, an
    entity) can put on the list when it plays. Its kind is the referring decl's type."""
    out: dict[tuple[str, str], dict[str, int]] = {}
    for name, p in sorted_particles(decls).items():
        for t, _k, ref in p["via"]:
            out.setdefault((t, ref), {})[name] = p["stages"]
    return out


#: The stock decl types a sorted route or a demon's kit runs through
STOCK_TYPES = ("particle", "fx", "projectileImpactEffect", "breakable", "entityDef", "projectile", "explosion",
               "aiBehavior", "aiComponent_WaveBlast", "aiComponent_PathManager", "aiComponent_GatewayController",
               "damage", "entityDamage", "goreGraph", "gorewounds", "weapon", "destructiblePieceInfo", "prop")


@dataclass
class Baseline:
    """Stock's weight on the list, read from the installed game."""

    whole_game: int                             # every stock particle a sorted route reaches, all live at once
    decls: int                                  # the stock particle decls on a sorted route
    kits: dict[str, int]                        # each stock SnapMap demon's kit (:func:`kit`), by its spawn-type flag
    effects: dict[str, dict]                    # per kind: the stock population of effect weights (stock_population)

    @property
    def heaviest_kit(self) -> tuple[str, int]:
        return max(self.kits.items(), key=lambda kv: kv[1])

    def population(self, kind: str) -> dict:
        """The stock effects of a kind; for a kind with fewer stock effects than the stock checks judge by
        (``stock_population.MIN_N``), or none, every stock effect."""
        from mounts.sdk.doom2016.checks.stock_population import MIN_N

        own = self.effects.get(kind.lower())
        return own if own is not None and own["n"] >= MIN_N else self.effects[ANY_KIND]

    @classmethod
    def build(cls, doom_root: Path) -> "Baseline":
        from mounts.sdk.doom2016.checks.stock_population import _stock_rows, _summary
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
        from mounts.sdk.doom2016.snapmap import stock as S

        index = StockIndex(Path(doom_root))
        decls = {(t.lower(), n.lower()): text for t in STOCK_TYPES for n, text in _stock_rows(index, t)}
        whole = sorted_particles(decls)
        kits = {flag: weight(kit(decls, d.entitydef)) for flag, d in S.read(index).items() if d.entitydef}
        by_kind: dict[str, list[float]] = {ANY_KIND: []}
        heaviest: dict[str, tuple[float, str]] = {}
        for (t, ref), parts in effects(decls).items():
            w = float(sum(parts.values()))
            for k in (t, ANY_KIND):
                by_kind.setdefault(k, []).append(w)
                if w > heaviest.get(k, (0.0, ""))[0]:
                    heaviest[k] = (w, ref)
        pops = {k: dict(_summary(v), heaviest=heaviest[k][1]) for k, v in by_kind.items() if v}
        return cls(sum(p["stages"] for p in whole.values()), len(whole), kits, pops)

    @classmethod
    def load_or_build(cls, doom_root: Path, cache: Path | None) -> "Baseline":
        from mounts.sdk.core import cachefs

        data = cachefs.read_json(cache) if cache else None
        if data and data.get("schema") == SCHEMA:
            return cls(data["whole_game"], data["decls"], data["kits"], data["effects"])
        b = cls.build(doom_root)
        if cache:
            cachefs.atomic_write_text(cache, json.dumps({"schema": SCHEMA, "doom_root": str(doom_root),
                                                         "whole_game": b.whole_game, "decls": b.decls, "kits": b.kits,
                                                         "effects": b.effects}, indent=1))
        return b


def demons(decls: Mapping[tuple[str, str], str]) -> int:
    """The demons a folder carries: its SnapMap Toybox rows (one a demon; a pack has one per member)."""
    return max(1, sum(1 for (t, _n) in decls if t.lower() == "snapeditorentitydef"))


def check(decls: Mapping[tuple[str, str], str], baseline: Baseline) -> dict:
    """A mod (one emitted folder or pack: the list keys a stage by its decl, so only one folder shares) on the sorted
    list against stock: each of its effects judged as the stock checks judge any number
    (``stock_population.judge``) against the stock effects of its kind, and its whole weight against the heaviest stock
    demon's kit once for each demon it carries (:func:`demons`). A far effect or a heavier mod fails; an outlier or a
    rare effect is listed. Also the world's headroom: the limit less the whole stock game live at once, and how many
    mods of this weight fit in it, every stage live."""
    from mounts.sdk.doom2016.checks.stock_population import judge

    parts = sorted_particles(decls)
    w = sum(p["stages"] for p in parts.values())
    flag, kit_max = baseline.heaviest_kit
    n_demons = demons(decls)
    findings = []
    for (t, ref), ps in sorted(effects(decls).items()):
        pop = baseline.population(t)
        got = judge(pop, float(sum(ps.values())))
        if got is not None:
            findings.append({"effect": f"{t} {ref}", "stages": sum(ps.values()), "particles": ps,
                             "stock_heaviest": pop.get("heaviest"), **got})
    room = MAX_SORTED_PARTICLE_STAGES - baseline.whole_game
    return {"weight": w, "demons": n_demons, "particles": parts, "stock_kit": {"demon": flag, "stages": kit_max},
            "budget": kit_max * n_demons, "stock_whole_game": baseline.whole_game, "headroom": room,
            "fit": room // w if w else None, "effects": findings,
            "pass": w <= kit_max * n_demons and not any(f["far"] for f in findings)}


def text(row: dict) -> str:
    fit = (f"{row['fit']} mods of this weight fit, every stage of each live" if row["fit"] is not None
           else "nothing of it is sorted")
    far = sum(1 for f in row["effects"] if f["far"])
    per = f" x {row['demons']} demons" if row["demons"] > 1 else ""
    lines = [f"sorted particle stages: {row['weight']} against the heaviest stock demon's {row['stock_kit']['stages']}"
             f"{per} ({row['stock_kit']['demon']}), {far} effect(s) far from stock's of their kind: "
             f"{'pass' if row['pass'] else 'FAIL'}; the world's {MAX_SORTED_PARTICLE_STAGES} less the whole stock game's "
             f"{row['stock_whole_game']} leaves {row['headroom']}: {fit}"]
    for f in row["effects"]:
        s = f["stock"]
        lines.append(f"  {'FAR' if f['far'] else 'rare' if f['rare'] else 'outlier'}: {f['effect']} {f['stages']} stages"
                     f" ({f['how']}; stock n {s['n']}, median {s['median']:g}, max {s['max']:g}, {f['stock_heaviest']})")
    for name, p in sorted(row["particles"].items(), key=lambda kv: -kv[1]["stages"]):
        lines.append(f"  {p['stages']:3d}  {name}  via {', '.join(sorted({f'{t}.{k}' for t, k, _ in p['via']}))}")
    return "\n".join(lines) + "\n"


__all__ = ["ANY_KIND", "Baseline", "CACHE_NAME", "MAX_ACTIVE_AIS", "MAX_SORTED_PARTICLE_STAGES", "OWN", "SORTED", "UNPARSED",
           "check", "counted", "demons", "effects", "kit", "particle_name", "routes", "sorted_particles", "stages", "text",
           "weight"]
