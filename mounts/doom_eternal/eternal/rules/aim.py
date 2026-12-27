"""A demon's aim graph: its Eternal ``fkgraph`` as 2016 ``fkGraph`` and ``trackingparms`` decls.

DOOM 2016's tracker (reports R-M4-aim, R-M5-fire-aim-turn) aims a demon's barrel at ``finalFocusPoint`` with
an ``idDeclFKGraph`` (sub graphs of FK nodes, links and effectors) and one ``idDeclTrackingParms`` per focus,
bound by the entityDef (``aiConstants.animation.fkGraph``; ``aiEditable.behaviors.trackingParmsList``).  This
module writes both in the exact text form of the stock decls (``fkgraph/hellknight``, ``fkgraph/laser_soldier``
for the arm chain and ``muzzlereference`` effector, ``trackingparms/aim_default``), from Eternal's graph.

Mapping rules (every dropped Eternal field is returned in ``dropped``; nothing is dropped silently):

* an effector keeps ``name``, ``tagName``, ``effectorType`` (Eternal: absent is FOCUS) and ``poseReferenceAnim``;
  2016 has ``animParentJoint`` too.  Eternal ``parentInheritType = FKINHERIT_ANIM_AND_FK`` becomes
  ``animParentJoint = chainParentJoint`` ("up to this joint the effector inherits animation and FK"); any
  other effector inherits FK only, so ``animParentJoint = origin`` (stock hellknight ``focus_look``: anim
  ``origin``, chain ``spine3``);
* an effector's tag must be an ``_info`` tag of the md6Def (the engine looks ``tagName`` up there and nowhere
  else): Eternal's ``rocket`` lives in the weapon attachment prop, so the effector names the ``_info`` copy
  that the animation layer's ``engine_tags`` adds (``focus_aim_precise``, ``focus_aim_idle`` ...);
* Eternal ``endJoint``, ``poseFrame``, ``trackingParmsName``, ``DANGER_perfectTracking``,
  ``subtractOriginRotation``, node ``recompose``, web mapping ``autoClear`` and ``trackerRange.turnYaw`` have
  no 2016 field.

The chain (read in the 2016 executable, Vulkan 13954591: the chain builder 0x14041A150, the chain state
0x140417770, the solve 0x1404140A0, the effector transform 0x140415B90):

* Eternal keeps every link of the graph in one list at the decl's top (``edit.links``, beside ``subGraphs``);
  2016 keeps a node's link inside its sub graph, keyed by the start node.  A sub graph written without links is
  a chain of its first node alone: the engine walks the links from the first node to the last one it reaches.
* 2016's chain is the joints of the graph that are the last node's joint or a skeleton ancestor of it, and a
  node's weight goes to the chain joint at the same place counted from the root.  So the nodes are written in
  chain order, and a node whose joint is not on the skeleton path to the last node's joint (Eternal links the
  first ported demon's lower arm to its hand and the hand to the gun joint, a sibling) is left out and its neighbours
  linked: it would only shift every later weight by one.
* The solve turns the chain so that the focus effector's tag points down its first axis at the tracked point,
  from the chain's own pose each frame.  An effector whose ``animParentJoint`` is a joint of the chain past the
  root rides the chain (the stock soldier's ``muzzlereference`` on its forearm, the Revenant's ``focus_aim`` on
  its shoulder gun), which is what Eternal's ``FKINHERIT_ANIM_AND_FK`` effectors on the gun joint ask for, and
  it holds the gun on the target through a clip that swings the arm.  With no links the gun effectors found a
  one-joint chain, took the transform meant for an effector off the chain and read a chain entry past the
  list's end: that was the thrash the first port measured (2026-11-12, work/M8).
"""

from __future__ import annotations

import re

from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX
from mounts.sdk.core.decl.decltext import Node, fmt, num, unquote

# The demon's names (doomforge.eternal.rules.chassis.names): the fkGraph is the behaviour's (fkgraph/<name>, as the
# stock "hellknight"), the tracking and turn parms are written under trackingparms/<demon>/ and aiturnparms/<demon>/
# (the stock names are "trackingparms/<demon>/aim_default"), the web mappings name the demon's own animWeb.

ENVELOPES = ("absoluteConstraints_modelSpace_min", "absoluteConstraints_modelSpace_max",
             "absoluteConstraints_localSpace_min", "absoluteConstraints_localSpace_max",
             "relativeConstraints_modelSpace_min", "relativeConstraints_modelSpace_max",
             "relativeConstraints_localSpace_min", "relativeConstraints_localSpace_max")

