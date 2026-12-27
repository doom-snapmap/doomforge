"""mega2 virtual-texture family members (DOOM 2016 build 13954591): geometry, reader, writer.

Layout (product docs/vt-baker.md, lane RB): 0x170-byte header, page payloads from 0x170,
cell index (349,527 u32, level order, row-major per level), page table ({u64 off, u64 size}).
"""
import struct

MAGIC = 0xA63FBB21
VERSION = 2
HDR = 0x170
LEVELS = 12
TEXELS = 245760          # level-0 texels per family side
PAGES0 = 2048            # level-0 pages per family side
SQ_TEXELS = 61440        # texels per square side
SQ_PAGES = 512           # level-0 pages per square side
PAGE = 120               # payload texels per page side
BORDER = 4
FULL = 128
EMPTY = 0xFFFFFFFF


def square_origin(n):
    """Column, row of square n (1..16)."""
    if not 1 <= n <= 16:
        raise ValueError("square %r outside 1..16" % n)
    return (n - 1) % 4, (n - 1) // 4


def level_table(n):
    """Six u32 per level: x, y, w, h (pages, global grid of that level), first cell, count."""
    col, row = square_origin(n)
    out, first = [], 0
    for L in range(LEVELS):
        w = max(SQ_PAGES >> L, 1)
        out.append(((col * SQ_PAGES) >> L, (row * SQ_PAGES) >> L, w, w, first, w * w))
        first += w * w
    return out


CELLS = sum(e[5] for e in level_table(1))   # 349,527


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


class Member:
    """A read-only view of one member file."""

    def __init__(self, path):
        import mmap
        self.path = path
        with open(path, "rb") as f:
            # mapped, not read: a member of a large multilayer board is gigabytes
            self.data = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        d = self.data
        if len(d) < HDR or u32(d, 0) != MAGIC or u32(d, 4) != VERSION:
            raise ValueError("%s: not a version 2 mega2 member" % path)
        self.header = bytes(d[:HDR])
        self.table_off = u64(d, 0x38)
        self.index_off = u64(d, 0x40)
        self.page_count = u32(d, 0x48)
        self.cell_count = u32(d, 0x4C)
        self.levels = [struct.unpack_from("<6I", d, 0x50 + 0x18 * L) for L in range(u32(d, 0x0C))]
        self.index = struct.unpack_from("<%dI" % self.cell_count, d, self.index_off)
        self.table = [struct.unpack_from("<QQ", d, self.table_off + 16 * i) for i in range(self.page_count)]

    def cell(self, level, x, y):
        """Cell number of global page (x, y) at level, or None when outside this member."""
        lx, ly, lw, lh, first, _ = self.levels[level]
        if not (lx <= x < lx + lw and ly <= y < ly + lh):
            return None
        return first + (y - ly) * lw + (x - lx)

    def page_id(self, level, x, y):
        c = self.cell(level, x, y)
        if c is None:
            return None
        p = self.index[c]
        return None if p == EMPTY else p

    def page_bytes(self, pid):
        off, size = self.table[pid]
        return self.data[off:off + size]

    def page(self, level, x, y):
        pid = self.page_id(level, x, y)
        return None if pid is None else self.page_bytes(pid)

    def cells(self):
        """Yield (level, x, y, page id) for every non-empty cell."""
        for L, (lx, ly, lw, lh, first, cnt) in enumerate(self.levels):
            for i in range(cnt):
                p = self.index[first + i]
                if p != EMPTY:
                    yield L, lx + i % lw, ly + i // lw, p


def write_member(path, square, cells, pages):
    """Write a member. cells: {(level, gx, gy): page index}; pages: list of stored page bytes."""
    lt = level_table(square)
    index = [EMPTY] * CELLS
    for (L, x, y), p in cells.items():
        lx, ly, lw, lh, first, _ = lt[L]
        if not (lx <= x < lx + lw and ly <= y < ly + lh):
            raise ValueError("cell %r outside square %d" % ((L, x, y), square))
        if not 0 <= p < len(pages):
            raise ValueError("cell %r names page %d of %d" % ((L, x, y), p, len(pages)))
        index[first + (y - ly) * lw + (x - lx)] = p
    offs, pos = [], HDR
    for pg in pages:
        offs.append((pos, len(pg)))
        pos += len(pg)
    index_off = pos
    table_off = index_off + 4 * CELLS
    h = bytearray(HDR)
    struct.pack_into("<10I", h, 0, MAGIC, VERSION, 16, LEVELS, TEXELS, TEXELS, PAGES0, PAGES0,
                     SQ_TEXELS, SQ_TEXELS)
    struct.pack_into("<2I", h, 0x28, SQ_PAGES, SQ_PAGES)
    struct.pack_into("<2I", h, 0x30, 2, 12)
    struct.pack_into("<QQII", h, 0x38, table_off, index_off, len(pages), CELLS)
    for L, e in enumerate(lt):
        struct.pack_into("<6I", h, 0x50 + 0x18 * L, *e)
    with open(path, "wb") as f:
        f.write(h)
        for pg in pages:
            f.write(pg)
        f.write(struct.pack("<%dI" % CELLS, *index))
        for o, s in offs:
            f.write(struct.pack("<QQ", o, s))
    return table_off + 16 * len(pages)


def _header(square, page_count, index_off, table_off):
    lt = level_table(square)
    h = bytearray(HDR)
    struct.pack_into("<10I", h, 0, MAGIC, VERSION, 16, LEVELS, TEXELS, TEXELS, PAGES0, PAGES0,
                     SQ_TEXELS, SQ_TEXELS)
    struct.pack_into("<2I", h, 0x28, SQ_PAGES, SQ_PAGES)
    struct.pack_into("<2I", h, 0x30, 2, 12)
    struct.pack_into("<QQII", h, 0x38, table_off, index_off, page_count, CELLS)
    for L, e in enumerate(lt):
        struct.pack_into("<6I", h, 0x50 + 0x18 * L, *e)
    return bytes(h)


