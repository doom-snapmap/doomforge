"""Particle census: what each stage of each particle the demon's effects play drew in the running 2016 game, against
what DOOM Eternal's particle decl says that stage should draw.

The recording is the entity inspector's JSON list; its ``fx.stages`` records (tools/daemon/inspector/sections/fx.py)
sample each running particle action's draw records every 100 ms of the fx clock: per stage, the particle count the
model drew that frame. ``expected`` reads Eternal's particle decl (legacy and NEW stages) into what each stage should
draw: how many particles at most at once, for how long, and whether it draws at all (a light stage draws none).
``compare`` sets the two against each other per stage and gives each a verdict:

    drawn      the stage drew within a factor of two of Eternal's count, for at least half of its life
    missing    Eternal's stage draws, the 2016 stage drew nothing (or has no draw record at all)
    few, many  the most it drew at once is under half, or over twice, Eternal's count (an endless stage's count
               within the time its emitter played, when that was shorter than its particles' life)
    short      it drew for less than half of the time Eternal's particles live (lives under 0.3 s are not judged:
               the samples are 100 ms apart)
    unsampled  it drew nothing, but the recording sampled its particle once only (the play ran past the recording)
    light      a light stage: Eternal draws no particle for it (not judged)

The draw record counts quads: a POR_TRAIL particle draws one per trail segment it has grown, up to numTrails + 1
(DOOM 2016 0x1415E7460, read), so a trail stage is many only past twice its particles times that; a stage that draws
a mesh per particle (staticData) counts the mesh's primitives and is not judged many. Particles that are not the
demon's own Eternal particles (the player's, the game's) are left out. A stage DOOM 2016 draws as several (doom2016/effects/particle_budget.py: a
count over its per-stage vertex budget) is summed back by ``--mod``, the emitted mod folder whose decls name the
copies.

A stage counts as working only when its verdict is ``drawn`` and, where the colour census measured it (``--placement``,
from ``census.measure_frames``), its place and size agree with Eternal's stage bounds (``judge_place``: the stage's
``bounds.b`` in metres, as units, scaled by the fx item's ``size``, which scales a particle in both games):

    placed     its centre (the centroid of its pixels at the emitter's depth) inside the bounds, its extent within
               a quarter and twice theirs
    misplaced  the centre outside the bounds (by more than a tenth of their extent)
    small, large   the larger of width over the bounds' width and height over their height under 1/4, or either over 2
    unseen     drawn by count but never on a census frame (too small or hidden)

    python -m doomforge.eternal.audit particles <demon> --events <recording.json> [--placement <json>] [--out <dir>]
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from mounts.sdk.core.decl.decltext import Node, num, unquote
from mounts.sdk.doom2016.units import UNITS_PER_METRE

PREFIX_RE = "mods/"          # a 2016 decl name of the mod: mods/<salt>/<eternal name>


def eternal_name(name: str) -> str:
    """The Eternal decl name of a mod decl name (mods/<salt>/x/y -> x/y)."""
    if name and name.startswith(PREFIX_RE):
        parts = name.split("/", 2)
        return parts[2] if len(parts) > 2 else name
    return name


def _scalar(node: Node | None, *path: str, default: float | None = None) -> float | None:
    n = node.find(*path) if node is not None else None
    if n is None or n.is_block:
        if n is not None and n.is_block:
            v = num(n.scalar("baseValue")) if n.get("baseValue") is not None else None
            return v if v is not None else default
        return default
    v = num(n.value)
    return v if v is not None else default


def _variance(node: Node | None) -> float:
    """The largest relative variance a NEW scalar's idParticleScalarModifierVariance gives (0 when none)."""
    if node is None or not node.is_block:
        return 0.0
    mods = node.get("modifiers")
    out = 0.0
    for m in (mods.children if mods is not None else []):
        if m.is_block and unquote(m.scalar("className") or "") == "idParticleScalarModifierVariance":
            out = max(out, num(m.find("object", "variance").value) if m.find("object", "variance") else 0.0)
    return out


