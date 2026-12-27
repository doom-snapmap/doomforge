"""Every number a mod writes, against what the installed DOOM 2016 writes for the same thing. Source-neutral.

The **population** (:class:`Population`) is read from the installed game: for each decl type below, every numeric
scalar of every stock decl, by key path with list positions folded (``item[3]`` -> ``item[]``); for articulated
figures (their own grammar) every settings value, every body's box sides and every constraint value; and two derived
quantities of a particle stage that no single key holds:

- ``stage brightness``: the stage's peak gain on the program that draws it, gp0 (``genericParm[0]``) packed into its
  byte (0 to 1) as the CPU does. A stage on 2016's own program: doomforge.doom2016.effects.particle_brightness.gain
  ((1 + 10 gp0) x the material's emissiveMult, or the environment's particleMult when it is not emissive; lit
  1 + 10 gp0); a stage whose material is a Graphics SDK particle look draws on the platform's: unlit (1 + 200 gp0) x
  ``glow``, lit (1 + 200 gp0) x ``litscale``, explosion ``glow`` (its fire's multiplier; gp0 is not read there)
  (R-AR4 6.3, R-FX9, read in both programs). An explosion or liquid stage on 2016's program has no gain;
- ``stage light``: brightness x ``totalParticles`` x the stage's first size squared (a light budget, R-AR4 6.2);
- ``<body mass>`` and ``<figure mass>`` of an articulated figure: a box body's density x its box volume (the mass
  2016 gives a body from its trace model), and their sum over a figure whose bodies are all boxes (R-AR4b: a
  mass outlier the per-key density and box sides cannot show).

A key a stock decl leaves out holds the engine's reset value, which 2016's decl texts never write (no stock fx item
writes ``fadeOutTime = 0`` and no stock stage ``fadeColor`` 0, where thousands rely on it): :data:`ENGINE_DEFAULTS`
names each such key with the reset that sets it, read in the engine, and the population counts it once for every
stock instance (a particle stage, an fx item) that omits the key (R-ST1).

Only numbers are kept (a sorted sample per path); no game bytes. The cache is ``.local/doomforge/cache/_shared/``.

The **check** (:func:`check`) takes a mod's decl texts and flags every value outside the stock population of its path,
with the stock numbers beside it. Thresholds are data-driven and written here:

- a path is judged only when the stock population has ``MIN_N`` values or more;
- a value is an **outlier** when it lies outside the stock range (below the smallest or above the largest stock value)
  by ``RANGE_FACTOR`` or more for a path whose stock values are all positive, or by ``SIGNED_MARGIN`` of the stock
  span for any other path;
- an outlier is **far** when it is also ``FAR_Z`` robust deviations (median absolute deviation of log10, x 1.4826)
  from the stock median: the line a reader should look at first;
- a value inside the stock range but beyond its ``RARE_Q`` quantiles (above 99.5 % or below 0.5 % of the stock
  values) is **rare**: listed, never a failure (a big demon's body is rare and right).

A number is judged as the engine reads it (:data:`ENGINE_READS`, each read in the engine, R-ST1): a key the engine
clamps is judged at its clamped value (a value past the clamp draws exactly as the clamp), and a key that is a random
seed is no magnitude at all: it is judged only against the domain the engine reads it in.
"""

from __future__ import annotations

import bisect
import json
import math
import re
import statistics
import zlib
from pathlib import Path
from typing import Iterable, Mapping

SCHEMA = "doomforge.stock-population.v4"   # v2: figure masses (R-AR4b); v3: stage brightness by each program's gain;
                                           # v4: the engine's reset values of keys a stock decl leaves out (R-ST1)
