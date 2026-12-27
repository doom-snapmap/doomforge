"""The part of Eternal's player body a kill animates that DOOM 2016's player lacks (the arm blade), as an animated
attachment of the mod on the host player's body: which surfaces, which joints, where it attaches, and when it shows.

Read (R-GK3, work/GK/gk3/blade-and-berserk.md): Eternal's player body mesh (the md6Def's ``init.mesh`` of the body
the player wears, doomforge.eternal.rules.sync.body) has one surface whose every weighted vertex is skinned to joints
2016's player skeleton (the game's skeleton of the same name) does not have; those joints hang, through one parent
chain, under a joint 2016's skeleton does have (the forearm roll joint). The kill clips key those joints; the blade is
out when they leave their bind pose, and Eternal's ``extend`` and ``slice_impact`` sounds sit at the edges of each such
window (checked on one demon's three kills: 4/10, 68/86; 2/9, 76/97; 31/44..150).

The rules, each keyed on that data and no name:

* **the helper's surfaces** (:func:`helper_surfaces`): the body mesh's surfaces skinned only to joints the host's
  skeleton lacks;
* **the helper's joints and its attach joint** (:func:`helper_chain`): those joints and their ancestors up to the
  first joint the host has, which is where the attachment is attached (DOOM 2016's ``ae_animatedAttachment_*`` events
  are handled by ``idAlignedEntity``, the class of the player's body, and attach an md6Def at a named joint of it on
  demand: VK 0x140757350 / 0x140757580, read; stock 2016 uses them on the player's own tp_body clips);
* **when it shows** (:func:`windows`): the frames where the travel joints' (:func:`travel_joints`: the helper joints
  below the mount) largest displacement from their bind pose
  exceeds ``fraction`` of the largest displacement over every kill clip of the body (the blade's full travel), so a
  clip that only nudges the joints (a berserk kill: 1.6 units against 55) shows nothing;
* **the rows** (:func:`attachment_rows`): per window, ``Attach``, ``Show`` and ``PlayAnim`` of the window's clip at the
  window's first frame, ``Hide`` and ``Detach`` one frame past its last, as rows of the player's clip (carried by the
  product's clip events, doomforge.eternal.rules.sync.web.carrier), so they play at the player clip's own rate.

Grade: read (the data, the handlers' entry); inferred (that the attachment's own clip advances at the host's rate; the
positions are pinned to the host joint either way). Not built here: the attachment's skeleton, mesh, clips and
md6Def (the closure does not yet follow the body mesh), the roll correction between Eternal's roll joint and 2016's
(2016 copies its arm rig's hinge onto the roll joints), and the wiring into the emit.
"""

from __future__ import annotations

import math
from typing import Iterable, Mapping, Sequence


def vertex_weights(tangent_w: int, normal_w: int) -> tuple[float, float, float, float]:
    """The four blend weights of a packed vertex (src/md6_codec: w1 = (t & 0x7f) / 254, w2 = high nibble / 45,
    w3 = low nibble / 60, w0 the rest)."""
    w1 = (tangent_w & 0x7F) / 254.0
    w2 = (normal_w >> 4) / 45.0
    w3 = (normal_w & 0xF) / 60.0
    return (1.0 - w1 - w2 - w3, w1, w2, w3)


def surface_joints(meshes: Iterable[Mapping], joint_names: Sequence[str], eps: float = 1e-4) -> dict[str, set[str]]:
    """{surface: joints with weight} from decoded meshes (doomforge.eternal.rules.model.mesh vertex tuples)."""
    out: dict[str, set[str]] = {}
    for m in meshes:
        used = out.setdefault(m["name"], set())
        for vert in m["verts"]:
            idx, tw, nw = vert[5], vert[4], vert[6]
            for j, w in zip(idx, vertex_weights(tw, nw)):
                if w > eps:
                    used.add(joint_names[j])
    return out


def _has(host: Iterable[str]) -> set[str]:
    return {n.lower() for n in host}


def helper_surfaces(used: Mapping[str, set[str]], host_joints: Iterable[str]) -> list[str]:
    """The surfaces whose every weighted joint the host's skeleton lacks (names compared without case)."""
    host = _has(host_joints)
    return [s for s, joints in used.items() if joints and not any(j.lower() in host for j in joints)]