# the stock aim_default / look_default values Eternal's parms do not state (its defaults match 2016's)
STOCK_PARMS = {"kickScale": "1", "springMaxLength": "128"}
# The servo values of 2016's base tracking decls (trackingparms/aim_default, trackingparms/look_default, the installed
# game's), which every stock tracking decl inherits. A value an Eternal entry omits takes its base's, as a stock
# decl's does; it is never written as 0. An omitted minRateInDecel written as 0 (a port's look and aim
# entries name none) left 2016's look tracker without a floor rate while it decelerates: its joint controller went
# non-finite and idFocusInfo::Update printed "has an NaN focus point!" every frame of a close fight (R-TG1, live
# tg1vk4 to tg1vk12; 0 lines with the base's 5). No stock look decl resolves to 0.
TRACKING_BASE = {
    "aim": {"rate": "600", "minRateInDecel": "5", "acceleration": "2000", "deceleration": "2000"},
    "look": {"rate": "720", "minRateInDecel": "5", "acceleration": "720", "deceleration": "720"},
}
# the tag fields the 2016 sub graph names for a tracking-parms entry
TRACKING_FOCUS_TAGS = {"default": "focus_aim", "precise": "focus_aim_precise", "walking": "focus_aim_walking",
                       "idle": "focus_aim_idle"}
# 2016 effector fields (reflected fkEffector_t: name, tagName, animParentJoint, chainParentJoint,
# poseReferenceAnim, effectorType)
EFFECTOR_FIELDS = ("name", "tagName", "animParentJoint", "chainParentJoint", "poseReferenceAnim", "effectorType")
ETERNAL_ONLY_EFFECTOR = ("endJoint", "poseFrame", "parentInheritType", "trackingParmsName", "DANGER_perfectTracking",
                         "subtractOriginRotation")


MUZZLE_EFFECTOR = "muzzlereference"   # the effector the engine's muzzle-reference aim asks for by name
BODY_FOCUS_TAG = "focus_aim"          # the aim sub graph's focus tag on the body (parent "origin")


def _link(lo: Node) -> dict:
    return {"name": unquote(lo.scalar("name")), "start": unquote(lo.scalar("startNode")),
            "end": unquote(lo.scalar("endNode"))}


def chain_order(g: dict) -> list[str]:
    """The sub graph's node names from its root along its links (the walk the engine does), then any node
    the links do not reach, in decl order."""
    names = [n["name"] for n in g["nodes"]]
    if not names:
        return []
    by_start = {}
    for l in g["links"]:
        by_start.setdefault(l["start"], l["end"])
    root = next((n["name"] for n in g["nodes"] if n["root"]), names[0])
    out, cur = [], root
    while cur is not None and cur in names and cur not in out:
        out.append(cur)
        cur = by_start.get(cur)
    return out + [n for n in names if n not in out]


def skeleton_path(g: dict, joint_parent) -> tuple[list[str], list[str]]:
    """(nodes on the 2016 chain in order, nodes left out).  The chain is the linked run from the root; with
    ``joint_parent(name) -> parent name or None`` a node whose joint is not the last node's joint or an
    ancestor of it is left out."""
    order = chain_order(g)
    by_start = {}
    for l in g["links"]:
        by_start.setdefault(l["start"], l["end"])
    run = order[:1]
    while run and by_start.get(run[-1]) in order and by_start[run[-1]] not in run:
        run.append(by_start[run[-1]])
    if joint_parent is None:
        return run, [n for n in order if n not in run]
    ancestors, j = set(), run[-1] if run else None
    while j is not None and j.casefold() not in ancestors:
        ancestors.add(j.casefold())
        j = joint_parent(j.casefold())
    keep = [n for n in run if n.casefold() in ancestors]
    return keep, [n for n in order if n not in keep]


def tag_parent(md6def_text: str, tag: str) -> str | None:
    """The parent joint of the model's tag `tag` (an md6Def tag row), or None."""
    m = re.search(r'tag\s+"%s"\s*\{[^}]*?parent\s+"([^"]+)"' % re.escape(tag), md6def_text or "", re.S)
    return m.group(1) if m else None


def _items(node: Node | None) -> list[Node]:
    return [c for c in (node.children if node is not None else []) if c.key.startswith("item[")]


def _obj(item: Node) -> Node:
    """An Eternal list entry ``item[i] = { className; object = {...} }`` -> its ``object``."""
    inner = item.get("object")
    return inner if inner is not None else item


