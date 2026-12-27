"""The bounds of a demon's Toybox entry (2016 units).

Rule: the recipe's ``entity.size`` when the author gives one; else DOOM Eternal's clip size of the demon (its
entityDef's ``clipModelInfo.size``, metres, read through the ``inherit`` chain) converted by the one unit factor
(``doomforge.doom2016.units``), each axis rounded. An entityDef chain that gives none yields ``None`` and the caller
draws a default box (a degrade, never a refusal).

Evidence (read, two demons, 2026-11-16): Eternal's ``ai/heavy/<demon>`` writes 1.5 x 1.5 x 2 m, which is 79 x 79 x
105 units; a recipe that wrote 59 x 59 x 79 had converted it by the old inch factor (R-DFA F9: every length three
quarters of true). The first ported demon's entry is an authored 185 x 185 x 256 where its clip size is 1.3 x 1.3 x
4 m (68 x 68 x 210): the editor's box around the drawn body, the author's choice, so a written value always wins.
Grade: read.
"""

from __future__ import annotations

import re
from typing import Callable

from mounts.sdk.doom2016 import units

DEFAULT = [64, 64, 128]          # the box drawn when neither the recipe nor Eternal gives a size

_CLIP = re.compile(r"clipModelInfo\s*=\s*\{.*?\bsize\s*=\s*\{([^}]*)\}", re.S)
_AXIS = re.compile(r"([xyz])\s*=\s*([-0-9.e]+)")
_INHERIT = re.compile(r'^\s*inherit\s*=\s*"([^"]+)"', re.M)


def eternal_clip_size(read: Callable[[str], str | None], entity: str) -> tuple[list[int], dict] | None:
    """``read(name)`` gives an Eternal entityDef's text or None. Returns (size in units, evidence) or None."""
    seen: set[str] = set()
    name = entity
    while name and name not in seen:
        seen.add(name)
        text = read(name)
        if text is None:
            return None
        m = _CLIP.search(text)
        if m:
            xyz = dict(_AXIS.findall(m.group(1)))
            size = [int(round(units.metres_to_units(float(xyz.get(c, 0.0))))) for c in "xyz"]
            return size, {"from": f"entitydef/{name} clipModelInfo.size", "metres": xyz, "units": size}
        parent = _INHERIT.search(text)
        name = parent.group(1) if parent else ""
    return None


def entity_size(recipe_entity: dict, read: Callable[[str], str | None], entity: str) -> tuple[list[int], dict]:
    """The size and where it came from: {"from": "recipe"}, the Eternal evidence, or {"from": "default"}."""
    if recipe_entity.get("size"):
        return list(recipe_entity["size"]), {"from": "recipe"}
    found = eternal_clip_size(read, entity)
    if found:
        return found
    return list(DEFAULT), {"from": "default"}


__all__ = ["DEFAULT", "entity_size", "eternal_clip_size"]
