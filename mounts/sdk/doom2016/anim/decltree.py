"""A brace-tree reader/writer for id text decls (md6Def, animWeb,
aiPainGraph, twitchPain, ...).

Statements are newline-terminated token lists; a statement ending in ``{``
opens a block whose head is the tokens before it.  Quoted strings and
parenthesised groups ``( a b c )`` are single tokens; ``//`` comments are
dropped.  The writer emits one statement per line with tab indentation, the
shape every shipped 2016 decl of these types uses.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_TOKEN_RE = re.compile(r'"[^"\n]*"|\([^()\n]*\)|//[^\n]*|\{|\}|\n|[^\s{}"()]+')


@dataclass
class Node:
    head: list[str]
    block: bool = False
    children: list["Node"] = field(default_factory=list)

    # -- helpers -----------------------------------------------------------
    @property
    def key(self) -> str:
        return self.head[0] if self.head else ""

    @property
    def name(self) -> str | None:
        return unq(self.head[1]) if len(self.head) > 1 else None

    def find(self, key: str, name: str | None = None) -> "Node | None":
        for c in self.children:
            if c.key == key and (name is None or c.name == name):
                return c
        return None

    def all(self, key: str) -> list["Node"]:
        return [c for c in self.children if c.key == key]

    def value(self, key: str, default=None):
        c = self.find(key)
        if c is None or c.block:
            return default
        return " ".join(c.head[1:])


def unq(tok: str) -> str:
    return tok[1:-1] if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"' else tok


def q(s: str) -> str:
    return '"' + s + '"'


def parse_text(text: str) -> Node:
    root = Node(head=[], block=True)
    stack = [root]
    pending: list[str] = []
    for m in _TOKEN_RE.finditer(text.replace("\r", "")):
        t = m.group(0)
        if t.startswith("//"):
            continue
        if t == "\n":
            if pending:
                stack[-1].children.append(Node(head=pending))
                pending = []
            continue
        if t == "{":
            n = Node(head=pending, block=True)
            stack[-1].children.append(n)
            stack.append(n)
            pending = []
        elif t == "}":
            if pending:
                stack[-1].children.append(Node(head=pending))
                pending = []
            if len(stack) == 1:
                raise ValueError("unbalanced '}'")
            stack.pop()
        else:
            pending.append(t)
    if pending:
        stack[-1].children.append(Node(head=pending))
    if len(stack) != 1:
        raise ValueError("unbalanced '{'")
    # A decl file is a single anonymous root block.
    if len(root.children) == 1 and root.children[0].block and not root.children[0].head:
        return root.children[0]
    return root


def write(node: Node, depth: int = 0) -> str:
    """Serialize ``node`` (an anonymous root block) to decl text."""
    out: list[str] = []
    if depth == 0 and not node.head:
        out.append("{")
        for c in node.children:
            _emit(c, 1, out)
        out.append("}")
        return "\n".join(out) + "\n"
    _emit(node, depth, out)
    return "\n".join(out) + "\n"


def _emit(n: Node, d: int, out: list[str]) -> None:
    pad = "\t" * d
    if n.block:
        out.append(pad + (" ".join(n.head) + " {" if n.head else "{"))
        for c in n.children:
            _emit(c, d + 1, out)
        out.append(pad + "}")
    else:
        out.append(pad + " ".join(n.head))


def leaf(*toks) -> Node:
    return Node(head=[str(t) for t in toks])


def block(*head, children=None) -> Node:
    return Node(head=[str(t) for t in head], block=True, children=list(children or []))
