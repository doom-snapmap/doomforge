"""Inheritance in the source model declaration's init block."""
from __future__ import annotations

import re

from mounts.sdk.doom2016.decls.decl_text import find_matching_brace

_INHERIT = re.compile(r'\binit\s*\{[^{}]*?\binherit\s+"([^"]+)"', re.S)


def md6_inherit(text: str) -> str | None:
    """The md6Def an md6Def's ``init`` block inherits, or None."""
    m = _INHERIT.search(text or "")
    return m.group(1) if m else None


def md6_chain(md6_of, name: str, limit: int | None = None) -> list[tuple[str, str]]:
    """Read the child and its ancestors once each, stopping at a missing declaration or a cycle."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    while name and name not in seen and (limit is None or len(out) < limit):
        seen.add(name)
        text = md6_of(name)
        if text is None:
            break
        out.append((name, text))
        name = md6_inherit(text)
    return out


def mesh_of(chain: list[tuple[str, str]]) -> str | None:
    """The last mesh a child or ancestor assigns, in the order of the init directives."""
    mesh = None
    for _, text in reversed(chain):
        inherited = mesh
        init = re.search(r"\binit\s*\{([^{}]*)\}", text, re.S)
        for field, value in re.findall(r'\b(mesh|inherit)\s+"([^"]+)"', init.group(1) if init else ""):
            mesh = value if field == "mesh" else inherited
    return mesh


def mesh_kits_text(model_text: str) -> str:
    """The last authored mesh-kit block in parent-to-child model text, including an explicit empty block."""
    blocks = list(re.finditer(r"\bmeshKits\s*\{", model_text))
    if not blocks:
        return ""
    start = blocks[-1].end() - 1
    return model_text[start + 1:find_matching_brace(model_text, start)]