def helper_chain(joints: Iterable[str], parent_of: Mapping[str, str | None], host_joints: Iterable[str]
                 ) -> tuple[str | None, list[str]]:
    """(attach joint, helper joints): ``joints`` and their ancestors the host lacks, parent first; the attach joint
    is the first ancestor the host has (None when the chain reaches the root without one, or the chains part)."""
    host = _has(host_joints)
    chain: list[str] = []
    attach: set[str] = set()
    for j in joints:
        path = []
        n = j
        while n is not None and n.lower() not in host:
            path.append(n)
            n = parent_of.get(n)
        attach.add(n)
        for p in reversed(path):
            if p not in chain:
                chain.append(p)
    if len(attach) != 1 or None in attach:
        return None, chain
    return attach.pop(), chain


def travel_joints(chain: Sequence[str], parent_of: Mapping[str, str | None], attach: str | None) -> list[str]:
    """The helper joints below its mount (the joints whose parent is the attach joint): their travel is the blade
    coming out. The mount's own translation moves the whole part and is not counted (Eternal's crucible clips carry
    the mount about 100 units away while the blade joints stay at bind: read on one demon's two crucible clips)."""
    return [j for j in chain if parent_of.get(j) != attach]


def displacement(frames: Sequence[Mapping[int, Sequence[float]]], bind_t: Mapping[int, Sequence[float]]
                 ) -> list[float]:
    """Per frame, the largest distance of a helper joint's translation from its bind translation (``frames``: the
    clip's sampled translations by joint index, a joint without a track at its bind value)."""
    return [max((math.dist(f.get(j, t), t) for j, t in bind_t.items()), default=0.0) for f in frames]


def windows(per_clip: Mapping[str, Sequence[float]], fraction: float = 0.1) -> dict[str, list[tuple[int, int]]]:
    """{clip: [(first, last)]} frames where the displacement exceeds ``fraction`` of the largest over every clip."""
    full = max((max(s, default=0.0) for s in per_clip.values()), default=0.0)
    out: dict[str, list[tuple[int, int]]] = {}
    if full <= 0.0:
        return {c: [] for c in per_clip}
    limit = fraction * full
    for clip, series in per_clip.items():
        rows, start = [], None
        for f, x in enumerate(series):
            if x > limit and start is None:
                start = f
            elif x <= limit and start is not None:
                rows.append((start, f - 1))
                start = None
        if start is not None:
            rows.append((start, len(series) - 1))
        out[clip] = rows
    return out


def window_alias(clip_alias: str, index: int) -> str:
    """The attachment md6Def's alias for a window of a kill clip."""
    return f"{clip_alias}_blade{index}"


def attachment_rows(spans: Sequence[tuple[int, int]], md6def: str, joint: str, clip_alias: str,
                    frames: int) -> list[dict]:
    """The player clip's rows for the windows ``spans`` (Eternal frames; :func:`windows`), in the carrier's row form
    ({command, frame_eternal, args}); the hide lands one frame past a window, clamped to the clip."""
    rows = []
    for i, (s, e) in enumerate(spans):
        end = min(e + 1, max(frames - 1, 0))
        for cmd, at, extra in (("ae_animatedAttachment_Attach", s, []), ("ae_animatedAttachment_Show", s, []),
                               ("ae_animatedAttachment_PlayAnim", s, [f'string "{window_alias(clip_alias, i)}"',
                                                                      "int 0"]),
                               ("ae_animatedAttachment_Hide", end, []), ("ae_animatedAttachment_Detach", end, [])):
            rows.append({"command": cmd, "frame_eternal": float(at),
                         "args": [f'md6Def "{md6def}"', f'string "{joint}"'] + extra})
    return rows


# ------------------------------------------------------------------ the attachment's model (stage 2)
def _qmul(a, b):
    from mounts.sdk.doom2016.model import rig2016

    return rig2016.qmul(a, b)


def _inv(t, q):
    from mounts.doom_eternal.eternal.rules.animation.legrig import _conj, _rot

    c = _conj(q)
    r = _rot(c, t)
    return (-r[0], -r[1], -r[2]), c


