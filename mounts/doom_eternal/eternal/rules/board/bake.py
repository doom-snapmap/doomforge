"""Bake a private mega2 virtual-texture family for DOOM 2016 (build 13954591).

Input is a layout (JSON): the family name, the square, and per material its rectangle in level-0
texels plus its source images. Output is one member file per square the family uses (the product
registers each: assets/virtualtextures/<family>_sq<N>.mega2, product docs/vt-baker.md) and bake.json,
the manifest material.py and validate.py read.

    python -m doomforge.eternal.rules.board.bake --layout <layout.json> --out <dir> [--images <dir>] [--jobs N]
                            [--multilayer] [--ml-cache <dir>] [--work <dir>]

Layout:
    {"family": "mods/<id>/<name>", "square": 1, "quality": 30,
     "materials": [{"name": "torso", "material": "<decl name>", "kind": "body", "rect": [x, y, w, h],
                    "albedo": "torso_albedo.png", "normal": "torso_normal.png",
                    "specular": "torso_specular.png", "smoothness": "torso_smoothness.png",
                    "emissive": [["torso_emissive.png", "srgb"]], "emissive_colour": [r, g, b],
                    "sss": "torso_sss.png"},
                   {"name": "gun_gib", "material": "<decl name>", "kind": "gib", "pages_of": "gun"}]}
Rect x and y are level-0 texels inside the square (0..61440) on a page boundary (multiples of 120);
w and h are the source images' own size (no resampling: a mod's board is its own, decision 26):
the material occupies whole pages, its slot (w and h rounded up to pages) padded by repeating its
edge texels so filtering and mips at its border see its own colours. A material with ``pages_of``
draws another material's pages (a second material on the same images: a gib piece's wound-program
copy of a body part). ``kind`` (body, wound, gib, projectile) picks the program material.py writes.
Relative image paths resolve against the layout file (or --images). normal: R = X, G = Y (tangent
space, 128 = 0). smoothness: R.

DOOM Eternal's multilayer materials and the ember (doomforge/eternal/rules/board/multilayer.py): with ``multilayer`` (the emitter
always asks for it) a page-owning material whose Eternal material is MATERIAL_IS_MULTILAYER keeps its own layer-0
pages at the layout's size with packedspec 0 (plane 1 holds its specular rgb) and is drawn by Snapmap+'s multilayer
program (the manifest row carries ``program``); one whose Eternal material is isember and not multilayer is baked
from Eternal's ember formula, placed by multilayer.pack, and composed at level zero in files
under ``work`` (np.memmap) by ``jobs`` worker processes.

Planes per texel, as the shipped demon pages hold them (stock Baron and Cyberdemon pages decoded
through the game's decoder, TY14) and as decls/renderprogs/includes/virtualtexture.inc
FETCH_PHYSICAL_ARRAY and lighting.inc read them:
  0 = albedo RGB, normal X
  1 = thickness, specular (grey), 0, normal Y        (the packedspec 1 form every stock demon uses:
                                                      thickness = R, specular = G)
  2 = emissive mask, subsurface mask, 255 (cover), smoothness as power
The emissive mask is sqrt of the brightest linear channel of the material's emissive images
(lighting.inc adds bloommaskscale * mask^2 * bloomcolor), so mask^2 is Eternal's emissive
intensity; bloomcolor is the intensity-weighted mean colour (bake.json). The subsurface mask is
the brightest channel of the Eternal sssmask image and is also the thickness (Eternal has no
thickness map); a material without one has neither (0).
Stored mips use the product's integer pyramid over decoded pages. Only keep_planes builds
additional source composites for comparison. Empty L0 slots take the mean of the materials.
Pages: 120 x 120 core plus a 4-texel border from the neighbouring composite texels, clamped at the
square edge (levels 10 and 11 are cells shared with other squares; the member's own copy clamps to
this square).
"""
import argparse
import json
import math
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