@dataclass
class StageExpect:
    stage: int
    kind: str                 # legacy, new, light
    material: str | None
    count: float              # the most particles Eternal draws at once
    life: float               # seconds a particle lives (the longest, with its variance)
    emission: float           # seconds over which a cycle spawns
    cycles: float             # 0 = unlimited
    size: float | None        # metres (the base size), when the stage states one
    note: str = ""
    bounds: tuple | None = None   # ((x0, y0, z0), (x1, y1, z1)) in metres, the stage's bounds.b
    quads: int = 1                # quads a particle draws (numTrails + 1 for a trail)
    rate: float = 0.0             # particles a second of an endless stage (0: a stage that spawns in bursts)


def _legacy_life(node: Node | None) -> float:
    """The longest life of a legacy particleLife parm: the larger of val0 and val1 with its variance (DOOM's GENERIC
    parm draws between them; default 1.5 s, the stage reset)."""
    if node is None:
        return 1.5
    if not node.is_block:
        return num(node.value) or 1.5
    vals = [num(node.scalar(k)) for k in ("val0", "val1") if node.scalar(k) is not None]
    if not vals:
        return 1.5
    return max(vals) * (1.0 + (num(node.scalar("variance")) or 0.0))


def expect_stage(index: int, st: Node) -> StageExpect:
    """What one Eternal particle stage draws (legacy fields as idParticleStage reads them; NEW as R-FX1 read the CPU
    spawn: AMOUNT spawns cpuSpawnRate in all over emissionTime, INSTANT at once, RATE per second)."""
    new = st.get("systemPropertiesNEW") is not None or (st.scalar("newSystem") or "").strip('"') == "true"
    if new:
        sp = st.get("systemPropertiesNEW")
        mat = unquote(sp.scalar("material")) if sp is not None and sp.scalar("material") else None
        life_n = sp.get("lifeTime") if sp is not None else None
        life = _scalar(sp, "lifeTime", default=1.0) or 1.0
        life_max = life * (1.0 + _variance(life_n))
        rate = _scalar(sp, "cpuSpawnRate", default=0.0) or 0.0
        emission = _scalar(sp, "emissionTime", default=1.0) or 1.0
        mode = unquote(sp.scalar("spawnMode") or '"PSPAWN_MODE_RATE"') if sp is not None else "PSPAWN_MODE_RATE"
        dead = _scalar(sp, "deadTime", default=0.0) or 0.0
        cycles = _scalar(sp, "cycles", default=0.0) or 0.0
        per_s = 0.0
        if mode == "PSPAWN_MODE_INSTANT" or mode == "PSPAWN_MODE_AMOUNT":
            count = rate
        else:
            cycle = emission + dead
            per_s = rate * emission / cycle if cycle > 0 else rate          # the average rate over a cycle
            count = per_s * life_max if life_max >= cycle else rate * min(life_max, emission)
        size = _scalar(st, "sizeNEW", "size")
        return StageExpect(index, "new", mat, count, life_max, emission, cycles, size,
                           "%s, %g over %g s" % (mode.replace("PSPAWN_MODE_", "").lower(), rate, emission),
                           rate=per_s if not cycles else 0.0)
    sp = st.get("systemProperties")
    light = st.get("light")
    is_light = light is not None and (light.scalar("isLight") or "").strip('"') == "true"
    mat = unquote(sp.scalar("material")) if sp is not None and sp.scalar("material") else None
    count = _scalar(sp, "totalParticles", default=100.0) or 0.0
    life = _legacy_life(sp.get("particleLife") if sp is not None else None)
    cycles = _scalar(sp, "cycles", default=0.0) or 0.0
    size = _scalar(st, "size", "size", "val0")
    if is_light:
        return StageExpect(index, "light", mat, 0.0, life, life, cycles, size,
                           "a light (its material the light's falloff): no particle drawn")
    o = st.get("orientation")
    quads = 1
    if o is not None and unquote(o.scalar("type") or "") == "POR_TRAIL":
        quads = int(num(o.scalar("numTrails")) or 0) + 1
    if sp is not None and sp.get("staticData") is not None:
        quads = 0                 # a mesh per particle: the record counts the mesh's primitives (not judged as many)
    dead = _legacy_life(sp.get("deadTime")) if sp is not None and sp.get("deadTime") is not None else 0.0
    rate = count / (life + dead) if not cycles and life + dead > 0 else 0.0
    return StageExpect(index, "legacy", mat, count, life, life, cycles, size, quads=quads, rate=rate)


