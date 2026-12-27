"""The virtual-texture board's source-neutral writer: slot and square geometry, the page cut, the page mask encoding and the double-add correction for 2016's lit page programs, and the page writer (split from the Eternal bake, DFC; moved verbatim)."""

import os
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image
from mounts.sdk.doom2016.vt import mega2, page
from mounts.sdk.doom2016.vt.material import KINDS as MATERIAL_KINDS


def _load(path, size, mode):
    img = Image.open(path)
    if mode == "RGB":
        img = img.convert("RGB")
    elif mode == "L":
        img = img.convert("RGBA").getchannel("R")
    else:
        img = img.convert("RGBA")
    if img.size != size:
        img = img.resize(size, Image.LANCZOS)
    return np.asarray(img, dtype=np.uint8)


def _resolve(base, path):
    return path if os.path.isabs(path) else os.path.join(base, path)


KINDS = tuple(MATERIAL_KINDS)


def _srgb_to_linear(a):
    a = a / 255.0
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def mask_bytes(inten):
    """The plane-2 bytes of an emissive intensity: DOOM 2016's lit page programs read plane 2 from the same sRGB
    texture array as the albedo (virtualtexture.inc FETCH_PHYSICAL_ARRAY: the three planes are layers of one map;
    the GUI fetch re-encodes the decoded albedo with linearSRGB, the lit fetch DeGammas only the unconverted alpha), so
    the mask m the program squares is the sRGB-decoded byte and its light is bloommaskscale x m^2 x bloomcolor. The
    byte is the sRGB encoding of sqrt(intensity), so m^2 is the intensity itself (R-G11)."""
    r = np.sqrt(np.clip(np.asarray(inten, np.float64), 0.0, 1.0))
    enc = np.where(r <= 0.0031308, r * 12.92, 1.055 * np.power(r, 1.0 / 2.4) - 0.055)
    return np.round(enc * 255.0).astype(np.uint8)


def owners(lay):
    """The materials that own pages (every material without ``pages_of``)."""
    return [m for m in lay["materials"] if not m.get("pages_of")]


def square_of(lay, m):
    """The square a page-owning material lies in (its own ``square``, else the layout's)."""
    return m.get("square", lay["square"])