#: the cache file under the shared cache, named by the schema so builds of another schema do not overwrite each other
CACHE_NAME = "stock-population.v4.json"
TYPES = ("fx", "particle", "entityDef", "projectile", "explosion", "damage", "advancedScreenViewShake")
AF = "articulatedFigure"
MIN_N = 20
RANGE_FACTOR = 2.0
SIGNED_MARGIN = 0.5
FAR_Z = 6.0
RARE_Q = 0.005
SAMPLE = 4001                     # quantile points kept per path
_INDEX = re.compile(r"\[\d+\]")
_NUM = re.compile(r"^-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")

#: (decl type, folded key) -> the value the engine's reset gives the key when a decl leaves it out. The instance is the
#: block up to the key's last ``item[]`` (one particle stage, one fx item); each entry is read in DOOM 2016 13954591.
#: What this gives up: a value between the reset (0) and the smallest written stock value is no longer judged, so a time
#: converted twice (250 ms written 0.00025) is at most rare, not far; 2016's data cannot tell it from Eternal's 1 ms.
ENGINE_DEFAULTS: dict[tuple[str, str], float] = {
    # the particle stage reset (VK 0x1418EDD30) zeroes fadeColor (stage +0x334 .. +0x343: colorAttributes +80)
    **{("particle", f"edit.stages.item[].colorAttributes.fadeColor.{c}"): 0.0 for c in "xyzw"},
    # the fx item reset (VK 0x1417A4C70): fadeInTime and fadeOutTime (+0x28, +0x2c) 0; duration 2, distance -1,
    # size 1 and colour 1 are written by stock texts when they differ and need no entry here
    ("fx", "edit.editEvents.item[].fadeInTime"): 0.0,
    ("fx", "edit.editEvents.item[].fadeOutTime"): 0.0,
}

#: (decl type, folded key) -> how the engine reads the number: ``("clamp", lo, hi)`` or ``("seed", lo, hi)``.
ENGINE_READS: dict[tuple[str, str], tuple] = {
    # a stage's friction per axis is clamped to 0 .. 1 before it slows the speed (VK 0x1419B8080: stage +0x230,
    # +0x244, +0x258; Eternal's legacy stages the same, FUN_14195E3F0 +0x2c0 .. +0x2f0)
    **{("particle", f"edit.stages.item[].friction.friction.friction[].{v}"): ("clamp", 0.0, 1.0)
       for v in ("val0", "val1")},
    # a stage's diversity seeds its particles' random stream: (stage +0x74 + the entity's diversity) & 0x7fff, the
    # start of an LCG (VK 0x1419B1400); its size means nothing
    ("particle", "edit.stages.item[].systemProperties.diversity"): ("seed", 0.0, float(0x7FFF)),
}


def fold(path: str) -> str:
    return _INDEX.sub("[]", path)


def engine_value(decl_type: str, path: str, v: float) -> float:
    """The number the engine reads for a key (:data:`ENGINE_READS`'s clamps); the written number otherwise."""
    how = ENGINE_READS.get((decl_type.lower(), fold(path)))
    if how is not None and how[0] == "clamp":
        return min(max(v, how[1]), how[2])
    return v


def omitted_defaults(decl_type: str, root) -> Iterable[tuple[str, float]]:
    """(folded key, the reset value) once for every instance of a stock decl that leaves an :data:`ENGINE_DEFAULTS`
    key out."""
    for (t, key), value in ENGINE_DEFAULTS.items():
        if t != decl_type.lower():
            continue
        head, _, rest = key.rpartition("item[].")
        for inst in _instances(root, [p for p in head.split(".") if p] + ["item"]):
            if inst.find(*rest.split(".")) is None:
                yield key, value


def _instances(node, parts: list[str]):
    if not parts:
        yield node
        return
    for c in node.children or ():
        if c.is_block and (c.key == parts[0] or (parts[0] == "item" and c.key.startswith("item["))):
            yield from _instances(c, parts[1:])


