"""Checks shared by the offline co-op audit and the two-peer simulation."""
import math
import re
import struct

from mounts.sdk.core.decl import decltext
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


def _value(text, key):
    m = re.search(rf'\b{key}\s*=\s*"?([^";]+)', text)
    return m[1].strip() if m else ""


def check_pose(plan, root, path, text):
    """The generated world/hand pair overrides the generic rifle carrier."""
    world = _value(text, "thirdPersonMD6")
    view = _value(text, "handsModelMD6")
    if not view.startswith("meshes/") or ".." in view or not view.endswith("/view.md6"):
        return
    if not world.endswith("/world.md6") and not (root / view).with_name("body.md6.decl").is_file():
        return
    name = path.relative_to(root).as_posix()
    pose = _value(text, "weaponAnimSet")
    tag = _value(text, "thirdPersonAttachTag")
    if not re.fullmatch(r"WEAPONANIM_(RIFLE|PISTOL|SHOTGUN|CHAINGUN|CHAINSAW|FISTS|ROCKET_LAUNCHER|CHARGEBALL)", pose):
        plan.fail("pose", name, "Missing or invalid third-person animation set")
    if not world.startswith("meshes/") or ".." in world or not (root / (world + ".decl")).is_file():
        plan.fail("pose", name, "Missing third-person weapon model")
        return
    body = (root / world).with_name("body.md6.decl")
    props = body.read_text(encoding="utf-8-sig") if body.is_file() else ""
    if tag != "right_hand" or not re.search(
            rf'prop\s+"{re.escape(world)}"\s*\{{[^}}]*tag\s+"right_hand"\s*\{{[^}}]*parent\s+"weapon_right"', props):
        plan.fail("pose", name, "World prop has no matching right_hand grip on weapon_right")
    plan.add("pose", name)


def check_damage(plan, root):
    for path in sorted((root / "decls/damage").rglob("*.decl")):
        text = path.read_text(encoding="utf-8-sig")
        source = _value(text, "damageSource")
        if not _value(text, "inherit").startswith("damage/zion/firearm/sp/"):
            continue
        if source not in {"DAMAGESRC_BULLET", "DAMAGESRC_PLASMA", ""}:
            continue
        if not source and _value(text, "inherit") != "damage/zion/firearm/sp/heavy_rifle":
            continue
        if _value(text, "nonInventoryDamage") == "true" or float(_value(text, "radius") or 0) > 0:
            continue
        name = path.relative_to(root).as_posix()
        scale = float(_value(text, "headshotAddDamageScale") or 0)
        if not math.isfinite(scale) or scale < 1:
            plan.fail("headshot", name, "Direct hit suppresses the victim's head damage scale")
        plan.add("direct", name)


def _alternate_critical(groups):
    """A variant can clear all armor scalars and retain one soft target.

    Demand a complete location table, a genuine default damage bonus at
    that target and explicit empty scalar lists everywhere else. The
    linked model must independently supply that target's hit volume.
    """
    rows = [row for row in groups.children if row.key.startswith("item[")]
    names = {decltext.unquote(row.scalar("groupName") or "").lower() for row in rows}
    if (groups.scalar("num") != str(len(rows)) or len(rows) != len(names)
            or "" in names or not {"head", "chest"} <= names):
        return None
    soft = None
    for row in rows:
        group = decltext.unquote(row.scalar("groupName")).lower()
        info = row.get("damageGroupScalarInfo")
        if info is None:
            return None
        if row.scalar("softTarget") == "true":
            if soft or group in {"head", "chest"}:
                return None
            base = info.get("item[0]")
            count = sum(s.key.startswith("item[") for s in info.children)
            if base is None or base.get("damageDecl") or info.scalar("num") != str(count):
                return None
            scale = float(base.scalar("damageScale") or 1)
            if not math.isfinite(scale) or scale <= 1:
                return None
            soft = group
        elif (row.scalar("locationArmor") != "0" or info.scalar("num") != "0"
              or any(s.key.startswith("item[") for s in info.children)):
            return None
    return soft


