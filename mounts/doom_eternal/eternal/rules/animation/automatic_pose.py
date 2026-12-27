"""Apply a looping constant pose to the full clips of its authored web nodes.

2016 blends the resulting poses with its normal web transitions. The separate
source layer's fade-in and fade-out clocks cannot be represented this way.
"""
from __future__ import annotations

import math
import struct

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.anim_tracks import rebuild, retarget, sample
from mounts.sdk.doom2016.anim.decltree import parse_text, unq
from mounts.sdk.doom2016.model.rig2016 import qmul


def _constant(clip):
    data = AnimBlob(parse_container(clip)["blob"], ">")
    if not data.h["flags"] & 1 or any(data.maps["anim" + c] for c in "RTS") or data.h["jointWeightsOffset"]:
        raise ValueError("expected an unweighted constant additive pose")
    for i in range(len(data.maps["constS"])):
        scale = struct.unpack_from(">3f", data.b, data.h["constSOffset"] + 12 * i)
        if any(abs(c - 1) > 1e-5 for c in scale):
            raise ValueError("automatic pose includes scaling")
    return sample(clip)[0]


def _apply(clip, pose):
    # FUN_141735E40 as in legrig: delta * base for local rotations,
    # base + delta for local translations. Preserve scales and user channels.
    data = AnimBlob(parse_container(clip)["blob"], ">")
    frames = sample(clip)
    dr, dt = pose
    r0, t0 = frames[0]
    if data.h["flags"] & 1 or dr.keys() - r0.keys() or dt.keys() - t0.keys():
        raise ValueError("automatic pose requires a full clip with the affected channels")
    rotations = {j: [qmul(dr[j], r[j]) if j in dr else r[j] for r, _ in frames] for j in r0}
    translations = {j: [tuple(a + b for a, b in zip(t[j], dt[j])) if j in dt else t[j] for _, t in frames] for j in t0}
    stripped = retarget(clip, {j: j for m in data.maps.values() for j in m}, channels="SU")
    out = rebuild(stripped, rotations, translations)
    for i, (r, t) in enumerate(sample(out)):
        for j in rotations:
            q = rotations[j][i]
            if min(math.dist(q, r[j]), math.dist(q, [-c for c in r[j]])) > 1e-4:
                raise ValueError(f"automatic pose rotation mismatch at frame {i} joint {j}")
        for j in translations:
            if math.dist(t[j], translations[j][i]) > 1e-4:
                raise ValueError(f"automatic pose translation mismatch at frame {i} joint {j}")
    return out


def _items(node):
    return (i for i in node.children if i.key.startswith("item["))


def bake(src, table, carried):
    spec = table.need("automatic_pose")
    behavior = src.tree("aibehavior", spec["behavior"]).get("edit")
    aliases = {unq(a.value("name")): unq(a.value("anim"))
               for a in parse_text(src.text("md6def", table.need("primary_md6def"))).find("aliases").all("alias")
               if a.value("anim")}
    key = spec["key"]
    info, = [i for i in _items(behavior.get("additiveAnimInfos")) if unquote(i.scalar("key")) == key]
    if info.scalar("loopForever") != "true" or unquote(info.scalar("wrapMode")) != "WRAP_REPEAT":
        raise ValueError(f"{key} is not a repeating pose")
    clip = aliases[unquote(info.scalar("anim"))]
    pose = _constant(carried(clip).body)
    paths = {unquote(n.scalar("webPath")) for i in _items(behavior.find("animation", "automaticAdditiveAnimations"))
             if unquote(i.scalar("additiveAnimKey")) == key for n in _items(i.get("nodes"))}
    web = table.need("animweb")
    selected, other, matched = set(), set(), set()
    for sub in parse_text(src.text("animweb", web)).find("subWebs").all("subWeb"):
        for node in sub.all("node"):
            path = f"{web}/{sub.name}/{node.name}"
            targets = other
            if path in paths:
                if "AW_CF_AUTO_ADDITIVE_ANIMS" not in node.find("props").value("customFlags", "").split():
                    raise ValueError(f"{path} does not activate automatic poses")
                matched.add(path)
                targets = selected
            trees = node.find("blendTrees")
            for tree in trees.all("tree") if trees else ():
                anims = tree.find("anims")
                if anims:
                    targets.update(unq(a.value("name")) for a in anims.all("alias") if a.value("name"))
    if matched != paths or not selected or selected & other:
        raise ValueError(f"automatic pose {key} requires dedicated clips and complete node coverage")
    for name in sorted(selected):
        asset = carried(name)
        asset.body = _apply(asset.body, pose)
    return {"pose": clip, "nodes": sorted(paths), "clips": sorted(selected)}
