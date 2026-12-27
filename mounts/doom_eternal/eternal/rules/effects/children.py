"""DOOM Eternal's child stages (``spawnChildren1NEW`` .. ``4NEW``) as Snapmap+'s parents and children.

Eternal (25216728, read): a NEW stage's ``spawnChildrenNNEW`` block names a child stage of the same particle and a
condition. The builder FUN_14192c2a0 emits, for PSPAWN_CONDITION_IN_TIMESPAN, the simulate command
SPAWN_IN_TIMESPAN 3 {delay, duration, rate} then SPAWN 6 {the child's slot, ...}; the simulate program counts, for a
parent particle of age t' = age - delay inside [0, duration], floor(t'' x rate) - floor(t' x rate) children a step
(a rate per second over the window) and SPAWN writes them at the parent's place (work/FXD/ghidra/eternal-children.txt;
what SPAWN gives of the parent's velocity is not read). The child stage has no spawn rate of its own: its
``maxGpuSpawnedParticles`` is the pool its children live in. Checked on one demon's closure: 20 uses in 15 particles,
all IN_TIMESPAN, every parent a burst (INSTANT or AMOUNT).

DOOM 2016 (13954591, read): a CPU stage's particle i is born i x (spawnBunching x bunchTime) / count after its cycle
starts, plus the stage's timeOffset (the per-stage job 0x1419B1400); a decl's stages are one array. So a child stage
can be timed to its parent's window and each of its particles paired with a parent: Snapmap+ draws child k where
parent k mod the parent's count was at the child's birth (``doom2016/effects/particle_motion.py``, ``family``).

The rule: the child stage spawns the parent's count x rate x duration particles over [delay, delay + duration] of
the parents' life, no more than its pool holds alive (pool x duration / the child's life). A 2016 stage spreads its
births over at most one life (spawnBunching <= 1), so a window longer than the child's life is written as several
copies of the child, each over its own part of the window (named ``<stage>~<index>`` as the budget split names its
copies). Without the product's capability a child stage draws its particles at the emitter, as before, at the
counts and times of Eternal's.
"""

from __future__ import annotations

import math
import re

from mounts.sdk.core.decl.decltext import Node, num, unquote
from mounts.sdk.doom2016.decls.build import kv
from mounts.sdk.doom2016.effects import particle_motion as PM
from mounts.sdk.doom2016.effects.particle_budget import DIVERSITY_STEP

_FIRST_SPLIT = re.compile(r"~(\d+)")
IN_TIMESPAN = "PSPAWN_CONDITION_IN_TIMESPAN"


def _base(node: Node | None, key: str, default: float) -> float:
    s = node.get(key) if node is not None else None
    if s is None:
        return default
    if not s.is_block:
        v = num(s.value)
        return default if v is None else v
    v = num(s.scalar("baseValue")) if s.scalar("baseValue") is not None else None
    return default if v is None else v


def links(stages: Node, instances: Node | None = None) -> tuple[list[dict], list[str]]:
    """Every parent-to-child link of an Eternal particle's stages, and what is not carried. A child is named by the
    particle's instance table (``edit.instances``: name, PARTICLE_STAGE_EMBEDDED, stageIndex; how the particles of
    one demon's closure name them) or by a stage's own stageName."""
    items = [c for c in stages.children if c.is_block and c.key.startswith("item[")]
    by_name = {unquote(c.scalar("stageName") or ""): int(c.key[5:-1]) for c in items if c.scalar("stageName")}
    for inst in (instances.children if instances is not None else []):
        if inst.is_block and unquote(inst.scalar("type") or "") == "PARTICLE_STAGE_EMBEDDED" and inst.scalar("name"):
            idx = num(inst.scalar("stageIndex") or "")
            if idx is not None:
                by_name[unquote(inst.scalar("name"))] = int(idx)
    out, lost = [], []
    for st in items:
        idx = int(st.key[5:-1])
        for slot in range(1, 5):
            b = st.get("spawnChildren%dNEW" % slot)
            if b is None:
                continue
            cond = unquote(b.scalar("condition") or "")
            child = unquote(b.scalar("stage") or "")
            if child not in by_name:
                lost.append("item[%d] spawnChildren%dNEW: its child stage %r is not in the particle" % (idx, slot, child))
                continue
            if cond != IN_TIMESPAN:
                lost.append("item[%d] spawnChildren%dNEW: condition %s (children are carried for IN_TIMESPAN)" % (idx, slot, cond))
                continue
            if by_name[child] not in [int(c.key[5:-1]) for c in items]:
                lost.append("item[%d] spawnChildren%dNEW: its child stage %r has no stage" % (idx, slot, child))
                continue
            csp = items[[int(c.key[5:-1]) for c in items].index(by_name[child])].get("systemPropertiesNEW")
            pool = num(csp.scalar("maxGpuSpawnedParticles")) if csp is not None and csp.scalar("maxGpuSpawnedParticles") else None
            out.append({"parent": idx, "child": by_name[child], "delay": _base(b, "delay", 0.0),
                        "duration": _base(b, "duration", 1.0), "rate": _base(b, "rate", 0.0), "pool": pool})
    return out, lost


