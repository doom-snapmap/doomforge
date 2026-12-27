"""Resolve inheritance and presentation bindings from mounted Dark Ages declarations."""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import Node, parse, unquote
from mounts.doom_dark_ages.darkages.read.decls import decode_entity_def


def stage_material(stage):
    """Dark Ages initializes every particle stage with the registered dot material."""
    return unquote(stage.scalar("systemProperties", "material", default='"effect/misc/dot"'))


def overlay(base, changes):
    for child in changes.children or ():
        found = base.get(child.key)
        if found and found.is_block and child.is_block:
            overlay(found, child)
        elif found:
            base.children[base.children.index(found)] = child.copy()
        else:
            base.children.append(child.copy())
    count = base.scalar("num")
    if count is not None:
        count = int(count)
        base.children[:] = [c for c in base.children if not (
            c.key.startswith("item[") and c.key.endswith("]") and int(c.key[5:-1]) >= count)]
    return base


def actor_edit(catalog, chain):
    result = Node("", children=[])
    for name in reversed(chain):
        source = catalog.find("entityDef", name)
        text = decode_entity_def(catalog.body(source)).original_edit
        if text:
            overlay(result, parse(text))
    return result


def edit(catalog, kind, name):
    levels = []
    seen = set()
    while name:
        if name in seen:
            raise ValueError(f"Cyclic {kind} inheritance at {name}")
        seen.add(name)
        asset = catalog.find(kind, name)
        if asset is None:
            raise ValueError(f"Missing {kind} {name}")
        tree = parse(catalog.body(asset).decode("utf-8-sig"))
        if row := tree.get("edit"):
            levels.append(row)
        name = unquote(tree.scalar("inherit") or "")
    result = Node("", children=[])
    for row in reversed(levels):
        overlay(result, row)
    return result


def value(node):
    if node.is_block:
        return {unquote(c.key): value(c) for c in node.children}
    return unquote(node.value)


def items(node):
    if node is None:
        return ()
    return tuple(node.get(f"item[{i}]") for i in range(int(node.scalar("num", default="0"))))


def leaves(node, path=()):
    for child in node.children or ():
        key = path + (unquote(child.key),)
        if child.is_block:
            yield from leaves(child, key)
        else:
            yield key, unquote(child.value)
