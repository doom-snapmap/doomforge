"""Tracked decl trees: every scalar value a rule reads is observed by the active ledger, attributed to that rule.

:func:`track` takes a parsed tree (``doomforge.core.decl.decltext.Node``) and, when a ledger is active
(``doomforge.core.ledger.session``), returns the same tree as :class:`TrackedNode` objects; otherwise it returns the
tree unchanged, so a run without a ledger behaves exactly as before. A tracked node behaves as a ``Node`` in every
way (same keys, values, children and methods, ``isinstance(n, Node)``); only reading a scalar's ``value`` is
recorded, as ``(kind, source, dotted key, rule)``. Navigation (``get``, ``find``, ``children``, ``key``) is not a
read: a rule that looks for a key and never reads its value has not consumed it. A copy (``Node.copy``) reads every
value it copies, so a rule that copies a block is credited with the whole block.

The **rule** is the first function on the call stack outside the reading infrastructure (this package, the decl
parser and the reader that called :func:`track`, ``INFRASTRUCTURE``): ``<module>.<qualified name>``. A module whose
decisions the adapter records itself (a generic tree transform that writes a conversion table and its drops) is
listed by the ledger in ``Ledger.recorded``; its reads are not counted, since its table says what became of each value.
"""

from __future__ import annotations

import contextlib
import contextvars
import sys

from mounts.sdk.core.decl.decltext import Node

INFRASTRUCTURE = ("mounts.sdk.core.decl.", "mounts.sdk.core.ledger.track", "mounts.sdk.core.ledger.ledger")
_VALUE = Node.__dict__["value"]
_CHILDREN = Node.__dict__["children"]
_RULES: dict[object, str | None] = {}


_PAUSED: contextvars.ContextVar[bool] = contextvars.ContextVar("doomforge_ledger_paused", default=False)


@contextlib.contextmanager
def untracked():
    """Read tracked trees without crediting anything: for a reader that scans values for what they name (a free FX
    condition, a decl the closure follows) and carries none of them. What it reads is credited only where a rule
    carries it."""
    token = _PAUSED.set(True)
    try:
        yield
    finally:
        _PAUSED.reset(token)


def _rule(ledger, depth: int = 2) -> str | None:
    if _PAUSED.get():
        return None
    frame = sys._getframe(depth)
    skip = INFRASTRUCTURE + tuple(getattr(ledger, "infrastructure", ()))
    recorded = tuple(getattr(ledger, "recorded", ()))
    while frame is not None:
        code = frame.f_code
        cached = _RULES.get((code, skip, recorded), False)
        if cached is not False:
            if cached == "":
                frame = frame.f_back
                continue
            return cached
        module = frame.f_globals.get("__name__", "")
        if module.startswith(skip):
            _RULES[(code, skip, recorded)] = ""
            frame = frame.f_back
            continue
        if module.startswith(recorded):
            _RULES[(code, skip, recorded)] = None
            return None
        name = f"{module}.{getattr(code, 'co_qualname', code.co_name)}"
        _RULES[(code, skip, recorded)] = name
        return name
    return None


class TrackedNode(Node):
    __slots__ = ("_lpath", "_lsource", "_lkind", "_lledger")

    def _get_value(self):
        v = _VALUE.__get__(self, Node)
        ledger = self._lledger
        if v is not None and ledger is not None:
            rule = _rule(ledger)
            if rule is not None:
                ledger.observe(self._lkind, self._lsource, self._lpath, rule)
        return v

    def _set_value(self, v) -> None:
        _VALUE.__set__(self, v)

    value = property(_get_value, _set_value)

    @property
    def is_block(self) -> bool:
        return _CHILDREN.__get__(self, Node) is not None

    def scalar(self, *path: str, default: str | None = None) -> str | None:
        node = self.find(*path)
        if node is None or node.is_block:
            return default
        return node.value


def observe(kind: str, source: str, key: str = "") -> None:
    """A read the reader reports itself (a decl handed over as whole text): attributed to the calling rule, as a
    tracked value is. A no-op when no ledger is active."""
    from mounts.sdk.core.ledger.ledger import active

    ledger = active()
    if ledger is not None:
        rule = _rule(ledger)
        if rule is not None:
            ledger.observe(kind, source, key, rule)


def _raw_value(node: Node):
    return _VALUE.__get__(node, Node)


def track(root: Node, source: str, kind: str = "decl.field") -> Node:
    """The tree, tracked for the active ledger (or unchanged when none is active). ``source`` names the item's
    source (the decl, ``<type folder>/<name>``)."""
    from mounts.sdk.core.ledger.ledger import active

    ledger = active()
    if ledger is None:
        return root

    def convert(node: Node, path: str) -> TrackedNode:
        children = _CHILDREN.__get__(node, Node)
        t = TrackedNode.__new__(TrackedNode)
        t.key = node.key
        _VALUE.__set__(t, _raw_value(node))
        t.eq = node.eq
        t._lpath, t._lsource, t._lkind, t._lledger = path, source, kind, ledger
        if children is None:
            _CHILDREN.__set__(t, None)
        else:
            _CHILDREN.__set__(t, [convert(c, f"{path}.{c.key}" if path else c.key) for c in children])
        return t

    return convert(root, "")


__all__ = ["TrackedNode", "track", "observe", "INFRASTRUCTURE"]
