"""How DOOM 2016's own gore bodies end: their entity's ``fadeAndRemoval``, read from the installed game.

A gore body (an ``idGoreEntity``: the bodies a sync kill or a gib leaves) is ended by its entityDef's
``fadeAndRemoval`` (read, 13954591, Vulkan and OpenGL alike; evidence .local/shared-ghidra/ar4/, R-AR4 report 12.1):

* The timer starts when the body enters the game: its spawn (VK 0x1408EA090, GL 0x1408E90C0) or, for a pooled body
  (``poolCount``), its hand-out from the pool (VK 0x1403BD170 calls the body's reset, VK 0x1408E95B0). Each hit on the
  body starts it again (VK 0x1408E9000, GL 0x1408E8040: the handler that pushes the body by the damage decl's force
  and adds its wound). The ragdoll start (VK 0x1408EA470) does not touch it.
* ``fadeAfterMS`` after that start the body's think (VK 0x1408E9CA0, GL 0x1408E8CD0) fades the body out over
  ``fadeAfterMS`` and posts its removal ``fadeAfterMS + removeAfterMS`` later. It raises condition 197 on the body's fx
  (``FX_ZIPLINE_SPEED_LUDICROUS`` by the build's own enum table: value strings "197" and "205" for
  ``FX_START_DEATH_2``), a constant in the code: the decl's ``fxCondition`` is loaded but read by no code.
* So an untouched body is gone ``2 * fadeAfterMS + removeAfterMS`` after it enters the game, whenever its clip
  ragdolls. Stock bodies do not wait for the ragdoll either: of 1,311 (stock gore body, clip) pairs with a ragdoll
  start, 145 start it after the fade (the latest at frame 201, 6.7 s at 30 fps, on a 4,000 ms body).

Watched (R-LV8, Vulkan): the port's bodies raise 197 at the sync's start + 4.0 s and leave after 9.1 to 9.2 s; three
stock Baron bodies raise it at +4.0 s from their spawn with their ragdolls at +1.4 to +2.1 s; a fourth at +6.1 s, 4.0
s after a shotgun shot at +2.1 s. A body's clip cannot end it: its clip stops at its ragdoll start, and every stock
gore clip puts that row last (R-LV8, 1,120 clips).

:func:`stock` takes the ``fadeAndRemoval`` most stock gore bodies with an articulated figure write (194 of 220:
{4000, 1000, FX_START_DEATH_2}). Source-neutral. Grade: read (the decls, the engine on both renderers), watched (the
timing, R-LV8).
"""

from __future__ import annotations

import dataclasses
from collections import Counter

from mounts.sdk.core.decl.decltext import unquote

GORE_CLASS = "idGoreEntity"


@dataclasses.dataclass(frozen=True)
class BodyEnd:
    fade_after_ms: int
    remove_after_ms: int
    condition: str
    shared_by: int          # how many stock gore bodies write it
    bodies: int             # how many stock gore bodies with a figure were read

    @property
    def gone_ms(self) -> int:
        """From the body's spawn (or its last hit) to its removal: the fade starts ``fade_after_ms`` in, and the
        removal is posted ``fade_after_ms + remove_after_ms`` after that."""
        return 2 * self.fade_after_ms + self.remove_after_ms


def _int(v) -> int | None:
    try:
        return int(round(float(unquote(v) if isinstance(v, str) else v)))
    except (TypeError, ValueError):
        return None


def stock(index) -> BodyEnd:
    """The ``fadeAndRemoval`` most of the installed game's gore bodies with an articulated figure write (``index``: the
    stock decl index, as doomforge.doom2016.snapmap.stock reads it). Raises ValueError when none is read."""
    from mounts.sdk.doom2016.snapmap import stock as S

    st = S.StockText(index)
    seen: Counter = Counter()
    bodies = 0
    for name in st.names("entitydef"):
        decl = f"entitydef/{name}"
        if GORE_CLASS not in st.text(decl) and "inherit" not in st.text(decl):
            continue
        tree = st.merged(decl)
        if unquote(tree.scalar("class") or "") != GORE_CLASS:
            continue
        edit = tree.get("edit")
        if edit is None or not unquote(edit.scalar("afProperties", "articulatedFigure") or ""):
            continue
        bodies += 1
        fade = edit.get("fadeAndRemoval")
        if fade is None:
            continue
        key = (_int(fade.scalar("fadeAfterMS")), _int(fade.scalar("removeAfterMS")),
               unquote(fade.scalar("fxCondition") or ""))
        if key[0] is not None and key[1] is not None and key[2]:
            seen[key] += 1
    if not seen:
        raise ValueError("no stock gore body with an articulated figure has a fadeAndRemoval: the installed game's "
                         "decls were not read")
    (fade_ms, remove_ms, cond), n = max(seen.items(), key=lambda kv: (kv[1], kv[0]))
    return BodyEnd(fade_ms, remove_ms, cond, n, bodies)


__all__ = ["BodyEnd", "GORE_CLASS", "stock"]
