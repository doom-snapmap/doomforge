"""Validate a private mega2 family member (product docs/vt-baker.md, Validation 1 to 5).

    python -m doomforge.eternal.rules.board.validate --member <dir>/virtualtextures/mods/<id>/<name>_sq<N>.mega2
        [--layout <layout.json> --images <dir>]   round trip against the source composite
        [--decls <dir>]                            check the materials' landpagefile and mapping
        [--renderer vulkan|opengl|both] [--psnr 25] [--json <report.json>]

1. member: magic, version 2, the family constants, the level table of its square, the index and
   page table inside the file, every non-empty id below the page count, every page inside the
   payload area, no overlap;
2. every page: stored size = 16 + streams, consistent absent flags, streams of at most 65,535
   bytes, no lightmap flag;
3. round trip: every page decodes through the game's own decoder (doomforge/doom2016/vt/oracle.py, offline,
   identical to `sh_vt decode`) without a fault, and with --layout each L0 plane's 120 x 120 core
   matches the baked composite within the PSNR threshold. Stored upper levels must be byte-identical
   to the product's recursive pyramid rebuilt from decoded L0, including coverage and edge extension;
4. coverage: with --layout every rectangle's cells are non-empty at all 12 levels; rectangles
   inside the square and disjoint; with --decls every material naming this family maps its
   rectangle / 245,760 within 1e-6;
5. names: the member path is virtualtextures/mods/<id>/.../<name>_sq<N>.mega2, lower case,
   without _vmtr.
Exit status 0 only when every check passes.
"""
import argparse
import json
import math
import os
import re
import struct
import sys

import numpy as np

from mounts.doom_eternal.eternal.rules.board import bake
from mounts.sdk.doom2016.vt import mega2, oracle, page
from mounts.sdk.doom2016.vt.validate import (  # noqa: F401 - moved to the writer (DFC); re-exported for this module's users
    check_member,
    check_name,
    decl_mappings,
    family_of,
    psnr,
)