def _compose(a_t, a_q, b_t, b_q):
    from mounts.doom_eternal.eternal.rules.animation.legrig import _norm, _rot

    r = _rot(a_q, b_t)
    return (a_t[0] + r[0], a_t[1] + r[1], a_t[2] + r[2]), _norm(_qmul(a_q, b_q))


def relative(host_t, host_q, src_t, src_q):
    """``inverse(host) * src``: the source joint's transform in the host joint's frame (both model space)."""
    it, iq = _inv(host_t, host_q)
    return _compose(it, iq, src_t, src_q)


def inverse_rows(t, q) -> tuple[float, ...]:
    """The 3x4 inverse base pose row a cooked 2016 skeleton stores for a joint at model (t, q): rows of R^T and
    -R^T t (checked against every joint of a converted skeleton, tests)."""
    x, y, z, w = q
    r = ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
         (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
         (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))
    rt = [[r[j][i] for j in range(3)] for i in range(3)]
    tt = [-sum(rt[i][k] * t[k] for k in range(3)) for i in range(3)]
    return tuple(v for i in range(3) for v in (rt[i][0], rt[i][1], rt[i][2], tt[i]))


def subset_skeleton(cooked: bytes, keep: Sequence[int]) -> bytes:
    """A cooked 2016 skeleton of the joints ``keep`` (indices of ``cooked``; ``keep[0]`` the anchor, every other's
    parent kept or the anchor before it): the anchor is the root at identity, the others keep their local base pose,
    so the new skeleton's model space is the anchor's frame; the inverse base pose is recomputed for that space,
    each joint keeps its weight-table bytes, and the parent table check word is the source's (a clip on it carries
    the same word)."""
    import struct

    from mounts.sdk.doom2016.model import skeleton_edit as SE
    from mounts.doom_eternal.eternal.rules.animation.legrig import model_pose

    s = SE._parse(cooked)
    table = SE.joint_table(cooked)
    bind = SE.bind_pose(cooked)
    parents = [p for _n, p in table]
    index = {j: i for i, j in enumerate(keep)}
    new_parent = [-1] + [index[parents[j]] for j in keep[1:]]
    if any(p < 0 or p >= i for i, p in enumerate(new_parent) if i):
        raise ValueError("a kept joint's parent is not kept before it")
    quat = [struct.pack(">4f", 0.0, 0.0, 0.0, 1.0)] + [s["quat"][j] for j in keep[1:]]
    trans = [struct.pack(">3f", 0.0, 0.0, 0.0)] + [s["trans"][j] for j in keep[1:]]
    lq = [(0.0, 0.0, 0.0, 1.0)] + [bind[j][0] for j in keep[1:]]
    lt = [(0.0, 0.0, 0.0)] + [bind[j][1] for j in keep[1:]]
    mt, mq = model_pose(new_parent, lq, lt)
    out = dict(s)
    out["nj"] = len(keep)
    out["quat"], out["trans"] = quat, trans
    out["scale"] = [s["scale"][j] for j in keep]
    out["parent"] = [struct.pack(">h", p) for p in new_parent]
    out["extra"] = None if s["extra"] is None else [b"\x00\x00"] * len(keep)
    out["handle"] = [s["handle"][j] for j in keep]
    out["weights"] = {o: bytearray(bytes(w[j] for j in keep)) for o, w in s["weights"].items()}
    out["inverse"] = [struct.pack(">12f", *inverse_rows(mt[i], mq[i])) for i in range(len(keep))]
    out["names"] = [s["names"][j] for j in keep]
    return SE._serialize(out)


def anchor_space_meshes(meshes: Iterable[Mapping], surfaces: Sequence[str], anchor_t, anchor_q,
                        index_of: Mapping[int, int]) -> list[dict]:
    """The decoded ``surfaces`` with every vertex moved into the anchor's frame (``anchor_t``, ``anchor_q``: its
    bind model transform) and its joint indices renumbered for the subset skeleton (``index_of``: source index ->
    subset index; an index of a zero-weight slot outside the subset goes to the anchor, 0)."""
    from mounts.doom_eternal.eternal.rules.animation.legrig import _conj, _rot, _sub

    c = _conj(anchor_q)
    out = []
    for m in meshes:
        if m["name"] not in surfaces:
            continue
        verts = []
        for (pos, uv, nrm, tan, tw, idx, nw) in m["verts"]:
            verts.append((_rot(c, _sub(pos, anchor_t)), uv, _rot(c, nrm), _rot(c, tan), tw,
                          bytes(index_of.get(j, 0) for j in idx), nw))
        out.append(dict(m, verts=verts))
    return out