from mounts.sdk.core.paths import scratch
from mounts.sdk.doom2016.vt import mega2, page
from mounts.sdk.doom2016.vt.board import (  # noqa: F401 - moved to the writer (DFC); re-exported for this module's users
    KINDS,
    _box,
    _interior,
    _load,
    _ordered,
    _page_axes,
    _resolve,
    _row_task,
    _rows,
    _srgb_to_linear,
    _unpack,
    _write_pages,
    check_layout,
    cut_page,
    double_add_divisor,
    global_cell,
    level_cells,
    mask_bytes,
    owners,
    page_planes,
    plan,
    slot,
    square_of,
    squares,
)


# Eternal's woundglow and heat images (material Parms woundglow, heatmask; doomforge/eternal/read/images.py kinds glow,
# heat, heatmask) are lit only by the instance parms woundglowamount and gunglow, both 0 by default (renderparm decls).
# 2016's lit demon programs add bloommaskscale * mask^2 * bloomcolor for every texel of plane 2 x, with no instance
# gate: a woundglow baked there glows for good (on a wound layer, which writes no bloom keys, white at the decl
# defaults 8 and 1,1,1). So they are never an emissive image.
WOUNDGLOW_KINDS = ("_glow", "_heat", "_heat_mask")


def woundglow_image(base, path):
    """True when ``path`` is an Eternal woundglow / heat image: by its decoded source in ``images.json`` beside it
    (a Parms image carries no ``mtlkind``; an emissive one has ``mtlkind=bloommask``), else by its kind suffix."""
    stem = os.path.splitext(os.path.basename(path))[0]
    index = os.path.join(os.path.dirname(_resolve(base, path)), "images.json")
    if os.path.isfile(index):
        row = json.load(open(index, encoding="utf-8")).get(stem)
        if row and "source" in row:
            return "mtlkind=" not in row["source"] and stem.endswith(WOUNDGLOW_KINDS)
    return stem.endswith(WOUNDGLOW_KINDS)


#: Eternal textureFormat values whose texels the game reads sRGB-decoded (bc1srgb, bc3srgb, bc7srgb; multilayer)
SRGB_FORMATS = (33, 34, 35)


def _png_srgb(base, path):
    """True when the decoded image ``path`` came from an Eternal image the game reads sRGB-decoded, by its
    ``format`` in ``images.json`` beside it; True (the bytes copied as they are, the old rule) when not recorded."""
    stem = os.path.splitext(os.path.basename(path))[0]
    index = os.path.join(os.path.dirname(_resolve(base, path)), "images.json")
    if os.path.isfile(index):
        row = json.load(open(index, encoding="utf-8")).get(stem)
        if row and row.get("format") is not None:
            return int(row["format"]) in SRGB_FORMATS
    return True


def srgb_encode_bytes(a):
    """uint8 values read as linear -> the uint8 sRGB encoding a 2016 sRGB view decodes back to them."""
    x = np.asarray(a, np.float64) / 255.0
    enc = np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1.0 / 2.4) - 0.055)
    return np.round(np.clip(enc, 0.0, 1.0) * 255.0).astype(np.uint8)


def eternal_emissive_scale(decls, material):
    """DOOM Eternal's resolved surfaceemissivescale of a material2 (its own value or its parents'), or None when the
    material does not resolve: the scale characteropaque multiplies its bloommask x surfaceemissivecolor by."""
    from mounts.doom_eternal.eternal.rules.board import multilayer as ML
    try:
        return float(ML.Material(decls, material).scalar("surfaceemissivescale"))
    except Exception:       # noqa: BLE001 - a material the reader does not hold
        return None