def _q(x: str | None) -> str:
    return '"' + (x or "") + '"'


def _val(node: Node | None, *path: str, default: str = "0") -> str:
    """A ``{ value = n; }`` number (Eternal / 2016 typesafe numbers) or a plain scalar."""
    if node is None:
        return default
    n = node.find(*path) if path else node
    if n is None:
        return default
    if n.is_block:
        v = n.scalar("value")
        return default if v is None else v
    return n.value if n.value is not None else default


def read_graph(tree: Node) -> dict:
    """The Eternal fkGraph decl as plain data."""
    sub = tree.find("edit", "subGraphs")
    graphs = []
    for it in _items(sub):
        o = _obj(it)
        name = unquote(o.scalar("name"))
        nodes = []
        for n in _items(o.get("nodes")):
            no = _obj(n)
            nodes.append({"name": unquote(no.scalar("name")),
                          "x": no.scalar("position", "x") or "0", "y": no.scalar("position", "y") or "0",
                          "root": no.scalar("root") == "true", "weight": no.scalar("weight"),
                          "recompose": no.scalar("recompose") == "true"})
        effectors = []
        for e in _items(o.get("effectors")):
            effectors.append({c.key: (unquote(c.value) if not c.is_block else None) for c in e.children})
        maps = []
        for m in _items(o.get("webNodeMappings")):
            maps.append({c.key: (unquote(c.value) if not c.is_block else None) for c in m.children})
        parms = []
        for p in _items(o.get("trackingParms")):
            body = p.get("parms")
            rng = p.get("trackerRange")
            turn = rng.get("turnYaw") if rng is not None else None
            base = TRACKING_BASE["aim" if name == "aim" else "look"]
            servo = {k: _val(body, k, default=None) for k in base}
            parms.append({"name": unquote(p.scalar("name")) or "default",
                          **{k: (v if v is not None else base[k]) for k, v in servo.items()},
                          "omitted": [k for k, v in servo.items() if v is None],
                          "range": {k: _val(rng, k) for k in ("minYaw", "maxYaw", "minPitch", "maxPitch")},
                          "turnYaw": ({k: turn.scalar(k) for k in ("minRange", "maxRange")} if turn is not None else None),
                          "default_focusTag": unquote(p.scalar("default_focusTag")),
                          "default_orientationTag": unquote(p.scalar("default_orientationTag"))})
        links = [_link(_obj(l)) for l in _items(o.get("links"))]
        graphs.append({"name": name, "x": o.scalar("position", "x") or "0", "y": o.scalar("position", "y") or "0",
                       "nodes": nodes, "effectors": effectors, "maps": maps, "parms": parms, "links": links})
    # Eternal's links are one list at the decl's top; each belongs to the sub graph that has both its nodes
    for l in _items(tree.find("edit", "links")):
        link = _link(_obj(l))
        for g in graphs:
            names = {n["name"] for n in g["nodes"]}
            if link["start"] in names and link["end"] in names and link not in g["links"]:
                g["links"].append(link)
    return {"graphs": graphs}


def override_names(md6def_text: str) -> dict:
    """Every name an ``ae_setOverride*`` event of the md6Def uses, per event."""
    import re
    out: dict[str, list[str]] = {}
    for ev in ("ae_setOverrideFocusTagName", "ae_setOverrideOrientationTagName", "ae_setOverrideTrackingParms"):
        names = []
        for m in re.finditer(r'event\s+"%s"\s*\{(.*?)\n\t\t\t\}' % ev, md6def_text, re.S):
            s = re.search(r'string\s+"([^"]*)"', m.group(1))
            if s:
                names.append(s.group(1))
        out[ev] = names
    return out


# ------------------------------------------------------------------ the fkGraph text
def _vec3(label: str, depth: int) -> str:
    t = "\t" * depth
    return (f"{t}{label} = {{\n{t}\tpitch = 0;\n{t}\tyaw = 0;\n{t}\troll = 0;\n{t}}}\n")


