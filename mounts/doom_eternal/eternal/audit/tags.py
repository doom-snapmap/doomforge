"""Section 4: tags, bind-pose geometry and aim data."""

from __future__ import annotations

import re
import struct

import numpy as np

from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq

from mounts.doom_eternal.eternal.audit.core import tree
from mounts.sdk.doom2016.units import UNITS_PER_METRE

_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?", re.I)


def _vec(tok: str) -> list[float]:
    return [float(x) for x in _NUM.findall(tok)]


def parse_tags(md6def_text: str, *, prop_name: str | None = None) -> dict[str, dict]:
    """``{tag: {trans, rot, parent}}`` from every ``prop`` block of an md6def (the tags live in ``_info``)."""
    root = parse_text(md6def_text)
    out: dict[str, dict] = {}
    props = root.find("props")
    for prop in (props.all("prop") if props else []):
        if prop_name is not None and prop.name != prop_name:
            continue
        for t in prop.all("tag"):
            d = {"trans": [0.0, 0.0, 0.0], "rot": [0.0, 0.0, 0.0, 1.0], "parent": "origin", "prop": unq(prop.head[1])}
            for c in t.children:
                if c.key == "trans":
                    d["trans"] = _vec(" ".join(c.head[1:]))
                elif c.key == "rot":
                    d["rot"] = _vec(" ".join(c.head[1:]))
                elif c.key == "parent":
                    d["parent"] = unq(c.head[1])
            out[unq(t.head[1])] = d
    return out


def info_tags(md6def_text: str) -> dict[str, dict]:
    """The tags the engine can find for an fx item or a muzzle: only the ``_info`` prop's (R-M5-fx-editor-idle 1a)."""
    # A later weapon prop can carry an independent tag of the same name.
    return parse_tags(md6def_text, prop_name="_info")


# ------------------------------------------------------------------ skeleton
def parse_skeleton(data: bytes, cooked: bool) -> dict:
    """Joint names, model-space bind positions and joint-to-model rotations from an md6skl.

    ``cooked`` is the 2016 big-endian file (units); otherwise the Eternal little-endian file (metres).  The
    model-space pose is read from the inverse base pose (model to joint, a 3x4 row-major matrix per joint), so
    no quaternion convention enters.  Layout: doomforge/eternal/rules/model/skeleton.py.
    """
    if cooked:
        end, size_off, blob_off = ">", 8, 12
        size = struct.unpack_from(">I", data, size_off)[0]
    else:
        end, blob_off = "<", 4
        size = struct.unpack_from("<I", data, 0)[0]
    blob = data[blob_off:blob_off + size]
    h = struct.unpack_from(end + "6H", blob, 0)
    nj, nc, inv = h[1], h[2], h[5]
    pj = (nj + 7) & ~7
    pc = (nc + 7) & ~7
    tail = data[blob_off + size:]
    names, p = [], 0
    for _ in range(pj + pc):
        (ln,) = struct.unpack_from("<I", tail, p)
        names.append(tail[p + 4:p + 4 + ln].decode("latin-1"))
        p += 4 + ln
    mats = np.array(struct.unpack_from(end + f"{pj * 12}f", blob, inv), dtype=np.float64).reshape(pj, 3, 4)
    pos, rot = [], []
    for i in range(nj):
        r, t = mats[i, :, :3], mats[i, :, 3]
        try:
            rinv = np.linalg.inv(r)
        except np.linalg.LinAlgError:
            rinv = np.eye(3)
        pos.append(-rinv @ t)
        rot.append(rinv)
    return {"names": names[:nj], "pos": np.array(pos), "rot": np.array(rot), "joints": nj}


def tag_position(tag: dict, skel: dict | None, scale: float = 1.0):
    """Model-space position of a tag, or None when its parent joint is not in the skeleton."""
    t = np.array(tag["trans"][:3], dtype=np.float64) * scale
    if tag["parent"] in ("origin", ""):
        return t
    if skel is None or tag["parent"] not in skel["names"]:
        return None
    j = skel["names"].index(tag["parent"])
    return skel["pos"][j] * scale + skel["rot"][j] @ t


def compare_skeletons(src: dict, emit: dict) -> dict:
    """Joint by joint: name present and distance between the converted (metres to units) bind positions."""
    sn, en = src["names"], emit["names"]
    dists, missing = {}, []
    for i, n in enumerate(sn):
        if n in en:
            j = en.index(n)
            dists[n] = float(np.linalg.norm(src["pos"][i] * UNITS_PER_METRE - emit["pos"][j]))
        elif n:
            missing.append(n)
    rot_err = 0.0
    for i, n in enumerate(sn):
        if n in en:
            rot_err = max(rot_err, float(np.abs(src["rot"][i] - emit["rot"][en.index(n)]).max()))
    return {"joints_source": len([n for n in sn if n]), "joints_emitted": len([n for n in en if n]),
            "missing_in_emitted": missing, "extra_in_emitted": sorted(set(n for n in en if n) - set(sn)),
            "max_joint_distance": max(dists.values(), default=0.0),
            "joints_over_1_unit": sorted(k for k, v in dists.items() if v > 1.0),
            "max_joint_rotation_matrix_error": rot_err}


# ------------------------------------------------------------------ usage and aim
def tag_uses(tags, texts) -> dict[str, list[str]]:
    """Where each tag name is spelled as a quoted string, outside the md6def tag definitions themselves."""
    uses: dict[str, set[str]] = {t: set() for t in tags}
    rx = {t: re.compile(r'"' + re.escape(t) + r'"') for t in tags}
    for type_, ref, text in texts:
        if not text:
            continue
        lines = [ln for ln in text.splitlines() if not re.match(r"\s*tag\s+\"", ln)]
        blob = "\n".join(lines)
        for t, r in rx.items():
            if r.search(blob):
                uses[t].add(f"{type_}:{ref}")
    return {t: sorted(v) for t, v in uses.items()}


