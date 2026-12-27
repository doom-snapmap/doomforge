"""Order-preserving idDecl text parser and serializer for cooked declaration writers.

This is the maintained extraction of the proven parser from the retired
``doomforge.convert.fx`` (fx.py:103-157 ``Node``/``parse``/``serialize``/
``serialize_top`` plus the fx.py:163-165/287-301 tree helpers).  Its byte
round-trip was proven in the singular era and is pinned permanently by
``tests/test_doomforge_iddecl_text.py`` against the 2016 reference fx decl
corpus and both owners' retained SourceBundle fx/particle/ribbon2 bodies.

Grammar: the decls this module handles are strictly pretty-printed idDecl
text -- one ``key = value;`` scalar or ``key = {`` / ``}`` block line per
line, tab-indented, with an outermost brace pair.  Both the DOOM 2016 and
the DOOM Eternal generated decl corpora satisfy this layout.  ``parse`` is
deliberately permissive (it skips blank lines and an optional pre-``{``
header) and ``serialize_top`` emits the canonical form: tab indentation and
exactly one trailing newline.  For canonically formatted input,
``serialize_top(parse(text))`` reproduces ``text`` byte-identically modulo
that trailing newline.

The algorithm is intentionally identical to the legacy fx.py implementation:
no behavior change is introduced by this extraction.
"""

from __future__ import annotations


class Node:
    """One idDecl tree node: a scalar (``value``) or a block (``children``)."""

    __slots__ = ("key", "value", "children")

    def __init__(self, key, value=None, children=None):
        self.key = key
        self.value = value          # scalar: the RHS text (with quotes if a string)
        self.children = children    # block: list[Node]  (None => scalar)


def parse(text):
    """Parse strictly pretty-printed idDecl text -> list[Node] (top-level children)."""
    lines = text.split("\n")
    i = 0
    n = len(lines)

    def parse_block(i):
        kids = []
        while i < n:
            ln = lines[i].strip()
            i += 1
            if ln == "" or ln == "{":
                continue
            if ln == "}":
                return kids, i
            if ln.endswith("{"):
                key = ln[: ln.rindex("=")].strip()
                sub, i = parse_block(i)
                kids.append(Node(key, children=sub))
            elif "=" in ln:
                k, v = ln.rstrip(";").split("=", 1)
                kids.append(Node(k.strip(), value=v.strip()))
        return kids, i

    while i < n and lines[i].strip() != "{":
        i += 1
    i += 1
    kids, _ = parse_block(i)
    return kids


def serialize(children, indent=1):
    """Serialize a child list to the canonical tab-indented body text."""
    pad = "\t" * indent
    out = []
    for nd in children:
        if nd.children is not None:
            out.append("%s%s = {" % (pad, nd.key))
            out.append(serialize(nd.children, indent + 1))
            out.append("%s}" % pad)
        else:
            out.append("%s%s = %s;" % (pad, nd.key, nd.value))
    return "\n".join(out)


def serialize_top(children):
    """Serialize top-level children to a full decl body with the outer braces."""
    return "{\n" + serialize(children, 1) + "\n}\n"


def strip_index(key):
    """``item[3]`` -> ``item``: drop the ``[N]`` ordinal suffix of a key."""
    return key.split("[", 1)[0]


def find_node(children, *path):
    """Walk a Node tree by index-stripped keys; -> the matched Node or None."""
    cur = children
    node = None
    for p in path:
        node = next((c for c in cur if strip_index(c.key) == p), None)
        if node is None:
            return None
        cur = node.children or []
    return node


def scalar_value(children, *path, default=None):
    """The scalar value at ``path`` (quotes preserved), else ``default``."""
    nd = find_node(children, *path)
    return nd.value if (nd is not None and nd.children is None) else default
