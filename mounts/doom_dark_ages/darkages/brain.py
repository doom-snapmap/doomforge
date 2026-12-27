"""Translate a selected Dark Ages melee attack for the DOOM 2016 Enemy SDK."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
from shutil import copyfile

from mounts.sdk.core.decl.decltext import Node, fmt, parse, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.sdk.doom2016.anim.anim_r1 import HDR_U16, decompose_blob, parse_container, seg_get
from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.sdk.doom2016.decls.decl_lua import lua_key
from mounts.sdk.doom2016.units import metres_to_units


def _items(node):
    if node is None:
        return []
    count = int(node.scalar("num", default="0"))
    result = [node.get(f"item[{i}]") for i in range(count)]
    if any(item is None for item in result):
        raise SourceError(f"{node.key} has a missing array element.")
    return result


def _number(value):
    n = float(value)
    if not math.isfinite(n):
        raise SourceError(f"Invalid source number {value!r}.")
    return n


def trace_group(model_decl: Node, group_name: str) -> str:
    """Render the source trace spheres in native md6Def jointGroups syntax."""
    table = model_decl.find("edit", "jointGroupCollection", "jointGroupsByType", "ptr")
    groups = [group for column in table.children if column.is_block for group in _items(column)
              if unquote(group.scalar("type")) == "JOINTGROUP_TRACE"
              and unquote(group.scalar("groupName")) == group_name] if table else []
    if len(groups) != 1:
        raise SourceError(f"Expected one trace group {group_name!r}, found {len(groups)}.")
    group = groups[0]
    joints = _items(group.get("joints"))
    count = len(joints)
    offsets = group.get("jointOffsets")
    radii = group.get("jointScalars")
    if not count or not radii or int(radii.scalar("num")) != count:
        raise SourceError(f"Trace group {group_name!r} needs one radius per joint.")
    if offsets and int(offsets.scalar("num")) != count:
        raise SourceError(f"Trace group {group_name!r} has misaligned joint offsets.")
    rows = [f'traceGroup {json.dumps(group_name)} {{']
    for i, joint in enumerate(joints):
        name = unquote(joint.value)
        radius = _number(radii.scalar(f"item[{i}]"))
        if not name or not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or radius <= 0:
            raise SourceError(f"Invalid sphere {i} in trace group {group_name!r}.")
        offset = offsets.get(f"item[{i}]") if offsets else None
        xyz = " ".join(fmt(metres_to_units(_number(offset.scalar(a, default="0")))) if offset else "0"
                       for a in "xyz")
        rows.extend([f"  {name} {{", f"    offset ( {xyz} )", f"    radius {fmt(metres_to_units(radius))}", "  }"])
    return "\n".join([*rows, "}"])


@dataclass(frozen=True)
class Attack:
    graph: str
    subgraph: str
    node: str
    name: str
    via: str
    dest: str
    criteria: list[dict]
    visibility: bool
    direct_nav: bool
    lead: float
    finish_timers: dict[str, float]


def _decl(catalog, kind, name):
    asset = catalog.find(kind, name)
    if asset is None:
        raise SourceError(f"Missing Dark Ages {kind} {name}.")
    return parse(catalog.body(asset).decode("utf-8-sig"))


def _named(rows, key, name):
    matches = [r for r in rows if r is not None and unquote(r.scalar(key)) == name]
    if len(matches) != 1:
        raise SourceError(f"Expected one {key} {name!r}, found {len(matches)}.")
    return matches[0]


def _criteria(row):
    values = {}
    words = unquote(row.scalar("validatorTypes", default="")).split()
    def enabled(flag):
        return not words or f"VALIDATE_{flag}" in words

    for key, out in (("distanceRange", "distance"), ("distanceRange_Vertical", "height")):
        for bound, label in (("minRange", "min"), ("maxRange", "max")):
            n = row.scalar(key, bound)
            if n is not None and enabled("DISTANCE"):
                values[f"{out}_{label}"] = metres_to_units(_number(n))
    for key, name in (("arcDirection", "yaw"), ("arcHalfLength", "yaw_half"),
                      ("arcVerticalHalfLength", "pitch_half")):
        if enabled("DIRECTION") and (v := row.scalar(key)) is not None:
            values[name] = _number(v)
    known = {"DISTANCE", "DIRECTION", "WALKSTATE", "PRECONDITIONS", "TOKENS", "MEMORY_KEYS", "TIMERS"}
    fields = {"validatorTypes", "distanceRange", "distanceRange_Vertical", "arcDirection", "arcHalfLength",
              "arcVerticalHalfLength", "timers_required", "validWalkStates"}
    unknown_validators = {w for w in words if w.removeprefix("VALIDATE_") not in known}
    unsupported = unknown_validators | ({v.key for v in row.children} - fields)
    if unsupported:
        raise SourceError(f"Unsupported Dark Ages attack criteria: {', '.join(sorted(unsupported))}.")
    values["validators"] = words
    values["walk_states"] = unquote(row.scalar("validWalkStates", default="")).split() if enabled("WALKSTATE") else []
    values["timers"] = [unquote(t.scalar("name")) for t in _items(row.get("timers_required"))] if enabled("TIMERS") else []
    return values


def read_attack(catalog, graph, subgraph, node, attack) -> Attack:
    doc = _decl(catalog, "attackgraph", graph)
    group = _named((r.get("object") for r in _items(doc.find("edit", "subGraphs"))), "name", subgraph)
    entry = _named((r.get("object") for r in _items(group.get("nodes"))), "name", node)
    leaf = _named(_items(entry.get("attackList")), "attackName", attack)
    levels = (group, entry, leaf)
    flags = {f for r in levels for f in unquote(r.scalar("flags", default="")).split()}
    via, dest = (unquote(leaf.scalar(k)) for k in ("viaNode", "destNode"))
    if not via or not dest:
        raise SourceError(f"{graph}/{subgraph}/{node}/{attack} needs both viaNode and destNode.")
    timers = {}
    for r in levels:
        for t in _items(r.get("timers_setOnAttackFinish")):
            timers[unquote(t.scalar("name"))] = _number(t.scalar("value", default="0"))
        for snip in _items(r.get("snippets_onAttackFinish")):
            if unquote(snip.scalar("className")) == "idAISnippet_Shared_SetTimers":
                for t in _items(snip.find("object", "timers")):
                    timers[unquote(t.scalar("name"))] = _number(t.scalar("value", default="0"))
    return Attack(graph, subgraph, node, attack, via, dest,
                  [_criteria(r.get("validationCriteria")) for r in levels if r.get("validationCriteria")],
                  "AIATTACKFLAG_VISIBILITY_REQUIRED" in flags, "AIATTACKFLAG_CHECK_DIRECT_NAV_TO_TARGET" in flags,
                  _number(leaf.scalar("predictionTime", default="0")) if leaf.scalar("leadTarget") == "true" else 0,
                  timers)


def _damage(catalog, name):
    fields, seen = {}, set()
    while name:
        if name in seen:
            raise SourceError(f"Inheritance cycle while reading damage {name}.")
        seen.add(name)
        doc = _decl(catalog, "damage", name)
        for key in ("damageName", "minDamage", "maxDamage", "intensity", "damageSource"):
            v = doc.find("edit", key)
            if v:
                fields.setdefault(key, v.scalar("defaultValue") if v.is_block else v.value)
        name = unquote(doc.scalar("inherit"))
    if unquote(fields.get("damageSource")) != "DAMAGESRC_MELEE" or not all(fields.get(k) for k in ("minDamage", "maxDamage")):
        raise SourceError("The selected contact event needs a melee damage declaration with numeric min/max damage.")
    fields["minDamage"] = fmt(_number(fields["minDamage"]))
    fields["maxDamage"] = fmt(_number(fields["maxDamage"]))
    fields["playerDamageScale"] = "1"
    body = Node("damageParms", children=[Node(k, v) for k, v in fields.items()])
    return write(Node("", children=[Node("inherit", '"damage/zion/ai/melee_base"'),
                                    Node("edit", children=[body])]))


class LuaFields(dict):
    """Named record fields. Map keys may be literal mod resource names."""


def _lua(value):
    if isinstance(value, str):
        if not value.isascii() or any(ord(c) < 32 for c in value):
            raise SourceError(f"Invalid source identifier {value!r}.")
        return json.dumps(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, list):
        return "{" + ", ".join(_lua(v) for v in value) + "}"
    if isinstance(value, LuaFields):
        return "{" + ", ".join(f"{lua_key(k)} = {_lua(v)}" for k, v in value.items()) + "}"
    return "{" + ", ".join(f"[{_lua(k)}] = {_lua(v)}" for k, v in value.items()) + "}"


def emit_brain(mod_dir, salt, attack: Attack, *, catalog, source_damage):
    """Write an entity-scoped script binding and the damage decl used by the native trace."""
    root = Path(mod_dir)
    lib = root / "scripts/lib"
    lib.mkdir(parents=True, exist_ok=True)
    damage = root / "decls/damage/melee.decl"
    damage.parent.mkdir(parents=True, exist_ok=True)
    damage.write_text(_damage(catalog, source_damage), encoding="utf-8")
    data = {"via": "/".join(attack.via.split("/")[-2:]), "dest": "/".join(attack.dest.split("/")[-2:]),
            "criteria": attack.criteria, "visibility": attack.visibility, "direct_nav": attack.direct_nav,
            "lead": attack.lead, "finish_timers": attack.finish_timers}
    web = parse_text((root / "decls/animweb/body.decl").read_text(encoding="utf-8"))
    motion = {f"{sub.name}/{n.name}": n for sub in web.find("subWebs").all("subWeb") for n in sub.all("node")}
    if data["dest"] not in motion or data["via"] not in motion:
        raise SourceError(f"The target animation web does not carry {attack.via} and {attack.dest}.")
    data["bridges"] = {name: True for name, n in motion.items()
                       if "AW_CF_PASSTHROUGH" in n.find("props").value("customFlags", "").split()}
    alias = motion[data["via"]].find("blendTrees").find("tree").find("anims").find("alias").find("name").name
    cooked = (root / alias).with_suffix(".bmd6anim")
    clip = decompose_blob(parse_container(cooked.read_bytes())["blob"], ">")
    header = dict(zip(HDR_U16, seg_get(clip, "hdr.u16")[2], strict=True))
    data["blend"] = float(web.find("props").value("defaultBlendDuration", 0)) / header["frameRate"]
    data["duration"] = header["numFrames"] / header["frameRate"]
    (lib / "attack_data.lua").write_text("return " + _lua(data) + "\n", encoding="utf-8")
    copyfile(Path(__file__).with_name("lua") / "darkages_melee.lua", lib / "darkages_melee.lua")
    entry = f'api = 1\nrequire("darkages_melee").bind({_lua(f"mods/{salt}/actor")}, require("attack_data"))\n'
    (root / "scripts/darkages_attack.lua").write_text(entry, encoding="utf-8")