def _node_text(n: dict, weight: str) -> str:
    t = "\t" * 5
    body = (f"{t}node = {{\n{t}\tobject = {{\n{t}\t\tclassName = \"idDeclFKNode\";\n{t}\t\tobject = {{\n"
            f"{t}\t\t\tname = {_q(n['name'])};\n{t}\t\t\tposition = {{\n{t}\t\t\t\tx = {n['x']};\n{t}\t\t\t\ty = {n['y']};\n"
            f"{t}\t\t\t}}\n{t}\t\t\tinternalOnly = false;\n{t}\t\t\tweight = {weight};\n")
    for env in ENVELOPES:
        body += _vec3(env, 8)
    body += (f"{t}\t\t\tenabled = true;\n{t}\t\t\troot = {'true' if n['root'] else 'false'};\n"
             f"{t}\t\t}}\n{t}\t}}\n{t}}}\n")
    return body


def _sub_text(g: dict, effectors: list[dict], maps: list[dict], weights: dict) -> str:
    t = "\t" * 3
    out = (f"{t}subGraph = {{\n{t}\tobject = {{\n{t}\t\tclassName = \"idDeclFKSubGraph\";\n{t}\t\tobject = {{\n"
           f"{t}\t\t\tname = {_q(g['name'])};\n{t}\t\t\tposition = {{\n{t}\t\t\t\tx = {g['x']};\n{t}\t\t\t\ty = {g['y']};\n"
           f"{t}\t\t\t}}\n{t}\t\t\teffectors = {{\n{t}\t\t\t\tnum = {len(effectors)};\n")
    for i, e in enumerate(effectors):
        out += f"{t}\t\t\t\titem[{i}] = {{\n"
        for k in EFFECTOR_FIELDS:
            out += f"{t}\t\t\t\t\t{k} = {_q(e[k])};\n"
        out += f"{t}\t\t\t\t}}\n"
    out += f"{t}\t\t\t}}\n{t}\t\t\twebNodeMappings = {{\n{t}\t\t\t\tnum = {len(maps)};\n"
    for i, m in enumerate(maps):
        out += (f"{t}\t\t\t\titem[{i}] = {{\n{t}\t\t\t\t\twebPath = {_q(m['webPath'])};\n"
                f"{t}\t\t\t\t\teffectorName = {_q(m['effectorName'])};\n{t}\t\t\t\t}}\n")
    out += f"{t}\t\t\t}}\n{t}\t\t\tenabled = true;\n{t}\t\t}}\n{t}\t}}\n"
    return out


def build_fkgraph_text(sources: dict) -> str:
    """The 2016 fkGraph text, in the stock layout: ``subGraphs`` (each ``subGraph = { object = {...} nodes =
    { node = ...} links = {...} }``)."""
    out = "{\n\tedit = {\n\t\tsubGraphs = {\n"
    for g in sources["graphs"]:
        out += g["text_head"]
        out += "\t\t\t\tnodes = {\n"
        for n in g["nodes"]:
            out += _node_text(n, n["weight2016"])
        out += "\t\t\t\t}\n\t\t\t\tlinks = {\n"
        by_start = {}
        for l in g["links"]:
            by_start.setdefault(l["start"], l)
        for n in g["nodes"]:
            l = by_start.get(n["name"])
            if l is None:
                out += f"\t\t\t\t\t{n['name']} = {{\n\t\t\t\t\t}}\n"
                continue
            out += (f"\t\t\t\t\t{n['name']} = {{\n\t\t\t\t\t\tlink = {{\n\t\t\t\t\t\t\tobject = {{\n"
                    f"\t\t\t\t\t\t\t\tclassName = \"idDeclFKLink\";\n\t\t\t\t\t\t\t\tobject = {{\n"
                    f"\t\t\t\t\t\t\t\t\tname = {_q(l['name'])};\n\t\t\t\t\t\t\t\t\tenabled = true;\n"
                    f"\t\t\t\t\t\t\t\t}}\n\t\t\t\t\t\t\t}}\n\t\t\t\t\t\t\tstartNode = {_q(l['start'])};\n"
                    f"\t\t\t\t\t\t\tendNode = {_q(l['end'])};\n\t\t\t\t\t\t}}\n\t\t\t\t\t}}\n")
        out += "\t\t\t\t}\n\t\t\t}\n"
    out += "\t\t}\n\t}\n}\n"
    return out