# ---------------------------------------------------------------- reading decls
def decl_numbers(text: str, skip_motion: bool = False):
    """(folded path, value) for every numeric scalar of a brace-grammar decl; with ``skip_motion`` none of the numbers
    a particle stage carries for Snapmap+'s simulated motion (:func:`motion_nodes`)."""
    from mounts.sdk.core.decl.decltext import DeclSyntaxError, num, parse, walk

    try:
        root = parse(text)
    except DeclSyntaxError:
        return
    skip = motion_nodes(root) if skip_motion else set()
    for path, node in walk(root):
        if not node.is_block and id(node) not in skip:
            v = num(node.value)
            if v is not None and math.isfinite(v):
                yield ".".join(path), v


def decl_defaults(decl_type: str, text: str):
    """(folded key, reset value) for every :data:`ENGINE_DEFAULTS` key a stock decl's instance leaves out."""
    from mounts.sdk.core.decl.decltext import DeclSyntaxError, parse

    if not any(t == decl_type.lower() for t, _k in ENGINE_DEFAULTS):
        return
    try:
        root = parse(text)
    except DeclSyntaxError:
        return
    yield from omitted_defaults(decl_type, root)


def af_numbers(text: str):
    """(path, value) of an articulated figure: settings values (``settings.<key>``, a list value's members as
    ``<key>[]``), each body's box sides (``body.box`` longest side, ``body.box_side`` every side), and every number
    of a constraint (``<kind>.<key>``); then the derived ``<body mass>`` (one per box body with a density) and
    ``<figure mass>`` (their sum, when every body is a box with a density)."""
    stack: list[str] = []
    bodies: list[dict] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.endswith("{"):
            stack.append(line.split()[0] if line != "{" else "")
            if stack[-1] == "body":
                bodies.append({})
            continue
        if line == "}":
            if stack:
                stack.pop()
            continue
        parts = line.split(None, 1)
        key, rest = parts[0], parts[1] if len(parts) > 1 else ""
        top = next((s for s in stack if s), "")
        if top == "body" and key == "model":
            m = re.search(r"box\(\s*\(([^)]*)\)\s*,\s*\(([^)]*)\)\s*\)", rest)
            if m:
                lo = [float(x) for x in m.group(1).split(",")]
                hi = [float(x) for x in m.group(2).split(",")]
                sides = [abs(b - a) for a, b in zip(lo, hi)]
                yield "body.box", max(sides)
                for s in sides:
                    yield "body.box_side", s
                if bodies:
                    bodies[-1]["volume"] = sides[0] * sides[1] * sides[2]
            elif bodies:
                bodies[-1]["volume"] = None             # not a box: no volume read
            continue
        if top == "body" and key == "density" and bodies and _NUM.match(rest.strip()):
            bodies[-1]["density"] = float(rest.strip())
        vals = [v for v in re.split(r"[,\s]+", rest.strip()) if _NUM.match(v)]
        block = ".".join(s for s in stack if s)
        for v in vals:
            yield f"{block}.{key}" if block else key, float(v)
    masses = [b["volume"] * b["density"] for b in bodies if b.get("volume") and b.get("density") is not None]
    for m in masses:
        yield "<body mass>", m
    if bodies and len(masses) == len(bodies):
        yield "<figure mass>", sum(masses)


def _stock_rows(index, decl_type: str):
    seen = set()
    for row in index.rows:
        if row.type.lower() != decl_type.lower() or not row.path.endswith(".decl") or row.name.lower() in seen:
            continue
        seen.add(row.name.lower())
        data_file = index.base / f"{row.container}.{'patch' if row.selector else 'resources'}"
        try:
            with open(data_file, "rb") as h:
                h.seek(row.offset)
                raw = h.read(row.zsize)
            body = raw if row.zsize == row.size else zlib.decompressobj(-15).decompress(raw, row.size)
        except (OSError, zlib.error):
            continue
        yield row.name, body.decode("utf-8", "replace")


