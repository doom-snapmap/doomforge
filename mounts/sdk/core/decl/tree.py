"""A line-exact idDecl text tree, for gates that must name a FILE LINE.

``doomforge.eternal.read.iddecl_text`` already round-trips the FX/particle grammar
byte-for-byte and stays the serializer of record.  It is not usable for a
validation gate for two reasons, both DIRECT against the shipped corpus:

* it accepts only ``key = {`` blocks, and the shipped 2016 entityDef corpus
  writes the root ``editorVars {`` with no ``=`` (``entitydef/ai/default.decl:3``);
* it discards line numbers, and a gate whose whole job is to say "this key at
  this line binds nothing" has to cite the line.

So this module parses the same grammar into a tree that keeps the source line of
every node, and refuses -- rather than silently skips -- a line shape it does not
recognise.  Across all 2,513 shipped ``entitydef/**`` decls exactly 15 lines are
not one of the four recognised shapes: 11 are ``//`` comments and 4 belong to
two files written in a quoted-type export form.  Both are handled explicitly.

Recognised shapes, one per line, whitespace-insensitive:

    {                       the root (or an anonymous block)
    }                       close
    key {                   block, no ``=``
    key = {                 block
    key = <value>;          scalar
    // ...                  comment (dropped)

``key`` may carry an ordinal suffix -- ``item[0]``, ``ptr[9]``, ``animWebs[0]``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterator

_KEY = r"[A-Za-z_][A-Za-z0-9_]*(?:\[\d+\])?"
_BLOCK_EQ_RE = re.compile(rf"^(?P<key>{_KEY})\s*=\s*\{{$")
_BLOCK_BARE_RE = re.compile(rf"^(?P<key>{_KEY})\s*\{{$")
_SCALAR_RE = re.compile(rf"^(?P<key>{_KEY})\s*=\s*(?P<value>.*?);$")


class DeclParseError(ValueError):
    """A line the idDecl grammar in this module does not recognise."""

    def __init__(self, message: str, *, line: int, text: str) -> None:
        self.line = line
        self.text = text
        super().__init__(f"{message} (line {line}): {text!r}")


@dataclass
class DeclNode:
    """One node of an idDecl tree.

    ``value is None`` marks a block; ``children`` is then its ordered body.
    ``key`` keeps any ``[N]`` suffix exactly as written -- the reflection gate
    needs the ordinal.
    """

    key: str
    line: int
    value: str | None = None
    children: list["DeclNode"] = field(default_factory=list)

    @property
    def is_block(self) -> bool:
        return self.value is None

    def child(self, key: str) -> "DeclNode | None":
        for node in self.children:
            if node.key == key:
                return node
        return None

    def walk(self, prefix: str = "") -> Iterator[tuple[str, "DeclNode"]]:
        """Yield ``(dotted path, node)`` for every descendant, pre-order."""

        for node in self.children:
            path = f"{prefix}.{node.key}" if prefix else node.key
            yield path, node
            if node.is_block:
                yield from node.walk(path)


def parse_decl(text: str, *, strict: bool = True) -> DeclNode:
    """Parse idDecl text into a line-numbered tree rooted at an unnamed node.

    ``strict=False`` skips unrecognised lines instead of raising -- used only
    when sweeping a broad reference corpus where two files use an unrelated
    export form.  The maintained emitter path always parses strict.
    """

    root = DeclNode(key="", line=0)
    stack: list[DeclNode] = [root]
    opened_root = False
    for number, raw in enumerate(text.split("\n"), start=1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line == "{":
            if not opened_root:
                opened_root = True
                continue
            block = DeclNode(key="", line=number)
            stack[-1].children.append(block)
            stack.append(block)
            continue
        if line == "}":
            if len(stack) == 1:
                if strict and number != len(text.rstrip().split("\n")):
                    # A close with nothing open before the final line is a
                    # malformed body, not a tolerable quirk.
                    raise DeclParseError("unbalanced close brace", line=number, text=line)
                continue
            stack.pop()
            continue
        match = _BLOCK_EQ_RE.match(line) or _BLOCK_BARE_RE.match(line)
        if match is not None:
            block = DeclNode(key=match.group("key"), line=number)
            stack[-1].children.append(block)
            stack.append(block)
            continue
        match = _SCALAR_RE.match(line)
        if match is not None:
            stack[-1].children.append(
                DeclNode(
                    key=match.group("key"),
                    line=number,
                    value=match.group("value").strip(),
                )
            )
            continue
        if strict:
            raise DeclParseError("unrecognised idDecl line", line=number, text=line)
    return root


def unquote(value: str) -> str | None:
    """Return the text of a quoted decl scalar, or None when it is not one.

    ``NULL`` (the engine's explicit clear) is deliberately NOT a string: it is
    returned as None so a caller cannot mistake a clear for the literal name
    ``"NULL"``.
    """

    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    return None


def is_null_clear(value: str) -> bool:
    """True for the bare ``NULL`` token -- an explicit clear, not an absence."""

    return value.strip() == "NULL"
