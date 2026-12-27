"""A tolerant, order-preserving idDecl text parser and a canonical writer.

Both games write generated decls in the same brace grammar: ``key = value;``,
``key = {`` ... ``}`` and the bare-block form ``key {`` (``editorVars``).  A
value is everything up to ``;`` (a quoted string, a number, an identifier,
``NULL``, or a tuple such as ``( 1, 1, 1, 1 )`` or ``0 0 1 1``).
"""

from __future__ import annotations

import re
from typing import Iterator

_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\n]*|[{}=;]|[^\s{}=;"]+')


class Node:
    __slots__ = ("key", "value", "children", "eq")

    def __init__(self, key: str, value: str | None = None, children: list["Node"] | None = None, eq: bool = True):
        self.key = key
        self.value = value
        self.children = children
        self.eq = eq

    @property
    def is_block(self) -> bool:
        return self.children is not None

    def get(self, key: str) -> "Node | None":
        for child in self.children or ():
            if child.key == key:
                return child
        return None

    def find(self, *path: str) -> "Node | None":
        node: Node | None = self
        for key in path:
            node = node.get(key) if node is not None else None
        return node

    def scalar(self, *path: str, default: str | None = None) -> str | None:
        node = self.find(*path)
        if node is None or node.is_block:
            return default
        return node.value

    def remove(self, key: str) -> "Node | None":
        for i, child in enumerate(self.children or ()):
            if child.key == key:
                return self.children.pop(i)
        return None

    def ensure(self, key: str, eq: bool = True) -> "Node":
        node = self.get(key)
        if node is None:
            node = Node(key, children=[], eq=eq)
            self.children.append(node)
        return node

    def set(self, key: str, value: str) -> "Node":
        node = self.get(key)
        if node is None or node.is_block:
            if node is not None:
                self.children.remove(node)
            node = Node(key, value)
            self.children.append(node)
        else:
            node.value = value
        return node

    def copy(self) -> "Node":
        return Node(self.key, self.value, [c.copy() for c in self.children] if self.children is not None else None, self.eq)


class DeclSyntaxError(ValueError):
    pass


_BRACKET = re.compile(r"\[\s*(\d+)\s*\]")


def _tokens(text: str) -> list[str]:
    text = _BRACKET.sub(lambda m: "[" + m.group(1) + "]", text)
    return [t for t in _TOKEN.findall(text) if not t.startswith("//")]


def parse(text: str) -> Node:
    """Parse one decl body -> a root block Node (key ``""``)."""

    toks = _tokens(text)
    pos = 0

    def block() -> list[Node]:
        nonlocal pos
        kids: list[Node] = []
        while pos < len(toks):
            tok = toks[pos]
            if tok == "}":
                pos += 1
                return kids
            if tok in ("{", "=", ";"):
                raise DeclSyntaxError(f"unexpected {tok!r} at token {pos}")
            key = tok
            pos += 1
            # tolerate the old header form ``"idLight" "" edit = {``: the key is the last word
            while pos < len(toks) and toks[pos] not in ("=", "{", ";", "}"):
                key = toks[pos]
                pos += 1
            eq = False
            if pos < len(toks) and toks[pos] == "=":
                eq = True
                pos += 1
            if pos < len(toks) and toks[pos] == "{":
                pos += 1
                kids.append(Node(key, children=block(), eq=eq))
                continue
            if not eq:
                raise DeclSyntaxError(f"key {key!r} without '=' or block")
            vals = []
            while pos < len(toks) and toks[pos] != ";":
                if toks[pos] in ("{", "}"):
                    raise DeclSyntaxError(f"unterminated value for {key!r}")
                vals.append(toks[pos])
                pos += 1
            pos += 1  # ';'
            kids.append(Node(key, value=" ".join(vals)))
        raise DeclSyntaxError("unclosed block")

    while pos < len(toks) and toks[pos] != "{":
        pos += 1
    if pos >= len(toks):
        raise DeclSyntaxError("no opening brace")
    pos += 1
    return Node("", children=block())


def write(root: Node) -> str:
    out: list[str] = ["{"]

    def emit(nodes: list[Node], depth: int) -> None:
        pad = "\t" * depth
        for n in nodes:
            if n.is_block:
                out.append(f"{pad}{n.key}{' =' if n.eq else ''} {{")
                emit(n.children, depth + 1)
                out.append(f"{pad}}}")
            else:
                out.append(f"{pad}{n.key} = {n.value};")

    emit(root.children or [], 1)
    out.append("}")
    return "\n".join(out) + "\n"


_INDEX = re.compile(r"\[\d+\]$")


def norm(key: str) -> str:
    return _INDEX.sub("[]", key)


def walk(node: Node, prefix: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Node]]:
    for child in node.children or ():
        path = prefix + (norm(child.key),)
        yield path, child
        if child.is_block:
            yield from walk(child, path)


def unquote(value: str | None) -> str | None:
    if value is None:
        return None
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    return value


def quote(text: str) -> str:
    return '"' + text + '"'


def num(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def fmt(x: float) -> str:
    if abs(x - round(x)) < 1e-9 and abs(x) < 1e12:
        return str(int(round(x)))
    text = f"{x:.6f}".rstrip("0").rstrip(".")
    return text if text not in ("-0", "") else "0"
