"""The focus check: a ported demon's aim and look trackers have the servo floor 2016's own trackers have (R-TG1).

DOOM 2016's tracking decls all inherit trackingparms/aim_default or trackingparms/look_default (rate, acceleration,
deceleration, and minRateInDecel 5). A tracking decl written whole, with minRateInDecel 0, leaves the look tracker
with no floor rate while it decelerates. Seen live (R-TG1, Vulkan, tg1vk4 to tg1vk12): a port's look focus
(ai +0xEEA0) controller went non-finite in a close fight with a moving target, and idFocusInfo::Update (VK
0x1404C78C0) printed "has an NaN focus point!" for every frame the focus was kept, about 200 lines a second. With
the base's 5 it printed none, and no stock look decl resolves to 0.

This check reads every emitted trackingparms decl. A finding is a decl whose servo rates are not all positive:
- minRateInDecel 0 or below on a look decl (``look floor``);
- rate, acceleration or deceleration 0 or below on any decl (``servo``).
Stock aim decls may set minRateInDecel 0 (the Revenant's aim_default does), so an aim decl's floor is not a finding.
It also reads every emitted fkgraph decl: a focus effector whose chainParentJoint is its sub graph's root node
(``chain parent``) leaves 2016 no chain joint to turn. Seen live (tg1vk20): a port's focus_look on
head_part01_md, its look chain's only node, flooded with the servo floor in place. Every stock focus effector hangs from
a joint above its chain's root, or rides a node past it.
A finding is a row {decl, rule, field, value}.
"""

from __future__ import annotations

import re

from mounts.sdk.core.decl.decltext import parse

SERVO = ("rate", "acceleration", "deceleration")


def _num(item, key):
    n = item.find(key) if item is not None else None
    if n is None:
        return None
    v = n.scalar("value") if n.is_block else n.value
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check(decls: dict) -> list[dict]:
    out = check_graphs(decls)
    for (kind, name), text in sorted(decls.items()):
        if kind != "trackingparms" or not isinstance(text, str):
            continue
        root = parse(text)
        edit = root.get("edit")
        parms = edit.get("parms") if edit is not None else None
        if parms is None:
            continue
        focus = (edit.scalar("default_focusTag") or "").strip('"')
        look = "look" in name.rsplit("/", 1)[-1] or focus.startswith("focus_look")
        for c in parms.children:
            if not c.is_block or not c.key.startswith("item"):
                continue
            for k in SERVO:
                v = _num(c, k)
                if v is not None and v <= 0:
                    out.append({"decl": name, "rule": "servo", "field": k, "value": v})
            floor = _num(c, "minRateInDecel")
            if look and (floor is None and not root.scalar("inherit") or floor is not None and floor <= 0):
                out.append({"decl": name, "rule": "look floor", "field": "minRateInDecel", "value": floor})
    return out


def _sub_graphs(text: str):
    """(name, root node, [(effector, chainParentJoint, effectorType)]) per sub graph of an fkgraph decl's text."""
    parts = re.split(r"subGraph\s*=\s*\{", text)[1:]
    for part in parts:
        m = re.search(r'name\s*=\s*"([^"]+)"', part)
        effs = re.findall(r'name\s*=\s*"([^"]+)";\s*tagName\s*=\s*"[^"]*";\s*animParentJoint\s*=\s*"[^"]*";\s*'
                          r'chainParentJoint\s*=\s*"([^"]+)";(?:\s*poseReferenceAnim\s*=\s*"[^"]*";)?'
                          r'(?:\s*effectorType\s*=\s*"([^"]+)";)?', part)
        nodes = re.findall(r'className\s*=\s*"idDeclFKNode";\s*object\s*=\s*\{\s*name\s*=\s*"([^"]+)"', part)
        ends = set(re.findall(r'endNode\s*=\s*"([^"]+)"', part))
        root = next((n for n in nodes if n not in ends), None)
        yield (m.group(1) if m else "?"), root, effs


def check_graphs(decls: dict) -> list[dict]:
    out = []
    for (kind, name), text in sorted(decls.items()):
        if kind != "fkgraph" or not isinstance(text, str):
            continue
        for sub, root, effs in _sub_graphs(text):
            for eff, chain, etype in effs:
                if root and chain == root and (etype or "FKEFFECTOR_FOCUS") == "FKEFFECTOR_FOCUS":
                    out.append({"decl": f"{name}:{sub}/{eff}", "rule": "chain parent", "field": "chainParentJoint",
                                "value": chain})
    return out


def text(rows: list[dict]) -> str:
    if not rows:
        return "focus: every tracker has 2016's servo floor and every focus effector a chain to turn"
    lines = [f"focus: {len(rows)} tracker or effector value(s) 2016's trackers cannot run"]
    lines += [f"  {r['decl']}: {r['field']} {r['value']} ({r['rule']})" for r in rows]
    return "\n".join(lines)
