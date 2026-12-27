"""Qualify Doom 3 base campaign actor definitions without writing source assets.

The base declarations use two inheritance trees. Entity fields select a model
and optional head. Model declarations select a mesh, skin and inherited takes.
The roster lists design choices separately from the mounted evidence.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import re

from mounts.doom3.doom3 import read
from mounts.doom3.doom3.md5 import SCALE
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.doom2016.snapmap import contract, stock, traversal
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.local_paths import resolve_local_path


ROSTER = Path(__file__).resolve().parents[1] / "packages/demons/doom3-roster.json"


def vector(value):
    xyz = tuple(map(float, value.split()))
    if len(xyz) != 3 or not all(map(math.isfinite, xyz)):
        raise ValueError(f"Expected three finite components in {value!r}")
    return xyz


def clip_bounds(fields):
    if "mins" in fields or "maxs" in fields:
        lo, hi = vector(fields["mins"]), vector(fields["maxs"])
    else:
        width, depth, height = vector(fields["size"])
        lo = (-width / 2, -depth / 2, 0)
        hi = (width / 2, depth / 2, height)
    if any(a >= b for a, b in zip(lo, hi)):
        raise ValueError("An actor needs positive clip dimensions")
    return tuple(tuple(x * SCALE for x in point) for point in (lo, hi))


def _curve(value, points):
    for (x, a), (y, b) in zip(points, points[1:]):
        if value <= y:
            return round(a + (b-a) * (value-x) / (y-x))
    return round(points[-1][1] * value / points[-1][0])


def health(hp, boss=False):
    """Proposed balance, inferred. Anchor common light, heavy and elite tiers.

    The boss band uses the campaign boss HP extrema and the requested
    SnapMap boss budget. Keep all other actors on one monotonic scale.
    """
    if not math.isfinite(hp) or hp <= 0:
        raise ValueError("Expected positive source health")
    if boss:
        return _curve(hp, [(0, 0), (800, 6000), (4000, 15000)])
    return max(1, _curve(hp, [(0, 0), (20, 75), (80, 150), (900, 1800), (1000, 2500)]))


def damage(value, source_player_hp, player_hp=100):
    """Preserve the fraction of a full, unarmored player hit before map buffs."""
    if not all(math.isfinite(x) and x > 0 for x in (source_player_hp, player_hp)) or not (0 <= value < math.inf):
        raise ValueError("Invalid damage or player health")
    return value * player_hp / source_player_hp


def _skins(mount):
    for name in mount.names:
        if name.endswith((".skin", ".def")):
            for key, body in read.blocks(read.uncomment(mount.text(name)).replace("\\", "/"), "skin"):
                yield key, {a.lower(): b.lower() for a, b in re.findall(
                    r'(?m)^[ \t]*"?([^\s"]+)"?[ \t]+"?([^\s"]+)"?', body) if a.lower() != "model"}


def visible(materials, mapping):
    result = []
    for shader in materials:
        target = mapping.get(shader.lower(), mapping.get("*", shader))
        if target.lower() not in ("textures/common/nodraw", "textures/common/shadow"):
            result.append(target)
    return result


@dataclass(frozen=True)
class Rig:
    names: tuple[str, ...]
    materials: tuple[str, ...]
    hierarchy: tuple[tuple[str, int], ...]


class Catalog:
    def __init__(self, mount):
        self.mount = mount
        text = "\n".join(mount.text(name) for name in mount.names
                         if name.startswith("def/") and name.endswith(".def"))
        self.defs = read.entities(text)
        self.models = dict(read.blocks(read.uncomment(text), "model"))
        self.skins = dict(_skins(mount))
        self.scripts = {}
        self.script_effects = {}
        for name in mount.names:
            if not name.endswith(".script"):
                continue
            script = read.uncomment(mount.text(name)).lower()
            for obj in re.findall(r'\bobject\s+(\w+)', script):
                self.scripts[obj] = name
            # References are evidence of available damage, not execution.
            self.script_effects[name] = {s for s in re.findall(r'"((?:melee|damage)_\w+)"', script)
                                         if "damage" in self.defs.get(s, {})}
        self.rigs = {}
        self.clips = {}

    def model(self, name, chain=()):
        name = name.lower()
        if name in chain:
            raise ValueError(f"Cyclic Doom 3 model inheritance at {name}")
        if name not in self.models:
            raise ValueError(f"No Doom 3 model declaration for {name}")
        body = self.models[name]
        inherit = re.search(r'(?im)^\s*inherit\s+"?([\w/.-]+)', body)
        parent = self.model(inherit[1], (*chain, name)) if inherit else None
        # The shared model reader takes one path token. Keep quoted or spaced
        # comma lists together before parsing the actor's frame block.
        body = re.sub(r'(?i)\.md5anim"?\s*,\s*"?', '.md5anim,', body)
        model = read.model(body, parent)
        if name == "monster_zombie_hellgrowth" and model.mesh not in self.mount.members and parent:
            from .hellgrowth import GROWTH
            return replace(model, mesh=parent.mesh, attachment=GROWTH)
        return model

    def mesh(self, model):
        mesh = self.mount.mesh(model.mesh)
        if model.attachment:
            from .hellgrowth import attach
            return attach(mesh, self.mount.read(model.attachment))
        return mesh

    def rig(self, model):
        key = (model.mesh, model.attachment)
        if key not in self.rigs:
            mesh = self.mesh(model)
            names = tuple(j.casefold() for j in mesh.joints)
            self.rigs[key] = Rig(names, tuple(mesh.materials), tuple(zip(names, mesh.parents)))
        return self.rigs[key]

    def hierarchy(self, path):
        if path in getattr(self.mount, "binary", {}):
            clip = self.mount.motion(path)
            return tuple(zip(map(str.casefold, clip.joints), clip.parents))
        if path not in self.clips:
            text = self.mount.text(path)
            block = re.search(r'\bhierarchy\s*\{([^}]*)}', text)
            if not block:
                raise ValueError(f"No MD5 hierarchy in {path}")
            self.clips[path] = tuple((n.casefold(), int(p)) for n, p in re.findall(
                r'"([^"]+)"\s+(-?\d+)', read.uncomment(block[1])))
        return self.clips[path]

    def inspect_model(self, model, skin=""):
        rig = self.rig(model)
        skin = read.key(skin or model.skin).removesuffix(".skin")
        if skin and skin not in self.skins:
            raise ValueError(f"Missing skin {skin}")
        draws = visible(rig.materials, self.skins.get(skin, {}))
        if not draws:
            raise ValueError(f"No visible surfaces on {model.mesh}")
        missing, mismatch = [], []
        for name, anim in model.anims.items():
            for path in anim.path.split(","):
                if path not in self.mount.members:
                    missing.append(name)
                elif self.hierarchy(path) != rig.hierarchy:
                    mismatch.append(name)
        return dict(mesh=model.mesh, archive=self.mount.archive(model.mesh), skin=skin,
                    joints=len(rig.names), draws=len(draws), clips=len(model.anims),
                    missing=missing, mismatched=mismatch, equipment=sorted({
                        s for s in draws if "/weapons/" in s or "sheild" in s or "shield" in s}))

    def inspect(self, name):
        fields = self.defs[name]
        model = self.model(fields["model"])
        body = self.inspect_model(model, fields.get("skin_xray") or fields.get("skin"))
        if model.attachment:
            body["reconstructed_with"] = model.attachment
        joints = self.rig(model).names
        head = None
        if ref := fields.get("def_head"):
            socket = fields.get("head_joint") or fields.get("joint_head")
            if not socket or socket.casefold() not in joints:
                raise ValueError(f"Cannot attach {ref} to {socket} on {name}")
            ref = ref.lower()
            child = self.model(ref if ref in self.models else self.defs[ref]["model"])
            head = self.inspect_model(child, fields.get("skin_head_xray"))
            head["socket"] = socket
            head["controls"] = {k.split()[1]: dst for k, dst in fields.items()
                                if k.startswith("copy_joint ") and k.split()[1] in joints
                                and dst.lower() in self.rig(child).names}
        lo, hi = clip_bounds(fields)
        shots = {v.lower() for k, v in fields.items() if k.startswith("def_projectile") and v}
        effects = {arg.lower() for anim in model.anims.values() for _, op, arg in anim.commands
                   if op in ("melee", "attack_begin") and arg}
        obj = fields.get("scriptobject", "").lower()
        script = self.scripts.get(obj)
        effects.update(self.script_effects.get(script, ()))
        effects.update(v.lower() for k, v in fields.items()
                       if k.startswith("def_") and v.lower().startswith(("melee_", "damage_")))
        for k, v in fields.items():
            if k.startswith("def_attack") and v:
                stem = re.sub(r"(?:_\d+)?\.prt$", "", v.lower())
                sub = self.defs.get(stem, {})
                if sub.get("def_damage"):
                    effects.add(sub["def_damage"].lower())
            if k == "snd_pickup" and v and "damage_vagaryobject" in self.defs:
                effects.add("damage_vagaryobject")
        velocities = {}
        for projectile in sorted(shots):
            data = self.defs[projectile]
            if "velocity" in data:
                velocities[projectile] = [x * SCALE for x in vector(data["velocity"])]
            effects.update(data[k].lower() for k in ("def_damage", "def_splash_damage") if data.get(k))
        player = float(self.defs["player_base"]["health"])
        hits, unresolved = {}, []
        for effect in sorted(effects):
            item = self.defs.get(effect, {})
            if "damage" in item:
                hits[effect] = damage(float(item["damage"]), player)
            else:
                unresolved.append(effect)
        hostile_def = None
        source_hp = int(fields["health"])
        friendly_hp = None
        if fields.get("team") == "0":
            for cand_name, cand_fields in sorted(self.defs.items()):
                if not cand_name.startswith("monster_") or cand_fields.get("team") != "1":
                    continue
                if "model" not in cand_fields or "health" not in cand_fields:
                    continue
                try:
                    if self.model(cand_fields["model"]).mesh == body["mesh"]:
                        hostile_def = cand_name
                        friendly_hp = source_hp
                        source_hp = int(cand_fields["health"])
                        break
                except (KeyError, FileNotFoundError, ValueError):
                    continue
        fallback_hits = {}
        if not shots and not hits:
            fallback_hits = {
                "melee_seeker_contact": damage(6.0, player),
                "melee_seeker_dive": damage(10.0, player),
            }
            hits = dict(fallback_hits)
        row = dict(body=body, head=head, total_joints=len(joints)+(head["joints"] if head else 0),
                   scriptobject=obj, script=script, team=fields.get("team"),
                   emitted_team="hostile",
                   bounds=[lo, hi], offset=[v * SCALE for v in model.offset], health=source_hp,
                   melee_range=float(fields.get("melee_range", 0)) * SCALE,
                   fly_offset=float(fields.get("fly_offset", 0)) * SCALE,
                   projectiles=sorted(shots), velocity=velocities, damage=hits, unresolved_damage=unresolved,
                   attached={k: v for k, v in fields.items() if k.startswith("def_attach") and v},
                   death_drops={k: v for k, v in fields.items() if k.startswith("def_dropdeathitem") and v})
        if hostile_def is not None:
            row["hostile_definition"] = hostile_def
            row["friendly_health"] = friendly_hp
        if fallback_hits:
            row["fallback_damage"] = fallback_hits
        return row


def campaign_counts(mount):
    """Count literal single-player placements separately from script spawns."""
    counts = Counter()
    for path in mount.names:
        if re.fullmatch(r"maps/game/[^/]+\.map", path):
            counts.update(re.findall(rb'(?m)^\s*"classname"\s*"(\w+)"', mount.read(path).lower()))
    return {key.decode("ascii"): n for key, n in counts.items()}


def qualify(mount, index=None, *, catalog=None, packages=None):
    catalog = catalog or Catalog(mount)
    roster = json.loads(ROSTER.read_text(encoding="ascii"))
    counts = campaign_counts(mount)
    rows, issues = {}, []
    hosts = {k: d for k, d in stock.read(index).items() if d.placeable_row} if index else {}
    if packages is None:
        from mounts.sdk.core.package import load_mod
        packages = [p for p in load_mod("doom3-demons").packages if not p.source.get("campaign")]
    for pkg in packages:
        slot, slug = pkg.target["slot"], pkg.target["slug"]
        name, parent, _ = roster[slug]
        if name != pkg.source["entity"] or parent != pkg.source["archetype"]:
            raise ValueError(f"Roster mismatch for {slug}")
        flies = parent == "flight" or pkg.source.get("flight", False)
        try:
            row = catalog.inspect(name)
            row.update(definition=name, parent=parent, placements=counts.get(name, 0),
                       target_health=health(row["health"], parent == "boss"))
            rows[slug] = row
            if row["scriptobject"] and not row["script"]:
                issues.append(f"{slug} has no definition for script object {row['scriptobject']}")
            if row["total_joints"] > 248:
                issues.append(f"{slug} needs a reduced joint palette")
            for part in ("body", "head"):
                rig = row[part]
                if rig and (rig["missing"] or rig["mismatched"]):
                    issues.append(f"{slug} has incompatible or missing {part} clips")
            if row["unresolved_damage"]:
                issues.append(f"{slug} has unresolved damage definitions")
            if hosts:
                facts = contract.Facts(parent == "boss", flies,
                                       bool(row["projectiles"]), row["target_health"])
                donor = contract.choose_standin(facts, hosts)
                row.update(standin=donor.entitydef, number=contract.number_for(slot))
                if parent in ("ground", "boss") and not flies:
                    size = tuple(b-a for a, b in zip(*row["bounds"]))
                    row["aas"] = traversal.profile(index, size, None).aas
        except (KeyError, FileNotFoundError, ValueError) as exc:
            issues.append(f"{slug} ({name}): {exc}")
    other = {}
    bodies = {row["body"]["mesh"] for row in rows.values()}
    for name in sorted(set(catalog.defs) - {v[0] for v in roster.values()}):
        monster = name.startswith("monster_")
        if not monster and name not in counts:
            continue
        data = catalog.defs[name]
        try:
            model = catalog.model(data.get("model", ""))
            if not monster and model.mesh not in bodies:
                continue
            rig = catalog.rig(model)
            reason = "same body" if model.mesh in bodies else "other body"
            other[name] = dict(placements=counts.get(name, 0), mesh=model.mesh,
                               health=data.get("health"), team=data.get("team"),
                               joints=len(rig.names), status=reason if data.get("health") else "no health")
        except (FileNotFoundError, ValueError) as exc:
            if monster:
                other[name] = dict(placements=counts.get(name, 0), status=str(exc))
    return dict(members=rows, issues=issues, other=other)


if __name__ == "__main__":
    with read.Mount(SOURCE.locate()) as source:
        report = qualify(source, StockIndex(resolve_local_path("DOOM_INSTALL")))
    print(json.dumps(report, indent=2))
    raise SystemExit(int(bool(report["issues"])))
