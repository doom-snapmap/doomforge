"""One virtual-texture family for several boards.

DOOM 2016 has 31 virtual-texture records and a mod board takes one (VK system +0x8B00, slots 1 to 31; about 27 are
free of the game's own), so a pack of many models must not bring a board each. A family is 16 squares of 512 x 512
pages (``mega2``): every board of a pack is placed in the same family, as a block of whole pages, and the pack
registers one record.

``merge`` takes each owner's planned layout (its materials already sized and placed inside the owner's own squares,
as a single board is baked) and gives one layout:

* a material several owners name (the same ``material`` decl: a shared gore kit) keeps the first owner's pages; the
  later owners' rows for it are dropped and what drew their pages (``pages_of``) draws the first's;
* each owner's rows of one square are a block: the bounding box of their slots. Blocks are placed in the owners'
  order, each in a square of its own while one of the 16 is free (so an owner's pages are one member file, and a
  square's bake composes only its own blocks), then in the square with the fewest pages that has room, at the
  lowest, then leftmost, page-aligned spot where the block overlaps no earlier one. The first owner's first block
  lies where it lies in a board of its own, alone in square 1, so its member is that board's, byte for byte;
  adding an owner at the end of the list moves no earlier block;
* row names are qualified ``<owner>/<name>`` when there are several owners (a layout's names must be unique).

Source-neutral: it reads rectangles and names only. Checked on two demons' boards (the block of the first equals its
own board's rectangles). Grade: read (the record count and the family geometry), measured (the placement).
"""

from __future__ import annotations

import copy
import os

from mounts.sdk.doom2016.vt import mega2
from mounts.sdk.doom2016.vt.board import owners, slot, square_of

IMAGE_KEYS = ("albedo", "normal", "specular", "smoothness", "sss", "emissive_mask", "blood")
SQUARES = 16


def absolute_images(layout: dict, folder: str) -> dict:
    """The layout with every image a row names as an absolute path under ``folder`` (rows of several owners read
    their images from several folders)."""
    out = copy.deepcopy(layout)

    def full(path):
        return path if os.path.isabs(path) else os.path.join(folder, path)

    for m in out["materials"]:
        for k in IMAGE_KEYS:
            if m.get(k):
                m[k] = full(m[k])
        if m.get("emissive"):
            m["emissive"] = [full(item) if isinstance(item, str) else [full(item[0])] + list(item[1:])
                             for item in m["emissive"]]
    return out


def _bbox(rows: list[dict]) -> tuple[int, int, int, int]:
    slots = [slot(m) for m in rows]
    return (min(s[0] for s in slots), min(s[1] for s in slots),
            max(s[0] + s[2] for s in slots), max(s[1] + s[3] for s in slots))


def _spot(placed: list[tuple[int, int, int, int]], w: int, h: int) -> tuple[int, int] | None:
    xs = sorted({0} | {x + bw for x, _y, bw, _bh in placed})
    ys = sorted({0} | {y + bh for _x, y, _bw, bh in placed})
    for y in ys:
        for x in xs:
            if x + w > mega2.SQ_TEXELS or y + h > mega2.SQ_TEXELS:
                continue
            if all(not (x < a + c and a < x + w and y < b + d and b < y + h) for a, b, c, d in placed):
                return x, y
    return None