def _model_frames(body: bytes, skeleton: bytes):
    """Per frame (model t, model q) of every joint of ``body`` played on ``skeleton``."""
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.sdk.doom2016.model import skeleton_edit as SE
    from mounts.doom_eternal.eternal.rules.animation.legrig import model_pose

    parents = [p for _n, p in SE.joint_table(skeleton)]
    bind = SE.bind_pose(skeleton)
    out = []
    for rr, tt in AT.sample(body):
        lq = [rr.get(j, bind[j][0]) for j in range(len(parents))]
        lt = [tt.get(j, bind[j][1]) for j in range(len(parents))]
        out.append((model_pose(parents, lq, lt), rr, tt))
    return out


def _path(parents: Sequence[int], a: int, b: int) -> list[int]:
    """The joints on the hierarchy path from ``a`` to ``b`` (both included), or [] when neither leads to the other."""
    def up(j):
        out = []
        while j >= 0:
            out.append(j)
            j = parents[j]
        return out
    ua, ub = up(a), up(b)
    if b in ua:
        return ua[:ua.index(b) + 1]
    if a in ub:
        return ub[:ub.index(a) + 1]
    return []


def host_anchor_poses(carried: bytes, host_skeleton: bytes, anchor: str) -> tuple[list, dict]:
    """Per frame (model t, model q) of ``anchor`` on the host player as DOOM 2016 poses it, from the carried clip
    (doomforge.eternal.rules.model.retarget.carry: the clip's own tracks plus the arm rig's). An anchor on the
    hierarchy path between an arm rig's middle and end joints takes the solved middle joint's rotation (2016 copies
    the hinge onto the forearm and its roll joints, retarget.py) at its own bind offset from it; any other joint is
    the clip's pose. Grade: inferred (the copy's arithmetic not read; the solve is rig2016's, read)."""
    from mounts.sdk.doom2016.model import rig2016
    from mounts.sdk.doom2016.model import skeleton_edit as SE
    from mounts.doom_eternal.eternal.rules.animation.legrig import _conj, _rot, _sub, model_pose
    from mounts.doom_eternal.eternal.rules.model.retarget import ARM_LIMBS

    table = SE.joint_table(host_skeleton)
    names = {n.lower(): i for i, (n, _p) in enumerate(table)}
    parents = [p for _n, p in table]
    a = names.get(anchor.lower())
    if a is None:
        raise ValueError(f"the host skeleton has no joint {anchor}")
    bind = SE.bind_pose(host_skeleton)
    mt0, mq0 = model_pose(parents, [q for q, _t in bind], [t for _q, t in bind])
    limb = None
    for side, (chain, rig) in ARM_LIMBS.items():
        idx = [names.get(n.lower()) for n in chain]
        rj = {k: names.get(v) for k, v in rig.items()}
        if None in idx or None in rj.values():
            continue
        on = _path(parents, idx[1], idx[2])
        if a in on and a != idx[2]:
            limb = (side, idx, rj)
            break
    frames = _model_frames(carried, host_skeleton)
    if limb is None:
        return [(mt[a], mq[a]) for (mt, mq), _r, _t in frames], {"rule": "the clip's pose"}
    side, (u, l, f), rj = limb
    parent = parents[rj["root"]]
    proto = rig2016.bake(mt0, mq0, parent, u, l, f)
    off = _rot(_conj(mq0[l]), _sub(mt0[a], mt0[l]))
    out = []
    for (mt, mq), rr, _tt in frames:
        pole = rr.get(rj["pole"], (0.0, 0.0, 0.0, 1.0))
        s = rig2016.evaluate(proto, mt[rj["root"]], mq[parent], mt[rj["target"]], mq[rj["target"]], pole[0], pole[3])
        out.append(_compose(s["leg_t"], s["leg_q"], off, (0.0, 0.0, 0.0, 1.0)))
    return out, {"rule": "the %s arm rig's solved middle joint" % side.lower(), "middle": table[l][0]}


