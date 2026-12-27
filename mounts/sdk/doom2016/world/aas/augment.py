"""Add axis-aligned walkable platforms to a shipped DOOM 2016 module AAS.

Given a shipped ``<module>.aas_<class>`` payload and a list of rectangular
platforms ``(x0, y0, x1, y1, z)``, produce a new binary AAS that contains the
original navigation *plus* one walkable area per platform, with the BSP tree,
clusters, obstaclePVS and reachabilities all kept consistent.

Each platform is also linked *vertically*, and **the height is arbitrary**:

* a drop at or below ``settings.maxStepHeight`` (18 for every monster class)
  gets a reciprocated pair of plain 0x20 walk reachabilities and no traversal
  at all -- see ``Augmenter._step_links``;
* anything taller gets, for every demon that can reach it, a baked traversal
  reachability up onto the platform and another back down, each with its
  paired ``traversalPoints`` record and ``traversalAnimNames`` entry.  The
  endpoints are the true geometry and the animation is merely *selected* by
  nearest nominal; the engine warps the clip onto those endpoints at run time
  (``animDeltaCorrection_t``).  Only a drop past ``T.MAX_STRETCH`` times a
  demon's largest animation is refused for that demon.

The shape is copied from ``classic_90_climb.aas_monster48``; the per-demon
words come from ``traversal_table.py``.  Without these links a demon can fall
off a generated platform but has no route onto it.

Everything here imitates values decoded out of shipped payloads.  Each
decision is justified in the docstring of the function that makes it; the
citations are to ``active/snapmap-navmesh/work/`` (decompilation logs) and to
the corpus dumps produced by ``analyze_corpus.py`` / ``study_fields.py``.

The codec (:mod:`src.aas.codec`) is used unmodified.

CLI::

    python -m src.aas.augment --src-dir <aasdir> --module ind_totally_blank_room_4x \\
        --out out "--platform=-512,768,512,1792,128"

The ``=`` form is required whenever the first coordinate is negative: argparse
reads a bare ``-512,...`` as an option rather than as a value.

For a whole MAP rather than a hand-written rectangle list, drive this through
``tools/navbake.py``, which derives the rectangles from the map's blocking
volumes and embeds the result as ``smnav1`` shards.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# Both siblings live in this package.  Importing them by package path (rather
# than by a sys.path bootstrap, as the campaign prototype did) is what lets the
# module be used as a library from `tools/navbake.py` and the test suite.
if __package__ in (None, ""):        # run directly as a script
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
from mounts.sdk.doom2016.world.aas import codec as A               # noqa: E402
from mounts.sdk.doom2016.world.aas import traversal_table as T     # noqa: E402


# --------------------------------------------------------------------------
# Constants recovered from shipped data.  Every one of these is an observed
# value, not a guess; the comment gives the observation.
# --------------------------------------------------------------------------

#: area.flags for a walkable floor area.  0x00000008 on all 8 real areas of
#: every ind_totally_blank_room_4x class file, and the modal value corpus-wide.
AREA_FLAGS_FLOOR = 0x00000008

#: area.travel_flags for a floor area.  0x000A on the seven floor slabs of
#: aas_monster48 (the ceiling area carries 0x000E, the two module-seam alcove
#: areas of the 96/128 classes carry 0x0002 -- we must not use 0x0002, it
#: marks the connector seam).
AREA_TRAVEL_FLAGS_FLOOR = 0x000A

#: edge.flags for an edge used by exactly one area (a ledge / outer boundary).
#: 0x0C01 is used by exactly 1 area in 17421 of 17442 shipped instances.
EDGE_FLAGS_BOUNDARY = 0x0C01

#: edge.flags for an edge shared by two areas.  0x0C00 is used by exactly
#: 2 areas in 1417 of 1421 shipped instances.
EDGE_FLAGS_SHARED = 0x0C00

#: reachability.travel_flags for a plain walk.  0x00000020 on all 100
#: reachabilities of the gridroom and on 85422 of 90929 corpus records.
REACH_WALK = 0x00000020

#: reachability.travel_time for a plain walk: 5 (73135 records; the other
#: value, 105, is 5 + settings.tt_barrierJump and means a barrier is crossed).
REACH_WALK_TIME = 5

#: reachability.travel_flags for walk-off-ledge / fall.  0x00000040, with
#: dz(area) strictly negative in 1559 of 1559 corpus records.  It occurs ONLY
#: in files whose settings.maxFallHeight > 0 -- i.e. never in a monster-class
#: module AAS, where maxFallHeight is 0.0.
REACH_FALL = 0x00000040

#: travel_time for a fall = settings.tt_startWalkOffLedge + round(drop*K).
#: K fitted over the 1559 shipped 0x40 records (lazarus.aas_monster24,
#: mp_basin.aas_botplayer): median extra time is drop/22.2 across the whole
#: 32..896 unit range, within +-1 everywhere.
REACH_FALL_TIME_PER_UNIT = 1.0 / 22.2

#: The BSP split plane for a walkable surface at height Z sits at Z - 9.6.
#: Measured as areaBounds[leaf].minz - planeZ over every (Z-plane, area-leaf)
#: node in the corpus: 9.6 is the modal value (1984 nodes; the runner-up 18.0
#: is maxStepHeight, used where a step joins two areas).  The gridroom uses
#: 9.6 exclusively: plane 12 = (0 0 1) d=9.6 for the z=0 floor and plane 7 =
#: (0 0 1) d=-3350.4 for the z=3360 ceiling.
BSP_FLOOR_EPS = 9.6

#: node.field4 for a node whose split plane is horizontal.  1 in 100% of the
#: (Z, node, area), (Z, node, node) and (Z, area, area) shipped nodes
#: (19279 + 43071 + 4895 records).  0 never appears on a Z-plane node.
#: Its *meaning* is unknown -- see the report.
NODE_F4_Z = 1

#: node.field4 for a node whose split plane is vertical.  0 in 61405/61563
#: (XY, node, area) and 150254/150292 (XY, area, area) shipped nodes.
NODE_F4_XY = 0

#: Spacing between successive walk reachabilities along a shared edge.
#: Bracketed by the gridroom itself: a 4880-unit edge gets 9 intervals and a
#: 336-unit edge gets 1, so the divisor is in (541.2, 608.75].  The exact
#: rule is unresolved; any value in the bracket reproduces both.
WALK_REACH_SPACING = 576.0

#: Each walk reachability endpoint is inset 5 units from the ends of the
#: shared edge (gridroom: edge y -1160..3720 -> samples at -1155 and 3715).
WALK_REACH_END_INSET = 5.0

#: ...and displaced 1 unit perpendicular, into the from/to area respectively
#: (gridroom: edge at x=-280 -> start x=-279, end x=-281).
REACH_SIDE_OFFSET = 1.0

#: idAAS2File::Load and ::LoadBinary both reject a tree deeper than this
#: (decomp_core.log:504 and :1028, "tree depth = %d for tree %d in '%s'").
MAX_TREE_DEPTH = 0x80

#: How far inside the platform *area* the platform-side end of a traversal
#: sits.  This one number is OUR convention, not a donor value: the animation's
#: root-motion distance -- which is what fixes the landing point in
#: ``classic_90_climb`` -- is carried by neither the AAS nor the universal
#: traversal table.  One unit inside the area boundary is the convention the
#: module's own walk reachabilities use (``REACH_SIDE_OFFSET``), and it is what
#: guarantees the point resolves to the platform area under ``point_area``.
TRAVERSAL_INNER_INSET = REACH_SIDE_OFFSET

#: reachability.travel_flags for a barrier jump up / a walk off a barrier down.
#: ``AAS_TFL_BARRIERJUMP`` = 0x100 and ``AAS_TFL_WALKOFFBARRIER`` = 0x80
#: (``reference/snaphak_info/enumvals.hpp``).  These are the engine's *generic*
#: vertical links: shipped ``e2m8.aas_monster128`` -- a monster-class file --
#: carries 24 of each, every one of the 24 up records reciprocated by a down
#: record between the same two areas, all at dz = +-26, all with travel_time
#: ``tt_barrierJump`` (100), **none** paired with a traversalPoint and **none**
#: naming an animation.  The gate is ``settings.maxBarrierHeight``: 64 in
#: e2m8, 64 in lazarus, 92 in mp_basin -- and **0 in every SnapMap module**,
#: which is why no module ships one.  See ``study_generic.py``.
REACH_BARRIER_JUMP = 0x00000100
REACH_WALK_OFF_BARRIER = 0x00000080

#: The barrier-jump window is ``(maxStepHeight, maxBarrierHeight]``.  A
#: monster-class module AAS carries ``maxBarrierHeight = 0``, so emitting one
#: means also writing that setting; ``generic='off'`` (the default) does not.
BARRIER_HEIGHT_FOR_MONSTER_CLASS = 64.0

INT16_MIN, INT16_MAX = -32768, 32767


# --------------------------------------------------------------------------
# small geometry helpers
# --------------------------------------------------------------------------

def _round_half_even(v: float) -> int:
    """The engine's float->short conversion in FUN_14175E920.

    The decompilation reads ``(short)(int)(min + K) + 1`` / ``(short)(int)(max
    - K) - 1`` with K = -1.0; the ``(int)`` is SSE cvtss2si, i.e. round to
    nearest even, so the +-1 cancels and the result is simply round(v).
    Verified against the shipped gridroom, whose vertices are not exact
    integers (z = 3359.999755859375 stores as 3360).
    """
    return int(round(v))


def _clamp16(v: float) -> int:
    return max(INT16_MIN, min(INT16_MAX, int(v)))


def _trunc(v: float) -> int:
    """C truncation toward zero -- how the shipped reachability endpoints are
    quantised (gridroom edge y=-1223.99987 -> endpoints -1224 / -1222)."""
    return int(v)


# --------------------------------------------------------------------------
# BSP queries
# --------------------------------------------------------------------------

def tree_root(f: A.AasFile) -> int:
    """Root node index.  Every shipped tree record is ``( 0 0 1 ) 1 1 N``;
    node 0 is a dummy with both children 0, so ``a`` = 1 is the root."""
    return f.trees[0].a if f.trees else 1


def point_area(f: A.AasFile, x: float, y: float, z: float,
               root: Optional[int] = None) -> int:
    """Walk the BSP the way the engine does: ``n.p + dist > 0`` takes child0.

    Returns the area number, or 0 for "no area".  Verified against the
    gridroom: (0, 1000, 10) -> area 7, (0, 1000, 3355) -> area 1.
    """
    n = tree_root(f) if root is None else root
    guard = 0
    while n > 0:
        nd = f.nodes[n]
        p = f.planes[nd.plane_num]
        d = p.a * x + p.b * y + p.c * z + p.dist
        n = nd.child0 if d > 0 else nd.child1
        guard += 1
        if guard > 4096:
            raise A.AasError("BSP walk did not terminate (cycle?)")
    return -n


def tree_depth(f: A.AasFile, root: Optional[int] = None) -> int:
    """Maximum root-to-leaf depth, counting the root as depth 1.

    ``FUN_1417783C0`` is not decompiled, so the exact counting convention is a
    hypothesis; this is the conservative reading (a leaf reference costs no
    level).  ``Load``/``LoadBinary`` reject > 0x80.
    """
    n = tree_root(f) if root is None else root
    if n <= 0:
        return 0
    best = 0
    stack = [(n, 1)]
    while stack:
        node, d = stack.pop()
        if d > best:
            best = d
        nd = f.nodes[node]
        for c in (nd.child0, nd.child1):
            if c > 0:
                stack.append((c, d + 1))
    return best


def tree_areas(f: A.AasFile, root: Optional[int] = None) -> set:
    """Set of area numbers reachable as leaves of the tree."""
    n = tree_root(f) if root is None else root
    out = set()
    if n <= 0:
        return out
    stack = [n]
    seen = set()
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        nd = f.nodes[node]
        for c in (nd.child0, nd.child1):
            if c > 0:
                stack.append(c)
            elif c < 0:
                out.add(-c)
    return out


# --------------------------------------------------------------------------
# platform description
# --------------------------------------------------------------------------

@dataclass
class Platform:
    x0: float
    y0: float
    x1: float
    y1: float
    z: float
    name: str = ""

    def normalised(self) -> "Platform":
        return Platform(min(self.x0, self.x1), min(self.y0, self.y1),
                        max(self.x0, self.x1), max(self.y0, self.y1),
                        self.z, self.name)

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def depth(self) -> float:
        return self.y1 - self.y0

    def inset(self, r: float) -> "Platform":
        """Shrink by the agent radius and snap to integers, inward.

        Integer corners matter: ``areaBounds`` is ``round()`` of the area's
        edge extents (FUN_14175E920), so a fractional rect would make the
        stated bounds up to half a unit *larger* than the volume the BSP
        actually gives the area.  Snapping inward keeps areaBounds exact and
        never claims space the platform does not have.
        """
        return Platform(float(math.ceil(self.x0 + r)),
                        float(math.ceil(self.y0 + r)),
                        float(math.floor(self.x1 - r)),
                        float(math.floor(self.y1 - r)),
                        float(round(self.z)), self.name)


@dataclass
class AugmentReport:
    module: str = ""
    nav_class: str = ""
    counts_before: Dict[str, int] = field(default_factory=dict)
    counts_after: Dict[str, int] = field(default_factory=dict)
    depth_before: int = 0
    depth_after: int = 0
    emitted: List[dict] = field(default_factory=list)
    skipped: List[dict] = field(default_factory=list)
    reachabilities: List[dict] = field(default_factory=list)
    traversals: List[dict] = field(default_factory=list)
    traversals_skipped: List[dict] = field(default_factory=list)
    traversal_anim_names: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "module": self.module,
            "nav_class": self.nav_class,
            "counts_before": self.counts_before,
            "counts_after": self.counts_after,
            "tree_depth_before": self.depth_before,
            "tree_depth_after": self.depth_after,
            "platforms_emitted": self.emitted,
            "platforms_skipped": self.skipped,
            "reachabilities_added": self.reachabilities,
            "traversals_added": self.traversals,
            "traversals_skipped": self.traversals_skipped,
            "traversal_anim_names": self.traversal_anim_names,
            "notes": self.notes,
        }


# --------------------------------------------------------------------------
# the augmenter
# --------------------------------------------------------------------------

class Augmenter:
    """Adds platform areas to a copy of a shipped AAS."""

    def __init__(self, src: A.AasFile, *, fall: str = "auto",
                 pvs: str = "copy", inset: bool = True,
                 cluster_mode: str = "join", void_carve: str = "skip",
                 traversal: str = "auto", generic: str = "off"):
        if fall not in ("auto", "always", "never"):
            raise ValueError("fall must be auto|always|never")
        if generic not in ("off", "on"):
            raise ValueError("generic must be off|on")
        if pvs not in ("copy", "empty"):
            raise ValueError("pvs must be copy|empty")
        if cluster_mode not in ("join", "own"):
            raise ValueError("cluster_mode must be join|own")
        if void_carve not in ("skip", "on"):
            raise ValueError("void_carve must be skip|on")
        self.src = src
        self.f = copy.deepcopy(src)
        self.fall = fall
        self.pvs = pvs
        self.inset = inset
        self.cluster_mode = cluster_mode
        self.void_carve = void_carve
        # traversal: "auto" = every demon that can reach that height, "never"
        # = none, or a comma-separated list of demon keys.
        self.traversal = traversal
        # generic: "on" also emits AAS_TFL_BARRIERJUMP / WALKOFFBARRIER for a
        # drop inside the barrier window.  Off by default -- see
        # REACH_BARRIER_JUMP.
        self.generic = generic
        if traversal not in ("auto", "never"):
            unknown = [k for k in traversal.split(",")
                       if k.strip() and k.strip() not in T.BY_KEY]
            if unknown:
                raise ValueError("unknown demon(s) %s; known: %s"
                                 % (unknown, sorted(T.BY_KEY)))
        self.report = AugmentReport()
        self.report.counts_before = dict(self.f.counts())
        self.report.depth_before = tree_depth(self.f)
        # dedup tables over the *existing* data
        self._vert_by_key: Dict[Tuple[int, int, int], int] = {}
        for i, v in enumerate(self.f.vertices):
            self._vert_by_key.setdefault(self._vkey(v.x, v.y, v.z), i)
        self._edge_by_key: Dict[Tuple[int, int], int] = {}
        for i, e in enumerate(self.f.edges):
            self._edge_by_key.setdefault((e.v0, e.v1), i)
        self._plane_by_key: Dict[Tuple[float, float, float, float], int] = {}
        for i, p in enumerate(self.f.planes):
            self._plane_by_key.setdefault((p.a, p.b, p.c, p.dist), i)

    # -- settings shortcuts -------------------------------------------
    @property
    def agent_radius(self) -> float:
        s = self.f.settings
        return max(s["bbox_maxx"], s["bbox_maxy"],
                   -s["bbox_minx"], -s["bbox_miny"])

    @property
    def agent_height(self) -> float:
        return self.f.settings["bbox_maxz"] - self.f.settings["bbox_minz"]

    @property
    def agent_footprint(self) -> Tuple[float, float]:
        s = self.f.settings
        return (s["bbox_maxx"] - s["bbox_minx"],
                s["bbox_maxy"] - s["bbox_miny"])

    # -- interning ----------------------------------------------------
    @staticmethod
    def _vkey(x, y, z):
        return (round(x, 3), round(y, 3), round(z, 3))

    def _vertex(self, x, y, z) -> int:
        k = self._vkey(x, y, z)
        i = self._vert_by_key.get(k)
        if i is None:
            i = len(self.f.vertices)
            self.f.vertices.append(A.Vertex(float(x), float(y), float(z)))
            self._vert_by_key[k] = i
        return i

    def _edge(self, v0: int, v1: int) -> int:
        """Return a *signed* edge index: +i if the edge runs v0->v1, -i if it
        already exists as v1->v0 (the shipped convention -- a negative
        edgeIndex entry means the edge is traversed reversed)."""
        i = self._edge_by_key.get((v0, v1))
        if i is not None:
            e = self.f.edges[i]
            if e.flags == EDGE_FLAGS_BOUNDARY:
                e.flags = EDGE_FLAGS_SHARED
            return i
        i = self._edge_by_key.get((v1, v0))
        if i is not None:
            e = self.f.edges[i]
            if e.flags == EDGE_FLAGS_BOUNDARY:
                e.flags = EDGE_FLAGS_SHARED
            return -i
        i = len(self.f.edges)
        self.f.edges.append(A.Edge(v0, v1, EDGE_FLAGS_BOUNDARY))
        self._edge_by_key[(v0, v1)] = i
        return i

    def _plane(self, a, b, c, dist) -> int:
        # round-trip through float32 so the key matches what read_binary gives
        import struct as _s
        a, b, c, dist = _s.unpack(">4f", _s.pack(">4f", a, b, c, dist))
        k = (a, b, c, dist)
        i = self._plane_by_key.get(k)
        if i is None:
            i = len(self.f.planes)
            self.f.planes.append(A.Plane(a, b, c, dist))
            self._plane_by_key[k] = i
        return i

    def _node(self, plane_num: int, field4: int, c0: int, c1: int) -> int:
        i = len(self.f.nodes)
        self.f.nodes.append(A.Node(plane_num, field4, c0, c1))
        return i

    # -- admission ----------------------------------------------------
    def _surfaces_above(self, p: Platform,
                        others: Sequence[Platform]) -> float:
        """Clearance above ``p``: distance to the lowest thing that overlaps
        it in XY and sits above it.  Uses the module's own areas (from
        areaBounds) plus the other platforms."""
        best = float("inf")
        for i, a in enumerate(self.f.areas):
            if i == 0:
                continue
            b = self.f.areaBounds[i]
            if b.minz <= p.z:
                continue
            if b.maxx <= p.x0 or b.minx >= p.x1:
                continue
            if b.maxy <= p.y0 or b.miny >= p.y1:
                continue
            best = min(best, b.minz - p.z)
        for q in others:
            if q is p or q.z <= p.z:
                continue
            if q.x1 <= p.x0 or q.x0 >= p.x1:
                continue
            if q.y1 <= p.y0 or q.y0 >= p.y1:
                continue
            best = min(best, q.z - p.z)
        return best

    def admit(self, platforms: Sequence[Platform]
              ) -> Tuple[List[Platform], List[dict]]:
        """Filter platforms this nav class can actually stand on.

        Two rules, both from the class's own settings block:

        * footprint -- the *effective* (radius-inset) rectangle must be at
          least the agent's bounding box footprint.  The inset itself is
          confirmed: the gridroom's floor slabs stop 24/48/64 units short of
          the x walls in the 48/96/128 class files, exactly the agent radius.
        * headroom -- clearance to the next surface above must be at least the
          agent's height (settings bbox maxz - minz).
        """
        fw, fd = self.agent_footprint
        r = self.agent_radius if self.inset else 0.0
        keep, skip = [], []
        for p in platforms:
            p = p.normalised()
            eff = p.inset(r)
            if eff.width < fw or eff.depth < fd:
                skip.append({
                    "platform": p.name, "rect": [p.x0, p.y0, p.x1, p.y1],
                    "z": p.z, "reason": "footprint",
                    "detail": ("effective %gx%g after %g-unit agent-radius "
                               "inset, needs %gx%g"
                               % (eff.width, eff.depth, r, fw, fd))})
                continue
            head = self._surfaces_above(p, platforms)
            if head < self.agent_height:
                skip.append({
                    "platform": p.name, "rect": [p.x0, p.y0, p.x1, p.y1],
                    "z": p.z, "reason": "headroom",
                    "detail": ("clearance %g, agent height %g"
                               % (head, self.agent_height))})
                continue
            for c in (eff.x0, eff.y0, eff.x1, eff.y1, eff.z):
                if not (INT16_MIN < c < INT16_MAX):
                    skip.append({
                        "platform": p.name,
                        "rect": [p.x0, p.y0, p.x1, p.y1], "z": p.z,
                        "reason": "int16-range",
                        "detail": "coordinate %g outside int16" % c})
                    break
            else:
                keep.append(p)
        return keep, skip

    # -- area construction --------------------------------------------
    def _add_area(self, eff: Platform, carrier: int) -> int:
        """Append one walkable area for ``eff`` and return its index."""
        f = self.f
        # closed edge loop, clockwise seen from +Z -- the winding of every
        # floor area of the gridroom (verified by shoelace on areas 2, 5, 8).
        corners = [(eff.x0, eff.y1), (eff.x1, eff.y1),
                   (eff.x1, eff.y0), (eff.x0, eff.y0)]
        vs = [self._vertex(x, y, eff.z) for x, y in corners]
        first_ei = len(f.edgeIndex)
        n_edges = 0
        for k in range(4):
            ei = self._edge(vs[k], vs[(k + 1) % 4])
            f.edgeIndex.append(A.IndexEntry(ei))
            n_edges += 1

        # cluster.  See choose_cluster() for the justification.
        cluster = self._choose_cluster(carrier)
        can = sum(1 for a in f.areas[1:] if a.cluster == cluster)

        first_pvs = len(f.obstaclePVS)
        if self.pvs == "copy" and 0 <= carrier < len(f.areas):
            row = self._pvs_row(carrier)
            f.obstaclePVS.extend(A.ObstaclePvsByte(b) for b in row)

        area = A.Area(
            flags=AREA_FLAGS_FLOOR,
            travel_flags=AREA_TRAVEL_FLAGS_FLOOR,
            num_edges=n_edges,
            first_edge_index=first_ei,
            cluster=cluster,
            cluster_area_num=can,
            first_obstacle_pvs=first_pvs,
            first_reach_from=-1,
            first_reach_to=-1,
            runtime1c=0,
            first_area_cover=len(f.areaCoverIndex),
            num_area_cover=0,
            first_trav_point=0,
            num_trav_point=0,
            extra28=0,
            extra2a=0,
        )
        idx = len(f.areas)
        f.areas.append(area)
        f.areaBounds.append(A.AreaBounds(
            _clamp16(_round_half_even(eff.x0)),
            _clamp16(_round_half_even(eff.y0)),
            _clamp16(_round_half_even(eff.z)),
            _clamp16(_round_half_even(eff.x1)),
            _clamp16(_round_half_even(eff.y1)),
            _clamp16(_round_half_even(eff.z))))
        # cluster bookkeeping: w0 == w1 == number of areas in the cluster,
        # true in 20/20 shipped payloads.
        c = f.clusters[cluster]
        c.w0 = c.w1 = can + 1
        return idx

    def _pvs_row(self, area_idx: int) -> List[int]:
        f = self.f
        lo = f.areas[area_idx].first_obstacle_pvs
        nxt = [a.first_obstacle_pvs for a in f.areas[area_idx + 1:]]
        hi = nxt[0] if nxt else len(f.obstaclePVS)
        hi = max(hi, lo)
        return [o.value for o in f.obstaclePVS[lo:hi]]

    def _choose_cluster(self, carrier: int) -> int:
        """Which cluster a platform area joins.

        **Join the carrier's cluster.**  Two facts decide it:

        * ``portalIndex`` is empty in 20/20 shipped payloads and the single
          ``portals`` record is all-zero, so this module (and every other
          sampled module AAS) has no real portal.  Clusters can therefore not
          be linked to each other at all in the file.
        * The one area the gridroom *does* put in its own cluster -- the
          ceiling, cluster 1 -- is also the one area with no reachabilities
          (``first_reach_from`` / ``_to`` == -1).  Giving a platform its own
          cluster reproduces exactly that unreachable shape.

        ``--cluster own`` is offered for A/B testing; it keeps the
        ``w0 == w1 == count`` invariant either way.
        """
        f = self.f
        if self.cluster_mode == "own":
            f.clusters.append(A.Cluster(0, 0, 0, 0))
            return len(f.clusters) - 1
        if 0 < carrier < len(f.areas):
            return f.areas[carrier].cluster
        # fall back to the most populated cluster
        counts: Dict[int, int] = {}
        for a in f.areas[1:]:
            counts[a.cluster] = counts.get(a.cluster, 0) + 1
        return max(counts, key=lambda k: counts[k]) if counts else 0

    # -- BSP ----------------------------------------------------------
    def _carve(self, area_idx: int, eff: Platform) -> int:
        """Splice ``area_idx`` into the BSP for the volume above ``eff``.

        Descends from the root with the agent's standing box.  Wherever the
        box reaches a leaf slot that holds a real area, the slot is replaced
        by a chain of six-at-most new nodes::

            z  > eff.z - 9.6  ->  x > x0 -> x < x1 -> y > y0 -> y < y1
                                                             -> -area_idx
            (any test failing)  ->  the original leaf

        Leaf slots holding 0 ("no area") are left alone by default
        (``void_carve='skip'``): that keeps every new node in one of the
        child-kind combinations whose ``field4`` value is unambiguous in
        shipped data -- (Z, node, area) = 1 in 19279/19279, (XY, node, area)
        = 0 in 61405/61563, (XY, area, area) = 0 in 150254/150292.  The
        combinations with a void child carry only the unexplained
        0x8000xxxx / 0x7fffxxxx values in shipped data, so authoring one is a
        guess.  The consequence is that a platform overhanging the module's
        navigable space is not navigable over the overhang; ``run()``
        measures and reports that as ``footprint_covered``.
        ``void_carve='on'`` carves them anyway (see the report).

        Returns the number of leaf slots carved.
        """
        f = self.f
        z0 = eff.z - BSP_FLOOR_EPS
        z1 = eff.z + self.agent_height
        box = (eff.x0, eff.y0, z0, eff.x1, eff.y1, z1)
        eps = 1e-3

        planes = [
            (self._plane(0.0, 0.0, 1.0, -(eff.z - BSP_FLOOR_EPS)), NODE_F4_Z),
            (self._plane(1.0, 0.0, 0.0, -eff.x0), NODE_F4_XY),
            (self._plane(-1.0, 0.0, 0.0, eff.x1), NODE_F4_XY),
            (self._plane(0.0, 1.0, 0.0, -eff.y0), NODE_F4_XY),
            (self._plane(0.0, -1.0, 0.0, eff.y1), NODE_F4_XY),
        ]

        def chain(original_leaf: int, cell) -> Optional[int]:
            """Build the carve chain for one leaf and return its head node.

            Split planes the leaf's own cell already satisfies are dropped
            (they would always take the same branch), which is what keeps the
            tree shallow.  ``cell`` is a superset of the true convex cell --
            oblique split planes on the path are not clipped -- so dropping a
            plane the *superset* satisfies is always sound.  Returns None when
            the cell lies wholly outside the platform, i.e. nothing to carve.
            """
            keep = []
            for pn, f4 in planes:
                p = self.f.planes[pn]
                s = _box_side(cell, p, 0.0)
                if s == "front":
                    continue                 # cell is wholly inside: drop it
                if s == "back":
                    return None              # cell is wholly outside
                keep.append((pn, f4))
            if not keep:
                # The whole cell is the platform.  Replace the leaf outright.
                return None if original_leaf == -area_idx else -area_idx
            head = -area_idx
            for pn, f4 in reversed(keep):
                head = self._node(pn, f4, head, original_leaf)
            return head

        carved = 0
        root = tree_root(f)
        if root <= 0:
            return 0
        BIG = 1e9
        stack = [(root, (-BIG, -BIG, -BIG, BIG, BIG, BIG))]
        while stack:
            ni, cell = stack.pop()
            nd = f.nodes[ni]
            p = f.planes[nd.plane_num]
            side = _box_side(box, p, eps)
            kids = ((0, nd.child0), (1, nd.child1))
            for slot, child in kids:
                if side == "front" and slot == 1:
                    continue
                if side == "back" and slot == 0:
                    continue
                sub = _clip_cell(cell, p, slot == 0)
                if child > 0:
                    stack.append((child, sub))
                    continue
                if child == 0 and self.void_carve != "on":
                    continue
                new_head = chain(child, sub)
                if new_head is None:
                    continue
                if slot == 0:
                    nd.child0 = new_head
                else:
                    nd.child1 = new_head
                carved += 1
        return carved

    def _footprint_coverage(self, area_idx: int, eff: Platform,
                            n: int = 9) -> Tuple[float, float]:
        """Fraction of the platform's footprint that resolves to its area,
        and the fraction that the *source* file already answered as void."""
        hit = void = 0
        tot = 0
        for i in range(n):
            for j in range(n):
                px = eff.x0 + (eff.x1 - eff.x0) * (i + 0.5) / n
                py = eff.y0 + (eff.y1 - eff.y0) * (j + 0.5) / n
                tot += 1
                if point_area(self.f, px, py, eff.z + 2.0) == area_idx:
                    hit += 1
                if point_area(self.src, px, py, eff.z + 2.0) == 0:
                    void += 1
        return hit / float(tot), void / float(tot)

    # -- reachabilities -----------------------------------------------
    def _flat_box(self, area_idx: int):
        b = self.f.areaBounds[area_idx]
        if b.minz != b.maxz:
            return None
        return (b.minx, b.miny, b.maxx, b.maxy, b.minz)

    def _walk_links(self, ai: int, bi: int) -> List[A.Reachability]:
        """Walk reachabilities across the shared edge of two flat areas.

        Shape copied from the gridroom's own 100 records: endpoints are
        1 unit either side of the shared edge (start inside ``from``, end
        inside ``to``), at the edge's z, sampled along the edge with the ends
        inset 5 units, plus one at the exact edge midpoint.
        """
        A_ = self._flat_box(ai)
        B_ = self._flat_box(bi)
        if A_ is None or B_ is None:
            return []
        ax0, ay0, ax1, ay1, az = A_
        bx0, by0, bx1, by1, bz = B_
        if abs(az - bz) > self.f.settings["maxStepHeight"]:
            return []
        ox0, ox1 = max(ax0, bx0), min(ax1, bx1)
        oy0, oy1 = max(ay0, by0), min(ay1, by1)
        if ox1 < ox0 or oy1 < oy0:
            return []
        out: List[A.Reachability] = []
        if ox1 == ox0 and oy1 > oy0:          # vertical shared segment
            xe = ox0
            sgn = 1.0 if (ax0 + ax1) / 2 < xe else -1.0
            for t in _samples(oy0, oy1):
                out.append(_reach(REACH_WALK, REACH_WALK_TIME, ai, bi,
                                  (xe - sgn * REACH_SIDE_OFFSET, t, az),
                                  (xe + sgn * REACH_SIDE_OFFSET, t, bz)))
        elif oy1 == oy0 and ox1 > ox0:        # horizontal shared segment
            ye = oy0
            sgn = 1.0 if (ay0 + ay1) / 2 < ye else -1.0
            for t in _samples(ox0, ox1):
                out.append(_reach(REACH_WALK, REACH_WALK_TIME, ai, bi,
                                  (t, ye - sgn * REACH_SIDE_OFFSET, az),
                                  (t, ye + sgn * REACH_SIDE_OFFSET, bz)))
        return out

    def _fall_links(self, ai: int, eff: Platform) -> List[A.Reachability]:
        """One walk-off-ledge reachability per platform edge, to whatever the
        BSP says is under the point just outside that edge.

        ``travel_flags`` 0x40 and the travel-time fit are both taken from
        shipped 0x40 records -- but note those records only exist in files
        whose ``maxFallHeight`` > 0, which no monster-class module AAS has.
        ``fall='auto'`` therefore emits nothing for a monster class; use
        ``fall='always'`` to emit them anyway (an off-precedent deviation).
        """
        f = self.f
        max_fall = f.settings["maxFallHeight"]
        tt = f.settings["tt_startWalkOffLedge"]
        out: List[A.Reachability] = []
        mids = [
            ((eff.x0 + eff.x1) / 2, eff.y1, 0.0, 1.0),
            ((eff.x0 + eff.x1) / 2, eff.y0, 0.0, -1.0),
            (eff.x0, (eff.y0 + eff.y1) / 2, -1.0, 0.0),
            (eff.x1, (eff.y0 + eff.y1) / 2, 1.0, 0.0),
        ]
        seen = set()
        for mx, my, nx, ny in mids:
            ox = mx + nx * REACH_SIDE_OFFSET
            oy = my + ny * REACH_SIDE_OFFSET
            target = point_area(f, ox, oy, eff.z)
            if target <= 0 or target == ai:
                continue
            tb = self._flat_box(target)
            if tb is None:
                continue
            tz = tb[4]
            drop = eff.z - tz
            if drop <= 0:
                continue
            if drop <= f.settings["maxStepHeight"]:
                # inside the step regime the demon walks down; no shipped 0x40
                # record spans less than 48 units (mp_basin), and _step_links
                # already emits the walk pair.
                continue
            if self.fall == "never":
                continue
            if self.fall == "auto" and drop > max_fall:
                continue
            key = (target, round(ox), round(oy))
            if key in seen:
                continue
            seen.add(key)
            time = int(tt) + int(round(drop * REACH_FALL_TIME_PER_UNIT))
            out.append(_reach(REACH_FALL, time, ai, target,
                              (mx - nx * REACH_SIDE_OFFSET,
                               my - ny * REACH_SIDE_OFFSET, eff.z),
                              (ox, oy, tz)))
        return out

    # -- baked traversals ---------------------------------------------
    def _demons(self, family: str, drop: float) -> List[T.Monster]:
        """The demons offered a link over ``drop`` -- an **arbitrary** height.

        A demon is offered the link when ``traversal_table.select_distance``
        can serve the drop from an animation it really has, i.e. when the drop
        is within ``MAX_STRETCH`` of its largest nominal in that family.  The
        58-placeholder capability rule still binds: the zombie's ``LEDGE_UP``
        stops at 128 (so 256 units of climb), the hellified soldier's at 192
        (384 units), and the Cyberdemon is not in the table at all.
        """
        if self.traversal == "never":
            return []
        avail = T.eligible_for_drop(family, drop)
        if self.traversal == "auto":
            return avail
        want = {k.strip() for k in self.traversal.split(",") if k.strip()}
        return [m for m in avail if m.key in want]

    def _resolve(self, x: float, y: float, z: float, want: int) -> bool:
        return point_area(self.f, x, y, z) == want

    def _platform_edges(self, ai: int, eff: Platform, req: Platform):
        """``(axis, outward sign, area edge, wall, floor area, floor z, drop)``
        for each of the four platform edges that has a flat floor area outside
        it and below it.  Shared by the step, barrier and traversal linkers so
        they all see exactly the same geometry."""
        f = self.f
        mx = (eff.x0 + eff.x1) / 2.0
        my = (eff.y0 + eff.y1) / 2.0
        sides = [
            (1, +1.0, eff.y1, req.y1), (1, -1.0, eff.y0, req.y0),
            (0, -1.0, eff.x0, req.x0), (0, +1.0, eff.x1, req.x1),
        ]
        out = []
        for axis, sgn, area_edge, wall in sides:
            along = area_edge + sgn * REACH_SIDE_OFFSET
            probe = (along, my, eff.z) if axis == 0 else (mx, along, eff.z)
            bi = point_area(f, probe[0], probe[1], probe[2])
            if bi <= 0 or bi == ai:
                continue
            tb = self._flat_box(bi)
            if tb is None:
                continue
            floor_z = float(tb[4])
            drop = eff.z - floor_z
            if drop <= 0:
                continue
            out.append((axis, sgn, area_edge, wall, bi, floor_z, drop))
        return out

    def _step_links(self, ai: int, eff: Platform, req: Platform,
                    already: set) -> List[A.Reachability]:
        """Plain walk links for a platform inside the **step** regime.

        ``settings.maxStepHeight`` is 18 for every monster class (16 for the
        botplayer).  Across the 26-payload donor corpus, **94 327** plain-walk
        (0x20) reachabilities join two flat areas and **not one** of them spans
        more than that: the whole observed distribution of the area-floor
        ``|dz|`` is 0 (99.09 %), 1, 6, 8, 12 and 16, and the largest endpoint
        ``|sz - ez|`` anywhere is 16.  A height change at or below
        ``maxStepHeight`` therefore needs **no traversal at all** -- the demon
        walks it -- which is why players report short volumes "somewhat
        working" today.

        Shape copied from the stepped pairs of ``hell_long_hall_wide`` and
        ``wc_office_arena``: a reciprocated pair of 0x20 records with
        ``travel_time`` 5, endpoints one unit either side of the shared edge,
        **each endpoint at its own area's z** (``(-1118 -1415 96) ->
        (-1118 -1417 80)``, dz 16).  All 54 stepped area pairs of
        ``wc_office_arena`` and all 4 of ``hell_long_hall_wide`` are
        reciprocated, so both directions are emitted.

        ``_walk_links`` cannot do this job: it only fires when the two flat
        boxes share a degenerate edge segment, and a generated platform is
        carved *inside* a floor slab, so their footprints overlap in 2D
        instead.  ``already`` holds the (from, to) pairs ``_walk_links``
        covered, so nothing is emitted twice; two different platform edges
        that reach the *same* floor slab are both linked, exactly as the
        traversal linker does.
        """
        f = self.f
        step = float(f.settings["maxStepHeight"])
        out: List[A.Reachability] = []
        for axis, sgn, area_edge, _wall, bi, floor_z, drop in \
                self._platform_edges(ai, eff, req):
            if drop > step:
                continue
            if (ai, bi) in already or (bi, ai) in already:
                continue
            lo, hi = ((eff.y0, eff.y1) if axis == 0 else (eff.x0, eff.x1))
            inner = area_edge - sgn * REACH_SIDE_OFFSET
            outer = area_edge + sgn * REACH_SIDE_OFFSET
            for t in _samples(lo, hi):
                up = (outer, t, floor_z) if axis == 0 else (t, outer, floor_z)
                dn = (inner, t, eff.z) if axis == 0 else (t, inner, eff.z)
                if not self._resolve(dn[0], dn[1], eff.z + 2.0, ai):
                    continue
                if not self._resolve(up[0], up[1], floor_z + 2.0, bi):
                    continue
                out.append(_reach(REACH_WALK, REACH_WALK_TIME, bi, ai,
                                  up, dn))
                out.append(_reach(REACH_WALK, REACH_WALK_TIME, ai, bi,
                                  dn, up))
            self.report.notes.append(
                "platform %r edge %s%s: drop %g is within maxStepHeight %g, "
                "so it is linked with plain walk reachabilities in both "
                "directions and needs no traversal animation"
                % (req.name, "+" if sgn > 0 else "-", "xy"[axis], drop, step))
        return out

    def _barrier_links(self, ai: int, eff: Platform, req: Platform,
                       already: set) -> List[A.Reachability]:
        """Generic ``BARRIERJUMP`` / ``WALKOFFBARRIER`` links, ``generic='on'``.

        The one vertical link shipped data makes **without** naming a per-demon
        animation.  Emitted only for drops in
        ``(maxStepHeight, maxBarrierHeight]`` and only on request, because
        every SnapMap module ships ``maxBarrierHeight = 0`` and this therefore
        also rewrites that setting.  See ``REACH_BARRIER_JUMP``.
        """
        f = self.f
        step = float(f.settings["maxStepHeight"])
        limit = float(f.settings["maxBarrierHeight"]) or \
            BARRIER_HEIGHT_FOR_MONSTER_CLASS
        tt = int(f.settings["tt_barrierJump"])
        out: List[A.Reachability] = []
        for axis, sgn, area_edge, _wall, bi, floor_z, drop in \
                self._platform_edges(ai, eff, req):
            if not (step < drop <= limit):
                continue
            if (ai, bi) in already or (bi, ai) in already:
                continue
            mid = ((eff.y0 + eff.y1) / 2.0 if axis == 0
                   else (eff.x0 + eff.x1) / 2.0)
            inner = area_edge - sgn * REACH_SIDE_OFFSET
            outer = area_edge + sgn * REACH_SIDE_OFFSET
            up = ((outer, mid, floor_z) if axis == 0
                  else (mid, outer, floor_z))
            dn = (inner, mid, eff.z) if axis == 0 else (mid, inner, eff.z)
            if not self._resolve(dn[0], dn[1], eff.z + 2.0, ai):
                continue
            if not self._resolve(up[0], up[1], floor_z + 2.0, bi):
                continue
            out.append(_reach(REACH_BARRIER_JUMP, tt, bi, ai, up, dn))
            out.append(_reach(REACH_WALK_OFF_BARRIER, tt, ai, bi, dn, up))
            if f.settings["maxBarrierHeight"] < drop:
                f.settings["maxBarrierHeight"] = limit
                self.report.notes.append(
                    "settings.maxBarrierHeight raised from 0 to %g so the "
                    "barrier-jump links are inside the file's own declared "
                    "regime (e2m8.aas_monster128 declares 64)" % limit)
            self.report.notes.append(
                "platform %r edge %s%s: drop %g is in the barrier window "
                "(%g, %g], linked with AAS_TFL_BARRIERJUMP up and "
                "AAS_TFL_WALKOFFBARRIER down -- no animation, no "
                "traversalPoint (the e2m8 shape)"
                % (req.name, "+" if sgn > 0 else "-", "xy"[axis], drop,
                   step, limit))
        return out

    def _traversal_links(self, ai: int, eff: Platform,
                         req: Platform) -> List[dict]:
        """Up- and down-traversal specs for one platform, one per demon per
        usable platform edge.

        Geometry, copied from ``classic_90_climb.aas_monster48``:

        * the ledge lip is the *requested* platform edge -- the wall face --
          because the platform *area* is inset by the agent radius, exactly as
          the module's own floor areas are;
        * the floor-side endpoint sits ``|offset.x|`` units outside that lip,
          where ``offset.x`` is the universal traversal table's own per-demon
          offset.  That rule reproduces the start x of all fourteen traversal
          reachabilities of ``classic_90_climb``: its up links start at
          ``384 + |offset|`` (416 imp, 424 hellified soldier, 457 hellknight)
          and its down links at ``320 - |offset|`` (300, 304, 296, 292);
        * the platform-side endpoint sits ``TRAVERSAL_INNER_INSET`` inside the
          platform area.  That one is our convention, not a donor value --
          see the constant.

        Every endpoint is checked with ``point_area``; anything that does not
        land in the area it claims is dropped and reported rather than
        written.

        **The height is arbitrary.**  Nothing is snapped and no height is
        refused for being unquantised.  The endpoints written are the true
        geometry; the animation is only *selected* by
        ``traversal_table.select_distance`` -- nearest available nominal -- and
        the engine delta-corrects it onto those endpoints at run time
        (``animDeltaCorrection_t``, ``DELTA_CORRECTION_CATEGORY_TRAVERSAL``).
        Shipped data does exactly this: of the 2484 paired traversal records
        whose animation is a universal-table LEDGE row, only 10.5 % have
        ``|dz|`` equal to the number in the animation's own name.  A link is
        refused only when the demon has no animation in that family or the
        drop is past ``T.MAX_STRETCH`` times its largest one.
        """
        f = self.f
        if self.traversal == "never":
            return []
        step = float(f.settings["maxStepHeight"])
        out: List[dict] = []
        mx = (eff.x0 + eff.x1) / 2.0
        my = (eff.y0 + eff.y1) / 2.0

        def pt(axis: int, along: float, z: float):
            return (along, my, z) if axis == 0 else (mx, along, z)

        for axis, sgn, area_edge, wall, bi, floor_z, drop in \
                self._platform_edges(ai, eff, req):
            if drop <= step:
                # the step regime: _step_links walks it, no animation needed
                continue
            if not T.eligible_for_drop("LEDGE_UP", drop) and \
                    not T.eligible_for_drop("LEDGE_DOWN", drop):
                self.report.traversals_skipped.append({
                    "platform": req.name, "area": ai, "floor_area": bi,
                    "axis": "xy"[axis], "outward": sgn, "drop": drop,
                    "reason": "beyond-every-animation",
                    "detail": ("drop %g is more than %.2fx the largest "
                               "traversal animation any demon has (%d); "
                               "shipped data never stretches one further"
                               % (drop, T.MAX_STRETCH,
                                  T.LEGAL_DISTANCES[-1]))})
                continue
            inner = area_edge - sgn * TRAVERSAL_INNER_INSET
            inner_pt = pt(axis, inner, eff.z)
            if not self._resolve(inner_pt[0], inner_pt[1], eff.z + 2.0, ai):
                self.report.traversals_skipped.append({
                    "platform": req.name, "area": ai, "floor_area": bi,
                    "axis": "xy"[axis], "outward": sgn, "drop": drop,
                    "reason": "platform-endpoint-outside-area",
                    "detail": "point %s resolves to area %d, not %d"
                              % (inner_pt, point_area(f, inner_pt[0],
                                                      inner_pt[1],
                                                      eff.z + 2.0), ai)})
                continue
            for family, up in (("LEDGE_UP", True), ("LEDGE_DOWN", False)):
                for mon in self._demons(family, drop):
                    dist, ratio, why = T.select_distance(mon, family, drop)
                    if dist is None:
                        self.report.traversals_skipped.append({
                            "platform": req.name, "area": ai,
                            "floor_area": bi, "demon": mon.key,
                            "family": family, "drop": drop,
                            "axis": "xy"[axis], "outward": sgn,
                            "reason": why.split(":")[0], "detail": why})
                        continue
                    err = drop - dist
                    anim = T.animation(mon, family, dist)
                    off = abs(anim.offset_x)
                    outer = wall + sgn * off
                    outer_pt = pt(axis, outer, floor_z)
                    if not self._resolve(outer_pt[0], outer_pt[1],
                                         floor_z + 2.0, bi):
                        self.report.traversals_skipped.append({
                            "platform": req.name, "area": ai,
                            "floor_area": bi, "demon": mon.key,
                            "family": family, "distance": dist,
                            "axis": "xy"[axis], "outward": sgn,
                            "reason": "floor-endpoint-outside-area",
                            "detail": ("the animation's %g-unit offset puts "
                                       "the floor end at %s, which resolves "
                                       "to area %d, not %d"
                                       % (off, outer_pt,
                                          point_area(f, outer_pt[0],
                                                     outer_pt[1],
                                                     floor_z + 2.0), bi))})
                        continue
                    time, prov = T.travel_time(mon, family, dist, anim)
                    if prov == "unknown":
                        self.report.traversals_skipped.append({
                            "platform": req.name, "demon": mon.key,
                            "family": family, "distance": dist,
                            "reason": "no-observed-travel-time",
                            "detail": "no shipped record uses %s or any "
                                      "neighbouring distance" % anim.path})
                        continue
                    start, end = ((outer_pt, inner_pt) if up
                                  else (inner_pt, outer_pt))
                    # facing is the XY travel direction: inward climbing up,
                    # outward dropping down (classic_90_climb w18 is
                    # 0x8002 == -32766 on its -X climb and 0x7FFE on the +X
                    # drop back).
                    d = -sgn if up else sgn
                    dxy = (d, 0.0) if axis == 0 else (0.0, d)
                    out.append({
                        "platform": req.name,
                        "demon": mon.key, "family": family,
                        "distance": dist, "drop": drop,
                        # how far the engine must delta-correct the clip
                        "animation_error": err, "animation_ratio": ratio,
                        "selection": why,
                        "anim": anim.path, "anim_offset_x": anim.offset_x,
                        "travel_time": time, "travel_time_source": prov,
                        "travel_flags": mon.travel_flags, "d30": mon.d30,
                        "from_area": bi if up else ai,
                        "to_area": ai if up else bi,
                        "start": start, "end": end, "dir": dxy,
                        "axis": "xy"[axis], "outward": sgn,
                    })
        return out

    def _emit_traversals(self, specs: List[dict]) -> None:
        """Write the specs as reachabilities + traversalPoints + anim names.

        Layout copied from ``classic_90_climb.aas_monster48``:

        * the traversal reachabilities are a contiguous *tail* of the
          reachability array (30..43 of 44 there; 5616..5872 of 5873 in
          ``wc_office_arena``);
        * ``traversalPoints[0]`` is an all-but-dummy record and the real
          records run 1..N, grouped by ``from_area`` in ascending area order,
          so ``area.first_trav_point`` / ``num_trav_point`` partition them
          (area 4 owns 1..6 and area 8 owns 7..14 there);
        * ``traversalPoints[j].d28`` is the index of the paired reachability
          and ``w24`` the index into ``traversalAnimNames``.
        """
        f = self.f
        if not specs:
            return
        if f.traversalPoints and len(f.traversalPoints) > 1:
            # regrouping shipped points would move indices other records may
            # depend on; no module we augment has any, so refuse loudly.
            raise A.AasError(
                "source already has %d traversalPoints; merging into an "
                "existing traversal set is not implemented"
                % (len(f.traversalPoints) - 1))

        # animation names: one lump entry per distinct path, appended after
        # whatever the source had (none, in every module we augment).
        anim_index: Dict[str, int] = {}
        for i, n in enumerate(f.traversalAnimNames):
            anim_index.setdefault(n.name, i)
        for s in specs:
            if s["anim"] not in anim_index:
                anim_index[s["anim"]] = len(f.traversalAnimNames)
                f.traversalAnimNames.append(_anim_name(s["anim"]))

        specs = sorted(specs, key=lambda s: (s["from_area"], s["to_area"],
                                             s["family"], s["demon"]))

        if not f.traversalPoints:
            f.traversalPoints.append(A.TraversalPoint(**T.DUMMY_POINT))

        base = len(f.reachabilities)
        for k, s in enumerate(specs):
            sx, sy, sz = s["start"]
            ex, ey, ez = s["end"]
            f.reachabilities.append(_reach(
                s["travel_flags"], s["travel_time"],
                s["from_area"], s["to_area"], s["start"], s["end"]))
            dx, dy = s["dir"]
            tp = A.TraversalPoint(
                f0=float(sx), f4=float(sy), f8=float(sz),
                fc=float(ex), f10=float(ey), f14=float(ez),
                w18=A._u16(int(round(dx * T.DIR_UNIT))),
                w1a=A._u16(int(round(dy * T.DIR_UNIT))),
                w1c=0, w1e=0, w20=0, w22=0,
                w24=anim_index[s["anim"]], w26=0,
                d28=base + k,
                w2c=T.TP_W2C, w2e=T.TP_W2E, d30=s["d30"],
                w34=s["from_area"], w36=s["to_area"],
                w38=T.TP_W38, w3a=T.TP_W3A)
            f.traversalPoints.append(tp)
            s["reachability"] = base + k
            s["traversal_point"] = len(f.traversalPoints) - 1
            s["anim_index"] = anim_index[s["anim"]]

        # per-area ownership of the point range
        for a in f.areas:
            a.first_trav_point = 0
            a.num_trav_point = 0
        for j, tp in enumerate(f.traversalPoints):
            if j == 0:
                continue
            a = f.areas[tp.w34]
            if a.num_trav_point == 0:
                a.first_trav_point = j
            a.num_trav_point += 1

        self.report.traversals = [
            {k: (list(v) if isinstance(v, tuple) else v)
             for k, v in s.items()} for s in specs]
        # call out the aggressive stretches: 1.563 is the p95 of the shipped
        # actual/nominal ratio, 2.0 the p99 and the generator's own ceiling.
        hard = [s for s in specs if s.get("animation_ratio", 1.0) > 1.563]
        if hard:
            worst = max(hard, key=lambda s: s["animation_ratio"])
            self.report.notes.append(
                "%d of %d traversals stretch their animation past the shipped "
                "p95 of 1.56x; the worst is %s %s over %g units on a "
                "%d-unit animation (%.2fx). Shipped data does go this far "
                "(max 2.25x) but these are the records to watch in a live test"
                % (len(hard), len(specs), worst["demon"], worst["family"],
                   worst["drop"], worst["distance"],
                   worst["animation_ratio"]))
        self.report.traversal_anim_names = [n.name
                                            for n in f.traversalAnimNames]

    # -- driver -------------------------------------------------------
    def run(self, platforms: Sequence[Platform]) -> A.AasFile:
        f = self.f
        keep, skip = self.admit(platforms)
        self.report.skipped = skip
        r = self.agent_radius if self.inset else 0.0
        new_areas: List[Tuple[int, Platform, Platform]] = []

        for p in sorted(keep, key=lambda q: q.z):
            eff = p.inset(r)
            carrier = point_area(f, (eff.x0 + eff.x1) / 2,
                                 (eff.y0 + eff.y1) / 2, eff.z)
            ai = self._add_area(eff, carrier)
            carved = self._carve(ai, eff)
            new_areas.append((ai, eff, p))
            cov, void = self._footprint_coverage(ai, eff)
            self.report.emitted.append({
                "platform": p.name,
                "requested_rect": [p.x0, p.y0, p.x1, p.y1],
                "effective_rect": [eff.x0, eff.y0, eff.x1, eff.y1],
                "agent_radius_inset": r,
                "z": p.z,
                "area": ai,
                "cluster": f.areas[ai].cluster,
                "carrier_area": carrier,
                "bsp_leaf_slots_carved": carved,
                "footprint_covered": round(cov, 4),
                "footprint_over_void_in_source": round(void, 4),
            })
            if cov < 1.0:
                self.report.notes.append(
                    "platform %r (area %d) covers only %.1f%% of its "
                    "footprint in the BSP; %.1f%% of that footprint is over "
                    "space the shipped file already answers as 'no area' "
                    "(void_carve=%s)"
                    % (p.name, ai, cov * 100.0, void * 100.0,
                       self.void_carve))

        # reachabilities: walk between anything that abuts, then falls
        added = 0
        walked: set = set()
        for ai, eff, _req in new_areas:
            for bi in range(1, len(f.areas)):
                if bi == ai:
                    continue
                for rr in self._walk_links(ai, bi):
                    f.reachabilities.append(rr)
                    walked.add((ai, bi))
                    added += 1
                for rr in self._walk_links(bi, ai):
                    f.reachabilities.append(rr)
                    walked.add((bi, ai))
                    added += 1
        # ...then the step regime: a platform whose drop is at or below
        # settings.maxStepHeight is joined by plain walk links in both
        # directions and needs no traversal animation at all.
        for ai, eff, req in new_areas:
            for rr in self._step_links(ai, eff, req, walked):
                f.reachabilities.append(rr)
                added += 1
        # ...then, on request, the generic barrier jump.
        if self.generic == "on":
            for ai, eff, req in new_areas:
                for rr in self._barrier_links(ai, eff, req, walked):
                    f.reachabilities.append(rr)
                    added += 1
        for ai, eff, _req in new_areas:
            for rr in self._fall_links(ai, eff):
                f.reachabilities.append(rr)
                added += 1
        for rr in f.reachabilities[len(f.reachabilities) - added:]:
            self.report.reachabilities.append({
                "travel_flags": "0x%08x" % rr.travel_flags,
                "travel_time": rr.travel_time,
                "from_area": rr.from_area, "to_area": rr.to_area,
                "start": [rr.sx, rr.sy, rr.sz],
                "end": [rr.ex, rr.ey, rr.ez]})

        # ...and last, the baked traversals, which must be a contiguous tail
        # of the reachability array (as they are in every shipped donor).
        specs: List[dict] = []
        for ai, eff, req in new_areas:
            specs += self._traversal_links(ai, eff, req)
        self._emit_traversals(specs)
        if new_areas and self.traversal != "never" and not specs:
            # only alarming when nothing else climbs either: inside the step
            # regime the walk links are the correct answer.
            climbable = {r.to_area for r in f.reachabilities
                         if r.travel_flags in (REACH_WALK,
                                               REACH_BARRIER_JUMP)}
            stranded = [ai for ai, _e, _r in new_areas if ai not in climbable]
            if stranded:
                self.report.notes.append(
                    "no baked traversal was emitted; nothing links the floor "
                    "UP onto area(s) %s, so a demon can fall off but not "
                    "climb on" % stranded)

        f.relink_reachabilities()

        # tree.c == (number of distinct areas the tree references) + 1,
        # true in 20/20 shipped payloads.
        if f.trees:
            f.trees[0].c = len(tree_areas(f)) + 1

        self.report.counts_after = dict(f.counts())
        self.report.depth_after = tree_depth(f)
        if self.report.depth_after > MAX_TREE_DEPTH:
            self.report.notes.append(
                "TREE DEPTH %d EXCEEDS THE LOADER LIMIT 0x80"
                % self.report.depth_after)
        if not new_areas:
            self.report.notes.append("no platform was emitted for this class")
        for ai, _eff, _req in new_areas:
            a = f.areas[ai]
            if a.first_reach_from < 0 and a.first_reach_to < 0:
                self.report.notes.append(
                    "area %d has no reachability at all -- it is an island; "
                    "vertical access must come from an info/traversal entity "
                    "(DESIGN-v2, AddTraversalReachability)" % ai)
        return f


def _box_side(box, p: A.Plane, eps: float) -> str:
    """Which side(s) of ``p`` the AABB ``box`` lies on.

    The engine takes child0 when ``n.p + dist > 0``.
    """
    x0, y0, z0, x1, y1, z1 = box
    lo = (p.a * (x0 if p.a > 0 else x1) + p.b * (y0 if p.b > 0 else y1)
          + p.c * (z0 if p.c > 0 else z1) + p.dist)
    hi = (p.a * (x1 if p.a > 0 else x0) + p.b * (y1 if p.b > 0 else y0)
          + p.c * (z1 if p.c > 0 else z0) + p.dist)
    if lo > eps:
        return "front"
    if hi <= -eps:
        return "back"
    return "both"


def _clip_cell(cell, p: A.Plane, front: bool):
    """Clip an AABB by an axis-aligned split plane.

    Non-axis-aligned planes leave the box alone, so the result is always a
    *superset* of the true convex cell -- which is what the pruning in
    ``chain`` needs to stay sound.
    """
    comps = (p.a, p.b, p.c)
    nz = [i for i, v in enumerate(comps) if v != 0.0]
    if len(nz) != 1:
        return cell
    ax = nz[0]
    comp = comps[ax]
    t = -p.dist / comp
    lo = list(cell[:3])
    hi = list(cell[3:])
    # front side is  comp*x + dist > 0
    if (comp > 0) == front:
        lo[ax] = max(lo[ax], t)
    else:
        hi[ax] = min(hi[ax], t)
    return (lo[0], lo[1], lo[2], hi[0], hi[1], hi[2])


def _samples(lo: float, hi: float) -> List[float]:
    """The gridroom's sample pattern along a shared edge."""
    a = lo + WALK_REACH_END_INSET
    b = hi - WALK_REACH_END_INSET
    if b < a:
        a = b = (lo + hi) / 2.0
    n = max(1, int(math.ceil((b - a) / WALK_REACH_SPACING)))
    pts = [a + (b - a) * k / n for k in range(n + 1)]
    pts.append((lo + hi) / 2.0)
    out, seen = [], set()
    for v in pts:
        t = _trunc(v)
        if t not in seen:
            seen.add(t)
            out.append(float(t))
    return out


