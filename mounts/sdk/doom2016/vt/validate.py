"""The virtual-texture board member's source-neutral checks: member layout, names, family, page PSNR and the decls that map the family (split from the board validator, DFC; moved verbatim)."""

import math
import os
import re
import struct
import numpy as np
from mounts.sdk.doom2016.vt import mega2, oracle, page


def check_member(path):
    errs = []
    m = mega2.Member(path)
    d = m.data
    sq = re.search(r"_sq(\d+)\.mega2$", path)
    square = int(sq.group(1)) if sq else 0
    want = struct.pack("<10I", mega2.MAGIC, mega2.VERSION, 16, mega2.LEVELS, mega2.TEXELS, mega2.TEXELS,
                       mega2.PAGES0, mega2.PAGES0, mega2.SQ_TEXELS, mega2.SQ_TEXELS)
    want += struct.pack("<4I", mega2.SQ_PAGES, mega2.SQ_PAGES, 2, 12)
    if d[:0x38] != want:
        errs.append("header constants differ from the family geometry")
    if not 1 <= square <= 16:
        errs.append("member name has no _sq1.._sq16 suffix")
    elif [tuple(e) for e in m.levels] != [tuple(e) for e in mega2.level_table(square)]:
        errs.append("level table is not square %d's" % square)
    if m.cell_count != mega2.CELLS:
        errs.append("cell count %d != %d" % (m.cell_count, mega2.CELLS))
    if m.index_off + 4 * m.cell_count > len(d) or m.table_off + 16 * m.page_count > len(d):
        errs.append("index or page table outside the file")
    pay_end = min(m.index_off, m.table_off)
    spans = []
    for i, (off, size) in enumerate(m.table):
        if off < mega2.HDR or off + size > pay_end:
            errs.append("page %d outside the payload area" % i)
        spans.append((off, off + size))
    spans.sort()
    for (a0, a1), (b0, _b1) in zip(spans, spans[1:]):
        if b0 < a1:
            errs.append("pages overlap at 0x%x" % b0)
            break
    used = set()
    for c in m.index:
        if c != mega2.EMPTY:
            if c >= m.page_count:
                errs.append("cell names page %d of %d" % (c, m.page_count))
                break
            used.add(c)
    if len(used) != m.page_count:
        errs.append("%d pages are not referenced by any cell" % (m.page_count - len(used)))
    return m, errs


def check_name(path):
    p = path.replace("\\", "/")
    k = p.find("virtualtextures/mods/")
    if k < 0:
        return ["member is not under virtualtextures/mods/<id>/"]
    rel = p[k:]
    errs = []
    if rel != rel.lower():
        errs.append("member path is not lower case")
    if "_vmtr" in rel:
        errs.append("member path contains _vmtr")
    if not re.match(r"^virtualtextures/mods/[^/]+/(.+/)?[^/]+_sq([1-9]|1[0-6])\.mega2$", rel):
        errs.append("member path is not virtualtextures/mods/<id>/<family>_sq<N>.mega2")
    return errs


def family_of(path):
    p = path.replace("\\", "/")
    rel = p[p.find("virtualtextures/") + len("virtualtextures/"):]
    return re.sub(r"_sq\d+\.mega2$", "", rel)


def psnr(a, b):
    e = ((a.astype(np.float64) - b.astype(np.float64)) ** 2).mean()
    return 99.0 if e == 0 else 10 * math.log10(255.0 * 255.0 / e)


def decl_mappings(decls_dir, family):
    """-> {decl path: (w, h, x, y)} for decls whose landpagefile names the family."""
    out = {}
    for root, _dirs, files in os.walk(decls_dir):
        for fn in files:
            if not fn.endswith(".decl"):
                continue
            p = os.path.join(root, fn)
            t = open(p, encoding="latin1").read()
            m = re.search(r'landpagefile\s+"([^"]*)"', t, re.I)
            if not m or m.group(1) != family:
                continue
            v = re.search(r"virtualmapping\s*\{([^}]*)\}", t, re.I)
            out[p] = tuple(float(x) for x in v.group(1).split(",")) if v else None
    return out
