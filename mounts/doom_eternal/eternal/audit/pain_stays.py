"""Compare recorded pain-node stays with the bound md6 joints, tagged clips and authored exit blend.

Run with `python -m doomforge.eternal.audit.pain_stays MOD DEMON RECORDING`. Arm the inspector with
anim and damage and request the `painIndex`, `staggerRate` and `staggerTimescale` scalars for clip selection and rate.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from mounts.sdk.core import package, paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.anim.anim_r1 import HDR_U16, R, parse_container
from mounts.sdk.doom2016.model.skeleton_edit import joint_table
from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.doom_eternal.eternal.audit.core import Mod
from mounts.doom_eternal.eternal.emit.base import load_recipe
from mounts.doom_eternal.eternal.read.decls import EternalDecls
from mounts.doom_eternal.eternal.read.md6def import md6_chain
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
from mounts.doom_eternal.eternal.rules.animation.pain_location import indexed, location_alias, source_locations, uses_gut
from mounts.doom_eternal.eternal.rules.model.animation import _parse_eternal_normalized_bytes


def joint_groups(md6, joints):
    """The first matching group in each category owns the joint, as in the md6 group lookup."""
    groups = {}
    section = md6.find("jointGroups")
    for group in section.children if section else ():
        if group.block:
            members = {row.key for row in group.children if row.key in joints}
        elif len(group.head) == 5 and group.head[2] == "=":
            members = groups.get((group.head[3], unq(group.head[4])), set())
        else:
            continue
        groups[group.key, group.name] = members
    owners = {}
    for (kind, name), members in groups.items():
        if kind in ("damageGroup", "painGroup"):
            for joint in members:
                owners.setdefault((kind, joint), name)
    return owners


def pain_tree(node):
    trees = node.find("blendTrees")
    for tree in trees.all("tree") if trees else ():
        if indexed(tree):
            return tree
    return None


class PainStays:
    @classmethod
    def from_source(cls, folder, demon):
        recipe = load_recipe(demon)
        result = cls(folder, recipe["entity"]["entitydef"])
        source = EternalDecls(paths.inventory(demon))
        table = json.loads(paths.resolve(recipe["animlayer_table"], demon).read_bytes())
        chain = md6_chain(lambda n: source.text("md6def", n) if source.has("md6def", n) else None, table["primary_md6def"])
        owners = joint_groups(parse_text(chain[0][1]), set(result.joints))
        result.source_owners = owners
        result.source_zones = source_locations(lambda k, n: source.tree(k, n) if source.has(k, n) else None,
                                               package.load(demon).source["entity"])
        web_text = source.text("animweb", table["animweb"])
        alias = location_alias([text for _, text in chain], web_text, result.source_zones)
        encoded = alias is not None and any(v == alias for (kind, _), v in result.owners.items() if kind == "painGroup")
        result.decode_location = {alias: "gut"} if encoded else {}
        for joint, group in owners.items():
            actual = result.owners.get(joint)
            if (result.decode_location.get(actual, actual) if joint[0] == "painGroup" else actual) != group:
                raise ValueError(f"{demon} {joint}: emitted group differs from Eternal {group!r}")
        web = parse_text(web_text)
        source_nodes = {(sub.name, n.name): (n, t) for sub in web.find("subWebs").all("subWeb") for n in sub.all("node")
                        if (t := pain_tree(n)) is not None}
        if source_nodes.keys() != result.nodes.keys():
            missing = sorted(source_nodes.keys() - result.nodes.keys())
            extra = sorted(result.nodes.keys() - source_nodes.keys())
            raise ValueError(f"{demon} pain nodes differ from Eternal: missing {missing}, extra {extra}")
        assets = {r["name"]: r for r in source.assets}
        clips = set()
        names = NameMap(result.view.salt)
        for key, (node, tree) in result.nodes.items():
            original, original_tree = source_nodes[key]
            rename = encoded and uses_gut(original_tree)
            if end_frames(original, key[0]) != end_frames(node, key[0]):
                raise ValueError(f"{demon} {key}: end-relative exit differs from Eternal")
            for old, new in zip(original_tree.find("anims").all("alias"), tree.find("anims").all("alias"), strict=True):
                clip = unq(old.value("name"))
                local = names.salted(clip)
                source_tags = set(old.value("tags", "").split())
                expected_tags = {alias if rename and tag == "gut" else tag for tag in source_tags}
                if local != unq(new.value("name")) or set(new.value("tags", "").split()) != expected_tags:
                    raise ValueError(f"{demon} {key}: clip or location tags differ from Eternal {clip}")
                if clip not in clips:
                    body = paths.object_file(assets[clip]["body"]["object"]).read_bytes()
                    frames = _parse_eternal_normalized_bytes(body)["blob"]
                    if clip_length(frames, "<") != result.length(local):
                        raise ValueError(f"{demon} {key}: frame count or rate differs from Eternal {clip}")
                    clips.add(clip)
        result.source = {"groups_by_joint": len(owners), "nodes": len(result.nodes), "clips": len(clips)}
        return result

    def __init__(self, folder: Path, entity: str):
        mod = Mod(folder)
        self.entity = entity
        self.view = mod.view
        self.source_zones = None
        self.decode_location = {}

        def decl(kind, name):
            text = self.view.text(f"generated/decls/{kind}/{name}.decl")
            if text is None:
                raise ValueError(f"missing {kind}/{name}")
            return text

        actor = parse(decl("entitydef", mod.ref(entity)))
        behavior = actor.scalar("edit", "aiEditable", "behaviors", "decl")
        monster_type = parse(decl("aibehavior", unquote(behavior))).scalar("edit", "monsterType") if behavior else None
        self.monster_type = unquote(monster_type) if monster_type else None
        model = unquote(actor.scalar("edit", "renderModelInfo", "model"))
        web = unquote(actor.scalar("edit", "aiConstants", "animation", "animWebs", "animWebs[0]"))
        md6 = parse_text(decl("md6def", model))
        mesh = unq(md6.find("init").value("mesh"))
        skeleton = self.view.path("generated/skeleton/" + mesh.removesuffix(".md6mesh") + ".bmd6skl")
        if skeleton is None:
            raise ValueError(f"missing skeleton for {mesh}")
        self.joints = [name for name, _ in joint_table(skeleton.read_bytes())]
        self.owners = joint_groups(md6, set(self.joints))
        self.nodes = {}
        self.passthrough = {}
        self.clips = {}
        web_tree = parse_text(decl("animweb", web))
        for sub in web_tree.find("subWebs").all("subWeb"):
            for node in sub.all("node"):
                props = node.find("props")
                if props and "AW_CF_PASSTHROUGH" in props.value("customFlags", "").split():
                    edges = node.find("edges")
                    self.passthrough[sub.name, node.name] = [self.destination(edge, sub.name)
                                                            for edge in edges.all("edge")] if edges else []
                tree = pain_tree(node)
                if tree is not None:
                    self.nodes[sub.name, node.name] = node, tree

    def tags_for_hit(self, hit):
        joints = {self.joints[i] for i in hit.get("joints", []) if isinstance(i, int) and 0 <= i < len(self.joints)}
        if not joints:
            zones = hit.get("zones", [])
            joints = {joint for (kind, joint), zone in self.owners.items() if kind == "damageGroup" and zone in zones}
        groups = {self.owners.get(("painGroup", joint), self.owners.get(("damageGroup", joint))) for joint in joints}
        groups.discard(None)
        # Both renderers use chest for gut. The stock Revenant also treats each gun as its arm.
        if "gut" in groups:
            groups.remove("gut")
            groups.add("chest")
        for side in ("left", "right"):
            gun = f"{side}_gun"
            if gun in groups and self.monster_type in (None, "AI_MONSTER_REVENANT"):
                groups.add(f"{side}_arm")
                if self.monster_type:
                    groups.remove(gun)
        return groups

    def length(self, clip):
        if clip not in self.clips:
            path = self.view.path("cooked/anim/" + clip.removesuffix(".md6anim") + ".bmd6anim")
            if path is None:
                raise ValueError(f"missing pain clip {clip}")
            self.clips[clip] = clip_length(parse_container(path.read_bytes())["blob"], ">")
        return self.clips[clip]

    def source_tags(self, hit):
        zones = {z for z in hit.get("zones", ()) if z}
        if not zones:
            zones = {self.source_owners.get(("damageGroup", self.joints[i])) for i in hit.get("joints", ())
                     if isinstance(i, int) and 0 <= i < len(self.joints)}
            zones.discard(None)
        return {tag for zone in zones for tag in self.source_zones.get(zone, {zone})}

    @staticmethod
    def destination(edge, subweb):
        return unq(edge.value("toSubWeb", "")) or subweb, unq(edge.value("toState", ""))

    def exits(self, destination):
        pending = [destination]
        visited = set()
        while pending:
            key = pending.pop()
            if key not in visited:
                visited.add(key)
                pending.extend(self.passthrough.get(key, ()))
        return sorted("/".join(key) for key in visited)

    def expectation(self, subweb, node, tree, hit, selection, samples, entry_frame, *, source=False):
        location = self.source_tags(hit) if source else self.tags_for_hit(hit)
        factors = unq(tree.value("blendEq")).replace(" ", "").split("*")[1:]
        rate = 1
        for factor in factors:
            values = samples.get(factor, set())
            if len(values) != 1 or next(iter(values)) <= 0:
                rate = None
                break
            rate *= next(iter(values))
        choices = tree.find("anims").all("alias")
        candidates = []
        for i, alias in enumerate(choices):
            tags = set(alias.value("tags", "").split())
            if source:
                tags = {self.decode_location.get(t, t) for t in tags}
            if selection is not None:
                if i != selection:
                    continue
            elif location and not tags.intersection(location):
                continue
            clip = unq(alias.value("name"))
            frames, fps = self.length(clip)
            for destination, start in end_frames(node, subweb):
                candidates.append({"alias": i, "clip": clip, "tags": sorted(tags),
                                   "exits": self.exits(destination),
                                   "frames": frames, "fps": fps, "start_before_end": start, "rate": rate,
                                   "expected_ms": round(1000 * max(0, frames - 1 - start - entry_frame) / (fps * rate), 3)
                                   if rate else None})
        return sorted(location), candidates

    def compare(self, events):
        events = [e for e in events if e.get("rel") == "self"]
        names = {e["ent"]["name"] for e in events if (e.get("ent") or {}).get("name")}
        # Older inspectors left the target off scalar samples. Only one named actor can own them unambiguously.
        scalar_owner = next(iter(names)) if len(names) == 1 else None
        actors = {}
        for e in events:
            actor = e.get("ent") or {}
            definition = actor.get("def", "")
            if definition.startswith("mods/"):
                definition = definition.split("/", 2)[-1]
            if definition and definition != self.entity:
                continue
            name = actor.get("name") or (scalar_owner if e["kind"] == "anim.scalars" else None)
            actors.setdefault(name, []).append(e)
        return sorted((dict(actor=name, **row) for name, stream in actors.items() for row in self._compare_actor(stream)),
                      key=lambda row: row["start"])

    def _compare_actor(self, events):
        rows = []
        hits = []
        previous = None
        samples = {}
        reaction = None
        for e in events:
            kind = e.get("kind")
            if kind == "dmg.in":
                if hits and hits[-1].get("f") != e.get("f"):
                    hits.clear()
                hits.append(e)
            elif kind == "pain.set":
                frame = e.get("f")
                impacts = [h for h in hits if frame is not None and h.get("f") in (frame - 1, frame)]
                reaction = frame, {key: [v for h in impacts for v in h.get(key, [])] for key in ("zones", "joints")}
                hits.clear()
            elif kind == "anim.scalars" and previous and (e.get("subweb"), e.get("node")) == previous[0]:
                for name, value in e.get("values", {}).items():
                    if isinstance(value, (int, float)) and math.isfinite(value):
                        samples.setdefault(name, set()).add(value)
            elif kind == "anim.node":
                key = e.get("subweb"), e.get("node")
                transition = e.get("start") if isinstance(e.get("start"), (float, int)) else e["t"]
                restarted = previous and e.get("start") is not None and transition != previous[1]
                if previous and (key != previous[0] or restarted):
                    old, start, source, entry_frame = previous
                    node, tree = self.nodes[old]
                    indices = samples.get("painIndex", set())
                    index = next(iter(indices)) if len(indices) == 1 else None
                    selection = int(index) if index is not None and index == int(index) else None
                    tags, candidates = self.expectation(old[0], node, tree, source, selection, samples, entry_frame)
                    observed_exit = "/".join(part for part in key if part)
                    exits = [c for c in candidates if observed_exit in c["exits"]]
                    durations = {c["expected_ms"] for c in exits}
                    expected = next(iter(durations)) if len(durations) == 1 and len(indices) <= 1 else None
                    observed = transition - start
                    row = {"node": "/".join(old), "start": start, "end": transition, "observed_ms": observed,
                                 "hit": source, "location_tags": tags, "painIndex": selection,
                                 "exit": observed_exit, "end_relative_exit": bool(exits), "expected_ms": expected,
                                 "delta_ms": round(observed - expected, 3) if expected is not None else None,
                                 "selected_location_agrees": (any(set(tags).intersection(c["tags"]) for c in candidates)
                                                              if selection is not None and tags and candidates else None),
                                 "candidates": exits or candidates}
                    if getattr(self, "source_zones", None) is not None:
                        source_tags, choices = self.expectation(old[0], node, tree, source, None, samples, entry_frame, source=True)
                        choices = [c for c in choices if observed_exit in c["exits"] and source_tags]
                        source_times = {c["expected_ms"] for c in choices}
                        source_ms = next(iter(source_times)) if len(source_times) == 1 else None
                        row.update(source_location_tags=source_tags, source_expected_ms=source_ms,
                                   source_delta_ms=round(observed - source_ms, 3) if source_ms is not None else None,
                                   source_clips=sorted({c["clip"] for c in choices}))
                    rows.append(row)
                if not previous or previous[0] != key or restarted:
                    hit = {}
                    if reaction and isinstance(e.get("f"), int) and reaction[0] in (e["f"] - 1, e["f"]):
                        hit = reaction[1]
                    previous = (key, transition, hit, max(0, e.get("start_frame") or 0)) if key in self.nodes else None
                    if key in self.nodes:
                        reaction = None
                    samples = {}
        return rows


def clip_length(blob, endian):
    header = dict(zip(HDR_U16, R(endian).u16a(blob, 0xC, len(HDR_U16))))
    return header["numFrames"], header["frameRate"]


def end_frames(node, subweb):
    result = []
    edges = node.find("edges")
    for edge in edges.all("edge") if edges else ():
        blend = edge.find("blendParms")
        if blend and blend.find("sourceEndRelative") is not None:
            result.append((PainStays.destination(edge, subweb), int(blend.value("sourceStartFrame", "0"))))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mod", type=Path)
    parser.add_argument("demon", help="the Doomforge recipe name")
    parser.add_argument("recording", type=Path)
    args = parser.parse_args()
    recording = json.loads(args.recording.read_bytes())
    events = recording if isinstance(recording, list) else recording["events"]
    stays = PainStays.from_source(args.mod, args.demon)
    print(json.dumps({"source": stays.source, "stays": stays.compare(events)}, indent=2))
