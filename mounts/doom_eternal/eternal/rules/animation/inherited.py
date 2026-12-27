"""Materialize the converted model of a variant before binding damage, gore and leg joints.

The entity can select an MD6 with only overrides. Both the editor and the
runtime body need the same mesh. The host's location and FX checks need the
complete groups and _info on that model, including any intermediate delta.
"""

from mounts.sdk.doom2016.anim.decltree import parse_text, q, write
from mounts.doom_eternal.eternal.read.md6def import md6_chain, md6_inherit


def _key(section, node):
    if section == "aliases":
        return node.key, node.value("name")
    if section in ("meshKits", "init"):
        return node.key
    return node.key, node.name


def _merge_clip(parent, child):
    """Inherit by frame and row, retaining all duplicates at the winning depth.

    VK 13954591 1416d7680 / 1416d9920. Resolve Eternal's fractional frames
    before rounding. A control at 0.9977 and an effect at 1.0 may share a row.
    """
    def position(event):
        return float(event.value("frame")), int(event.value("row"))

    if any(event.key != "event" or event.value("frame") is None or event.value("row") is None
           for clip in (child, parent) for event in clip.children):
        return child
    occupied = {position(event) for event in child.children}
    child.children.extend(event for event in parent.children if position(event) not in occupied)
    return child


def _overlay(base, child):
    """Overlay groups, individual tags within _info and individual clip events."""
    index = {_key(base.key, n): i for i, n in enumerate(base.children)}
    for node in child.children:
        if base.key == "init" and node.key == "inherit":
            continue
        key = _key(base.key, node)
        if key not in index:
            index[key] = len(base.children)
            base.children.append(node)
        elif base.key == "props" and node.key == "prop" and node.name == "_info":
            _overlay(base.children[index[key]], node)
        elif base.key == "events" and node.key == "anim":
            base.children[index[key]] = _merge_clip(base.children[index[key]], node)
        else:
            base.children[index[key]] = node


def _remaps(emitter):
    """The owning behavior's replacements apply to inherited clips too."""
    from mounts.sdk.core.decl.decltext import unquote
    from mounts.sdk.core.decl.inherit import resolved
    from mounts.doom_eternal.eternal.read.decls import EternalDecls
    from mounts.doom_eternal.eternal.rules.chassis.names import read

    src = EternalDecls(emitter.inventory_path)
    def tree(kind, name):
        return src.tree(kind, name) if src.has(kind, name) else None

    names = read(emitter.recipe["demon"], emitter.recipe, tree)
    edit = resolved(tree, "aibehavior", names.behavior)
    rows = edit.find("edit", "declRemaps", "damageRemaps")
    if rows is None:
        return {}
    pairs = {}
    for i in range(int(rows.scalar("num") or 0)):
        row = rows.get(f"item[{i}]")
        source, target = (unquote(row.scalar(key) or "") for key in ("sourceDecl", "targetDecl"))
        if not source or not target or not src.has("damage", target):
            raise ValueError(f"incomplete damage remap on {names.behavior}")
        key = emitter.names.salted(source)
        if key in pairs:
            raise ValueError(f"ambiguous damage remap on {names.behavior}: {source}")
        pairs[key] = emitter.names.salted(target)
    return pairs


def _map_damage(node, pairs, counts):
    if node.key == "event":
        for arg in node.all("damage"):
            if arg.name in pairs:
                source = arg.name
                arg.head[1] = q(pairs[source])
                counts[source] = counts.get(source, 0) + 1
    for child in node.children:
        if child.block:
            _map_damage(child, pairs, counts)


def flatten(chain, engine_tags=(), *, damage=None, counts=None, resolved_events=False):
    """Child-first MD6 chain. Only fully local ancestors may be inlined."""
    if md6_inherit(chain[-1][1]):
        raise ValueError(f"incomplete model chain for {chain[0][0]}")
    model = parse_text(chain[-1][1])
    for _, text in reversed(chain[:-1]):
        child = parse_text(text)
        for section in child.children:
            before = model.find(section.key)
            if before is None:
                model.children.append(section)
            elif resolved_events and section.key == "events":
                # Build already resolved the raw event ancestry. Sync edits and
                # conversion trims on that result must survive binding unaltered.
                model.children[model.children.index(before)] = section
            else:
                _overlay(before, section)
    if engine_tags:
        from .md6def import add_engine_tags

        add_engine_tags(model.find("props"), model.find("jointGroups"), engine_tags)
    if damage:
        _map_damage(model, damage, counts if counts is not None else {})
    return write(model)


def participant_rows(text_of, rows, models):
    """Account for complete inherited clips on the model that plays them.

    Keep source identities unchanged in the conversion ledger. A sync report
    also needs each participant's effective events, including inherited
    wounds and ragdoll transitions.
    """
    from mounts.doom_eternal.eternal.rules.sync.plan import model_lineage

    indexed = {}
    for row in rows:
        by_clip = indexed.setdefault(row.get("md6def"), {})
        by_clip.setdefault(row["clip"], []).append(row)
    extra = []
    for model in sorted(models):
        seen = set(indexed.get(model, {}))
        for parent in model_lineage(text_of, model)[1:]:
            for clip, events in indexed.get(parent, {}).items():
                if clip not in seen:
                    seen.add(clip)
                    extra.extend(dict(r, md6def=model) for r in events)
    return rows + extra


def inherit_events(text, inherited):
    """Resolve source events before conversion, keeping inherit for the other sections."""
    model = parse_text(text)
    parent_events = parse_text(inherited).find("events")
    if parent_events is None:
        return text
    events = model.find("events")
    if events is not None:
        _overlay(parent_events, events)
        model.children[model.children.index(events)] = parent_events
    else:
        model.children.append(parent_events)
    return write(model)


def bind(emitter):
    """Process only inherited actor models. Stock models used in syncs stay external."""
    models = {c.path.split("/md6def/", 1)[1][:-5]: c for c in emitter.files.values()
              if c.origin == "animlayer" and c.path.startswith("generated/decls/md6def/")}
    sources = {name: c.body.decode() for name, c in models.items()}
    primary = emitter.names.salted(emitter.recipe["entity"]["model"])
    for name, text in sources.items():
        if md6_inherit(text) not in sources:
            continue
        chain = md6_chain(sources.get, name)
        if md6_inherit(chain[-1][1]) and name != primary:
            continue
        tags = emitter._animlayer_table().get("engine_tags", ()) if name == primary else ()
        damage = _remaps(emitter) if name == primary else {}
        counts = {}
        models[name].body = flatten(chain, tags, damage=damage, counts=counts, resolved_events=True).encode()
        if counts:
            emitter.report["inherited_damage_remaps"] = {
                src: {"target": damage[src], "commands": n} for src, n in counts.items()
            }
        emitter.report.setdefault("inherited_models", {})[name] = [n for n, _ in chain[1:]]