def _anim_name(path: str) -> A.Name128:
    """One ``traversalAnimNames`` record: NUL-padded ASCII, zero after the
    terminator (verified over 299 shipped records, R-003 sec 1.3)."""
    raw = path.encode("latin-1")
    if len(raw) > 127:
        raise A.AasError("animation path %r is %d bytes; the record holds "
                         "127 plus a terminator" % (path, len(raw)))
    return A.Name128(name_bytes=raw.ljust(128, b"\0"))


def _reach(flags: int, time: int, a: int, b: int, s, e) -> A.Reachability:
    return A.Reachability(
        travel_flags=A._u32(flags), travel_time=A._u16(time),
        from_area=A._u16(a), to_area=A._u16(b), pad_a=0,
        sx=_clamp16(_trunc(s[0])), sy=_clamp16(_trunc(s[1])),
        sz=_clamp16(_trunc(s[2])),
        ex=_clamp16(_trunc(e[0])), ey=_clamp16(_trunc(e[1])),
        ez=_clamp16(_trunc(e[2])),
        runtime18=b"\0" * 8, next_from=-1, next_to=-1)


# --------------------------------------------------------------------------
# per-module, all three nav classes
# --------------------------------------------------------------------------

NAV_CLASSES = ("monster48", "monster96", "monster128")


