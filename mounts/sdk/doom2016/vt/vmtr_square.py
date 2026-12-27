"""Lit virtual textures for mods: the reference packer of the stock `_vmtr` family's free squares
(DOOM 2016 build 13954591). Snapmap+ (src/backend/vtpack.c) implements the same rules and is
tested against this module.

Why: every lit model program the game ships (skinvmtr, skinvmtrwounds, outside and the rest)
samples only the stock `_vmtr` family (record 1: vmtrpagetablemap, vmtrphysicalpagesmaparray0),
so a mod's lit pages must live inside that family. Squares 16, 8 and 7 hold no level-0 page and
only a few page rows at levels 1 to 8 (TL2 and VT2, live 2026-11-11); every other square is
mostly full (its member is 0.6 to 3 GB).

The mod form (relative to the mod; nothing names a square or another mod):
  member    virtualtextures/mods/<salt>/vmtr.mega2, a version 2 member whose level table is
            square 1's, its pages from the origin: the extent is the level-0 cells' bounding box
            (w, h pages); the node is the smallest power of two S >= max(w, h), at most 256;
            every non-empty cell at level L lies inside max(S >> L, 1) cells per side.
  materials landpagefile "mods/<salt>/vmtr", usevirtualmapping 1, virtualmapping { w, h, x, y }
            relative to the member's origin (x, y in square 1), no stock vmtr parameters.

The packer (deterministic for its inputs):
  place     nodes already held keep their place; every other mod, largest node first, then by
            key, takes the aligned S x S position, in the squares given (16, 8, 7), that touches no
            stock cell at levels 0..log2 S and no other node, choosing the most carried coarse
            levels (below), then the square given first, then the lowest row and column.
  carry     a mod's levels 0..log2 S are always written (its own cells shifted by the node's
            position >> L). A coarser level L (log2 S < L <= 8) is also written, as its own
            cell (L, 0, 0), while the node is aligned to 2^L, the stock cell there is empty and
            no other served node lies in that 2^L block. Levels 9 to 11 are the stock cells.
  member    per square, every stock page unchanged and in its stock order, then the pages of
            each served mod placed there in key order, each page once.
  material  in stock form: landpagefile and any stock vmtr line dropped, the stock vmtr tail
            added before the closing brace, x and y moved by the node's global position; a mod
            that finds no room is served without virtual-texture lines on the non-vmtr programs.

    python -m doomforge.doom2016.vt.vmtr_square --doom <DOOM> --mod <key>=<.../mods/<salt>/vmtr.mega2> [--mod ...] \
        --out <dir> [--materials <key>=<decl root> --rewritten <dir>]
"""
import argparse
import json
import os
import re

from mounts.sdk.doom2016.vt import mega2

SQUARES = (16, 8, 7)     # the nearly empty stock squares, in the order a tie prefers them
LIT_SQUARE = 1           # the relative form's own square
NODE_MAX = 256           # largest node: a 512 node is the whole square, top row included
CARRY_MAX = 8            # levels 9..11 are cells shared with other squares: always stock

STOCK_TAIL = (
    "physicalfilterparms\tphysicalvmtrfilterparms",
    "minlodmap\t_black",
    "pagetablemap\t_vmtrpagetable",
    "physicalmappingsmap\t_physicalvmtrmappings",
    "physicalpagesmaparray0\t_physicalvmtrpages0",
    "physicalpagesmaparray1\t_physicalvmtrpages0",
    "physicalpagesmap4\t_black",
    "physicalpagesprtmap4\t_black",
)
TAIL_KEYS = {t.split("\t")[0] for t in STOCK_TAIL}


def log2(n):
    return n.bit_length() - 1


def local_cells(member, square):
    """{L: set((x, y))} square-local non-empty cells."""
    col, row = mega2.square_origin(square)
    out = {L: set() for L in range(mega2.LEVELS)}
    for L, x, y, _p in member.cells():
        out[L].add((x - ((col * mega2.SQ_PAGES) >> L), y - ((row * mega2.SQ_PAGES) >> L)))
    return out


