"""An idDecl's ``inherit`` chain read as one decl, without copying a value.

The id Tech decl inheritance both games share: a child decl's block merges key by key over its parent's, a scalar
replaces, a list keeps its parent's items by index unless the child sizes it (``num``): a parent's items past the
child's ``num`` are not the child's (``num = 0`` empties the list). :func:`overlay` builds that merged view from the
chain's trees with every leaf the original node (so a tracked value a rule reads through the view is credited to the
decl that wrote it, doomforge.core.ledger.track); only the block containers are new. Source-neutral.
"""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import Node, unquote


def overlay(nearest_first: list[Node]) -> Node | None:
    """The merged view of a chain of trees, the decl's own first, its root ancestor last. None for an empty chain."""
    if not nearest_first:
        return None
    out = nearest_first[-1]
    for child in reversed(nearest_first[:-1]):
        out = _over(out, child)
    return out


def _over(parent: Node, child: Node) -> Node:
    if not (parent.is_block and child.is_block):
        return child
    children = list(parent.children)
    index = {c.key: i for i, c in enumerate(children)}
    for c in child.children:
        i = index.get(c.key)
        if i is None:
            index[c.key] = len(children)
            children.append(c)
        else:
            children[i] = _over(children[i], c) if (c.is_block and children[i].is_block) else c
    n = child.get("num")
    if n is not None and not n.is_block:
        raw = n.value
        if isinstance(raw, str) and raw.isdigit():
            own = {c.key for c in child.children}
            children = [c for c in children if not (c.key.startswith("item[") and c.key.endswith("]")
                                                    and c.key[5:-1].isdigit() and int(c.key[5:-1]) >= int(raw)
                                                    and c.key not in own)]
    return Node(child.key, children=children, eq=child.eq)


def chain(tree_of, decl_type: str, name: str) -> list[Node]:
    """A decl's tree and its ancestors' (``tree_of(type, name)`` -> tree or None), nearest first; a parent the reader
    lacks ends the chain."""
    out, seen = [], set()
    while name and name not in seen:
        seen.add(name)
        t = tree_of(decl_type, name)
        if t is None:
            break
        out.append(t)
        name = unquote(t.scalar("inherit") or "")
    return out


def resolved(tree_of, decl_type: str, name: str) -> Node | None:
    """The decl as its ``inherit`` chain gives it (:func:`overlay` of :func:`chain`)."""
    return overlay(chain(tree_of, decl_type, name))


def effective_items(node: Node | None) -> list[Node]:
    """Items visible through a list's declared size, in index order."""
    if node is None or not node.is_block:
        return []
    size = node.scalar("num")
    limit = int(size) if size is not None else None
    indexed = [(int(c.key[5:-1]), c) for c in node.children if c.key.startswith("item[") and c.key.endswith("]")
               and c.key[5:-1].isdigit()]
    return [row for i, row in sorted(indexed, key=lambda v: v[0]) if limit is None or i < limit]


__all__ = ["overlay", "chain", "resolved", "effective_items"]