def augment_module(src_dir: str, module: str, platforms: Sequence[Platform],
                   out_dir: str, *, classes: Sequence[str] = NAV_CLASSES,
                   **kw) -> dict:
    """Augment one module for every nav class and write the results."""
    os.makedirs(out_dir, exist_ok=True)
    manifest = {"module": module, "source_dir": os.path.abspath(src_dir),
                "output_dir": os.path.abspath(out_dir),
                "options": {k: v for k, v in kw.items()},
                "platforms_requested": [
                    {"name": p.name, "rect": [p.x0, p.y0, p.x1, p.y1],
                     "z": p.z} for p in platforms],
                "classes": {}}
    for cls in classes:
        src_path = os.path.join(src_dir, "%s.aas_%s" % (module, cls))
        raw = open(src_path, "rb").read()
        src = A.read_binary(raw)
        aug = Augmenter(src, **kw)
        aug.report.module = module
        aug.report.nav_class = cls
        out = aug.run(platforms)
        blob = A.write_binary(out)
        out_path = os.path.join(out_dir, "%s.aas_%s" % (module, cls))
        with open(out_path, "wb") as fh:
            fh.write(blob)
        rep = aug.report.to_json()
        rep["source_bytes"] = len(raw)
        rep["output_bytes"] = len(blob)
        rep["output_path"] = os.path.abspath(out_path)
        rep["agent_bbox"] = [src.settings["bbox_minx"], src.settings["bbox_miny"],
                             src.settings["bbox_minz"], src.settings["bbox_maxx"],
                             src.settings["bbox_maxy"], src.settings["bbox_maxz"]]
        rep["max_step_height"] = src.settings["maxStepHeight"]
        rep["max_fall_height"] = src.settings["maxFallHeight"]
        manifest["classes"][cls] = rep
    return manifest