# ------------------------------------------------------------------ trackingparms text
def tracking_text(parm: dict, focus_tag: str, orientation_tag: str, *, look: bool) -> str:
    r = parm["range"]
    return (
        "{\n\tedit = {\n\t\tparms = {\n\t\t\tnum = 1;\n\t\t\titem[0] = {\n"
        f"\t\t\t\tkickScale = {STOCK_PARMS['kickScale']};\n"
        f"\t\t\t\trate = {{\n\t\t\t\t\tvalue = {parm['rate']};\n\t\t\t\t}}\n"
        f"\t\t\t\tminRateInDecel = {{\n\t\t\t\t\tvalue = {parm['minRateInDecel']};\n\t\t\t\t}}\n"
        f"\t\t\t\tacceleration = {{\n\t\t\t\t\tvalue = {parm['acceleration']};\n\t\t\t\t}}\n"
        f"\t\t\t\tdeceleration = {{\n\t\t\t\t\tvalue = {parm['deceleration']};\n\t\t\t\t}}\n"
        f"\t\t\t\tspringMaxLength = {STOCK_PARMS['springMaxLength']};\n"
        "\t\t\t}\n\t\t}\n\t\ttrackerRange = {\n"
        f"\t\t\tminYaw = {{\n\t\t\t\tvalue = {r['minYaw']};\n\t\t\t}}\n"
        f"\t\t\tmaxYaw = {{\n\t\t\t\tvalue = {r['maxYaw']};\n\t\t\t}}\n"
        f"\t\t\tminPitch = {{\n\t\t\t\tvalue = {r['minPitch']};\n\t\t\t}}\n"
        f"\t\t\tmaxPitch = {{\n\t\t\t\tvalue = {r['maxPitch']};\n\t\t\t}}\n"
        "\t\t}\n"
        f"\t\tdefault_orientationTag = {_q(orientation_tag)};\n\t\tdefault_focusTag = {_q(focus_tag)};\n\t}}\n}}\n")


def turn_text(*, delay: str, extra: str, predict: str) -> str:
    return ("{\n\tedit = {\n"
            f"\t\tturnDelay = {delay};\n\t\textraAngleScale = {extra};\n\t\tpredictTurns = {predict};\n"
            "\t\tallowTurns = true;\n\t\tturnToFocus = true;\n\t}\n}\n")