# ---------------------------------------------------------------- particle stages
def stages(text: str):
    """(stage key, material, stage node, totalParticles, first size) of each stage of a particle decl."""
    from mounts.sdk.core.decl.decltext import DeclSyntaxError, num, parse

    try:
        root = parse(text)
    except DeclSyntaxError:
        return
    st = root.find("edit", "stages")
    for it in (st.children if st is not None and st.is_block else []):
        if not it.is_block or not it.key.startswith("item"):
            continue
        sp = it.get("systemProperties")
        mat = sp.scalar("material") if sp is not None else None
        n = num(sp.scalar("totalParticles")) if sp is not None else None
        size = num(it.scalar("size", "size", "size[0]", "val0"))
        yield it.key, (mat or "").strip('"'), it, n, size


def motion_nodes(root) -> set[int]:
    """The nodes (by id) of a particle decl's tree that carry Snapmap+'s simulated motion: the keys of
    doomforge.doom2016.effects.particle_motion.CHANNEL on each stage that asks for it. Those are 2016's GPU-stage keys
    on a CPU stage, which 2016 never reads there; their stock values are a different quantity (an angle, a colour, a
    bounds expansion), so they are not judged against them."""
    from mounts.sdk.core.decl.decltext import walk
    from mounts.sdk.doom2016.effects import particle_motion

    st = root.find("edit", "stages")
    out: set[int] = set()
    for it in (st.children if st is not None and st.is_block else []):
        if not (it.is_block and it.key.startswith("item")):
            continue
        carried = particle_motion.channel_paths(it)
        if carried:
            out |= {id(n) for p, n in walk(it) if ".".join(p) in carried}
    return out


def _look_value(material_text: str, key: str, default: float) -> float:
    m = re.search(r"^\s*%s\s+([-\d.eE]+)" % key, material_text, re.M)
    return float(m.group(1)) if m else default


def is_look(material_text: str | None) -> bool:
    """Whether a material is a Graphics SDK particle look (``type particle``: doomforge.doom2016.graphics.looks)."""
    return bool(material_text) and re.match(r"\s*\{?\s*type\s+particle\b", material_text) is not None


def stage_metrics(stage, n, size, material_text: str | None,
                  particle_mult: float | None = None) -> tuple[float | None, float | None]:
    """(the stage's brightness, its light) on the program its material puts it on (module text); (None, None) for a
    stage without a gain (an explosion or a liquid on 2016's program, a material not read)."""
    from mounts.sdk.doom2016.effects import particle_brightness as PB

    gp0 = PB.generic_parm0(stage)
    if is_look(material_text):
        lighting = (re.search(r"^\s*lighting\s+(\w+)", material_text, re.M) or [None, "unlit"])[1]
        if lighting == "explosion":
            bright = _look_value(material_text, "glow", 1.0)
        else:
            bright = (1 + 200 * gp0) * _look_value(material_text, "glow" if lighting == "unlit" else "litscale", 1.0)
    else:
        got = PB.gain(stage, material_text or "", PB.PARTICLE_MULT_DEFAULT if particle_mult is None else particle_mult)
        if got is None:
            return None, None
        bright = got[1]
    light = bright * n * size * size if n and size else None
    return bright, light