def parse_platform(spec: str, idx: int) -> Platform:
    parts = spec.split(",")
    if len(parts) not in (5, 6):
        raise ValueError("platform spec must be x0,y0,x1,y1,z[,name]")
    vals = [float(v) for v in parts[:5]]
    name = parts[5] if len(parts) == 6 else "P%d" % idx
    return Platform(vals[0], vals[1], vals[2], vals[3], vals[4], name)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src-dir", required=True)
    ap.add_argument("--module", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--platform", action="append", default=[],
                    help="x0,y0,x1,y1,z[,name] (repeatable)")
    ap.add_argument("--fall", choices=("auto", "always", "never"),
                    default="auto")
    ap.add_argument("--traversal", default="auto",
                    help="auto = every demon with a real animation at the "
                         "platform height, never = none, or a comma-separated "
                         "list of demon keys (%s)"
                         % ",".join(sorted(T.BY_KEY)))
    ap.add_argument("--generic", choices=("off", "on"), default="off",
                    help="also emit AAS_TFL_BARRIERJUMP / "
                         "AAS_TFL_WALKOFFBARRIER for a drop inside "
                         "(maxStepHeight, maxBarrierHeight] -- the engine's "
                         "one animation-free vertical link, shipped in "
                         "e2m8.aas_monster128.  Off by default because every "
                         "SnapMap module ships maxBarrierHeight = 0, so "
                         "turning it on also rewrites that setting")
    ap.add_argument("--pvs", choices=("copy", "empty"), default="copy")
    ap.add_argument("--no-inset", action="store_true",
                    help="do not shrink the platform by the agent radius")
    ap.add_argument("--cluster", choices=("join", "own"), default="join")
    ap.add_argument("--void-carve", choices=("skip", "on"), default="skip",
                    help="carve BSP leaves that hold no area (no shipped "
                         "field4 precedent for the resulting node shapes)")
    ap.add_argument("--manifest", default=None)
    args = ap.parse_args(argv)

    plats = [parse_platform(s, i) for i, s in enumerate(args.platform)]
    man = augment_module(args.src_dir, args.module, plats, args.out,
                         fall=args.fall, pvs=args.pvs,
                         inset=not args.no_inset, cluster_mode=args.cluster,
                         void_carve=args.void_carve,
                         traversal=args.traversal, generic=args.generic)
    text = json.dumps(man, indent=2)
    if args.manifest:
        with open(args.manifest, "w") as fh:
            fh.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