def validate(member, layout=None, images=None, decls=None, renderers=("vulkan",), threshold=25.0, log=print,
             lay=None, levels=None, chunk=1024):
    """``layout`` is a layout file, or ``lay`` the planned layout itself (the bake's layout.json: multilayer
    materials placed); ``levels`` the square's composite levels when the caller has them (the bake's), else they
    are rebuilt from the images (a square of plain materials). Pages are decoded ``chunk`` at a time."""
    report = {"member": member, "errors": [], "renderers": {}}
    errs = report["errors"]
    errs += check_name(member)
    m, e = check_member(member)
    errs += e
    sq = re.search(r"_sq(\d+)\.mega2$", member)
    square = int(sq.group(1)) if sq else 0
    bad, first_bad, big = 0, None, 0
    for i in range(m.page_count):
        p = m.page_bytes(i)
        problems = page.check(p)
        if problems:
            bad += 1
            first_bad = first_bad or problems
        big = max([big] + list(page.parse(p)["lengths"][:3]))
    if bad:
        errs.append("%d pages fail the page checks (first: %s)" % (bad, first_bad))
    report["pages"] = m.page_count
    report["member_bytes"] = len(m.data)
    report["stream_bytes_max"] = big
    if lay is None and layout:
        with open(layout) as f:
            lay = json.load(f)
    if lay is not None:
        lay = dict(lay)
        lay["family"] = family_of(member)
        bake.check_layout(lay)
        expect_cells = {(L, gx, gy) for (L, _cx, _cy, gx, gy) in bake.plan(lay, square)}
        have = {(L, x, y) for (L, x, y, _p) in m.cells()}
        if expect_cells - have:
            errs.append("%d rectangle cells are empty" % len(expect_cells - have))
        report["cells_extra"] = len(have - expect_cells)
        # The source mip chain independently samples multilayer textures. It is
        # not the input to the encoder above L0, especially at sparse edges.
        try:
            report["pyramid"] = mega2.verify_canonical(member)
        except ValueError as exc:
            errs.append(str(exc))
    for r in renderers:
        rr = {"decoded": 0}
        if lay is not None:
            if levels is None:
                levels, _fill = bake.composite_levels(dict(lay, square=square),
                                                      images or os.path.dirname(os.path.abspath(layout)),
                                                      log=lambda *a: None)
            ps = []
            worst = None
            work = bake.plan(lay, square)
            core = slice(mega2.BORDER, mega2.BORDER + mega2.PAGE)
            planes = bake.page_planes(levels, (item for item in work if item[0] == 0), square)
            for c0 in range(0, len(work), chunk):
                part = work[c0:c0 + chunk]
                pids = [m.page_id(L, gx, gy) for (L, _cx, _cy, gx, gy) in part]
                dec = oracle.decode_pages([m.page_bytes(pid) for pid in pids], r)
                rr["decoded"] += len(pids)
                for n, (L, cx, cy, gx, gy) in enumerate(part):
                    if L != 0:
                        continue
                    _item, exp = next(planes)
                    for k in range(3):
                        v = psnr(dec[n, k, core, core], exp[k, core, core])
                        ps.append(v)
                        if worst is None or v < worst[0]:
                            worst = (v, L, gx, gy, k)
            rr.update(source_planes=len(ps), psnr_min=min(ps), psnr_mean=float(np.mean(ps)), worst=worst)
            if min(ps) < threshold:
                errs.append("%s: plane PSNR %.2f dB below %.1f (level %d cell %d,%d plane %d)"
                            % (r, worst[0], threshold, worst[1], worst[2], worst[3], worst[4]))
        else:
            for c0 in range(0, m.page_count, chunk):
                oracle.decode_pages([m.page_bytes(i) for i in range(c0, min(m.page_count, c0 + chunk))], r)
                rr["decoded"] = min(m.page_count, c0 + chunk)
        report["renderers"][r] = rr
    if decls:
        fam = family_of(member)
        maps = decl_mappings(decls, fam)
        report["decls"] = len(maps)
        col, row = mega2.square_origin(square)
        mine = 0
        for p, v in maps.items():
            if v is None or len(v) != 4:
                errs.append("%s: no virtualmapping { w, h, x, y }" % p)
                continue
            w, h, x, y = (round(t * mega2.TEXELS) for t in v)
            if any(abs(a - b / mega2.TEXELS) > 1e-6 for a, b in zip(v, (w, h, x, y))):
                errs.append("%s: virtualmapping is not a whole-texel rectangle" % p)
            lx, ly = x - col * mega2.SQ_TEXELS, y - row * mega2.SQ_TEXELS
            if not (0 <= lx < mega2.SQ_TEXELS and 0 <= ly < mega2.SQ_TEXELS):
                continue                     # a material of another square of the family
            mine += 1
            for L in range(mega2.LEVELS):
                for cx, cy in bake.level_cells([(lx, ly, w, h)], L):
                    gx, gy = bake.global_cell(square, L, cx, cy)
                    if m.page_id(L, gx, gy) is None:
                        errs.append("%s: level %d cell %d,%d empty" % (p, L, gx, gy))
                        break
        if not maps:
            errs.append("no material under %s names landpagefile %r" % (decls, fam))
    report["ok"] = not errs
    return report


def main(argv=None):
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(description="Validate a private mega2 family member.")
    ap.add_argument("--member", required=True)
    ap.add_argument("--layout")
    ap.add_argument("--images")
    ap.add_argument("--decls")
    ap.add_argument("--renderer", default="vulkan", choices=("vulkan", "opengl", "both"))
    ap.add_argument("--psnr", type=float, default=25.0)
    ap.add_argument("--json", type=output_arg)
    a = ap.parse_args(argv)
    rs = ("vulkan", "opengl") if a.renderer == "both" else (a.renderer,)
    rep = validate(a.member, a.layout, a.images, a.decls, rs, a.psnr)
    txt = json.dumps(rep, indent=1, default=str)
    if a.json:
        with open(a.json, "w") as f:
            f.write(txt)
    print(txt)
    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    main()