def lit_info(member):
    """The relative form's extent and node, or ValueError with the cause."""
    if [tuple(e) for e in member.levels] != [tuple(e) for e in mega2.level_table(LIT_SQUARE)]:
        raise ValueError("its level table is not the relative form's (square 1)")
    cells = local_cells(member, LIT_SQUARE)
    if not cells[0]:
        raise ValueError("it has no level-0 page")
    w = max(x for x, _ in cells[0]) + 1
    h = max(y for _, y in cells[0]) + 1
    S = 1
    while S < max(w, h):
        S <<= 1
    if S > NODE_MAX:
        raise ValueError("its pages cover %d x %d level-0 pages; at most %d x %d fit" % (w, h, NODE_MAX, NODE_MAX))
    for L in range(mega2.LEVELS):
        lim = max(S >> L, 1)
        for x, y in cells[L]:
            if x >= lim or y >= lim:
                raise ValueError("level %d cell %d,%d lies outside its %d-page node" % (L, x, y, S))
            if L + 1 < mega2.LEVELS and (x >> 1, y >> 1) not in cells[L + 1]:
                raise ValueError("level %d cell %d,%d has no level %d page above it" % (L, x, y, L + 1))
    return {"extent": [w, h], "node": S, "pages": member.page_count}


class Stock:
    """A stock square's member and its occupied cells (square-local)."""

    def __init__(self, member):
        self.member = member
        self.square = next(n for n in range(1, 17)
                           if [tuple(e) for e in member.levels] == [tuple(e) for e in mega2.level_table(n)])
        self.cells = local_cells(member, self.square)

    def empty(self, L, x0, y0, n):
        """No stock cell in the n x n level-L cells at (x0, y0)."""
        c = self.cells[L]
        return not any((x, y) in c for y in range(y0, y0 + n) for x in range(x0, x0 + n))


def fits(stock, x0, y0, S):
    for L in range(log2(S) + 1):
        if not stock.empty(L, x0 >> L, y0 >> L, max(S >> L, 1)):
            return False
    return True


def _overlap(a, b):
    """Nodes (x0, y0, S, square) overlap: same square and intersecting."""
    return (a[3] == b[3] and a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[2]
            and b[1] < a[1] + a[2])


def carry_level(stock, node, others):
    """Highest level written for node (x0, y0, S, square) among `others` (the node itself excluded)."""
    x0, y0, S, sq = node
    top = log2(S)
    for L in range(top + 1, CARRY_MAX + 1):
        n = 1 << L
        if x0 % n or y0 % n or not stock.empty(L, x0 >> L, y0 >> L, 1):
            break
        if any(_overlap((x0, y0, n, sq), o) for o in others):
            break
        top = L
    return top


def place(stocks, reqs, held=None):
    """stocks: [Stock] in the order a tie prefers them; reqs: {key: S}; held: {key: (x0, y0, square)}
    kept as they are. -> {key: (x0, y0, S, square)}; a key that finds no room is absent."""
    out = {}
    for k, (x0, y0, sq) in sorted((held or {}).items()):
        if k in reqs:
            out[k] = (x0, y0, reqs[k], sq)
    for k in sorted((k for k in reqs if k not in out), key=lambda k: (-reqs[k], k)):
        S = reqs[k]
        best = None
        for st in stocks:
            for y0 in range(0, mega2.SQ_PAGES - S + 1, S):
                for x0 in range(0, mega2.SQ_PAGES - S + 1, S):
                    c = (x0, y0, S, st.square)
                    if any(_overlap(c, o) for o in out.values()) or not fits(st, x0, y0, S):
                        continue
                    score = carry_level(st, c, list(out.values()))
                    if best is None or score > best[0]:
                        best = (score, c)
        if best:
            out[k] = best[1]
    return out


def compose(stock_member, mods, out_path):
    """mods: [(key, Member, (x0, y0, S, square))] served now; those in the stock member's square
    are merged. Writes the merged member; returns a report."""
    stock = Stock(stock_member)
    pages, cells = [], {}
    for i in range(stock_member.page_count):
        pages.append(stock_member.page_bytes(i))
    for L, x, y, p in stock_member.cells():
        cells[(L, x, y)] = p
    col, row = mega2.square_origin(stock.square)
    nodes = {k: n for k, _m, n in mods}
    rep = {"square": stock.square, "stock_pages": len(pages), "mods": {}}
    for key, m, node in sorted(mods, key=lambda t: t[0]):
        x0, y0, S, sq = node
        if sq != stock.square:
            continue
        top = carry_level(stock, node, [n for k, n in nodes.items() if k != key])
        own = local_cells(m, LIT_SQUARE)
        ids = {}
        written = 0
        for L in range(top + 1):
            gx0 = ((col * mega2.SQ_PAGES + x0) >> L)
            gy0 = ((row * mega2.SQ_PAGES + y0) >> L)
            for x, y in sorted(own[L], key=lambda c: (c[1], c[0])):
                p = m.page_id(L, x, y)
                g = (L, gx0 + x, gy0 + y)
                if g in cells:
                    raise ValueError("%s: level %d cell %d,%d is already taken" % (key, L, g[1], g[2]))
                if p not in ids:
                    ids[p] = len(pages)
                    pages.append(m.page_bytes(p))
                cells[g] = ids[p]
                written += 1
        rep["mods"][key] = {"node": list(node), "levels": top + 1, "cells": written, "pages": len(ids)}
    mega2.write_member(out_path, stock.square, cells, pages)
    rep["pages"] = len(pages)
    rep["bytes"] = os.path.getsize(out_path)
    return rep


