"""decl_text -- minimal, robust helpers for the id-tech brace-decl text format.

The md6def / fx / aivoiceover / projectileimpacteffect decls are all the same
brace-nested text grammar:  header "name" { key value  key "quoted"  nested { .. } }.
These helpers walk that structure without a full grammar parser -- enough to slice
out a named block's body and iterate the sub-blocks at one level, string-aware so a
'{' or '}' inside a quoted value never miscounts.

Legitimate single-player game-modding research (DOOM 2016 SnapMap custom-asset import).
"""
import re

TAB = "\t"


def find_matching_brace(text, open_pos):
    """text[open_pos] must be '{'; return the index of its matching '}'.

    String-aware: braces inside "..." (with \\-escapes) are ignored.
    """
    assert text[open_pos] == "{", "open_pos must point at '{'"
    depth = 0
    i = open_pos
    n = len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\":
                    i += 1
                i += 1
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced braces from %d" % open_pos)


def block_body(text, header_regex, start=0):
    """Find the FIRST `header {` matching header_regex at/after start; return
    (body_text, open_pos, close_pos). body_text excludes the outer braces.
    header_regex must end right before the '{' (whitespace allowed between)."""
    m = re.compile(header_regex).search(text, start)
    if not m:
        return None
    open_pos = text.index("{", m.end() - 1 if text[m.end() - 1] == "{" else m.end())
    close = find_matching_brace(text, open_pos)
    return text[open_pos + 1:close], open_pos, close


def iter_named_blocks(body, keyword):
    """Yield (name, inner_text) for every `<keyword> "<name>" {  ...  }` found at
    the current nesting level of `body`. Robust to nested blocks of OTHER keywords
    inside each block (they are skipped via brace matching)."""
    pat = re.compile(r'(?m)^[ \t]*' + re.escape(keyword) + r'\s+"([^"]*)"\s*\{')
    i = 0
    while True:
        m = pat.search(body, i)
        if not m:
            return
        open_pos = body.index("{", m.end() - 1)
        close = find_matching_brace(body, open_pos)
        yield m.group(1), body[open_pos + 1:close]
        i = close + 1


def body_lines(inner_text):
    """Split a flat block body into stripped, non-empty logical lines."""
    return [ln.strip() for ln in inner_text.splitlines() if ln.strip()]


def indent(text, tabs):
    pad = TAB * tabs
    return "\n".join((pad + ln if ln else ln) for ln in text.splitlines())