def _item(stages: Node, idx: int) -> Node | None:
    return stages.get("item[%d]" % idx)


def _set(sp: Node, key: str, value: str) -> None:
    n = sp.get(key)
    if n is None:
        sp.children.append(kv(key, value))
    else:
        n.value = value


def apply(stages: Node, found: list[dict]) -> list[str]:
    """Time each child stage of a 2016 particle's (rebuilt) stages to its parent's window and mark both; returns one
    sentence per link for the emit report. Copies of a child go after the decl's other stages."""
    said = []
    items = [c for c in stages.children if c.is_block and c.key.startswith("item[")]
    n = len(items)
    for ln in found:
        parent, child = _item(stages, ln["parent"]), _item(stages, ln["child"])
        if parent is None or child is None or ln["rate"] <= 0 or ln["duration"] <= 0:
            continue
        psp, csp = parent.get("systemProperties"), child.get("systemProperties")
        if psp is None or csp is None:
            continue
        n_parent = int(num(psp.scalar("totalParticles")) or 0)
        life = num(csp.scalar("particleLife", "val1")) or num(csp.scalar("particleLife", "val0")) or 0.0
        total = n_parent * ln["rate"] * ln["duration"]
        if ln["pool"] and life > 0:
            total = min(total, ln["pool"] * ln["duration"] / life)
        total = max(1, int(round(total)))
        copies = max(1, math.ceil(ln["duration"] / life - 1e-6)) if life > 0 else 1
        width = ln["duration"] / copies
        name = unquote(child.scalar("stageName") or "") or "stage"
        diversity = int(num(csp.scalar("diversity")) or 0)
        for j in range(copies):
            st = child if j == 0 else child.copy()
            sp = st.get("systemProperties")
            _set(sp, "totalParticles", str(max(1, int(round(total / copies)))))
            _set(sp, "spawnBunching", PM._g(min(1.0, width / life) if life > 0 else 0.0))
            _set(sp, "timeOffset", PM._g(ln["delay"] + j * width))
            if psp.scalar("cycles") is not None:
                _set(sp, "cycles", psp.scalar("cycles"))
            if j:
                _set(sp, "diversity", str((diversity + j * DIVERSITY_STEP) & 0x7FFF))
                nm = st.get("stageName")
                label = '"%s~%d"' % (name, ln["child"])
                if nm is None:
                    st.children.insert(0, Node("stageName", label))
                else:
                    nm.value = label
                st.key = "item[%d]" % n
                n += 1
                stages.children.append(st)
            PM.mark_family(st, 1000.0 + ln["parent"] - ln["child"])      # relative to the original; relink() places it
        PM.mark_family(parent, -1.0)
        said.append("item[%d] -> item[%d]: %d children over %s s after %s s (%d parents x %s a second%s), %s" % (
            ln["parent"], ln["child"], total, PM._g(ln["duration"]), PM._g(ln["delay"]), n_parent, PM._g(ln["rate"]),
            ", held to the pool of %d alive" % ln["pool"] if ln["pool"] else "",
            "%d windows" % copies if copies > 1 else "one window"))
    if n != len(items):
        num_node = stages.get("num")
        if num_node is not None:
            num_node.value = str(n)
    return said


def relink(stages: Node) -> None:
    """After every copy of a stage is made (children's windows, the vertex budget's split): each child copy's link
    from its own index. A copy is named ``<stage>~<original index>``; its link was written for the original."""
    for st in [c for c in stages.children if c.is_block and c.key.startswith("item[")]:
        m = PM.read(st)
        if m is None or m.family < 900:
            continue
        own = int(st.key[5:-1])
        hit = _FIRST_SPLIT.search(unquote(st.scalar("stageName") or ""))
        original = int(hit.group(1)) if hit else own
        if original == own:
            continue
        parent = original + int(round(m.family - 1000))
        m.family = 1000.0 + parent - own
        PM.write(st, m)