_VM = re.compile(r"^virtualmapping\s*\{\s*([^}]*)\}\s*$", re.M)


def global_offset(node):
    """Texel offset (fraction of the family) of a node's origin, x and y."""
    col, row = mega2.square_origin(node[3])
    return ((col * mega2.SQ_PAGES + node[0]) * mega2.PAGE / mega2.TEXELS,
            (row * mega2.SQ_PAGES + node[1]) * mega2.PAGE / mega2.TEXELS)


def rewrite_material(text, node):
    """The material in stock form, its virtualmapping moved to the node."""
    dx, dy = global_offset(node)
    m = _VM.search(text)
    if not m:
        raise ValueError("no virtualmapping")
    w, h, x, y = (float(v) for v in m.group(1).split(","))
    vm = "virtualmapping\t{ %.10f, %.10f, %.10f, %.10f }" % (w, h, x + dx, y + dy)
    lines = []
    for line in text.replace(m.group(0), vm).splitlines():
        key = line.split(None, 1)[0].lower() if line.strip() else ""
        if key == "landpagefile" or key in TAIL_KEYS:
            continue
        lines.append(line)
    close = len(lines) - 1 - lines[::-1].index("}")
    return "\n".join(lines[:close] + list(STOCK_TAIL) + lines[close:]) + "\n"


PLAIN_DROP = {"landpagefile", "usevirtualmapping", "virtualmapping", "virtualtexturefeedbackfloat"} | TAIL_KEYS


def rewrite_plain(text):
    """The material of a mod whose pages found no room: no virtual-texture line, and the programs
    that read no virtual texture, so it draws its ordinary images."""
    lines = []
    for line in text.splitlines():
        key = line.split(None, 1)[0].lower() if line.strip() else ""
        if key in PLAIN_DROP:
            continue
        if key == "ambientprogram":
            line = "ambientprogram\toutsidenonvmtr"
        elif key == "shadowprogram":
            line = "shadowprogram\tshadownonvmtr"
        lines.append(line)
    lines.index("}")
    return "\n".join(lines) + "\n"


def lit_family(text):
    m = re.search(r'^landpagefile\s+"([^"]*)"', text, re.M | re.I)
    return m.group(1) if m else None


def main(argv=None):
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(description="Pack mods' lit pages into the stock _vmtr family's free squares.")
    ap.add_argument("--doom", required=True, help="the DOOM install (its virtualtextures/_vmtr_sq<N>.mega2)")
    ap.add_argument("--mod", action="append", default=[], help="<key>=<vmtr.mega2> (served)")
    ap.add_argument("--out", type=output_arg, required=True, help="folder the merged _vmtr_sq<N>.mega2 members are written to")
    ap.add_argument("--materials", action="append", default=[], help="<key>=<material decl root>")
    ap.add_argument("--rewritten", type=output_arg, help="folder the rewritten material decls are written to")
    a = ap.parse_args(argv)
    stocks = [Stock(mega2.Member(os.path.join(a.doom, "virtualtextures", "_vmtr_sq%d.mega2" % n))) for n in SQUARES]
    members, reqs = {}, {}
    for spec in a.mod:
        key, path = spec.split("=", 1)
        members[key] = mega2.Member(path)
        reqs[key] = lit_info(members[key])["node"]
    nodes = place(stocks, reqs)
    os.makedirs(a.out, exist_ok=True)
    rep = {"nodes": nodes, "not_placed": sorted(set(reqs) - set(nodes)), "squares": {}}
    for st in stocks:
        if any(n[3] == st.square for n in nodes.values()):
            rep["squares"][st.square] = compose(st.member, [(k, members[k], nodes[k]) for k in sorted(nodes)],
                                                os.path.join(a.out, "_vmtr_sq%d.mega2" % st.square))
    for spec in a.materials:
        key, root = spec.split("=", 1)
        for base, _dirs, files in os.walk(root):
            for f in files:
                if not f.endswith(".decl"):
                    continue
                p = os.path.join(base, f)
                with open(p, encoding="utf-8") as fh:
                    t = fh.read()
                fam = lit_family(t)
                if not fam or not fam.endswith("/vmtr"):
                    continue
                dst = os.path.join(a.rewritten, os.path.relpath(p, root))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(rewrite_material(t, nodes[key]) if key in nodes else rewrite_plain(t))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