def write_member_stream(path, square, cells, pages, count):
    """write_member with the pages taken one by one from an iterable (``count`` of them, in page-index order), so a
    large board is never held in memory. -> (file size, page bytes, largest plane stream)."""
    from mounts.sdk.doom2016.vt import page as P
    lt = level_table(square)
    index = [EMPTY] * CELLS
    for (L, x, y), p in cells.items():
        lx, ly, lw, lh, first, _ = lt[L]
        if not (lx <= x < lx + lw and ly <= y < ly + lh):
            raise ValueError("cell %r outside square %d" % ((L, x, y), square))
        if not 0 <= p < count:
            raise ValueError("cell %r names page %d of %d" % ((L, x, y), p, count))
        index[first + (y - ly) * lw + (x - lx)] = p
    offs, pos, big = [], HDR, 0
    with open(path, "wb") as f:
        f.write(bytes(HDR))
        n = 0
        for pg in pages:
            offs.append((pos, len(pg)))
            pos += len(pg)
            big = max([big] + list(P.parse(pg)["lengths"][:3]))
            f.write(pg)
            n += 1
        if n != count:
            raise ValueError("%d pages written, %d expected" % (n, count))
        index_off = pos
        table_off = index_off + 4 * CELLS
        f.write(struct.pack("<%dI" % CELLS, *index))
        f.write(b"".join(struct.pack("<QQ", o, s) for o, s in offs))
        f.seek(0)
        f.write(_header(square, count, index_off, table_off))
    return table_off + 16 * count, pos - HDR, big


def _canonicalizer():
    """Build the product's integer page codec once per source revision, even across worktrees."""
    import hashlib
    from pathlib import Path
    import subprocess
    import tempfile
    from mounts.sdk.core import paths
    from mounts.sdk.local_paths import resolve_local_path

    product = Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT"))
    build = product / "tools/build_mega2.ps1"
    backend = product / "src/backend"
    inputs = [build, product / "tools/mega2_canonicalize.c", product / "src/third_party/idjxr/transform.h",
              product / "src/third_party/idjxr/vlc_tables.h",
              *sorted(backend.glob("snappack*.h")), *[backend / f"snappack_{name}.c"
                                                       for name in ("hdp", "vlc", "pyramid")]]
    inputs.extend(backend / name for name in ("file_digest.h", "sha256.h", "sha256.c"))
    key = hashlib.sha256(b"".join(p.read_bytes() for p in inputs)).hexdigest()[:20]
    folder = paths.tools() / "vt"
    exe = folder / f"mega2-{key}.exe"
    if not exe.exists():
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as work:
            tmp = Path(work) / "mega2.exe"
            subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(build), "-Out", str(tmp)], check=True)
            try:
                tmp.rename(exe)
            except FileExistsError:  # a simultaneous bake finished first
                pass
    return exe


def verify_canonical(path, *, build_dir=None):
    """Rebuild from L0, optionally retaining the product's proof for a verified member."""
    import hashlib
    import json
    from pathlib import Path
    import subprocess
    from mounts.sdk.core import paths

    with paths.work_directory() as tmp:
        result = Path(tmp) / "pyramid"
        args = [_canonicalizer(), path, result]
        if build_dir is not None:
            args.append(build_dir)
        info = json.loads(subprocess.check_output(args))
        with open(path, "rb") as before, result.open("rb") as after:
            digest = hashlib.file_digest(before, "sha256").hexdigest()
            if digest != hashlib.file_digest(after, "sha256").hexdigest():
                raise ValueError(f"{path} differs from the canonical pyramid rebuilt from L0")
        if build_dir is not None and not (Path(build_dir) / "pyramid" / f"{digest}.cache").is_file():
            raise OSError(f"The product codec could not write the pyramid proof for {path}")
        return {**info, "sha256": digest}


def bake_member_stream(path, square, cells, base_pages):
    """Stream only stored L0. The shared native writer fills all occupied upper cells recursively.

    Preserve caller IDs at L0. Reserve the other directory slots with empty headers.
    Only replace the destination after the entire pyramid has been written successfully.
    """
    import itertools
    import json
    from pathlib import Path
    import subprocess
    import tempfile

    path = Path(path)
    base = sorted(i for (level, _, _), i in cells.items() if not level)
    if not base or base != list(range(len(base))):
        raise ValueError("expected contiguous L0 pages first")
    upper = len(cells) - len(base)
    if not upper:
        return (*write_member_stream(path, square, cells, base_pages, len(base)), 0)
    exe = _canonicalizer()
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        tmp = Path(work) / "base"
        result = Path(work) / "member"
        pages = itertools.chain(base_pages, itertools.repeat(bytes(16), upper))
        _, _, largest = write_member_stream(tmp, square, cells, pages, len(cells))
        # Keep local build metadata outside the tree of published assets.
        # Standalone intermediate boards use their own parent as the root.
        root = next((p.parent for p in path.parents if p.name.lower() in
                     {"virtual-textures", "virtualtextures"}), path.parent)
        info = json.loads(subprocess.check_output([exe, tmp, result, root / ".build"]))
        size = result.stat().st_size
        if (info["l0"], info["pages"], info["bytes"]) != (len(base), len(cells), size):
            raise ValueError("inconsistent native pyramid output")
        result.replace(path)
        return size, size - HDR - 4 * CELLS - 16 * len(cells), max(largest, info["largest"]), info["coarsened"]