# ------------------------------------------------------------------ the build
def convert(eternal_tree: Node, md6def_text: str, *, names, tag_exists=None, joint_parent=None, rig=None) -> dict:
    """Convert the Eternal graph.  Returns ``{fkgraph, trackingparms: {name: text}, turnparms: {name: text},
    tags_needed, override, rows, dropped, effectors}``.  ``tag_exists(name)`` (optional) says whether the
    Eternal md6Def defines the tag (``_info`` or any prop); ``joint_parent(name)`` (optional) answers a joint's
    parent in the demon's skeleton, so a node off the skeleton path of its chain can be left out.  ``names``: the
    demon's names (``tracking_prefix``, ``turn_prefix``, ``animweb``)."""
    TRACKING, TURN = names.tracking_prefix, names.turn_prefix
    web = "animweb/" + names.animweb + "/"
    src = read_graph(eternal_tree)
    spelling = {name.casefold(): name for name in rig or ()}
    if rig:
        joint_parent = {name.casefold(): parent for name, parent in rig.items()}.get

    def joint(name):
        return spelling.get(name.casefold(), name)
    rows: list[dict] = []
    dropped: list[dict] = []
    tags_needed: dict[str, str] = {}      # md6 _info tag the emitted fkGraph names -> why
    effectors_out = []
    parms_out: dict[str, dict] = {}

    def drop(where: str, field: str, value, why: str):
        dropped.append({"where": where, "field": field, "eternal_value": value, "reason": why})

    graphs = []
    for g in src["graphs"]:
        pose_default = next((e.get("poseReferenceAnim") for e in g["effectors"] if e.get("poseReferenceAnim")), "")
        effs = []
        # the 2016 chain: the linked nodes from the root, less any whose joint is off the skeleton path
        keep, out = skeleton_path(g, joint_parent)
        by_name = {n["name"]: n for n in g["nodes"]}
        for name in out:
            drop(f"{g['name']}/{name}", "node", by_name[name].get("weight") or "1",
                 "not on the skeleton path from the chain's root to its last joint: 2016's chain is the last "
                 "node's joint and its ancestors, and weights pair with them in order")
        g["nodes"] = [{**by_name[n], "name": joint(n)} for n in keep]
        keep = [joint(n) for n in keep]
        g["links"] = [{"name": f"{a}_To_{b}", "start": a, "end": b} for a, b in zip(keep, keep[1:])]
        chain_joints = {joint.casefold() for joint in keep}
        riders = {joint.casefold() for joint in keep[1:]}
        for e in g["effectors"]:
            name, tag = e["name"], e.get("tagName") or e["name"]
            chain = joint(e.get("chainParentJoint") or "origin")
            anim = chain if e.get("parentInheritType") == "FKINHERIT_ANIM_AND_FK" else "origin"
            etype = e.get("effectorType") or "FKEFFECTOR_FOCUS"
            pose = e.get("poseReferenceAnim") or pose_default
            # 2016 turns the chain's nodes below an effector's chainParentJoint. An Eternal effector whose chain
            # parent is the chain's root node (a port's focus_look on head_part01_md, its look chain's only
            # node) leaves 2016 no chain joint to turn: its look controller grew without bound and went
            # non-finite, flooding "has an NaN focus point!" (R-TG1, live tg1vk20). Every stock default look
            # effector hangs from the joint above its chain (spine3 above neck and head), so such an effector's
            # parents become the root's parent. The default look must also hang above a multi-joint neck
            # when its source parent is the head it drives. A precise effector can ride a moving joint.
            root = keep[0] if keep else None
            drives_tip = name == "focus_look" and keep and chain.casefold() == keep[-1].casefold()
            if (etype == "FKEFFECTOR_FOCUS" and root and joint_parent is not None
                    and (chain.casefold() == root.casefold() or drives_tip)):
                up = joint_parent(root.casefold()) or "origin"
                rows.append({"where": f"{g['name']}/{name}", "field": "chainParentJoint", "eternal": chain,
                             "emitted": up, "rule": "hang the focus above its root when parented to the root "
                             "or when the default look is parented to the head it drives"})
                anim = up if anim == chain else anim
                chain = up
            # an Eternal tag that is not an _info tag (rocket: the weapon attachment prop) is named by its
            # _info copy; the animation layer adds the copy (demons/<demon>/animation.json engine_tags)
            tag_out = tag
            if tag == "rocket":
                tag_out = name
                tags_needed[name] = "copy of the weapon attachment tag 'rocket' (not an _info tag in Eternal either)"
            else:
                tags_needed[tag] = "Eternal _info tag"
            if not e.get("poseReferenceAnim"):
                drop(f"{g['name']}/{name}", "poseReferenceAnim", None,
                     f"Eternal states none; the sub graph's {pose_default!r} is written (a stock effector always names one)")
            for k in ETERNAL_ONLY_EFFECTOR:
                if e.get(k) is not None and k != "parentInheritType":
                    drop(f"{g['name']}/{name}", k, e.get(k), "no 2016 fkEffector_t field")
            if e.get("parentInheritType"):
                rows.append({"where": f"{g['name']}/{name}", "field": "parentInheritType", "eternal": e["parentInheritType"],
                             "emitted": f"animParentJoint = {anim}, chainParentJoint = {chain}",
                             "rule": "ANIM_AND_FK -> animParentJoint = chainParentJoint (animation and FK to that joint); "
                                     "otherwise FK only: animParentJoint origin (stock hellknight focus_look)"})
            rides = anim.casefold() in riders and chain.casefold() in riders
            if g["name"] == "aim" and etype == "FKEFFECTOR_FOCUS" and rides:
                # Eternal's ANIM_AND_FK effector on a chain joint: 2016 has the same thing when both parents
                # are that joint (the effector rides the chain; stock soldier and Revenant). It keeps its tag.
                rows.append({"where": f"{g['name']}/{name}", "field": "rides", "eternal": f"tag {tag}, parent {chain}",
                             "emitted": f"tag {tag_out}, parents {chain}",
                             "rule": "an effector on a chain joint past the root rides the chain in 2016 and is "
                                     "aimed from the chain's own pose each frame"})
            elif g["name"] == "aim" and etype == "FKEFFECTOR_FOCUS" and (
                    chain.casefold() in chain_joints or (tag_parent(md6def_text, tag) or "").casefold() in chain_joints):
                # An effector that does not ride the chain while its tag does (Eternal's default focus_aim:
                # the muzzle tag, FK only, from a reference pose) is measured by 2016 on the pose of the clip
                # that plays, which moves with the arm. It keeps its name, so tracking parms and the clips'
                # focus overrides still resolve, and aims the sub graph's body focus tag as stock demons do.
                rows.append({"where": f"{g['name']}/{name}", "field": "anchor", "eternal": f"tag {tag}, parent {chain}",
                             "emitted": f"tag {BODY_FOCUS_TAG}, parents origin",
                             "rule": "a focus effector off the chain whose tag rides it is anchored on the body "
                                     "as stock demons are"})
                tag_out, anim, chain = BODY_FOCUS_TAG, "origin", "origin"
                tags_needed[BODY_FOCUS_TAG] = "Eternal _info tag"
            effs.append({"name": name, "tagName": tag_out, "animParentJoint": anim, "chainParentJoint": chain,
                         "poseReferenceAnim": pose, "effectorType": etype, "eternal_tag": tag})
        # The behaviour's focusTrackBehavior.useMuzzleReferenceTag makes the engine's aim tracker ask the
        # aim sub graph for an effector NAMED "muzzlereference" (VK 0x14041B140 -> 0x140435050; read live:
        # the atoms are "muzzlereference" and, for the second precision, "muzzlereference2"). The stock
        # soldier graphs carry it (fkgraph/plasma_soldier, laser_soldier: tag muzzlereference, both parents
        # the gun arm's joint). Without it the tracker's effector index stays -1 and the engine reads the
        # slot before the list: an access violation one second after the demon spawns (M6, 2026-11-11).
        if g["name"] == "aim" and not any(e["name"] == MUZZLE_EFFECTOR for e in effs):
            effs.append({"name": MUZZLE_EFFECTOR, "tagName": BODY_FOCUS_TAG, "animParentJoint": "origin",
                         "chainParentJoint": "origin", "poseReferenceAnim": pose_default,
                         "effectorType": "FKEFFECTOR_FOCUS", "eternal_tag": MUZZLE_EFFECTOR})
            tags_needed[BODY_FOCUS_TAG] = "Eternal _info tag"
            rows.append({"where": "aim/" + MUZZLE_EFFECTOR, "field": "effector", "eternal": "(none of that name)",
                         "emitted": f"FKEFFECTOR_FOCUS on tag {BODY_FOCUS_TAG}, parents origin",
                         "rule": "the engine's muzzle-reference aim asks for an effector of this name "
                                 "(stock fkgraph/plasma_soldier)"})
        # web node mappings -> 2016 fkWebNodeMapping_t {webPath, effectorName}
        maps = []
        for m in g["maps"]:
            path = m["webPath"]
            maps.append({"webPath": PREFIX + names.animweb + "/" + path[len(web):]
                         if path.startswith(web) else PREFIX + path,
                         "effectorName": m["effectorName"]})
            if m.get("autoClear") is not None:
                drop(f"{g['name']}/webNodeMappings", "autoClear", m["autoClear"], "no 2016 fkWebNodeMapping_t field")
        # nodes: weight, root, position (recompose has no 2016 field)
        for n in g["nodes"]:
            n["weight2016"] = fmt(float(n["weight"])) if n["weight"] is not None else "1"
            if n["weight"] is None:
                rows.append({"where": f"{g['name']}/{n['name']}", "field": "weight", "eternal": "(unset)",
                             "emitted": "1", "rule": "Eternal's omitted weight is its default, 1 (stock nodes write 1 or 0)"})
            if n["recompose"]:
                drop(f"{g['name']}/{n['name']}", "recompose", "true", "no 2016 idDeclFKNode field")
        head = _sub_text(g, effs, maps, {})
        graphs.append({**g, "text_head": head, "effectors2016": effs, "maps2016": maps})
        effectors_out += [{"graph": g["name"], **e} for e in effs]
        for p in g["parms"]:
            parms_out[f"{g['name']}:{p['name']}"] = {**p, "graph": g["name"]}
            for k in p.get("omitted") or ():
                rows.append({"where": f"trackingParms {g['name']}:{p['name']}", "field": k, "eternal": "(unset)",
                             "emitted": p[k], "rule": "an omitted servo value is 2016's base tracking decl's "
                             f"(trackingparms/{'aim' if g['name'] == 'aim' else 'look'}_default), as every stock "
                             "tracking decl inherits it; never 0 (TRACKING_BASE)"})
            if p["turnYaw"] is not None:
                drop(f"trackingParms {g['name']}:{p['name']}", "trackerRange.turnYaw", p["turnYaw"],
                     "no 2016 trackerRange field (the body-turn trigger is the yaw limit; turn parms are separate)")
    text = build_fkgraph_text({"graphs": graphs})

    # tracking parms: one decl per Eternal entry; the default tags by the effector Eternal binds to the entry
    tracking: dict[str, str] = {}
    entries: list[dict] = []
    for key, p in parms_out.items():
        graph = p["graph"]
        nm = p["name"]
        if graph == "aim":
            focus = p["default_focusTag"] or TRACKING_FOCUS_TAGS.get(nm, "focus_aim")
            orient = p["default_orientationTag"] or "orientation_aim"
            decl = f"{TRACKING}aim_{'default' if nm == 'default' else nm}"
            tracking[decl] = tracking_text(p, focus, orient, look=False)
            entries.append({"name": nm, "aim": decl, "focus": focus, "orientation": orient, "range": p["range"]})
        else:
            decl = f"{TRACKING}look_{'default' if nm == 'default' else nm}"
            tracking[decl] = tracking_text(p, p["default_focusTag"] or "focus_look",
                                           p["default_orientationTag"] or "orientation_look", look=True)
            entries.append({"name": nm, "look": decl, "range": p["range"]})
    for nm in ("walking", "idle"):
        drop(f"trackingParms aim:{nm}", "effector trackingParmsName", nm,
             "Eternal binds this entry to the effector (focus_aim_%s) so it follows the anim web node; 2016 selects "
             "an entry only by name (ae_setOverrideTrackingParms or a state), so the entry is written for a script" % (
                 "walking" if nm == "walking" else "idle"))
    turn = {
        TURN + "relaxed_idle": turn_text(delay="1000", extra="0", predict="false"),
        TURN + "combat_idle": turn_text(delay="0", extra="0", predict="false"),
    }
    return {"fkgraph": text, "trackingparms": tracking, "turnparms": turn, "tags_needed": tags_needed,
            "override": override_names(md6def_text), "rows": rows, "dropped": dropped, "effectors": effectors_out,
            "tracking_entries": entries,
            "nodes": {g["name"]: [n["name"] for n in g["nodes"]] for g in graphs},
            "parents": sorted({e["animParentJoint"] for e in effectors_out} | {e["chainParentJoint"] for e in effectors_out}),
            "web_paths": sorted({m["webPath"] for g in graphs for m in g["maps2016"]})}


