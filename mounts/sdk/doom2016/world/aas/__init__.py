"""AAS (`.aas_*`) navmesh codec and platform augmenter.

Three modules, in dependency order:

* :mod:`src.aas.codec` -- read and write both serialisations of a DOOM 2016
  ZIONAAS file (binary ``2SAA`` 3.29, text ``ZIONAAS`` 3.22). Pure standard
  library, no dependency on anything else here.
* :mod:`src.aas.traversal_table` -- the per-demon traversal recipe: which
  animation, what it costs, which demons exist at all. Reads the shipped
  ``universal_traversal_table.decl`` out of ``reference/`` at import time and
  the observed travel times out of the sibling ``anim_travel_times.json``.
* :mod:`src.aas.augment` -- merge author-supplied walkable rectangles into a
  shipped module AAS, keeping the BSP tree, clusters, obstaclePVS and
  reachabilities consistent.

Graduated from ``.re-discipline/active/snapmap-navmesh/work/{codec,augment}/``
where they were prototyped and validated; the campaign copies are now shims
onto this package so the campaign's own scripts keep running unchanged.

Nothing is imported eagerly: :mod:`src.aas.traversal_table` touches the
filesystem at import, so a caller that only wants the codec should not pay for
it.
"""
from __future__ import annotations

__all__ = ["codec", "traversal_table", "augment"]