def fk_effectors(fk_text: str) -> list[dict]:
    """Every node of an fkGraph that names a ``tagName`` (the effectors), plus the joints of its subgraphs."""
    root = tree(fk_text)
    out = []
    for path, n in root.walk():
        if n.is_block and n.child("tagName") is not None:
            tn = n.child("tagName")
            nm = n.child("name")
            ty = n.child("effectorType")
            out.append({"name": unq(nm.value) if nm else "", "tag": unq(tn.value), "type": unq(ty.value) if ty else "",
                        "path": path})
    return out


def fk_joints(fk_text: str) -> list[str]:
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.rules.aim import read_graph

    return [node["name"] for graph in read_graph(parse(fk_text))["graphs"] for node in graph["nodes"]]


def audit_tags(src_md6def: str, emit_md6def: str | None, src_skel: bytes | None, emit_skel: bytes | None,
               src_texts, emit_texts, src_fk: str | None, emit_has_fk: bool, aim_events: list[dict],
               stock_has_fk: bool | None = None) -> dict:
    s_tags = parse_tags(src_md6def)
    e_tags = parse_tags(emit_md6def) if emit_md6def else {}
    s_skel = parse_skeleton(src_skel, False) if src_skel else None
    e_skel = parse_skeleton(emit_skel, True) if emit_skel else None
    skel_cmp = compare_skeletons(s_skel, e_skel) if s_skel and e_skel else None
    s_uses = tag_uses(s_tags, src_texts)
    e_uses = tag_uses(e_tags, emit_texts)
    rows = []
    for name, st in s_tags.items():
        et = e_tags.get(name)
        row = {"section": "tags", "id": name, "source": {**st, "units": "metres"},
               "emitted": ({**et, "units": "units"} if et else None), "notes": [],
               "used_by_source": s_uses.get(name, []), "used_by_emitted": e_uses.get(name, [])}
        if et is None:
            row["status"] = "dropped"
            rows.append(row)
            continue
        problems = []
        if et["parent"] != st["parent"]:
            problems.append(f"parent {st['parent']} -> {et['parent']}")
        conv = [v * UNITS_PER_METRE for v in st["trans"]]
        terr = max(abs(a - b) for a, b in zip(conv, et["trans"]))
        row["translation_max_error_in"] = terr
        if terr > 0.01:
            problems.append(f"translation differs by {terr:.3f} in after the unit conversion")
        rerr = max(abs(a - b) for a, b in zip(st["rot"], et["rot"]))
        row["rotation_max_component_error"] = rerr
        if rerr > 1e-4:
            problems.append(f"rotation differs by {rerr:.5f}")
        ps = tag_position(st, s_skel, UNITS_PER_METRE)
        pe = tag_position(et, e_skel, 1.0)
        if ps is not None and pe is not None:
            d = float(np.linalg.norm(ps - pe))
            row["bind_pose_distance_in"] = d
            row["bind_pose_position_source_in"] = [round(float(x), 3) for x in ps]
            row["bind_pose_position_emitted_in"] = [round(float(x), 3) for x in pe]
            if d > 1.0:
                problems.append(f"model-space bind position is {d:.2f} units from the Eternal one")
        elif s_skel and e_skel:
            problems.append("parent joint not found in a skeleton: bind position not computed")
        row["notes"] = problems
        row["status"] = "changed" if problems else "same"
        rows.append(row)
    extra = sorted(set(e_tags) - set(s_tags))
    # aim data
    aim_rows = []
    if src_fk:
        for ef in fk_effectors(src_fk):
            present = ef["tag"] in e_tags
            aim_rows.append({"section": "aim", "id": f"fkgraph effector {ef['name']}", "source": ef,
                             "emitted": {"fkgraph_decl_emitted": emit_has_fk, "tag_in_emitted_info": present},
                             "status": "dropped" if not emit_has_fk else "same",
                             "notes": ([] if present else [f"tag {ef['tag']} is not in the emitted _info"]) +
                                      ([] if emit_has_fk else ["the mod emits no fkgraph decl"])})
        joints = {n.casefold(): n for n in e_skel["names"]} if e_skel else {}
        for j in sorted(set(fk_joints(src_fk))):
            name = joints.get(j.casefold())
            aim_rows.append({"section": "aim", "id": f"fkgraph joint {j}", "source": {"joint": j},
                             "emitted": {"joint": name, "joint_in_emitted_skeleton": name is not None,
                                         "fkgraph_decl_emitted": emit_has_fk},
                             "status": "dropped" if not emit_has_fk or not name else "same" if name == j else "changed",
                             "notes": [] if name else ["joint missing from the emitted skeleton"]})
    for ev in aim_events:
        aim_rows.append({"section": "aim", "id": f"event {ev['id']}", "source": ev["source"], "emitted": ev["emitted"],
                         "status": ev["status"], "notes": ev["notes"] +
                         ([f"names tag/effector {ev['source']['args']}; the fkgraph that defines it is "
                           f"{'emitted' if emit_has_fk else 'NOT emitted'}"] if ev["source"]["args"] else [])})
    return {"rows": rows + aim_rows, "tag_rows": rows, "aim_rows": aim_rows, "emitted_only_tags": extra,
            "skeleton_comparison": skel_cmp, "stock_2016_has_fkgraph_decls": stock_has_fk}