def emissive_plane(m, base, size, albedo=None):
    """-> (uint8 (h, w) mask, bloom colour [r, g, b] or None). ``albedo`` (uint8 sRGB (h, w, 3), the page's own): the
    mask holds Eternal's emissive divided by 2016's double add (double_add_divisor)."""
    w, h = size
    for item in (m.get("emissive") or []) + ([m["emissive_mask"]] if m.get("emissive_mask") else []):
        path = item if isinstance(item, str) else item[0]
        if woundglow_image(base, path):
            raise ValueError("%s: %s is an Eternal woundglow/heat image (lit only by an instance parm that is 0 by "
                             "default): not an emissive mask" % (m.get("name"), path))
    inten = np.zeros((h, w))
    colour = np.zeros(3)
    for item in m.get("emissive") or []:
        path, space, tint = ((item, "srgb", None) if isinstance(item, str) else (list(item) + [None])[:3])
        rgb = _load(_resolve(base, path), size, "RGB").astype(np.float64)
        lin = _srgb_to_linear(rgb) if space == "srgb" else rgb / 255.0
        # a layout colour is the number the Eternal decl writes for an srgb render parm (surfaceemissivecolor,
        # instanceemissivecolor): the game multiplies by its linear value (multilayer.Material.vec; R-DFA F8)
        if tint:                        # a grey glow mask lit in a colour (Eternal instanceemissivecolor)
            lin = lin.max(axis=2)[..., None] * _srgb_to_linear(np.clip(np.asarray(tint, np.float64), 0.0, 1.0) * 255.0)
        elif m.get("emissive_colour"):  # Eternal surfaceemissivecolor: the colour the emissive map is multiplied by
            lin = lin * _srgb_to_linear(np.clip(np.asarray(m["emissive_colour"], np.float64), 0.0, 1.0) * 255.0)
        i = lin.max(axis=2)
        colour += (lin * i[..., None]).reshape(-1, 3).sum(0)
        inten = np.maximum(inten, i)
    if m.get("emissive_mask"):          # Eternal heatmask: where the heat glow shows
        inten = inten * (_load(_resolve(base, m["emissive_mask"]), size, "RGB").max(axis=2) / 255.0)
    if not inten.any():
        return np.zeros((h, w), np.uint8), None
    c = colour / max(colour.max(), 1e-9)
    if albedo is not None:
        inten = inten / double_add_divisor(albedo, c)
    return mask_bytes(inten), [round(float(v), 6) for v in c]


