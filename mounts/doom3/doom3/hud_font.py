"""Retail PC fontInfo_t pages, as read by neo/renderer/tr_font.cpp."""

from __future__ import annotations

import json
import struct
from pathlib import PurePosixPath

from PIL import Image

from . import material, read


# 32-bit material pointer on disk is discarded by RegisterFont. The following
# shader name, relative to "fonts/", identifies the page, even on a 64-bit host.
_GLYPH = struct.Struct("<7i4fI32s")
_TRAILER = struct.Struct("<f64s")
_COUNT = 256


def _cstring(field):
    return field.partition(b"\0")[0].decode("ascii")


def read_font(mount, family, points=48):
    """Combine whole pages without resampling, trimming bearings or applying alpha twice."""
    directory = PurePosixPath("fonts/english") / family
    source = f"{directory}/fontimage_{points}.dat"
    data = mount.read(source)
    end = _COUNT * _GLYPH.size
    if len(data) != end + _TRAILER.size:
        raise ValueError(f"Expected {_COUNT} retail glyphs and a font trailer in {source}")
    scale, name = _TRAILER.unpack_from(data, end)
    pages, glyphs = {}, {}
    for code, row in enumerate(_GLYPH.iter_unpack(data[:end])):
        height, top, bottom, pitch, advance, w, h, s, t, s2, t2, _, shader = row
        path = read.key(_cstring(shader))
        page = str(directory / path.removeprefix("fonts/"))
        if page not in pages:
            pages[page] = material._tga(mount, page)
        pw, ph = pages[page].size
        x, y = s * pw, t * ph
        if not (x.is_integer() and y.is_integer() and 0 <= s < s2 <= 1 and 0 <= t < t2 <= 1
                and x + w == s2 * pw and y + h == t2 * ph):
            raise ValueError(f"Invalid UV box in {source} for glyph {code} on {page}")
        # The product accepts literal characters or decimal keys. NUL is not
        # renderable. Keep its original record as the missing-character glyph.
        key = chr(code) if 32 <= code < 127 else f"{code or 0xfffd:03d}"
        glyphs[key] = dict(code=code, x=int(x), y=int(y), w=w, h=h, advance=advance,
                           height=height, top=top, bottom=bottom, pitch=pitch,
                           shader=_cstring(shader), page=page)

    pw, ph = next(iter(pages.values())).size
    if any(image.size != (pw, ph) for image in pages.values()):
        raise ValueError(f"Inconsistent glyph page sizes in {source}")
    # A rectangular power-of-two grid avoids wasting half the atlas for eight pages.
    bits = (len(pages) - 1).bit_length()
    cols, rows = 1 << ((bits + 1) // 2), 1 << (bits // 2)
    width, height = pw * cols, ph * rows
    atlas = Image.new("RGBA", (width, height))
    origins = {}
    for i, (page, image) in enumerate(pages.items()):
        origins[page] = i % cols * pw, i // cols * ph
        atlas.paste(image, origins[page])

    # Doom 3 draws at baseline - top. The DAT has no global baseline.
    baseline = max(g["top"] for g in glyphs.values())
    for g in glyphs.values():
        left, up = origins[g["page"]]
        x, y = left + g["x"], up + g["y"]
        g.update(x=x, y=y, x_off=0, y_off=baseline - g["top"],
                 s=x / width, t=y / height, s2=(x + g["w"]) / width, t2=(y + g["h"]) / height)
    return atlas, dict(atlas_width=width, atlas_height=height, baseline=baseline,
                       line_height=max(g["height"] for g in glyphs.values()), glyphs=glyphs,
                       glyph_scale=scale, face=_cstring(name), source=source)


def write_fonts(mount, families, folder):
    """Return source GUI font names mapped to the mod's font IDs."""
    (folder / "fonts").mkdir(parents=True, exist_ok=True)
    result = {}
    for font in sorted(families):
        family = font.removeprefix("fonts").strip("/")
        if family and not family.isidentifier():
            raise ValueError(f"Invalid retail HUD font {font!r}")
        result[font] = stem = "d3_" + (family or "default")
        atlas, metrics = read_font(mount, family)
        metrics["texture"] = f"fonts/{stem}.png"
        atlas.save(folder / metrics["texture"])
        (folder / f"fonts/{stem}.json").write_text(
            json.dumps(metrics, separators=(",", ":")) + "\n", encoding="ascii", newline="\n")
    return result
