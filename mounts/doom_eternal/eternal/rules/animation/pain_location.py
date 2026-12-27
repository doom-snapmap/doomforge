"""Preserve location tags whose literal spelling changes DOOM 2016's pain selection."""
from __future__ import annotations

import re

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.core.decl.inherit import resolved
from mounts.doom_eternal.eternal.rules.animation.decltree import block, leaf, parse_text, q, unq, write


def source_locations(tree_of, actor):
    entity = resolved(tree_of, "entitydef", actor)
    name = unquote(entity.scalar("edit", "actorEditable", "entityDamageComponent", "entityDamage")) if entity else None
    damage = resolved(tree_of, "entitydamage", name) if name else None
    mappings = damage.find("edit", "hitTestGroupMappings") if damage else None
    zones = {}
    for mapping in mappings.children if mappings else ():
        hit = unquote(mapping.scalar("hitTestGroupName"))
        if hit:
            zone = unquote(mapping.scalar("damageGroupName")) or hit
            pain = unquote(mapping.scalar("painGroupName")) or hit
            zones.setdefault(zone, set()).add(pain)
    return zones


def bind_damage_locations(text, joints, pain_names):
    """Give a damage-only model the host's three location tables.

    A hit can name the actual child joint rather than the sphere joint. Match
    explicit damage regions first, then sphere owners, then the nearest
    grouped ancestor. The pelvis anchors the lower torso.
    """
    if "twitchGroup " in text or "damageGroup " not in text:
        return text
    model = parse_text(text)
    groups = model.find("jointGroups")
    regions = {g.name: g for g in groups.all("damageGroup")}
    assigned = {j.key.lower(): name for name, group in regions.items() for j in group.children}
    for hit in groups.all("hitTestGroup"):
        if hit.name in regions:
            for j in hit.children:
                if j.find("radius"):
                    assigned.setdefault(j.key.lower(), hit.name)
    if "gut" in regions:
        assigned.setdefault("hips", "gut")
    present = {j.key.lower() for group in regions.values() for j in group.children}
    for joint, parent in joints:
        key = joint.lower()
        if key not in assigned and parent >= 0:
            assigned[key] = assigned.get(joints[parent][0].lower())
        name = assigned.get(key)
        if name and key not in present:
            regions[name].children.append(leaf(joint))
    by_location = {}
    for name, group in regions.items():
        by_location.setdefault(pain_names.get(name, name), []).append(group)
    for kind in ("painGroup", "twitchGroup", "deathGroup"):
        if groups.find(kind):
            continue
        for location, sources in by_location.items():
            if len(sources) == 1:
                groups.children.append(leaf(kind, q(location), "=", "damageGroup", q(sources[0].name)))
            else:
                groups.children.append(block(kind, q(location), children=[j for g in sources for j in g.children]))
    return write(model)


def indexed(tree):
    return unq(tree.value("blendEq", "")).replace(" ", "").split("*")[0] == "anim[painIndex]"


def location_alias(models, web, zones):
    # The target substitutes chest for the literal gut. An ordinary private name reaches its tag matcher intact.
    if zones.get("gut") != {"gut"}:
        return None
    subwebs = parse_text(web).find("subWebs")
    trees = (tree for sub in subwebs.all("subWeb") for node in sub.all("node")
             for blends in node.all("blendTrees") for tree in blends.all("tree")) if subwebs else ()
    if not any(uses_gut(tree) for tree in trees):
        return None
    taken = set(re.findall(r"[\w]+", "\n".join([web, *models])))
    name = "eternal_pain_gut"
    while name in taken:
        name += "_"
    return name


def uses_gut(tree):
    location = tree.find("tagGroup", "location")
    return (indexed(tree) and location is not None and location.find("tag", "gut") is not None
            and any("gut" in a.value("tags", "").split() for anims in tree.all("anims") for a in anims.all("alias")))


def model_groups(groups, private_name):
    if not groups or not private_name:
        return
    has_pain = groups.find("painGroup", "gut") is not None
    for group in groups.children:
        if group.key == "painGroup" and group.name == "gut":
            group.head[1] = q(private_name)
        if len(group.head) == 5 and group.head[2:4] == ["=", "painGroup"] and unq(group.head[4]) == "gut":
            group.head[4] = q(private_name)
    if not has_pain and groups.find("damageGroup", "gut"):
        groups.children.append(leaf("painGroup", q(private_name), "=", "damageGroup", q("gut")))


def share_falter_locations(web):
    """Map a single full-body recoil onto the host's per-location pain selector."""
    from copy import deepcopy
    normal = web.find("subWeb", "falter")
    heavy = web.find("subWeb", "falter_heavy")
    if not normal or not heavy:
        return
    for node in heavy.all("node"):
        source = normal.find("node", node.name)
        source_trees = source.find("blendTrees") if source else None
        peers = source_trees.find("tree") if source_trees else None
        group = peers.find("tagGroup", "location") if peers else None
        trees = node.find("blendTrees")
        if not group or not trees or not indexed(peers):
            continue
        locations = [t.name for t in group.all("tag")]
        for tree in trees.all("tree"):
            anims = tree.find("anims")
            # Rate multipliers are still present before the host strips
            # undriven scalars. Preserve them for the shared equation pass.
            equation = unq(tree.value("blendEq", ""))
            if (not anims or not locations or tree.find("tagGroup")
                    or not re.fullmatch(r"anim0(?:\s*\*\s*\w+)*", equation)):
                continue
            aliases = list(anims.all("alias"))
            if len(aliases) != 1 or aliases[0].find("tags"):
                continue
            tree.find("blendEq").head[1] = q(equation.replace("anim0", "anim[ painIndex ]", 1))
            tree.children.insert(tree.children.index(anims), deepcopy(group))
            anims.children.remove(aliases[0])
            for name in locations:
                alias = deepcopy(aliases[0])
                alias.children.append(leaf("tags", name))
                anims.children.append(alias)


def web_tags(tree, private_name):
    # CheckPainAnim requests a destination injury even for an actor
    # with no injured variants. Keep all authored location choices.
    if indexed(tree) and tree.find("tagGroup", "location") and not tree.find("tagGroup", "injuredState"):
        anims = tree.find("anims")
        if anims:
            tree.children.insert(tree.children.index(anims), block(
                "tagGroup", q("injuredState"), children=[leaf("tag", q("not_injured"), 0)]))
            for alias in anims.all("alias"):
                tags = alias.find("tags")
                if tags:
                    tags.head.append("not_injured")
                else:
                    alias.children.append(leaf("tags", "not_injured"))
    if not private_name or not uses_gut(tree):
        return
    for group in tree.all("tagGroup"):
        if group.name != "location":
            continue
        for tag in group.all("tag"):
            if tag.name == "gut":
                tag.head[1] = q(private_name)
    for anims in tree.all("anims"):
        for alias in anims.all("alias"):
            for tags in alias.all("tags"):
                tags.head[1:] = [private_name if name == "gut" else name for name in tags.head[1:]]