def stage_bounds(st: Node) -> tuple | None:
    """A stage's bounds.b (metres) as two corners, or None."""
    b = st.find("bounds", "b")
    if b is None:
        return None
    corners = []
    for k in ("b[0]", "b[1]"):
        n = b.get(k)
        if n is None:
            return None
        corners.append(tuple(num(n.scalar(a)) or 0.0 for a in "xyz"))
    return tuple(corners)


def expect_particle(tree: Node) -> list[StageExpect]:
    stages = tree.find("edit", "stages")
    out = []
    for c in (stages.children if stages is not None else []):
        if c.key.startswith("item[") and c.is_block:
            se = expect_stage(int(c.key[5:-1]), c)
            se.bounds = stage_bounds(c)
            out.append(se)
    return out


def judge_place(bounds: tuple | None, scale: float, meas: dict | None) -> tuple[str, dict]:
    """Place and size of one stage on the census frames against Eternal's bounds (metres) times the fx item's size.
    The frame's right axis is the particle's x, up its z (the census camera looks along the emitter's y). Returns the
    verdict and the numbers, in units."""
    if meas is None or not meas.get("frames"):
        return "unseen", {}
    if bounds is None:
        return "no bounds", {}
    (x0, _y0, z0), (x1, _y1, z1) = [[v * UNITS_PER_METRE * scale for v in c] for c in bounds]
    bw, bh = max(abs(x1 - x0), 1e-6), max(z1 - z0, 1e-6)
    info = {"bounds_w": round(bw, 1), "bounds_h": round(bh, 1), "w": meas["width"], "h": meas["height"],
            "right": meas["right"], "up": meas["up"]}
    lo_x, hi_x = sorted((x0, x1))
    if not (lo_x - 0.1 * bw <= meas["right"] <= hi_x + 0.1 * bw) or not (z0 - 0.1 * bh <= meas["up"] <= z1 + 0.1 * bh):
        return "misplaced", info
    rw, rh = meas["width"] / bw, meas["height"] / bh
    if rw > 2.0 or rh > 2.0:
        return "large", info
    if max(rw, rh) < 0.25:
        return "small", info
    return "placed", info


@dataclass
class StageRow:
    fx: str
    item: str
    particle: str
    stage: int
    kind: str
    material: str | None
    expected_count: float
    expected_life_s: float
    drawn_max: int = 0
    drawn_first_ms: int | None = None
    drawn_last_ms: int | None = None
    plays: int = 0
    recorded: bool = False            # the stage had a draw record at least once
    sampled_ms: int = 0               # the span of the particle's samples in the recording
    play_ms: int = 0                  # the longest one play of it was sampled
    rate: float = 0.0
    quads: int = 1                    # the most quads a particle draws (a trail's segments)
    verdict: str = ""
    where: dict | None = None         # filled by the census frames, when measured
    size: dict | None = None
    note: str = ""
    place: str = ""                   # judge_place's verdict, when the census measured the stage