def source_anchor_poses(clip: bytes, skeleton: bytes, anchor_index: int) -> list:
    """Per frame (model t, model q) of the anchor in Eternal's clip on Eternal's skeleton."""
    return [(mt[anchor_index], mq[anchor_index]) for (mt, mq), _r, _t in _model_frames(clip, skeleton)]


def resample(values: Sequence, rate: float, kind: str) -> list:
    """``values`` (one per source frame) as played on a clock ``rate`` times slower than the source's: output frame
    k holds the source at frame k / ``rate`` (interpolated: quaternions normalized-lerped on the short arc,
    translations lerped), the last value held past the end; as many frames as the source."""
    from mounts.doom_eternal.eternal.rules.animation.legrig import _norm

    n = len(values)
    out = []
    for k in range(n):
        x = min(k / rate, n - 1) if rate > 0 else k
        i = int(x)
        f = x - i
        a, b = values[i], values[min(i + 1, n - 1)]
        if kind == "q":
            if sum(p * q for p, q in zip(a, b)) < 0:
                b = tuple(-c for c in b)
            out.append(_norm(tuple(p + (q - p) * f for p, q in zip(a, b))))
        else:
            out.append(tuple(p + (q - p) * f for p, q in zip(a, b)))
    return out


def attachment_clip(clip: bytes, skeleton: bytes, keep: Sequence[int], correction: Sequence, skeleton_name: bytes,
                    check: int, rate: float = 1.0) -> bytes:
    """The attachment's clip: Eternal's clip (``clip``, the transcoder's 2016 form on Eternal's ``skeleton``) with
    every track dropped, then a rotation and a translation track for each subset joint: the anchor's from
    ``correction`` (per frame (t, q): Eternal's anchor in the host anchor's frame), the others their own local values
    (bind where the clip has no track); every track resampled by ``rate`` (:func:`resample`: the host clip's play
    rate against the attachment's own clock, doomforge.doom2016.anim.rates)."""
    from mounts.sdk.doom2016.anim import anim_tracks as AT
    from mounts.sdk.doom2016.model import skeleton_edit as SE
    from mounts.doom_eternal.eternal.rules.animation.legrig import _norm

    bind = SE.bind_pose(skeleton)
    empty = AT.retarget(clip, {}, skeleton_name, check)
    frames = AT.sample(clip)
    if len(frames) != len(correction):
        raise ValueError("the correction has %d frames for a clip of %d" % (len(correction), len(frames)))
    rot = {0: [_norm(q) for _t, q in correction]}
    tra = {0: [tuple(t) for t, _q in correction]}
    for i, j in enumerate(keep[1:], start=1):
        rot[i] = [_norm(rr.get(j, bind[j][0])) for rr, _tt in frames]
        tra[i] = [tuple(tt.get(j, bind[j][1])) for _rr, tt in frames]
    rot = {j: resample(v, rate, "q") for j, v in rot.items()}
    tra = {j: resample(v, rate, "t") for j, v in tra.items()}
    return AT.rebuild(empty, rot, tra)


def md6def_text(mesh: str, aliases: Mapping[str, str]) -> str:
    """The attachment's md6Def (2016 grammar, the form the emitter writes a demon's in): its mesh and one alias per
    clip ({alias: anim}), then every section the 2016 parser requires after the aliases (md6def_tail: without them
    the engine refused this md6Def, live R-GK5, and the attachment never had a model)."""
    from mounts.sdk.doom2016.anim.editor import md6def_tail
    # every alias force-loaded, as the stock attachment md6Defs write theirs (zion/player/human/gore/death/
    # death1_body.md6, chest_hole.md6): R-GK5 live, without it the clip was not resident when the player clip's
    # PlayAnim row asked for it, the start failed without a message and the attachment never became active (its
    # think flags 0, joints in the bind pose: the blade stayed folded in the gauntlet); with it the blade extends
    rows = "".join("\t\talias {\n\t\t\tname \"%s\"\n\t\t\tflags {\n\t\t\t\tforceLoad\n\t\t\t}\n\t\t\tanim \"%s\"\n\t\t}\n"
                   % (a, c) for a, c in sorted(aliases.items()))
    return ("{\n\tinit {\n\t\tmesh \"%s\"\n\t\toffset ( 0 0 0 )\n\t\tcalcRefBoundsFromJoints 0\n\t}\n"
            "\tuserProps {\n\t}\n\tjointGroups {\n\t}\n\tevents {\n\t}\n\taliases {\n%s\t}\n" % (mesh, rows)
            + md6def_tail() + "}\n")