def bloom_colour_of(lay, name, base):
    """The LINEAR bloomcolor the manifest gives layout row ``name`` (a part name or its Eternal material): its page
    owner's emissive images (pages_of), read at an eighth of the owner's rectangle as the manifest takes it; None
    without an emissive, and None for a material the bake evaluates from Eternal (its colour comes from that
    evaluation, bake.json). What a converter multiplies an instance emissive tint by (doomforge fxbuild)."""
    rows = {m["name"]: m for m in lay["materials"]}
    m = rows.get(name) or next((r for r in lay["materials"] if (r.get("material") or "").lower() == name.lower()),
                               None)
    if m is None:
        return None
    owner = rows.get(m.get("pages_of") or m["name"], m)
    if owner.get("blend") or not owner.get("emissive"):
        return None
    r = owner["rect"]
    return emissive_plane(owner, base, (max(r[2] // 8, 1), max(r[3] // 8, 1)))[1]


def material_planes(m, base):
    """-> uint8 (3, h, w, 4) level-0 planes for one material."""
    _x, _y, w, h = m["rect"]
    # a material without a base colour or a normal image is drawn with what it has: the slot's constant
    # (doomforge.eternal.rules.board.slots.ABSENT), never refused
    from mounts.doom_eternal.eternal.rules.board.slots import ABSENT
    alb = (_load(_resolve(base, m["albedo"]), (w, h), "RGB") if m.get("albedo")
           else np.full((h, w, 3), ABSENT["albedo"][:3], np.uint8))
    nrm = (_load(_resolve(base, m["normal"]), (w, h), "RGBA") if m.get("normal")
           else np.full((h, w, 4), ABSENT["normal"], np.uint8))
    spe = _load(_resolve(base, m["specular"]), (w, h), "RGB") if m.get("specular") else np.zeros((h, w, 3), np.uint8)
    grey = np.round(spe.astype(np.float64) @ np.array([0.2126, 0.7152, 0.0722])).astype(np.uint8)
    if m.get("smoothness"):
        pw = _load(_resolve(base, m["smoothness"]), (w, h), "L")
    else:
        pw = np.full((h, w), 128, np.uint8)
    if m.get("sss"):
        sss = _load(_resolve(base, m["sss"]), (w, h), "RGB").max(axis=2)
        # 2016 reads every plane of the page through the sRGB view (mask_bytes): a subsurface image Eternal reads as it
        # is stored (every sssmask the first two demons use: textureFormat 23 or 10, not an _SRGB one) is written
        # sRGB-encoded, so the thickness and the mask 2016 decodes are Eternal's values (R-G11 open check, R-LK1)
        if not _png_srgb(base, m["sss"]):
            sss = srgb_encode_bytes(sss)
    else:
        sss = np.zeros((h, w), np.uint8)
    # the multilayer program reads layer 0's mask raw and divides its own blended emissive (multilayer.frag)
    emi, _c = emissive_plane(m, base, (w, h), albedo=None if m.get("program") else alb)
    out = np.empty((3, h, w, 4), np.uint8)
    out[0, ..., :3] = alb
    out[0, ..., 3] = nrm[..., 0]
    from mounts.sdk.doom2016.vt import material as VM
    kind = m.get("kind") or ("wound" if m.get("wounds") else "body")
    if m.get("program") or not VM.uses_packed_spec(kind):
        # Multilayer materials and non-skin VT materials (outsidegun, outside, mp_pickup) read plane 1 directly
        # as RGB specular; skin programs unpack (sss, grey_spec, 0) via packedspec 1.
        out[1, ..., :3] = spe
    else:
        out[1, ..., 0] = sss
        out[1, ..., 1] = grey
        out[1, ..., 2] = 0
    out[1, ..., 3] = nrm[..., 1]
    out[2, ..., 0] = emi
    out[2, ..., 1] = sss
    out[2, ..., 2] = 255
    out[2, ..., 3] = pw
    return out


def composite_levels(lay, base, log=print, *, include_mips=True):
    """-> (list over levels of uint8 (3, H, W, 4) square-local composites, fill colours) of the layout's square, in
    memory (a square of plain materials; validate.py rebuilds it the same way)."""
    mats = [m for m in owners(lay) if square_of(lay, m) == lay["square"]]
    W = max(slot(m)[0] + slot(m)[2] for m in mats)
    H = max(slot(m)[1] + slot(m)[3] for m in mats)
    comp = np.zeros((3, H, W, 4), np.uint8)
    mask = np.zeros((H, W), bool)
    acc, n = np.zeros((3, 4)), 0
    for m in mats:
        x, y, w, h = m["rect"]
        _sx, _sy, sw, sh = slot(m)
        p = material_planes(m, base)
        comp[:, y:y + sh, x:x + sw] = np.pad(p, ((0, 0), (0, sh - h), (0, sw - w), (0, 0)), mode="edge")
        mask[y:y + sh, x:x + sw] = True
        acc += p.reshape(3, -1, 4).astype(np.float64).sum(1)
        n += w * h
        log("  %-12s rect %5d %5d %5d %5d" % (m["name"], x, y, w, h))
    fill = np.round(acc / n).astype(np.uint8)
    for i in range(3):
        comp[i][~mask] = fill[i]
    levels = [comp]
    for _L in range(1, mega2.LEVELS if include_mips else 1):
        levels.append(_box(levels[-1]))
    return levels, fill


# ------------------------------------------------------------------------------- squares with multilayer materials
_W = {}


def _worker_init(cache, eternal, resources, specs):
    from mounts.doom_eternal.eternal.rules.board import multilayer as ML
    im = ML.Images(eternal, resources, cache=cache, budget=512 << 20)
    _W["blends"] = {k: ML.Blend(s, im) for k, s in specs.items()}


def _worker_tile(task):
    """Evaluate one tile of a multilayer material at one level into the level's composite file. -> level-0 stats."""
    from mounts.doom_eternal.eternal.rules.board import multilayer as ML
    key, path, shape, L, X0, Y0, w, h, rect, sss, escale = task
    b = _W["blends"][key]
    rx, ry, rw, rh = rect
    s = float(1 << L)
    us = ((np.arange(X0, X0 + w, dtype=np.float64) + 0.5) * s - rx) / rw
    vs = ((np.arange(Y0, Y0 + h, dtype=np.float64) + 0.5) * s - ry) / rh
    e = b.evaluate_grid(us, vs, (rw / s, rh / s))
    p = ML.to_planes(e, escale, sss, double_add=b.spec.get("emissive_channel"))
    mm = np.memmap(path, np.uint8, "r+", shape=shape)
    mm[:, Y0:Y0 + h, X0:X0 + w] = p
    mm.flush()
    del mm
    if L:
        return None
    em = e["emissive"].reshape(-1, 3).astype(np.float64) / max(escale, 1e-9)
    i = em.max(axis=1)
    return (key, p.reshape(3, -1, 4).astype(np.float64).sum(1), w * h, (em * i[:, None]).sum(0), bool(i.any()))


def emissive_scale(m):
    """The scale an evaluated material's emissive plane is divided by (its bloommaskscale): Eternal's
    surfaceemissivescale, or the ember's own range (multilayer.plan_layout: ``bake_emissive_scale``)."""
    b = m["blend"]
    return float(b.get("bake_emissive_scale") or b["base"]["emissive_scale"] or 1.0)


class _Square:
    """One square composed in files (np.memmap per level) with its multilayer materials evaluated per level."""

    def __init__(self, lay, base, sq, work, log):
        self.lay, self.base, self.sq, self.work, self.log = lay, base, sq, work, log
        self.mats = [m for m in owners(lay) if square_of(lay, m) == sq]
        self.W = max(slot(m)[0] + slot(m)[2] for m in self.mats)
        self.H = max(slot(m)[1] + slot(m)[3] for m in self.mats)
        self.shapes = []
        w, h = self.W, self.H
        for _L in range(mega2.LEVELS):
            self.shapes.append((3, h, w, 4))
            w, h = -(-w // 2), -(-h // 2)
        self.paths = [os.path.join(work, "sq%d_L%d.u8" % (sq, L)) for L in range(mega2.LEVELS)]
        self.bloom = {}

    def level(self, L, mode="r"):
        return np.memmap(self.paths[L], np.uint8, mode, shape=self.shapes[L])

    def _tasks(self, L, key, m):
        X0, Y0, X1, Y1 = _interior(m["rect"], L)
        T = 512
        path, shape = self.paths[L], self.shapes[L]
        sss = bool(m.get("sss"))
        escale = emissive_scale(m)
        for y in range(Y0, Y1, T):
            for x in range(X0, X1, T):
                yield (key, path, shape, L, x, y, min(T, X1 - x), min(T, Y1 - y), tuple(m["rect"]), sss, escale)

    def _evaluate(self, L, pool):
        tasks = [t for m in self.mats if m.get("blend") for t in self._tasks(L, m["name"], m)]
        if not tasks:
            return []
        return list(pool.map(_worker_tile, tasks, chunksize=1))

    def build(self, pool, *, include_mips=True):
        """Compose L0, plus reference levels only when requested. Return fill colour."""
        self.count = mega2.LEVELS if include_mips else 1
        for L in range(self.count):
            np.memmap(self.paths[L], np.uint8, "w+", shape=self.shapes[L]).flush()
        comp = self.level(0, "r+")
        acc, n = np.zeros((3, 4)), 0
        occupied = np.zeros((-(-self.H // mega2.PAGE), -(-self.W // mega2.PAGE)), bool)
        for m in self.mats:
            x, y, w, h = m["rect"]
            _sx, _sy, sw, sh = slot(m)
            occupied[y // mega2.PAGE:(y + sh) // mega2.PAGE, x // mega2.PAGE:(x + sw) // mega2.PAGE] = True
            if m.get("blend"):
                continue
            p = material_planes(m, self.base)
            comp[:, y:y + sh, x:x + sw] = np.pad(p, ((0, 0), (0, sh - h), (0, sw - w), (0, 0)), mode="edge")
            acc += p.reshape(3, -1, 4).astype(np.float64).sum(1)
            n += w * h
            self.log("  %-12s rect %5d %5d %5d %5d" % (m["name"], x, y, w, h))
        comp.flush()
        del comp
        for m in self.mats:
            if m.get("blend"):
                self.log("  %-12s rect %5d %5d %5d %5d (multilayer, square %d)" % ((m["name"],) + tuple(m["rect"]) +
                                                                                   (self.sq,)))
        bloom = {}
        for key, sums, count, col, anyem in self._evaluate(0, pool):
            acc += sums
            n += count
            c, a = bloom.get(key, (np.zeros(3), False))
            bloom[key] = (c + col, a or anyem)
        # a multilayer material's slot beyond its rectangle repeats its edge texels, as a plain material's
        comp = self.level(0, "r+")
        for m in self.mats:
            if not m.get("blend"):
                continue
            x, y, w, h = m["rect"]
            _sx, _sy, sw, sh = slot(m)
            if sw > w:
                comp[:, y:y + h, x + w:x + sw] = np.asarray(comp[:, y:y + h, x + w - 1:x + w])
            if sh > h:
                comp[:, y + h:y + sh, x:x + sw] = np.asarray(comp[:, y + h - 1:y + h, x:x + sw])
        comp.flush()
        del comp
        # bake.emissive_plane's bloomcolor: the intensity-weighted mean colour of the material's emissive
        for key, (c, a) in bloom.items():
            self.bloom[key] = [round(float(v), 6) for v in c / max(c.max(), 1e-9)] if a else None
        fill = np.round(acc / max(n, 1)).astype(np.uint8)
        comp = self.level(0, "r+")
        P = mega2.PAGE
        for cy in range(occupied.shape[0]):
            row = occupied[cy]
            cx = 0
            while cx < len(row):
                if row[cx]:
                    cx += 1
                    continue
                c1 = cx
                while c1 < len(row) and not row[c1]:
                    c1 += 1
                y0, y1 = cy * P, min((cy + 1) * P, self.H)
                x0, x1 = cx * P, min(c1 * P, self.W)
                comp[:, y0:y1, x0:x1] = fill[:, None, None, :]
                cx = c1
        comp.flush()
        del comp
        for L in range(1, self.count):
            self._mip(L)
            self._evaluate(L, pool)
        return fill

    def _mip(self, L):
        prev = self.level(L - 1)
        nxt = self.level(L, "r+")
        H = self.shapes[L][1]
        band = max(8, (96 << 20) // (2 * prev.shape[2] * 12))      # about 96 MB of the previous level at a time
        for r0 in range(0, H, band):
            r1 = min(H, r0 + band)
            block = np.asarray(prev[:, 2 * r0:min(2 * r1, prev.shape[1])])
            nxt[:, r0:r1] = _box(block)
        nxt.flush()
        del prev, nxt

    def levels(self):
        return [self.level(L) for L in range(self.count)]


def bake(layout_path, out_dir, jobs=8, log=print, keep_planes=False, images=None, family=None, multilayer=False,
         ml_images=None, ml_decls=None, work=None, ml_rows=None):
    """Bake the layout (a path or a dict). With ``multilayer`` the Eternal multilayer materials are planned and
    evaluated (doomforge/eternal/rules/board/multilayer.py; ``ml_decls`` / ``ml_images`` default to the installed DOOM Eternal);
    ``ml_rows`` (a list) receives their size rows. -> the manifest (with ``keep_planes``: (manifest, {square:
    levels})); the planned layout is written beside the manifest as layout.json."""
    if isinstance(layout_path, dict):
        lay = json.loads(json.dumps(layout_path))
        here = images or os.getcwd()
    else:
        with open(layout_path) as f:
            lay = json.load(f)
        here = os.path.dirname(os.path.abspath(layout_path))
    if family:
        lay["family"] = family
    base = images or here
    if multilayer:
        from mounts.doom_eternal.eternal.rules.board import multilayer as ML
        ml_images = ml_images or ML.Images()
        ml_decls = ml_decls or ML.Decls.eternal()
        if not lay.get("planned"):       # a layout already planned (several boards merged into one family) is baked as it is
            lay, rows = ML.plan_layout(lay, ml_decls, ml_images, log=log)
            if ml_rows is not None:
                ml_rows.extend(rows)
    check_layout(lay)
    q = int(lay.get("quality", 30))
    log("baking %s squares %s (quality %d)" % (lay["family"], squares(lay), q))
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "layout.json"), "w") as f:
        json.dump(lay, f, indent=1)
    members = []
    kept = {}
    blooms = {}
    tmp = None
    pool = None
    try:
        for sq in squares(lay):
            sub = dict(lay, square=sq)
            mats = [m for m in owners(lay) if square_of(lay, m) == sq]
            work_cells = plan(lay, sq)
            if any(m.get("blend") for m in mats):
                if tmp is None:
                    tmp = work or tempfile.mkdtemp(prefix="vt-ml-", dir=scratch())
                    os.makedirs(tmp, exist_ok=True)
                if pool is None:
                    from concurrent.futures import ProcessPoolExecutor
                    specs = {m["name"]: m["blend"] for m in owners(lay) if m.get("blend")}
                    if not ml_images.cache:            # workers share the decoded images through files
                        ml_images.cache = os.path.join(tmp, "mips")
                        os.makedirs(ml_images.cache, exist_ok=True)
                    for s in specs.values():           # decode every image once, into the shared cache
                        for L in [s["base"]] + [x for x in s["layers"] if x]:
                            for name in L["res"].values():
                                ml_images.meta(name)
                        if s["mask"]:
                            ml_images.meta(s["mask"])
                    pool = ProcessPoolExecutor(max_workers=jobs, initializer=_worker_init,
                                               initargs=(ml_images.cache, ml_images.eternal, ml_images.resources,
                                                         specs))
                S = _Square(lay, base, sq, tmp, log)
                S.build(pool, include_mips=keep_planes)
                levels = S.levels()
                blooms.update(S.bloom)
            else:
                levels, _fill = composite_levels(sub, base, log, include_mips=keep_planes)
            rel = "virtualtextures/%s_sq%d.mega2" % (lay["family"], sq)
            member = os.path.join(out_dir, *rel.split("/"))
            size, npages, page_bytes, per_level, max_stream, coarser = _write_pages(
                member, sq, work_cells, levels, q, jobs, log)
            log("wrote %s: %d bytes, %d pages (%d page bytes)" % (member, size, npages, page_bytes))
            members.append({"square": sq, "member": rel, "member_bytes": size, "pages": npages,
                            "page_bytes": page_bytes, "pages_per_level": per_level, "stream_bytes_max": max_stream,
                            "planes_coarsened": coarser})
            if keep_planes:
                kept[sq] = levels
    finally:
        if pool is not None:
            pool.shutdown()
    by_name = {m["name"]: m for m in lay["materials"]}
    rows = []
    for m in lay["materials"]:
        owner = by_name[m.get("pages_of") or m["name"]]
        r = owner["rect"]
        col, row = mega2.square_origin(square_of(lay, owner))
        bloom = None
        if owner.get("blend"):
            bloom = blooms.get(owner["name"])
        elif owner.get("emissive"):
            _mask, bloom = emissive_plane(owner, base, (max(r[2] // 8, 1), max(r[3] // 8, 1)))
        blend = owner.get("blend") or {}
        ember = bool(blend.get("ember"))
        multi = bool(blend) and (blend.get("mask") is not None or any(blend.get("layers") or []))
        entry = {"name": m["name"], "material": m.get("material"), "kind": m.get("kind", "body"),
                 "pages_of": m.get("pages_of"), "rect": r, "square": square_of(lay, owner),
                 "virtualmapping": [r[2] / mega2.TEXELS, r[3] / mega2.TEXELS,
                                    (col * mega2.SQ_TEXELS + r[0]) / mega2.TEXELS,
                                    (row * mega2.SQ_TEXELS + r[1]) / mega2.TEXELS],
                 "emissive": bloom is not None, "bloomcolor": bloom, "sss": bool(owner.get("sss")),
                 "multilayer": multi, "ember": ember}
        prog = owner.get("program") if m.get("program") else None
        if prog:
            entry["program"] = prog
            entry["multilayer"] = True
            entry["ember"] = ember = bool(prog["spec"].get("ember"))
            if ember:
                entry["bloomscale"] = prog["emissive_scale"]
                entry["ember_cap"] = float(prog["spec"]["ember"].get("woundcap") or 0.0) > 0.0
        elif ember:
            entry["bloomscale"] = emissive_scale(owner)   # the material must light its pages at the bake's scale
            # a wound cap's whole wound block is in the pages (its blood level is the cap image's); without a cap the
            # blood level is per vertex, raised by hits at run time, and only the unhit state is baked
            entry["ember_cap"] = float(blend["ember"].get("woundcap") or 0.0) > 0.0
        if prog and not ember:
            entry["bloomscale"] = prog["emissive_scale"]  # the program's emissive parms are relative to it
        elif "bloomscale" not in entry and multilayer and (m.get("source_material") or m.get("material")):
            # a page material lights its mask at its own Eternal material's surfaceemissivescale (resolved through
            # inheritance; a pages_of piece by its own material, the mask being the owner's bloommask x colour)
            s = eternal_emissive_scale(ml_decls, m.get("source_material") or m["material"])
            if s is not None:
                entry["bloomscale"] = s
        rows.append(entry)
    first = members[0]
    manifest = {
        "family": lay["family"], "square": first["square"], "quality": q, "member": first["member"],
        "member_bytes": sum(x["member_bytes"] for x in members), "pages": sum(x["pages"] for x in members),
        "page_bytes": sum(x["page_bytes"] for x in members),
        "pages_per_level": [sum(x["pages_per_level"][L] for x in members) for L in range(mega2.LEVELS)],
        "members": members, "materials": rows,
    }
    with open(os.path.join(out_dir, "bake.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    if keep_planes:
        return manifest, kept, tmp
    if tmp is not None and not work:
        shutil.rmtree(tmp, ignore_errors=True)
    return manifest


def main(argv=None):
    from contextlib import ExitStack
    from mounts.sdk.core import cachefs
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(description="Bake a private mega2 family.")
    ap.add_argument("--layout", required=True)
    ap.add_argument("--out", type=output_arg, required=True)
    ap.add_argument("--images", help="folder relative image paths resolve against (default: the layout's)")
    ap.add_argument("--family", help="override the layout's family name (mods/<id>/<name>; the member bytes do not depend on it)")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--multilayer", action="store_true", help="bake DOOM Eternal's multilayer materials (needs the install)")
    ap.add_argument("--ml-cache", type=output_arg, help="folder for decoded Eternal layer images (default: none)")
    ap.add_argument("--work", type=output_arg, help="folder for the composite files of a multilayer square (kept)")
    a = ap.parse_args(argv)
    for other in (a.ml_cache, a.work):
        if other and (a.out.is_relative_to(other) or other.is_relative_to(a.out)):
            ap.error("Use separate folders for the baked output, image cache and work files.")
    ml_images = None
    if a.multilayer:
        from mounts.doom_eternal.eternal.rules.board import multilayer as ML
        ml_images = ML.Images(cache=a.ml_cache)
    with ExitStack() as stack:
        out = stack.enter_context(cachefs.build_directory(a.out, "bake.json"))
        work = a.work
        if work is None and a.multilayer:
            work = stack.enter_context(tempfile.TemporaryDirectory(dir=scratch()))
        bake(a.layout, out, a.jobs, images=a.images, family=a.family, multilayer=a.multilayer, ml_images=ml_images,
             work=work)


if __name__ == "__main__":
    main()