def slot(m):
    """(x, y, w, h) of a material's slot: its rectangle rounded up to whole pages."""
    x, y, w, h = m["rect"]
    P = mega2.PAGE
    return x, y, -(-w // P) * P, -(-h // P) * P


def double_add_divisor(albedo_srgb, colour):
    """1 + the linear albedo in the bloom colour's brightest channel, per texel: DOOM 2016's lit page programs
    (skinvmtr, skinvmtrwounds) add a page's emissive twice, once into the ambient light the albedo multiplies
    (lighting.inc: bloommaskscale m^2 colorscale color bloomcolor, then x albedo) and once in the program's composite
    (bloommaskscale m^2 bloomcolor), so a mask m leaves the surface as bloommaskscale m^2 bloomcolor (1 + albedo) at
    the model's default colorscale and color 1. DOOM Eternal writes its emissive once (characteropaque). A page whose
    mask^2 is divided by this leaves the bloom colour's brightest channel exactly as Eternal's (the others within the
    ratio of their 1 + albedo terms)."""
    j = int(np.argmax(np.asarray(colour, np.float64)))
    return 1.0 + _srgb_to_linear(np.asarray(albedo_srgb, np.float64)[..., j])


def check_layout(lay):
    mega2.square_origin(lay["square"])
    fam = lay["family"]
    if fam != fam.lower() or not fam.startswith("mods/") or fam.count("/") < 2 or "_vmtr" in fam:
        raise ValueError("family %r: must be lower case, mods/<id>/<name>, without _vmtr" % fam)
    names = {m["name"] for m in lay["materials"]}
    if len(names) != len(lay["materials"]):
        raise ValueError("two layout materials share a name")
    seen = []
    for m in lay["materials"]:
        if m.get("kind", "body") not in KINDS:
            raise ValueError("%s: kind %r is not one of %s" % (m["name"], m.get("kind"), ", ".join(KINDS)))
        if m.get("pages_of"):
            own = next((o for o in lay["materials"] if o["name"] == m["pages_of"]), None)
            if own is None or own.get("pages_of"):
                raise ValueError("%s: pages_of %r names no page-owning material" % (m["name"], m["pages_of"]))
            continue
        x, y, w, h = m["rect"]
        mega2.square_origin(square_of(lay, m))
        if x % mega2.PAGE or y % mega2.PAGE or w <= 0 or h <= 0:
            raise ValueError("%s: rect %r does not start on a page boundary" % (m["name"], m["rect"]))
        sx, sy, sw, sh = slot(m)
        if sx + sw > mega2.SQ_TEXELS or sy + sh > mega2.SQ_TEXELS:
            raise ValueError("%s: rect %r leaves the square" % (m["name"], m["rect"]))
        for other, sq, (a, b, c, d) in seen:
            if sq == square_of(lay, m) and sx < a + c and a < sx + sw and sy < b + d and b < sy + sh:
                raise ValueError("%s overlaps %s" % (m["name"], other))
        seen.append((m["name"], square_of(lay, m), (sx, sy, sw, sh)))


def _box(prev):
    """One 2 x 2 box mip of a (3, H, W, 4) composite (an odd side repeats its last row or column)."""
    prev = prev.astype(np.uint16)
    if prev.shape[1] % 2:
        prev = np.concatenate([prev, prev[:, -1:]], axis=1)
    if prev.shape[2] % 2:
        prev = np.concatenate([prev, prev[:, :, -1:]], axis=2)
    nxt = (prev[:, 0::2, 0::2] + prev[:, 1::2, 0::2] + prev[:, 0::2, 1::2] + prev[:, 1::2, 1::2] + 2) >> 2
    return nxt.astype(np.uint8)


def level_cells(rects, L):
    """Square-local cells (cx, cy) at level L touched by any rectangle (x, y, w, h)."""
    size = mega2.PAGE << L
    cells = set()
    for x, y, w, h in rects:
        for cy in range(y // size, (y + h - 1) // size + 1):
            for cx in range(x // size, (x + w - 1) // size + 1):
                cells.add((cx, cy))
    return sorted(cells, key=lambda c: (c[1], c[0]))


def global_cell(square, L, cx, cy):
    col, row = mega2.square_origin(square)
    return ((col * mega2.SQ_PAGES) >> L) + cx, ((row * mega2.SQ_PAGES) >> L) + cy


def _page_axes(shape, L, cx, cy, square):
    """The composite rows and columns (uy, ux) of the page at square-local level-L cell (cx, cy), borders included,
    clamped at the square's and the composite's edges."""
    col, row = mega2.square_origin(square)
    sq_size = max(mega2.SQ_TEXELS >> L, 1)
    gx, gy = global_cell(square, L, cx, cy)
    sqx = (col * mega2.SQ_TEXELS) >> L
    sqy = (row * mega2.SQ_TEXELS) >> L
    ux = gx * mega2.PAGE - mega2.BORDER + np.arange(mega2.FULL) - sqx
    uy = gy * mega2.PAGE - mega2.BORDER + np.arange(mega2.FULL) - sqy
    ux = np.clip(np.clip(ux, 0, sq_size - 1), 0, shape[2] - 1)
    uy = np.clip(np.clip(uy, 0, sq_size - 1), 0, shape[1] - 1)
    return uy, ux


def cut_page(comp, L, cx, cy, square):
    """uint8 (3, 128, 128, 4): the page at square-local level-L cell (cx, cy), with borders."""
    uy, ux = _page_axes(comp.shape, L, cx, cy, square)
    if isinstance(comp, np.memmap):
        y0, y1 = int(uy.min()), int(uy.max()) + 1
        x0, x1 = int(ux.min()), int(ux.max()) + 1
        block = np.array(comp[:, y0:y1, x0:x1])
        return block[:, (uy - y0)[:, None], (ux - x0)[None, :]]
    return comp[:, uy[:, None], ux[None, :]]


def page_planes(levels, work, square):
    """Yield (item, uint8 (3, 128, 128, 4)) for every page of ``work`` in its order. A level composed in a file is read
    one page row at a time (the rows every page of that row needs, full width), never page by page: a page cut from a
    file of tens of gigabytes touches 384 scattered rows."""
    key, band, y0 = None, None, 0
    for item in work:
        L, cx, cy, _gx, _gy = item
        comp = levels[L]
        if not isinstance(comp, np.memmap):
            yield item, cut_page(comp, L, cx, cy, square)
            continue
        uy, ux = _page_axes(comp.shape, L, cx, cy, square)
        if key != (L, cy):
            y0, y1 = int(uy.min()), int(uy.max()) + 1
            band = np.array(comp[:, y0:y1])           # read now: a view of the file would be read page by page
            key = (L, cy)
        yield item, band[:, (uy - y0)[:, None], ux[None, :]]


def plan(lay, square=None):
    """-> list of (L, cx, cy, gx, gy) for every page the layout needs in ``square`` (default the layout's), in level
    order."""
    square = square or lay["square"]
    rects = [m["rect"] for m in owners(lay) if square_of(lay, m) == square]
    work = []
    for L in range(mega2.LEVELS):
        for cx, cy in level_cells(rects, L):
            gx, gy = global_cell(square, L, cx, cy)
            work.append((L, cx, cy, gx, gy))
    return work


def squares(lay):
    return sorted({square_of(lay, m) for m in owners(lay)})


def _interior(rect, L):
    """Level-L texels whose whole footprint lies inside the level-0 rectangle: (X0, Y0, X1, Y1)."""
    x, y, w, h = rect
    s = 1 << L
    return -(-x // s), -(-y // s), (x + w) // s, (y + h) // s


def _rows(work):
    """The work items grouped by page row (level, cy), in order."""
    out, key = [], None
    for item in work:
        k = (item[0], item[2])
        if k != key:
            out.append([])
            key = k
        out[-1].append(item)
    return out


def _write_pages(member, square, work, levels, q, jobs, log):
    """Encode and write a square's pages in order, streaming. -> (member bytes, pages, page bytes, per level, max
    stream, planes coarsened). One task per page row (its band read once, its pages cut and encoded in the same
    thread): page-sized tasks made every thread wait on the interpreter lock at each step."""
    cells = {(L, gx, gy): i for i, (L, _cx, _cy, gx, gy) in enumerate(work)}
    coarser = [0]

    def encode(planes):
        try:
            return page.planes_to_page(planes, q=q)
        except ValueError:
            # a plane stream over the page format's 65,535 bytes: the page at the next coarser quality until every
            # plane fits (one quality byte for the three planes, as stock pages: plane 1's byte also parameterises 2)
            qq = q
            while True:
                qq += 2
                try:
                    pg = page.planes_to_page(planes, q=qq)
                    break
                except ValueError:
                    if qq >= 0xFE:
                        raise
            coarser[0] += 1
            return pg

    def row(items):
        return [encode(planes) for _item, planes in page_planes(levels, items, square)]

    os.makedirs(os.path.dirname(member), exist_ok=True)
    per_level = [sum(1 for w in work if w[0] == L) for L in range(mega2.LEVELS)]
    base = [item for item in work if item[0] == 0]
    if any(isinstance(lv, np.memmap) for lv in levels):
        # a square composed in files: rows go to worker processes, each reading its band from the file (threads
        # convoy on the interpreter lock: 12 threads ran slower than 4)
        from concurrent.futures import ProcessPoolExecutor
        files = [(lv.filename, lv.shape) if isinstance(lv, np.memmap) else None for lv in levels]
        tasks = [(files, items, square, q) for items in _rows(base)]
        mem = [lv if not isinstance(lv, np.memmap) else None for lv in levels]
        with ProcessPoolExecutor(max_workers=jobs) as px, ThreadPoolExecutor(max_workers=2) as tx:
            def task(t):
                if all(files[it[0]] is not None for it in t[1]):
                    return px.submit(_row_task, t)
                return tx.submit(lambda items=t[1]: row(items))

            def pages():
                from collections import deque
                q_ = deque()
                it = iter(tasks)
                for t in it:
                    q_.append(task(t))
                    if len(q_) >= 2 * jobs:
                        break
                while q_:
                    got, n_coarse = _unpack(q_.popleft().result())
                    coarser[0] += n_coarse
                    yield from got
                    for t in it:
                        q_.append(task(t))
                        break

            size, page_bytes, max_stream, extra = mega2.bake_member_stream(member, square, cells, pages())
        del mem
    else:
        with ThreadPoolExecutor(max_workers=jobs) as ex:
            def pages():
                for got in _ordered(ex, row, _rows(base), window=max(2, jobs)):
                    yield from got

            size, page_bytes, max_stream, extra = mega2.bake_member_stream(member, square, cells, pages())
    return size, len(work), page_bytes, per_level, max_stream, coarser[0] + extra


def _unpack(result):
    """A row's result: (pages, pages coarsened) from a worker process, or the pages of a thread task."""
    if isinstance(result, tuple):
        return result
    return result, 0


def _row_task(task):
    """One page row of a square composed in files, in a worker process: its band read from the level's file with
    plain reads (three contiguous plane bands), its pages cut and encoded. -> (stored pages, pages coarsened)."""
    files, items, square, q = task
    L = items[0][0]
    path, shape = files[L]
    _, H, W, _c = shape
    uy0, _ux = _page_axes(shape, L, items[0][1], items[0][2], square)
    y0, y1 = int(uy0.min()), int(uy0.max()) + 1
    band = np.empty((3, y1 - y0, W, 4), np.uint8)
    with open(path, "rb", buffering=0) as f:
        for k in range(3):
            f.seek(((k * H) + y0) * W * 4)
            f.readinto(memoryview(band[k]).cast("B"))
    out, coarse = [], 0
    for L_, cx, cy, _gx, _gy in items:
        uy, ux = _page_axes(shape, L_, cx, cy, square)
        planes = band[:, (uy - y0)[:, None], ux[None, :]]
        try:
            out.append(page.planes_to_page(planes, q=q))
        except ValueError:
            qq = q
            while True:
                qq += 2
                try:
                    out.append(page.planes_to_page(planes, q=qq))
                    break
                except ValueError:
                    if qq >= 0xFE:
                        raise
            coarse += 1
    return out, coarse


def _ordered(ex, fn, items, window=256):
    """fn over items through the executor, in order, at most ``window`` in flight."""
    from collections import deque
    it = iter(items)
    q = deque()
    for x in it:
        q.append(ex.submit(fn, x))
        if len(q) >= window:
            break
    while q:
        yield q.popleft().result()
        for x in it:
            q.append(ex.submit(fn, x))
            break