def measured(events: list[dict], copies: dict | None = None) -> dict:
    """(fx decl, item name, particle decl) -> {stage: {max, first, last}}, the number of plays and the span of the
    samples, from fx.stages. ``copies`` {Eternal particle name: {2016 stage index: the stage it was split from}}
    folds a split stage's copies into it (their counts summed per sample)."""
    out: dict = defaultdict(lambda: {"stages": defaultdict(lambda: {"max": 0, "first": None, "last": None,
                                                                    "recorded": False}),
                                     "plays": set(), "t0": None, "t1": None, "spans": {}})
    for e in events:
        if e.get("kind") != "fx.stages":
            continue
        key = (e.get("decl"), e.get("name"), e.get("prt"))
        rec = out[key]
        rec["plays"].add((e.get("ent") or {}).get("name") or e.get("item"))
        t = e.get("t")
        rec["t0"] = t if rec["t0"] is None else min(rec["t0"], t)
        rec["t1"] = t if rec["t1"] is None else max(rec["t1"], t)
        play = (e.get("ent") or {}).get("name") or e.get("item")
        lo, hi = rec["spans"].get(play, (t, t))
        rec["spans"][play] = (min(lo, t), max(hi, t))
        fold = (copies or {}).get(eternal_name(e.get("prt") or ""), {})
        summed: dict = defaultdict(int)
        for s in e.get("stages") or []:
            summed[fold.get(s[0], s[0])] += s[1] or 0
        for idx, count in summed.items():
            st = rec["stages"][idx]
            st["recorded"] = True
            st["max"] = max(st["max"], count)
            if count > 0:
                st["first"] = t if st["first"] is None else min(st["first"], t)
                st["last"] = t if st["last"] is None else max(st["last"], t)
    return out


def judge(row: StageRow) -> str:
    if row.kind == "light":
        return "light"
    if row.expected_count <= 0:
        return "drawn" if row.drawn_max == 0 else "many"
    if not row.recorded or row.drawn_max == 0:
        return "unsampled" if row.sampled_ms < 100 else "missing"
    want = row.expected_count
    if row.rate and row.play_ms:          # an endless stage on an emitter that lived less than its particles
        want = min(want, row.rate * (row.play_ms / 1000.0 + 0.1))
    if row.drawn_max < 0.5 * want:
        return "few"
    if row.quads and row.drawn_max > 2.0 * row.expected_count * row.quads:
        return "many"
    span = ((row.drawn_last_ms or 0) - (row.drawn_first_ms or 0)) / 1000.0 + 0.1   # a sample is 100 ms
    if row.expected_life_s >= 0.3 and span < 0.5 * min(row.expected_life_s, 10.0):
        return "short"
    return "drawn"


