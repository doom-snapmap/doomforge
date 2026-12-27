"""Combine animations for matching native instigator and target roles."""

from mounts.sdk.core.decl.decltext import parse, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.sdk.doom2016.anim import decltree as web
from mounts.sdk.doom2016.decls.build import kv
from mounts.sdk.doom2016.snapmap.stock import items


def _participants(source, donor):
    def key(row):
        return tuple(row.scalar(k) for k in ("type", "entityDef", "animSetName"))

    combined = list(items(donor))
    by_key = {key(row): row for row in combined}
    for row in items(source):
        prior = by_key.get(key(row))
        if prior is None:
            if unquote(row.scalar("type")) != "HELPER":
                raise SourceError(f"Incompatible forward cast role {key(row)}")
            combined.append(row)
            by_key[key(row)] = row
            continue
        if prior.scalar("attachJointName") != row.scalar("attachJointName"):
            raise SourceError(f"Conflicting attachment for sync participant {key(row)}")
    # Native clips may address a participant by index. Keep every donor index.
    source.children = [kv("num", len(combined))]
    for i, row in enumerate(combined):
        row = row.copy()
        row.key = f"item[{i}]"
        source.children.append(row)


def _extend_web(dest, extra, conductors, model):
    info = dest.find("props").find("modelInfos")
    known = {tuple(row.head): i for i, row in enumerate(info.children)}
    indices = {}
    for j, row in enumerate(extra.find("props").find("modelInfos").children):
        if web.unq(row.key) in conductors:
            row.head[0] = web.q(model)
        key = tuple(row.head)
        if key not in known:
            known[key] = len(info.children)
            info.children.append(row)
        indices[j] = known[key]

    states = dest.find("states")
    for state in extra.find("states").all("state"):
        if not states.find("state", state.name):
            states.children.append(state)
    groups = dest.find("subWebs")
    for group in extra.find("subWebs").all("subWeb"):
        old = groups.find("subWeb", group.name)
        for node in group.all("node"):
            if group.name == node.name == "null":
                continue
            if old and old.find("node", node.name):
                raise SourceError(f"Conflicting sync state {group.name}/{node.name}")
            for tree in node.find("blendTrees").all("tree"):
                i = tree.find("modelIndex")
                i.head[1] = str(indices[int(i.head[1])])
            if old:
                old.children.append(node)
        if old is None:
            groups.children.append(group)


def combine(stock, folder, primary, donor, donor_web):
    """A role pair chooses one conductor before looking up the animation state."""
    entity_path = folder / (primary + ".decl")
    entity = parse(entity_path.read_text(encoding="utf-8"))
    edit = entity.get("edit")
    for field in ("participants", "thirdPersonParticipants"):
        _participants(edit.get(field), donor.get(field))

    private = unquote(edit.scalar("renderModelInfo", "model"))
    base = unquote(donor.scalar("renderModelInfo", "model"))
    first = unquote(donor.scalar("firstPersonModelOverride")) or base
    path = folder / (private + ".decl")
    model = web.parse_text(path.read_text(encoding="utf-8"))
    init = model.find("init")
    expected = web.unq(init.value("mesh", '""'))
    chain = []
    mesh = None
    name = base
    while name and name not in chain:
        chain.append(name)
        inherited = web.parse_text(stock.text("md6def/" + name)).find("init")
        mesh = web.unq(inherited.value("mesh", '""'))
        if mesh:
            break
        name = web.unq(inherited.value("inherit", '""'))
    existing_base = web.unq(init.value("inherit", '""'))
    if first not in chain or not mesh or (expected and expected != mesh) or (not expected and existing_base != base):
        raise SourceError(f"Native first-person and observer conductors do not share {expected}: {chain}")
    if expected:
        init.children.remove(init.find("mesh"))
        init.children.insert(0, web.leaf("inherit", web.q(base)))
    path.write_text(web.write(model), encoding="utf-8")

    web_path = folder / (unquote(edit.scalar("animWeb")) + ".decl")
    tree = web.parse_text(web_path.read_text(encoding="utf-8"))
    _extend_web(tree, donor_web, {first, base}, private)
    web_path.write_text(web.write(tree), encoding="utf-8")
    if value := donor.scalar("onlyOrientIn2D"):
        edit.set("onlyOrientIn2D", value)
    entity_path.write_text(write(entity), encoding="utf-8")
