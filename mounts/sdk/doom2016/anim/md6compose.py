"""Two texts of one DOOM 2016 md6Def composed into one: the md6Defs every converted demon's kills extend.

A kill's player clips are listed on the shared player's body and arm blade. Each demon's emit
writes its own copy of the shared declarations, listing its kills' event rows (``events``), their alias names
(``aliases``) and the props they attach (``props``). Two demons in one mod write one decl of that name, so the mod must
carry every demon's part of it, or a demon's kill plays without its rows (R-SK1: in the first two-demon pack the
second demon's kills lost ``ae_syncEnd``, the camera attach and ``ae_releasePlayerFromSync``).

The rule, on 2016's md6Def grammar (``{ init { } userProps { } jointGroups { } events { anim "<clip>" { } ... }
aliases { alias { } ... } props { prop "<md6>" { } ... } eyeInfoCollection 0 { } userChannelWeightGroupOverride { } }``,
read in every converted md6Def): both texts have the same top-level blocks in the same order; ``events``, ``aliases``
and ``props`` are the union of both texts' child blocks (an ``anim`` and a ``prop`` known by the name it gives, an
``alias`` by its text), in first-seen order, a child both list the same way listed once; every other block is the same
in both. Anything else (other blocks, a child both list with other contents, a text that does not parse) has no
composition: None with the reason, so the pack refuses it instead of keeping one demon's.
"""

from __future__ import annotations

import re

from mounts.sdk.doom2016.decls import decl_text as dt

#: the top-level blocks whose children every demon's kills add to (their child key)
UNION = {"events": "anim", "aliases": "alias", "props": "prop"}
_HEAD = re.compile(r'\s*([A-Za-z_][A-Za-z0-9_]*)((?:\s+(?:"(?:[^"\\]|\\.)*"|[-0-9.]+))*)\s*\{')


def _blocks(text: str, start: int, end: int) -> list[tuple[str, str, str]] | None:
    """The blocks ``<key> [<name or number> ...] { ... }`` between start and end, as (key, head words, whole text);
    None when anything else sits there."""
    out = []
    i = start
    while True:
        while i < end and text[i].isspace():
            i += 1
        if i >= end:
            return out
        m = _HEAD.match(text, i, end)
        if not m:
            return None
        close = dt.find_matching_brace(text, m.end() - 1)
        if close >= end:
            return None
        out.append((m.group(1), m.group(2).strip(), text[m.start(1):close + 1]))
        i = close + 1


def _inner(block: str):
    open_pos = block.index("{")
    return _blocks(block, open_pos + 1, dt.find_matching_brace(block, open_pos))


def _top(text: str):
    s = text.find("{")
    if s < 0 or text[:s].strip():
        return None
    try:
        close = dt.find_matching_brace(text, s)
    except (AssertionError, ValueError):
        return None
    if text[close + 1:].strip():
        return None
    return _blocks(text, s + 1, close)


def _norm(block: str) -> str:
    return re.sub(r"\s+", " ", block).strip()


_ALIAS_NAME = re.compile(r'\bname\s+("(?:[^"\\]|\\.)*")')


def _ident(child: str, head: str, text: str) -> str:
    if head:
        return head
    if child == "alias" and (m := _ALIAS_NAME.search(text)):
        return m.group(1)
    return _norm(text)


def _union(key: str, a: str, b: str) -> tuple[list[str] | None, str]:
    """The children of ``b`` that ``a`` lacks, or None and why."""
    child = UNION[key]
    ka, kb = _inner(a), _inner(b)
    if ka is None or kb is None or any(k != child for k, _h, _t in ka + kb):
        return None, f"the {key} block holds something other than {child} blocks"
    have: dict[str, str] = {}
    for _k, h, t in ka:
        ident = _ident(child, h, t)
        norm = _norm(t)
        if ident in have and have[ident] != norm:
            return None, f"{child} {ident} is listed twice in the first text with other contents"
        have[ident] = norm
    add = []
    for _k, h, t in kb:
        ident = _ident(child, h, t)
        norm = _norm(t)
        if ident in have:
            if have[ident] != norm:
                return None, f"{child} {ident} is listed by both with other contents"
            continue
        have[ident] = norm
        add.append(t)
    return add, ""


def compose(first: str, later: str) -> tuple[str | None, str]:
    """(the composed md6Def text, "") or (None, why). ``first`` keeps its order and layout; ``later``'s children that
    ``first`` does not list are appended to its blocks of UNION."""
    a, b = _top(first), _top(later)
    if a is None or b is None:
        return None, "a text is not an md6Def of top-level blocks"
    if [(k, h) for k, h, _t in a] != [(k, h) for k, h, _t in b]:
        return None, "the two texts have other top-level blocks"
    adds: dict[str, list[str]] = {}
    for (k, _h, ta), (_k, _h2, tb) in zip(a, b):
        if k in UNION:
            add, why = _union(k, ta, tb)
            if add is None:
                return None, why
            if add:
                adds[k] = add
        elif _norm(ta) != _norm(tb):
            return None, f"the {k} blocks differ"
    if not adds:
        return first, ""
    out, cursor = [], 0
    s = first.index("{")
    for k, _h, ta in a:
        if k not in adds:
            continue
        at = first.index(ta, cursor if cursor else s)
        close = at + len(ta) - 1                                    # the block's own closing brace
        out.append(first[cursor:close].rstrip() + "\n" + "".join("\t\t" + t + "\n" for t in adds[k]) + "\t")
        cursor = close
    out.append(first[cursor:])
    return "".join(out), ""