def compare(events: list[dict], eternal_tree, placement: dict | None = None,
            scales: dict | None = None, copies: dict | None = None) -> list[StageRow]:
    """Every stage of every particle the recording played. ``eternal_tree(name)`` gives Eternal's particle decl
    (a Node) or None. ``placement`` is {Eternal particle name: {stage: measure_frames' record}} (from the colour
    census) and ``scales`` {Eternal particle name: the fx item's size}."""
    rows = []
    for (decl, item, prt), rec in sorted(measured(events, copies).items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        tree = eternal_tree(eternal_name(prt)) if prt else None
        if tree is None:
            continue                  # not one of the demon's Eternal particles (the player's own, the game's)
        exp = expect_particle(tree)
        seen = set()
        for se in exp:
            m = rec["stages"].get(se.stage, {"max": 0, "first": None, "last": None, "recorded": False})
            row = StageRow(eternal_name(decl or ""), item or "", eternal_name(prt), se.stage, se.kind, se.material,
                           round(se.count, 1), round(se.life, 3), m["max"], m["first"], m["last"],
                           len(rec["plays"]), m["recorded"], note=se.note,
                           sampled_ms=(rec["t1"] or 0) - (rec["t0"] or 0), quads=se.quads, rate=se.rate,
                           play_ms=max((hi - lo for lo, hi in rec["spans"].values()), default=0))
            row.verdict = judge(row)
            pname = eternal_name(prt)
            if placement is not None and pname in placement and se.kind != "light":
                meas = placement[pname].get(str(se.stage), placement[pname].get(se.stage))
                row.place, info = judge_place(se.bounds, (scales or {}).get(pname, 1.0), meas)
                if info:
                    row.where = {k: info[k] for k in ("right", "up")}
                    row.size = {k: info[k] for k in ("w", "h", "bounds_w", "bounds_h")}
            rows.append(row)
            seen.add(se.stage)
        for idx, m in sorted(rec["stages"].items()):
            if idx not in seen:
                rows.append(StageRow(eternal_name(decl or ""), item or "", eternal_name(prt), idx, "unknown", None, 0.0,
                                     0.0, m["max"], m["first"], m["last"], len(rec["plays"]), m["recorded"],
                                     verdict="extra", note="no such stage in Eternal's decl"))
    return rows


def split_copies(mod) -> dict:
    """{Eternal particle name: {2016 stage index: the stage it was split from}}, from an emitted mod's particle decls
    (a copy's stageName ends ``~<index>``, doom2016/effects/particle_budget.py)."""
    from mounts.sdk.core.decl.decltext import parse
    from mounts.sdk.doom2016.effects.particle_budget import split_of
    from mounts.sdk.doom2016.modfolder.authoring import EngineView
    view = EngineView(Path(mod))
    prefix = f"generated/decls/particle/mods/{view.salt.lower()}/"
    out: dict = {}
    for req in sorted(view.requests()):
        if not (req.startswith(prefix) and req.endswith(".decl")):
            continue
        text = view.text(req)
        if "~" not in text:
            continue
        stages = parse(text).find("edit", "stages")
        for c in (stages.children if stages is not None else []):
            if c.is_block and c.key.startswith("item["):
                i = split_of(unquote(c.scalar("stageName") or ""))
                if i is not None:
                    out.setdefault(req[len(prefix):-5], {})[int(c.key[5:-1])] = i
    return out


def table(rows: list[StageRow]) -> str:
    head = ("| particle | stage | kind | material | Eternal at once | drawn at most | drawn from..to (ms) | verdict "
            "| w x h (bounds), units | centre right, up | place |")
    out = [head, "|" + "---|" * 11]
    for r in rows:
        span = "-" if r.drawn_first_ms is None else "%d..%d" % (r.drawn_first_ms, r.drawn_last_ms)
        size = "-" if not r.size else "%g x %g (%g x %g)" % (r.size["w"], r.size["h"], r.size["bounds_w"],
                                                              r.size["bounds_h"])
        where = "-" if not r.where else "%g, %g" % (r.where["right"], r.where["up"])
        out.append("| %s | %d | %s | %s | %g | %d | %s | %s | %s | %s | %s |" % (
            r.particle, r.stage, r.kind, r.material or "-", r.expected_count, r.drawn_max, span, r.verdict, size,
            where, r.place or "-"))
    return "\n".join(out)


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit particles", description=__doc__.split("\n")[0])
    ap.add_argument("demon")
    ap.add_argument("--events", required=True, type=Path)
    ap.add_argument("--recipe", type=Path, default=None)
    ap.add_argument("--out", type=output_arg, default=None)
    ap.add_argument("--mod", type=Path, default=None, help="the emitted mod folder (its split stages)")
    ap.add_argument("--placement", type=Path, default=None,
                    help="the colour census's measure: {particle: {stage: record}, '_scale': {particle: size}}")
    a = ap.parse_args(argv)
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.read.decls import EternalDecls
    recipe = a.recipe or Path(__file__).resolve().parents[2] / "packages" / "demons" / a.demon / "emit.json"
    rec = json.loads(Path(recipe).read_text(encoding="utf-8"))
    decls = EternalDecls(P.resolve(rec.get("inventory", "sources:inventory.json"), a.demon))

    def tree(name):
        return decls.tree("particle", name) if decls.has("particle", name) else None

    placement = json.loads(a.placement.read_text(encoding="utf-8")) if a.placement else None
    scales = placement.pop("_scale", {}) if placement else {}
    copies = split_copies(a.mod) if a.mod else None
    rows = compare(json.loads(a.events.read_text(encoding="utf-8")), tree, placement, scales, copies)
    text = table(rows)
    print(text)
    counts = defaultdict(int)
    places = defaultdict(int)
    for r in rows:
        counts[r.verdict] += 1
        if r.place:
            places[r.place] += 1
    print("verdicts:", dict(counts))
    if places:
        print("place:", dict(places))
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "particles.json").write_text(json.dumps([asdict(r) for r in rows], indent=1), encoding="utf-8")
        (a.out / "particles.md").write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