# ---------------------------------------------------------------- the population
class Population:
    def __init__(self, data: dict):
        self.data = data

    @classmethod
    def build(cls, doom_root: Path, types: Iterable[str] = TYPES) -> "Population":
        from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

        index = StockIndex(Path(doom_root))
        values: dict[str, dict[str, list[float]]] = {}
        materials = {name.lower(): text for name, text in _stock_rows(index, "material")}
        from mounts.sdk.doom2016.effects import particle_brightness as PB
        from mounts.sdk.doom2016.snapmap.stock import StockText

        pm = PB.particle_mult(StockText(index))
        for t in types:
            pop = values.setdefault(t.lower(), {})
            for _name, text in _stock_rows(index, t):
                for path, v in decl_numbers(text):
                    pop.setdefault(fold(path), []).append(engine_value(t, path, v))
                for path, v in decl_defaults(t, text):
                    pop.setdefault(path, []).append(v)
                if t.lower() == "particle":
                    for _k, mat, node, n, size in stages(text):
                        b, light = stage_metrics(node, n, size, materials.get(mat.lower()), pm)
                        if b is not None:
                            pop.setdefault("<stage brightness>", []).append(b)
                        if light is not None:
                            pop.setdefault("<stage light>", []).append(light)
        af = values.setdefault(AF.lower(), {})
        for _name, text in _stock_rows(index, AF):
            for path, v in af_numbers(text):
                af.setdefault(fold(path), []).append(v)
        out = {t: {p: _summary(vs) for p, vs in pop.items()} for t, pop in values.items()}
        return cls({"schema": SCHEMA, "doom_root": str(doom_root), "types": out})

    @classmethod
    def load_or_build(cls, doom_root: Path, cache: Path | None) -> "Population":
        from mounts.sdk.core import cachefs

        data = cachefs.read_json(cache) if cache else None
        if data and data.get("schema") == SCHEMA:
            return cls(data)
        pop = cls.build(doom_root)
        if cache:
            cachefs.atomic_write_text(cache, json.dumps(pop.data))     # shared by every gate at once (R-RF1)
        return pop

    def stats(self, decl_type: str, path: str) -> dict | None:
        return self.data["types"].get(decl_type.lower(), {}).get(fold(path))


def _summary(vs: list[float]) -> dict:
    vs = sorted(vs)
    n = len(vs)
    q = vs if n <= SAMPLE else [vs[round(i * (n - 1) / (SAMPLE - 1))] for i in range(SAMPLE)]
    pos = [v for v in vs if v > 0]
    logs = [math.log10(v) for v in pos] if len(pos) == n and n else []
    med_log = statistics.median(logs) if logs else None
    mad = statistics.median([abs(x - med_log) for x in logs]) * 1.4826 if logs else None
    return {"n": n, "min": vs[0], "max": vs[-1], "median": statistics.median(vs), "q": q,
            "positive": len(pos) == n, "median_log": med_log, "mad_log": mad}


def quantile(st: dict, v: float) -> float:
    q = st["q"]
    return bisect.bisect_left(q, v) / max(1, len(q) - 1)


def judge(st: dict, v: float) -> dict | None:
    """The finding for one value against its path's stock statistics, or None when it lies within them."""
    if st is None or st["n"] < MIN_N:
        return None
    lo, hi = st["min"], st["max"]
    if lo <= v <= hi:
        q = quantile(st, v)
        if lo < hi and (q > 1 - RARE_Q or (q < RARE_Q and v < st["median"])) and v != st["median"]:
            return {"how": f"inside the stock range but rarer than {100 * (1 - RARE_Q):g} % of it (quantile {q:.4f})",
                    "ratio": None, "far": False, "rare": True, "z": None,
                    "stock": {"n": st["n"], "min": lo, "median": st["median"], "max": hi}}
        return None
    if st["positive"] and v > 0:
        ratio = v / hi if v > hi else lo / v
        if ratio < RANGE_FACTOR:
            return None
        z = abs(math.log10(v) - st["median_log"]) / st["mad_log"] if st["mad_log"] else math.inf
        how = f"{ratio:.3g} x {'above the largest' if v > hi else 'below the smallest'} stock value"
    else:
        span = max(hi - lo, 1e-9)
        over = (v - hi) if v > hi else (lo - v)
        if over < SIGNED_MARGIN * span:
            return None
        z = over / span
        ratio = None
        how = f"{over:.4g} {'above' if v > hi else 'below'} the stock range ({over / span:.2g} of its span)"
    return {"how": how, "ratio": ratio, "far": z >= FAR_Z, "rare": False, "z": None if math.isinf(z) else round(z, 1),
            "stock": {"n": st["n"], "min": lo, "median": st["median"], "max": hi}}