def check_groups(plan, root):
    directory = root / "decls/entitydamage"
    if not directory.is_dir():
        return
    # Link the actual actor to its model and damage table. A static turret
    # or a tentacle with a chest-only damage table needs no critical volume.
    links = {}
    for path in (root / "entities").rglob("*.decl"):
        text = path.read_text(encoding="utf-8-sig")
        damage, model = _value(text, "entityDamage"), _value(text, "model")
        if damage.startswith("decls/entitydamage/") and model.startswith("meshes/"):
            links.setdefault(model+".decl", set()).add(damage+".decl")
    heads, tables = set(), set()
    alternate = {}
    linked = {table for refs in links.values() for table in refs}
    for path in sorted(directory.rglob("*.decl")):
        table = path.relative_to(root).as_posix()
        tables.add(table)
        doc = decltext.parse(path.read_text(encoding="utf-8-sig"))
        groups = doc.find("edit", "damageGroups")
        if not groups:
            continue
        native = doc.scalar("inherit") == '"zion/ai/default"'
        for row in groups.children:
            inherited = native and row.key == "item[0]"
            if row.scalar("groupName", default='"head"' if inherited else "") != '"head"':
                continue
            heads.add(table)
            info = row.get("damageGroupScalarInfo")
            if not info and inherited:
                continue
            if inherited and table in linked and (soft := _alternate_critical(groups)):
                alternate[table] = soft
                continue
            if not info or not any(s.scalar("damageFlags", "headShot") == "true"
                                   and float(s.scalar("damageScale") or 1) > 1 for s in info.children):
                plan.fail("headshot", path.relative_to(root).as_posix(), "No bonus headShot scalar for head")
    for path in sorted((root / "meshes").rglob("*.md6.decl")):
        text = path.read_text(encoding="utf-8-sig")
        name = path.relative_to(root).as_posix()
        bound = links.pop(name, set())
        for missing in sorted(bound - tables):
            plan.fail("groups", name, f"Missing damage declaration {missing}")
        groups = {k.lower(): v.split() for k, v in re.findall(r'damageGroup\s+"([^"]+)"\s*\{([^}]*)\}', text)}
        if not groups:
            if bound:
                plan.fail("groups", name, "Actor has no damage groups")
            continue
        mesh = re.search(r'\bmesh\s+"(meshes/[^"]+)\.md6mesh"', text)
        if not mesh or ".." in mesh[1]:
            plan.fail("groups", name, "No local skeleton for location damage")
            continue
        # A material variant can share its parent's skeleton. Check the
        # skeleton bound by the binary, even if a sibling file also exists.
        binary = root / (mesh[1] + ".bmd6model")
        skeleton = root / (mesh[1] + ".bmd6skl")
        if binary.is_file():
            ref = parse_mesh(binary.read_bytes()).skeleton_name.decode("ascii")
            local = re.fullmatch(r"md6/mods/[\w-]+/([\w./-]+)\.md6skl", ref)
            if not local or ".." in local[1] or local[1].startswith("/"):
                plan.fail("groups", name, "No local skeleton for location damage")
                continue
            skeleton = root / "meshes" / (local[1] + ".bmd6skl")
        if not skeleton.is_file():
            plan.fail("groups", name, "Missing skeleton for location damage")
            continue
        joints = [j for j, _ in skeleton_edit.joint_table(skeleton.read_bytes())]
        required = {joints[0], *(j for j in joints if re.fullmatch(r"(?:d3_)?hips(?:_part\d+_md)?", j, re.I))}
        missing = required.difference(*groups.values())
        if missing:
            plan.fail("groups", name, "No damage group for " + ", ".join(sorted(missing)))
        volume = re.search(r'hitTestGroup\s+"head"\s*\{((?:[^{}]|\{[^{}]*\})*)\}', text)
        if bound & heads or volume or ("head" in groups and not bound):
            hit_joints = re.findall(r'([\w.-]+)\s*\{', volume[1] if volume else "")
            if not set(groups.get("head", ())).intersection(hit_joints, joints):
                plan.fail("groups", name, "No shared head joint in skeleton, damage and hit-test groups")
            if bound - heads:
                plan.fail("groups", name, "Actor damage table omits the model's head")
        for table in sorted(bound & alternate.keys()):
            soft = alternate[table]
            hit = re.search(rf'hitTestGroup\s+"{re.escape(soft)}"\s*\{{((?:[^{{}}]|\{{[^{{}}]*\}})*)\}}', text)
            spheres = {joint for joint, radius in re.findall(
                r'([\w.-]+)\s*\{[^{}]*?\bradius\s+([.\d]+)', hit[1] if hit else "") if float(radius) > 0}
            if not spheres.intersection(groups.get(soft, ()), joints):
                plan.fail("groups", name, f"No shared {soft} joint for the alternate critical volume")
        plan.add("locations", name)
    for missing in sorted(links):
        plan.fail("groups", missing, "Missing actor model for location damage")


def route_bounds(data):
    """Validate the indices and capacities used by a 3.29 area cache."""
    if data[:6] != b"2SAA\x03\x1d":
        raise ValueError("Expected AAS version 3.29")
    offset = 394
    lumps = []
    # See snapmap-plus aas_edit.h for the fixed big-endian record layout.
    for size in (16, 12, 12, 4, 40, 44, 16, 12, 4, 16, 1, 132, 128, 128, 128, 56, 4, 4, 60, 24, 24, 12):
        if offset+4 > len(data):
            raise ValueError("Truncated AAS table")
        count, = struct.unpack_from(">I", data, offset)
        start = offset+4
        offset = start+size*count
        if offset > len(data):
            raise ValueError("Truncated AAS records")
        lumps.append((start, count))
    if offset != len(data):
        raise ValueError("Trailing AAS data")
    areas, count = lumps[5]
    clusters, nclusters = lumps[9]
    covered = set()
    for i in range(1, count):
        cluster, local = struct.unpack_from(">hH", data, areas+i*44+12)
        if cluster < 1 or cluster >= nclusters:
            raise ValueError(f"Area {i} has no valid module cluster")
        limit, = struct.unpack_from(">i", data, clusters+cluster*16+4)
        if local >= limit or (cluster, local) in covered:
            raise ValueError(f"Invalid cluster-local route index at area {i}")
        covered.add((cluster, local))
    incoming, outgoing = [0]*count, [0]*count
    reaches, n = lumps[4]
    for i in range(n):
        start, end = struct.unpack_from(">HH", data, reaches+i*40+6)
        if start >= count or end >= count:
            raise ValueError(f"Invalid route endpoint at record {i}")
        outgoing[start] += 1
        incoming[end] += 1
        if incoming[end] > 256 or outgoing[start] > 256:
            raise ValueError(f"Route {start} to {end} exceeds the 256-link area budget")
    return max(incoming, default=0), max(outgoing, default=0)
