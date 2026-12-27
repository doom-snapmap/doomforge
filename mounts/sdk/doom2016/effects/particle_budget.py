"""DOOM 2016's vertex budget for a CPU particle stage, and the split that keeps a stage's whole count.

DOOM 2016 draws a CPU particle stage into at most 32 KiB of vertices, 48 bytes each: 682 vertices (0x2AA). A stage
whose totalParticles times its vertices per particle is over that is cut at load to 0x8000 / (vertices x 48)
particles, with a console warning "Particle %s exceeds max vert count, reducing number of particles", and the
per-frame job has the same budget (stage finalize 0x1417CCE30, refill 0x1415E7770, per-particle loop 0x1419B1400;
VK 13954591, read). A particle is 4 vertices, (numTrails + 1) x 4 for POR_TRAIL (0x1415E7460, read): 170 quads,
or 42 particles of a three-trail stage. Each stage has a budget of its own and no model or decl caps the sum (read).

So a stage that asks for more is written as several stages that share its count, each within the budget. A
particle's random stream is seeded by its stage's systemProperties.diversity, the entity's Diversity and its index
only (0x1419B1400, read): copies with one diversity would draw the same particles on top of each other, so each copy
takes its own. The copies go after the decl's other stages (an index a stage held keeps it) and carry the stage's
name with ``~<its index>`` so a reader can sum them back (``split_of``).

A copy is a stage of its own, so it would take a slot of 2016's world-wide list of 1,024 sorted particle stages, but
only for a particle that list sorts (a breakable's, a smoke-system fx event's; ``doomforge.doom2016.checks.
sorted_stages``): every other particle is drawn by a model of its own and never sorted. R-PS1 counted the split on
both ported demons: one copy of a sorted stage in each (the rest, the 69-stage decl's among them, are never sorted).
"""

from __future__ import annotations

import re

from mounts.sdk.core.decl.decltext import Node

STAGE_BYTES = 0x8000
VERTEX_BYTES = 0x30
MAX_STAGE_VERTS = STAGE_BYTES // VERTEX_BYTES          # 682
DIVERSITY_STEP = 1031                                   # each copy's seed apart (diversity is taken mod 32768)
SPLIT_RE = re.compile(r"~(\d+)$")


def _num(v) -> float | None:
    try:
        return float(str(v).strip('"'))
    except (TypeError, ValueError):
        return None


def verts_per_particle(stage: Node) -> int | None:
    """4 for a quad, (numTrails + 1) x 4 for a trail; None for a stage with a static model (its own vertex count)."""
    sp = stage.get("systemProperties")
    if sp is not None and any(sp.get(k) is not None for k in ("staticData", "staticModel", "model")):
        return None
    o = stage.get("orientation")
    if o is not None and (o.scalar("type") or "").strip('"') == "POR_TRAIL":
        n = _num(o.scalar("numTrails"))
        return (int(n or 0) + 1) * 4
    return 4


def budget(stage: Node) -> int | None:
    """The most particles DOOM 2016 draws for this stage, or None when it cannot say (a static model)."""
    v = verts_per_particle(stage)
    return None if v is None else STAGE_BYTES // (v * VERTEX_BYTES)


#: DOOM 2016's ordinary CPU particle vertex pool, shared by every CPU particle stage drawn in a frame: 65,532 vertices,
#: bound by its 16-bit quad index buffer (16,383 quads), cannot be raised (allocator VK 0x141764D60, refusal 0x141764D8B,
#: counters world +0x1284 / +0x1280; R-GK5 6, read and watched: a gib peaked it at 62,164)
POOL_VERTS = 65532
#: The most of the pool one particle decl may ask for. A frame holds many effects at once (a rocket gib: the demon's
#: pieces, their trails, the player's explosions), so one decl is held to an eighth: eight such effects at their peak
#: fill the pool, never one alone (R-LK1; the share is the platform's choice, every decl of every mod the same)
POOL_SHARE = POOL_VERTS // 8


def _cpu_stages(stages: Node) -> list[Node]:
    return [c for c in stages.children if c.is_block and c.key.startswith("item[")
            and c.get("systemProperties") is not None and (c.scalar("gpuStage") or "").strip('"') != "true"
            and (c.get("systemProperties").scalar("isLight") or "").strip('"') != "true"]


def demand(stages: Node) -> int:
    """The CPU vertices a decl's stages ask of the ordinary pool at their fullest: each stage's particles times its
    vertices a particle, at most its own budget (682); a stage with a static model counts nothing here."""
    out = 0
    for st in _cpu_stages(stages):
        v = verts_per_particle(st)
        n = _num(st.get("systemProperties").scalar("totalParticles"))
        if v is None or n is None:
            continue
        out += min(int(n) * v, MAX_STAGE_VERTS)
    return out


def cap_to_pool_share(stages: Node, share: int = POOL_SHARE) -> tuple[int, int] | None:
    """Hold a decl to ``share`` vertices of the pool, in place: every CPU stage's count scaled by one factor (at least
    one particle each), so the effect keeps its shape with fewer particles instead of some stage silently failing to
    draw when the pool is full. Returns (demand before, after) when it scaled, else None."""
    before = demand(stages)
    if before <= share:
        return None
    k = share / before
    for st in _cpu_stages(stages):
        tp = st.get("systemProperties").get("totalParticles")
        n = _num(tp.value) if tp is not None else None
        if n is None or verts_per_particle(st) is None:
            continue
        tp.value = str(max(1, int(n * k)))
    return before, demand(stages)


def split_of(stage_name: str | None) -> int | None:
    """The index of the stage a copy was split from, or None."""
    m = SPLIT_RE.search(stage_name or "")
    return int(m.group(1)) if m else None


def split_over_budget(stages: Node) -> list[tuple[int, int, int]]:
    """Split every stage of a 2016 decl's edit.stages over its budget, in place. Returns (stage index, its count,
    the copies made) per stage split."""
    items = [c for c in stages.children if c.is_block and c.key.startswith("item[")]
    done = []
    added: list[Node] = []
    for st in items:
        idx = int(st.key[5:-1])
        sp = st.get("systemProperties")
        if sp is None or (sp.scalar("isLight") or "").strip('"') == "true":
            continue
        total = _num(sp.scalar("totalParticles"))
        cap = budget(st)
        if total is None or cap is None or total * (verts_per_particle(st) or 4) <= MAX_STAGE_VERTS:
            continue
        total = int(total)
        parts = -(-total // cap)
        shares = [total // parts + (1 if k < total % parts else 0) for k in range(parts)]
        base = int(_num(sp.scalar("diversity")) or 0)
        name = (st.scalar("stageName") or '""').strip('"') or "stage"
        sp.get("totalParticles").value = str(shares[0])
        for k in range(1, parts):
            cp = st.copy()
            cp.get("systemProperties").get("totalParticles").value = str(shares[k])
            csp = cp.get("systemProperties")
            div = csp.get("diversity")
            value = str((base + k * DIVERSITY_STEP) & 0x7FFF)
            if div is None:
                csp.children.append(Node("diversity", value))
            else:
                div.value = value
            nm = cp.get("stageName")
            label = '"%s~%d"' % (name, idx)
            if nm is None:
                cp.children.insert(0, Node("stageName", label))
            else:
                nm.value = label
            added.append(cp)
        done.append((idx, total, parts - 1))
    if added:
        n = len(items)
        for k, cp in enumerate(added):
            cp.key = "item[%d]" % (n + k)
            stages.children.append(cp)
        num = stages.get("num")
        if num is not None:
            num.value = str(n + len(added))
    return done