def merge(parts: list[tuple[str, dict]], family: str) -> tuple[dict, dict, dict]:
    """``parts``: [(owner, planned layout)] in the pack's order. Returns (layout, names, report): the one layout
    (``planned`` set: its materials are already sized), ``names[(owner, row name)]`` the merged layout's row that
    holds that row's pages, and the report (blocks, shared materials)."""
    several = len(parts) > 1
    if not several:
        # one owner: its board as it is (the layout a board of its own bakes), nothing moved or renamed
        owner, lay = parts[0]
        out = copy.deepcopy(lay)
        out["family"] = family
        out["planned"] = True
        mine = owners(lay)
        blocks = [{"owner": owner, "from_square": sq, "square": sq, "at": list(_bbox(rows)[:2]),
                   "size": [_bbox(rows)[2] - _bbox(rows)[0], _bbox(rows)[3] - _bbox(rows)[1]],
                   "pages": sum(-(-s[2] // mega2.PAGE) * -(-s[3] // mega2.PAGE) for s in (slot(m) for m in rows))}
                  for sq in sorted({square_of(lay, m) for m in mine})
                  for rows in [[m for m in mine if square_of(lay, m) == sq]]]
        return out, {(owner, m["name"]): m["name"] for m in lay["materials"]}, {
            "blocks": blocks, "shared": [], "squares": sorted({b["square"] for b in blocks})}
    first_of: dict[str, tuple[str, str]] = {}          # material (lower) -> (owner, row name) of its first pages
    names: dict[tuple[str, str], str] = {}
    shared: list[dict] = []
    kept: list[tuple[str, dict]] = []

    def qualified(owner: str, name: str) -> str:
        return f"{owner}/{name}" if several else name

    for owner, lay in parts:
        dropped: dict[str, str] = {}                    # this owner's dropped row -> the merged row that replaces it
        for m in lay["materials"]:
            key = (m.get("material") or "").lower()
            if not m.get("pages_of") and key and key in first_of and first_of[key][0] != owner:
                o, n = first_of[key]
                dropped[m["name"]] = qualified(o, n)
                names[(owner, m["name"])] = qualified(o, n)
                shared.append({"material": m.get("material"), "pages_of": o, "also": owner})
                continue
            if not m.get("pages_of") and key:
                first_of.setdefault(key, (owner, m["name"]))
            row = copy.deepcopy(m)
            row["square"] = square_of(lay, m) if not m.get("pages_of") else None
            row["_owner"] = owner
            kept.append((owner, row))
            names[(owner, m["name"])] = qualified(owner, m["name"])
        for _o, row in kept:
            if row["_owner"] == owner and row.get("pages_of"):
                row["pages_of"] = dropped.get(row["pages_of"]) or qualified(owner, row["pages_of"])
    placed: dict[int, list[tuple[int, int, int, int]]] = {}
    pages: dict[int, int] = {}
    blocks: list[dict] = []
    for owner, lay in parts:
        mine = [row for o, row in kept if o == owner and not row.get("pages_of")]
        for sq in sorted({row["square"] for row in mine}):
            rows = [row for row in mine if row["square"] == sq]
            x0, y0, x1, y1 = _bbox(rows)
            w, h = x1 - x0, y1 - y0
            # a square of its own while one is free (one member file an owner: a map that uses one owner need not
            # carry the others' pages, and a square's bake composes only its own blocks); past 16 blocks, the
            # square with the fewest pages that has room
            order = sorted(range(1, SQUARES + 1), key=lambda n: (pages.get(n, 0), n))
            for target in order:
                spot = _spot(placed.get(target, []), w, h)
                if spot:
                    break
            else:
                raise ValueError("%s: no square of the family has room for a %d x %d block" % (owner, w, h))
            pages[target] = pages.get(target, 0) + (w // mega2.PAGE) * (h // mega2.PAGE)
            placed.setdefault(target, []).append((spot[0], spot[1], w, h))
            for row in rows:
                r = row["rect"]
                row["rect"] = [r[0] - x0 + spot[0], r[1] - y0 + spot[1], r[2], r[3]]
                row["square"] = target
            blocks.append({"owner": owner, "from_square": sq, "square": target, "at": list(spot),
                           "size": [w, h], "pages": sum(-(-s[2] // mega2.PAGE) * -(-s[3] // mega2.PAGE)
                                                        for s in (slot(m) for m in rows))})
    materials = []
    for owner, row in kept:
        row = dict(row)
        row.pop("_owner")
        row["name"] = qualified(owner, row["name"])
        if row.get("pages_of") or row.get("square") is None:
            row.pop("square", None)
        materials.append(row)
    # The family shares one quantizer. Respect the finest step requested by any member.
    quality = min(int(layout.get("quality", 30)) for _, layout in parts)
    out = {"family": family, "square": 1, "quality": quality, "planned": True,
           "materials": materials}
    return out, names, {"blocks": blocks, "shared": shared, "squares": sorted(placed)}


__all__ = ["IMAGE_KEYS", "absolute_images", "merge"]
