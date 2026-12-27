"""Read AAS2 from the pack and exercise the module merge predicates offline.

Build 13954591, R2 Navigation. The stock path preserves cooked geometry,
including sub-unit edge rounding and a non-manifold edge in one 128 hull.
The generated profile requires exact seams, point queries and paired walks.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from math import isfinite
import struct

from mounts.sdk.doom2016.world.aas import augment
from mounts.sdk.doom2016.world.aas import codec as aas
from mounts.sdk.doom2016.world.aas import traversal_table as T


def _check(condition, what):
    if not condition:
        raise ValueError(f"AAS2 {what}")


def _decode(data, size):
    _check(size in (48, 96, 128), "unknown actor class")
    _check(len(data) >= 394, "incomplete header")
    for offset in (34, 102, 170):
        _check(struct.unpack_from(">I", data, offset)[0] == 64, "invalid settings name length")
    try:
        f = aas.read_binary(data)
    except (aas.AasError, struct.error) as exc:
        raise ValueError(f"AAS2 {exc}") from exc
    s = f.settings
    _check(len(f.counts()) == 22 and s.type == 1 and s.fileExtensionAAS == f"aas_monster{size}"
           and s.groupName == "aas" and s.explicitGroupName == f"aas{size}", "wrong class or lump schema")
    r = size // 2
    _check(all(map(isfinite, s.words)) and s.words[:6] == [-r, -r, 0, r, r, 96 if size == 48 else 180]
           and s.words[8:16] == [0, 0, -1, 1066, 18, 0, 0, 0]
           and abs(s.words[16] - .7) < 1e-6, "incorrect hull or movement settings")
    _check(not any((f.firstFakeVertex, f.firstFakeEdge, f.firstFakeEdgeIndex, f.firstFakeArea)),
           "unexpected fake geometry")
    _check(1 < len(f.areas) <= 65536 and len(f.areas) == len(f.areaBounds), "missing area bounds")
    _check(1 < len(f.nodes) and 1 < len(f.edges) and 1 < len(f.clusters) <= 32768
           and f.vertices and f.planes and f.cover and f.traversalPoints and f.hintNodes, "empty required lump")
    _check(f.areas[0] == aas.Area(0, 0, 0, 0, 0, 0, 0, -1, -1, 0, 0, 0, 0, 0, 0, 0)
           and f.areaBounds[0] == aas.AreaBounds(1, 1, 1, -1, -1, -1)
           and f.nodes[0] == aas.Node(0, 0, 0, 0) and f.clusters[0] == aas.Cluster(0, 0, 0, 0)
           and f.edges[0].v0 == f.edges[0].v1 == 0 and f.cover[0].area == 0
           and f.traversalPoints[0].w34 == f.traversalPoints[0].w36 == 0 and f.hintNodes[0].we == 0,
           "invalid sentinel")
    _check(f.portals == [aas.Portal(0, 0, 0, 0, 0, 65535)] and not f.portalIndex,
           "unexpected cluster portals before placement merge")
    _check(all(isfinite(v) for p in f.planes for v in (p.a, p.b, p.c, p.dist))
           and all(isfinite(v) for p in f.vertices for v in (p.x, p.y, p.z)), "non-finite geometry")
    _check(all(0 <= e.v0 < len(f.vertices) and 0 <= e.v1 < len(f.vertices) and e.v0 != e.v1
               for e in f.edges[1:]), "bad edge endpoint")
    _check(all(0 < entry.value < len(f.cover) for entry in f.areaCoverIndex)
           and all(0 < c.area < len(f.areas) for c in f.cover[1:]), "bad cover reference")
    return f


def _tree(f):
    _check(f.trees == [aas.Tree(0, 0, 1, 1, 1, len(f.areas))], "invalid tree root or limits")
    todo = [(1, 1)]
    seen, leaves = set(), set()
    maximum = 0
    while todo:
        i, depth = todo.pop()
        _check(i not in seen and depth <= 128, "cycle, repeated node or excessive tree depth")
        seen.add(i)
        maximum = max(maximum, depth)
        node = f.nodes[i]
        _check(0 <= node.plane_num < len(f.planes), f"node {i} plane out of range")
        for j in (node.child0, node.child1):
            _check(-len(f.areas) < j < len(f.nodes), f"node {i} child out of range")
            if j > 0:
                todo.append((j, depth + 1))
            elif j < 0:
                leaves.add(-j)
    _check(len(seen) + 1 == len(f.nodes) and len(leaves) + 1 == len(f.areas), "unreachable node or area")
    return maximum


def _obstacles(f):
    """Bound each PVS row by its successor, then verify the area sees itself."""
    stream = bytes(b.value for b in f.obstaclePVS)
    for i, area in enumerate(f.areas[1:], 1):
        pos = area.first_obstacle_pvs
        end = f.areas[i+1].first_obstacle_pvs if i+1 < len(f.areas) else len(stream)
        _check(pos < end <= len(stream) and (i != 1 or pos == 0), f"bad obstacle PVS offset {i}")
        bits = 0
        self_visible = False
        while bits < len(f.areas):
            _check(pos < end, f"truncated obstacle PVS {i}")
            token = stream[pos]
            pos += 1
            if token & 128:
                bits += (token & 63) + 1
                if token & 64:
                    _check(pos < end, f"truncated obstacle skip {i}")
                    bits += stream[pos] << 6
                    pos += 1
                _check(bits <= len(f.areas), f"excessive obstacle skip {i}")
            else:
                if bits <= i < bits + 7:
                    self_visible = bool(token & (1 << (i - bits)))
                _check(token >> min(7, len(f.areas) - bits) == 0, "invalid PVS padding")
                bits += 7
        _check(self_visible and pos == end, f"invalid obstacle PVS row {i}")


def _inside(box, x, y, z, epsilon):
    return (box.minx - epsilon <= x <= box.maxx + epsilon
            and box.miny - epsilon <= y <= box.maxy + epsilon
            and box.minz - epsilon <= z <= box.maxz + epsilon)


def _rings(f, stock):
    offset = cover_offset = 0
    usage = Counter()
    rings, clusters = {}, defaultdict(set)
    for i, area in enumerate(f.areas[1:], 1):
        _check(area.flags == 8 and area.travel_flags & 2 and 0 < area.cluster < len(f.clusters)
               and area.cluster_area_num not in clusters[area.cluster], f"invalid walk area {i}")
        clusters[area.cluster].add(area.cluster_area_num)
        _check(area.first_area_cover == cover_offset
               and area.first_trav_point + area.num_trav_point <= len(f.traversalPoints)
               and area.extra28 + area.extra2a <= len(f.hintNodes), f"bad area {i} metadata")
        cover_offset += area.num_area_cover
        _check(area.num_edges >= 3 and area.first_edge_index == offset
               and offset + area.num_edges <= len(f.edgeIndex), f"invalid edge span for area {i}")
        ring = []
        for ref in f.edgeIndex[offset:offset + area.num_edges]:
            k = ref.value
            _check(0 < abs(k) < len(f.edges), f"bad directed edge in area {i}")
            edge = f.edges[abs(k)]
            ring.append((edge.v0, edge.v1) if k > 0 else (edge.v1, edge.v0))
            usage[k] += 1
        offset += area.num_edges
        _check(all(q == r for (_, q), (r, _) in zip(ring, ring[1:] + ring[:1])), f"open ring in area {i}")
        points = [f.vertices[u] for u, _ in ring]
        box = f.areaBounds[i]
        _check(all(_inside(box, v.x, v.y, v.z, .01 if stock else 0) for v in points),
               f"vertices beyond area {i} bounds")
        _check(sum(p.x*q.y - q.x*p.y for p, q in zip(points, points[1:] + points[:1])) < 0,
               f"non-clockwise area {i}")
        if not stock:
            _check((box.minx, box.miny, box.minz, box.maxx, box.maxy, box.maxz)
                   == tuple(fn(getattr(p, axis) for p in points) for fn in (min, max) for axis in "xyz"),
                   f"loose area bounds {i}")
            _check(len({u for u, _ in ring}) == len(ring)
                   and all((q.x-p.x)*(r.y-q.y) <= (q.y-p.y)*(r.x-q.x)
                           for p, q, r in zip(points, points[1:] + points[:1], points[2:] + points[:2])),
                   f"non-convex area {i}")
            _check(augment.point_area(f, (box.minx+box.maxx)/2, (box.miny+box.maxy)/2, box.minz+2) == i,
                   f"bad area {i} BSP lookup")
        rings[i] = points

    _check(offset == len(f.edgeIndex) and cover_offset == len(f.areaCoverIndex), "unused area indices")
    for i, cluster in enumerate(f.clusters[1:], 1):
        _check(cluster.w0 == cluster.w1 == len(clusters[i]) and cluster.w0 > 0
               and not cluster.w2 and not cluster.w3 and clusters[i] == set(range(cluster.w0)),
               f"inconsistent cluster {i}")
    for i, edge in enumerate(f.edges[1:], 1):
        _check(usage[i] and (stock or (usage[i] == 1 and usage[-i] <= 1
                                       and (edge.flags == 0xc00 if usage[-i] else edge.flags in (0xc01, 0xc02)))),
               f"invalid shared edge {i}")
    return rings


def _walks(f, stock):
    """Reconstruct the link heads in one pass. Never follow unvalidated indices."""
    out = [-1] * len(f.areas)
    into = out.copy()
    counts, graph = Counter(), defaultdict(set)
    trav_reaches = {}
    quantized = 0
    seen_traversal = False
    for i, r in enumerate(f.reachabilities):
        a, b = r.from_area, r.to_area
        _check(0 < a < len(out) and 0 < b < len(out) and a != b
               and r.next_from == out[a] and r.next_to == into[b], f"invalid reach chain {i}")
        out[a] = into[b] = i
        p, q = (r.sx, r.sy, r.sz), (r.ex, r.ey, r.ez)
        _check(_inside(f.areaBounds[a], *p, int(stock)) and _inside(f.areaBounds[b], *q, int(stock)),
               f"reach {i} endpoint outside its floor")
        if (augment.point_area(f, r.sx, r.sy, r.sz+2) != a or augment.point_area(f, r.ex, r.ey, r.ez+2) != b):
            _check(stock, f"reach {i} BSP endpoint mismatch")
            quantized += 1
        if r.travel_flags == 32:
            _check(not seen_traversal or stock, f"walk {i} placed after traversal tail")
            _check(r.travel_time > 0 and f.areas[a].cluster == f.areas[b].cluster, f"invalid walk {i}")
            if not stock:
                _check(abs(p[2]-q[2]) <= 18 and abs(p[0]-q[0])+abs(p[1]-q[1]) == 2 and r.travel_time == 5,
                       f"walk {i} exceeds step or edge tolerance")
                counts[a, b, p, q] += 1
        elif r.travel_flags in T.OBSERVED_FLAGS:
            seen_traversal = True
            _check(r.travel_time > 0 and (stock or f.areas[a].cluster == f.areas[b].cluster),
                   f"invalid traversal reach {i}")
            trav_reaches[i] = r
        else:
            _check(False, f"unsupported reachability flags {r.travel_flags:#x} at {i}")
        graph[a].add(b)
    _check(all((a.first_reach_from, a.first_reach_to) == (out[i], into[i]) for i, a in enumerate(f.areas)),
           "wrong reach list heads")
    out_deg = Counter(r.from_area for r in f.reachabilities)
    in_deg = Counter(r.to_area for r in f.reachabilities)
    _check(all(n <= 256 for n in out_deg.values()) and all(n <= 256 for n in in_deg.values()),
           "area exceeds 256 reachability engine limit")
    _check(all(n == counts[b, a, q, p] == 1 for (a, b, p, q), n in counts.items()),
           "missing reverse walk or repeated endpoint")
    _check(len(f.traversalPoints) - 1 == len(trav_reaches), "unpaired traversal points")
    if trav_reaches and not stock:
        last_reach = -1
        by_area = defaultdict(list)
        for j, tp in enumerate(f.traversalPoints[1:], 1):
            _check(tp.d28 in trav_reaches and tp.d28 > last_reach, f"misordered traversal point {j}")
            last_reach = tp.d28
            r = trav_reaches[tp.d28]
            _check(0 <= tp.w24 < len(f.traversalAnimNames) and bool(f.traversalAnimNames[tp.w24].name),
                   f"invalid traversal animation index at {j}")
            _check(tp.w34 == r.from_area and tp.w36 == r.to_area, f"mismatched traversal areas at {j}")
            _check((round(tp.f0), round(tp.f4), round(tp.f8)) == (r.sx, r.sy, r.sz)
                   and (round(tp.fc), round(tp.f10), round(tp.f14)) == (r.ex, r.ey, r.ez),
                   f"mismatched traversal endpoints at {j}")
            by_area[tp.w34].append(j)
        for area_i, area in enumerate(f.areas[1:], 1):
            pts = by_area.get(area_i, [])
            if pts:
                _check(area.first_trav_point == pts[0] and area.num_trav_point == len(pts)
                       and pts == list(range(pts[0], pts[0] + len(pts))),
                       f"non-contiguous traversal slice on area {area_i}")
            else:
                _check(area.first_trav_point == 0 and area.num_trav_point == 0,
                       f"unexpected traversal count on area {area_i}")
    return graph, quantized


def _turn(x, y, turns):
    for _ in range(turns):
        x, y = -y, x
    return x, y


def _joins(f, rings, graph, doors, radius, stock):
    """Match measured blank-room strips after placement, one yaw at a time.

    The opposing stock strip extends r past the interface, has a 32-unit
    return, and its two walk starts flank the midpoint 5 units from the
    ends. Its inward axis in the paired frame is the new door's outward
    axis. Never infer a match from the presence of a doorway alone.
    """
    w, nominal = 192 - radius, 32 + radius
    strips = set()
    for door in doors:
        _check(len(door) == 6 and all(map(isfinite, door)), "invalid door")
        axis = int(door[0] != door[3])
        _check(door[axis] == door[axis+3] and door[4-axis] - door[1-axis] == 512
               and door[5] - door[2] >= f.settings.words[5], "unsupported door aperture")
        x, y, z = (door[0] + door[3])/2, (door[1] + door[4])/2, door[2]
        k = augment.point_area(f, x, y, z+2)
        _check(k in rings and k not in strips and graph[k], "missing or duplicate door approach")
        strips.add(k)
        bounds = f.areaBounds[k]
        _check(bounds.minz == bounds.maxz == z, "door floor height")
        normal = 1 if door[axis] > (bounds.miny+bounds.maxy if axis else bounds.minx+bounds.maxx)/2 else -1
        nx, ny = (0, normal) if axis else (normal, 0)
        walks = [r for r in f.reachabilities if r.from_area == k and r.travel_flags == 32]
        dx = sum(r.ex-r.sx for r in walks)
        dy = sum(r.ey-r.sy for r in walks)
        _check(dx or dy, "zero net door reach direction")
        _check(any(k in graph[j] for j in graph[k]), "door missing reverse walks")

        # The shipped negative-Y return differs from the nominal plane
        # by 0.000122 units. Keep its actual length; only the transverse
        # positions must match across both edges without any tolerance.
        inner = max((x-v.x)*nx + (y-v.y)*ny for v in rings[k])
        _check(abs(inner - nominal) <= (.001 if stock else 0), "wrong approach return")
        for yaw in range(4):
            ax, ay = _turn(nx, ny, yaw)
            ux, uy = _turn(dx, dy, yaw)
            inward = ax * (1 if ux > 0 else -1) if abs(ux) > abs(uy) else ay * (1 if uy > 0 else -1)
            _check(inward == -1, "door walks not opposed to the stock approach")

            def point(s, t):
                return ax*s - ay*t, ay*s + ax*t

            # Inclusive short bounds on the placed candidate and stock side.
            mx, my = zip(*(point(s, t) for s in (-radius, nominal) for t in (-w, w)))
            candidates = []
            for j, b in enumerate(f.areaBounds[1:], 1):
                if not b.minz <= z <= b.maxz:
                    continue
                px, py = zip(_turn(b.minx-x, b.miny-y, yaw), _turn(b.maxx-x, b.maxy-y, yaw))
                if min(px) <= max(mx) and min(mx) <= max(px) and min(py) <= max(my) and min(my) <= max(py):
                    candidates.append(j)
            _check(candidates == [k], "competing stock door matches")

            # Drop the outward edge, fix both longitudinal flanks to the
            # stock inner corners, then walk the resulting clockwise cycle.
            placed = [_turn(v.x-x, v.y-y, yaw) for v in rings[k]]
            start = point(-inner, -w)
            end = point(-inner, w)
            inside, flanks, outer = {}, set(), set()
            for p, q in zip(placed, placed[1:] + placed[:1]):
                u, v = p[0]*ax + p[1]*ay, q[0]*ax + q[1]*ay
                if u != v:
                    flanks.add((p, q))
                elif u == -inner:
                    inside[p] = q
                else:
                    outer.add((p, q))
            _check(flanks == {(end, point(radius, w)), (point(radius, -w), start)}
                   and outer == {(point(radius, w), point(radius, -w))}, "misaligned door flanks")
            tip = start
            while inside:
                _check(tip in inside, "disconnected inside chain")
                tip = inside.pop(tip)
            _check(tip == end, "wrong approach width")
            cycle = [start, end, point(nominal, w), point(nominal, -w)]
            _check(sum(p[0]*q[1]-p[1]*q[0] for p, q in zip(cycle, cycle[1:] + cycle[:1]))
                   == -4*(inner+nominal)*w, "invalid merged floor winding")
    if strips:
        todo = [min(strips)]
        seen = set()
        while todo:
            i = todo.pop()
            if i not in seen:
                seen.add(i)
                todo.extend(graph[i])
        _check(strips <= seen, "disconnected door approaches")
    return len(strips) * 4


def check_nav(data, size, doors=(), *, stock=False):
    """Check all 22 streams, geometry and per-placement walk joins."""
    f = _decode(data, size)
    depth = _tree(f)
    _obstacles(f)
    rings = _rings(f, stock)
    graph, quantized = _walks(f, stock)
    if not stock:
        _check(sum(e.flags == 0xc02 for e in f.edges) == len(doors), "unmatched door ledge")
        _check(all(abs(p.a*p.a+p.b*p.b+p.c*p.c-1) < 1e-5 for p in f.planes), "bad plane")
        visited = set()
        for i in rings:
            if i in visited:
                continue
            pending, count = [i], 0
            while pending:
                j = pending.pop()
                if j not in visited:
                    visited.add(j)
                    count += 1
                    pending.extend(graph[j])
            _check(count == f.clusters[f.areas[i].cluster].w0, f"disconnected cluster at area {i}")
    joins = _joins(f, rings, graph, doors, size // 2, stock)
    return dict(size=size, areas=len(f.areas)-1, reaches=len(f.reachabilities),
                traversals=len(f.traversalPoints)-1,
                clusters=len(f.clusters)-1, depth=depth, joins=joins,
                stock_endpoint_mismatches=quantized, lumps=f.counts())