# ---------------------------------------------------------------- the check
def check(decls: Mapping[tuple[str, str], str], population: Population, *,
          material_of=None) -> list[dict]:
    """Every outlier of a mod's decls (``(type folder, name) -> text``). ``material_of(name)``: a material's text in
    the mod, for the particle stages' brightness (None when the mod does not carry it)."""
    rows = []
    for (t, name), text in sorted(decls.items()):
        tl = t.lower()
        if tl == AF.lower():
            for path, v in af_numbers(text):
                rows += _row(population, AF, name, path, v)
            continue
        if not any(tl == x.lower() for x in TYPES):
            continue
        for path, v in decl_numbers(text, skip_motion=tl == "particle"):
            rows += _row(population, t, name, path, v)
        if tl == "particle":
            for key, mat, node, n, size in stages(text):
                b, light = stage_metrics(node, n, size, material_of(mat) if material_of else None)
                if b is not None:
                    rows += _row(population, "particle", name, f"<stage brightness> {key}", b,
                                 stat_path="<stage brightness>")
                if light is not None:
                    rows += _row(population, "particle", name, f"<stage light> {key}", light, stat_path="<stage light>")
    return rows


def _row(population: Population, t: str, name: str, path: str, v: float, stat_path: str | None = None) -> list[dict]:
    how = ENGINE_READS.get((t.lower(), fold(stat_path or path)))
    if how is not None and how[0] == "seed":
        if v == int(v) and how[1] <= v <= how[2]:
            return []
        return [{"type": t, "decl": name, "path": path, "value": v, "ratio": None, "far": True, "rare": False,
                 "z": None, "how": f"not a seed the engine reads (an integer {how[1]:g} .. {how[2]:g})",
                 "stock": {"n": 0, "min": how[1], "median": how[1], "max": how[2]}}]
    st = population.stats(t, stat_path or path)
    j = judge(st, engine_value(t, stat_path or path, v))
    if j is None:
        return []
    return [{"type": t, "decl": name, "path": path, "value": v, **j}]


def text(rows: list[dict], limit: int = 60) -> str:
    """Grouped by (type, path): one line per group with its worst value, the decls it is in, and the stock numbers."""
    out_rows = [r for r in rows if not r.get("rare")]
    rare = [r for r in rows if r.get("rare")]
    groups: dict[tuple, list] = {}
    for r in out_rows:
        groups.setdefault((r["type"], _group_path(r["path"])), []).append(r)
    order = sorted(groups.items(), key=lambda kv: (not any(r["far"] for r in kv[1]),
                                                   -max((r["ratio"] or 0) for r in kv[1]), kv[0]))
    out = [f"stock check: {len(out_rows)} value(s) outside the stock population in {len(groups)} key(s) "
           f"({sum(1 for r in out_rows if r['far'])} far); {len(rare)} rare"]
    for (t, path), rs in order[:limit]:
        worst = max(rs, key=lambda r: r["ratio"] or 0)
        s = worst["stock"]
        decls = sorted({r["decl"] for r in rs})
        out.append(f"  {'FAR    ' if any(r['far'] for r in rs) else 'OUTSIDE'} {t} {path}: {len(rs)} value(s) in "
                   f"{len(decls)} decl(s), e.g. {worst['decl']} = {worst['value']:.6g}: {worst['how']} "
                   f"(stock n {s['n']}, min {s['min']:.4g}, median {s['median']:.4g}, max {s['max']:.4g})")
    return "\n".join(out)


def _group_path(path: str) -> str:
    return path.split(" ", 1)[0] if path.startswith("<") else path


__all__ = ["CACHE_NAME", "Population", "check", "judge", "text", "TYPES", "AF", "MIN_N", "RANGE_FACTOR", "FAR_Z",
           "ENGINE_DEFAULTS", "ENGINE_READS", "af_numbers", "decl_defaults", "decl_numbers", "engine_value",
           "omitted_defaults", "stages", "is_look", "motion_nodes", "stage_metrics"]