def mesh_skeleton(src, md6def_text: str) -> str | None:
    """The Eternal skeleton of an md6Def: its init mesh's skeleton, as the inventory's mesh row records it."""
    m = re.search(r'\bmesh\s+"([^"]+)"', md6def_text)
    row = src.asset(m.group(1)) if m and hasattr(src, "asset") else None
    return (row or {}).get("mesh", {}).get("skeleton")


def skeleton_parents(src, skeleton: str | None) -> dict | None:
    """joint -> parent joint of the demon's Eternal skeleton, or None when the inventory has none."""
    from mounts.doom_eternal.eternal.read.gore import read_skeleton
    row = src.asset(skeleton) if skeleton and hasattr(src, "asset") else None
    if not row or row.get("status") != "extracted":
        return None
    from mounts.sdk.core import paths as P

    skel = read_skeleton(P.object_file(row["body"]["object"]).read_bytes())
    return {n: (skel.names[p] if p >= 0 else None) for n, p in zip(skel.names, skel.parents)}


def build(ctx) -> dict:
    """Convert the Eternal graph and register its decls as the contribution's raw decls (the text is final)."""
    N = ctx.names
    md6_text = ctx.src.text("md6def", "md6def/" + N.md6)
    parents = skeleton_parents(ctx.src, mesh_skeleton(ctx.src, md6_text))
    result = convert(ctx.src.tree("fkgraph", N.fkgraph), md6_text, names=N, rig=parents)
    ctx.rig_joints = {name.casefold() for name in parents or ()}
    raw = getattr(ctx, "raw_decls", None)
    if raw is None:
        raw = ctx.raw_decls = {}
    raw[("fkGraph", N.fkgraph)] = result["fkgraph"]
    for name, text in result["trackingparms"].items():
        raw[("trackingParms", name)] = text
    for name, text in result["turnparms"].items():
        raw[("aiTurnParms", name)] = text
    for e in result["effectors"]:
        ctx.row(N.fkgraph, "fkGraph", f"{e['graph']}.effectors.{e['name']}",
                f"{e['tagName']} / {e['animParentJoint']} / {e['chainParentJoint']} / {e['effectorType']}",
                "fkgraph/" + N.fkgraph, f"{e['graph']}.effectors.{e['name']}", e["eternal_tag"],
                "converted (see aimgraph rules)")
    for d in result["dropped"]:
        ctx.drop(N.fkgraph, "fkGraph", d["field"], None if d["eternal_value"] is None else str(d["eternal_value"]),
                 "fkgraph/" + N.fkgraph, f"{d['where']}: {d['reason']}")
    ctx.aim = result
    return result