def props_block(prop: str, tag: str, parent: str) -> str:
    """The host model's tag info for the attachment (stock ``tp_body.md6`` ``props``: ``prop "<md6Def>" { tag
    "<tag>" { trans rot parent } }``): the attachment sits at the joint itself (its clip carries the correction)."""
    return ("\tprops {\n\t\tprop \"%s\" {\n\t\t\ttag \"%s\" {\n\t\t\t\ttrans ( 0 0 0 )\n\t\t\t\trot ( 0 0 0 1 )\n"
            "\t\t\t\tparent \"%s\"\n\t\t\t}\n\t\t}\n\t}\n" % (prop, tag, parent))


def add_props(md6_text: str, block: str) -> str:
    """``block``'s props joined to the md6Def's own top-level ``props`` block (the 2016 parser takes one, after the
    aliases and before ``eyeInfoCollection``), or placed as its last block when it has none."""
    at = md6_text.find("\n\tprops {\n")
    if at >= 0:
        inner = block[block.index("{\n") + 2:block.rstrip().rfind("\n") + 1]
        head = at + len("\n\tprops {\n")
        return md6_text[:head] + inner + md6_text[head:]
    end = md6_text.rstrip().rfind("}")
    return md6_text[:end] + block + md6_text[end:]


def lead_start(series: Sequence[float], start: int, floor: float = 0.0) -> int:
    """The frame the travel starts rising into a window that opens at ``start``: walking back while it falls, and
    stopping at a frame at rest (at or under ``floor``: a drift of hundredths of a unit is not the blade coming out)."""
    f = start
    while f > 0 and series[f - 1] < series[f] and series[f - 1] > floor:
        f -= 1
    return max(f - 1, 0)           # the last frame at rest: shown as it starts to come out


def kill_rows(series: Sequence[float], spans: Sequence[tuple[int, int]], md6def: str, tag: str, alias: str,
              release: int | None, floor: float = 0.0) -> list[dict]:
    """The player clip's rows for one kill: the attachment attached and its clip started at frame 0 when the clip
    holds the blade retracted there (else at the first window's lead), shown from each window's lead to one frame
    past it, detached at the player's release (else one frame past the last window)."""
    if not spans:
        return []
    frames = len(series)
    last = frames - 1
    first = 0 if spans[0][0] > 0 else lead_start(series, spans[0][0], floor)
    head = [f'md6Def "{md6def}"', f'string "{tag}"']
    rows = [{"command": "ae_animatedAttachment_Attach", "frame_eternal": float(first), "args": head},
            {"command": "ae_animatedAttachment_PlayAnim", "frame_eternal": float(first),
             "args": head + [f'string "{alias}"', "int 0"]}]
    end = 0
    for s, e in spans:
        end = min(e + 1, last)
        rows.append({"command": "ae_animatedAttachment_Show", "frame_eternal": float(lead_start(series, s, floor)),
                     "args": head})
        rows.append({"command": "ae_animatedAttachment_Hide", "frame_eternal": float(end), "args": head})
    at = release if release is not None and release >= end else end
    rows.append({"command": "ae_animatedAttachment_Detach", "frame_eternal": float(min(at, last)), "args": head})
    return rows


__all__ = ["add_props", "anchor_space_meshes", "attachment_clip", "attachment_rows", "displacement", "helper_chain",
           "helper_surfaces", "host_anchor_poses", "inverse_rows", "kill_rows", "lead_start", "md6def_text",
           "props_block", "relative", "resample", "source_anchor_poses", "subset_skeleton", "surface_joints", "travel_joints",
           "vertex_weights", "window_alias", "windows"]
