"""How much hue a DOOM Eternal material's emissive spans, from its own images (offline, R-LK1).

DOOM 2016 draws one bloom colour per material (``bloomcolor`` times the page's mask; borrowed from 2016, owner
2026-11-16), so a material whose Eternal emissive shifts hue across its surface (orange core, red tubes) is drawn flat.
This says which materials those are before anyone sees them, by measuring the decoded images the board bake reads
(``<cache>/<demon>/vt-images``: ``<part>_emissive*.png`` with their Eternal ``format`` in ``images.json``).

Per material: the texels lit above ``floor`` of the brightest (linear intensity = the brightest channel, sRGB-decoded
when Eternal's format is an _SRGB one), their hue in degrees weighted by intensity; the circular mean hue, the
circular spread (degrees, sqrt(-2 ln R)), the hue range holding the middle 90 % of the light, the share of the light
more than ``wide`` degrees from the mean, and the bloom colour 2016 is given (the intensity-weighted mean colour, the
board bake's rule). A material is ``shifts`` when that share passes ``share``.

    python -m doomforge.eternal.audit.emissive_hue <vt-images folder> [...] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SRGB_FORMATS = (33, 34, 35)


def _linear(rgb: np.ndarray, srgb: bool) -> np.ndarray:
    c = rgb.astype(np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4) if srgb else c


def _hue(lin: np.ndarray) -> np.ndarray:
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    mx, mn = lin.max(-1), lin.min(-1)
    d = np.where(mx - mn > 1e-9, mx - mn, 1.0)
    h = np.where(mx == r, ((g - b) / d) % 6.0, np.where(mx == g, (b - r) / d + 2.0, (r - g) / d + 4.0))
    return h * 60.0


def measure(lin: np.ndarray, floor: float = 0.05, wide: float = 20.0) -> dict:
    """The hue figures of one emissive (linear (h, w, 3))."""
    inten = lin.max(-1)
    peak = float(inten.max()) if inten.size else 0.0
    if peak <= 0.0:
        return {"lit": 0}
    lit = inten > floor * peak
    sat = (lin.max(-1) - lin.min(-1)) / np.maximum(lin.max(-1), 1e-9)
    w = inten[lit]
    h = _hue(lin)[lit]
    s = sat[lit]
    ang = np.radians(h)
    # a grey texel has no hue: it counts by its saturation
    wc = w * s
    C, S = float((wc * np.cos(ang)).sum()), float((wc * np.sin(ang)).sum())
    tot = float(wc.sum()) or 1e-12
    R = math.hypot(C, S) / tot
    mean = math.degrees(math.atan2(S, C)) % 360.0
    dev = (h - mean + 180.0) % 360.0 - 180.0
    order = np.argsort(dev)
    cum = np.cumsum(wc[order]) / tot
    lo = float(dev[order][np.searchsorted(cum, 0.05)])
    hi = float(dev[order][min(np.searchsorted(cum, 0.95), len(cum) - 1)])
    colour = (lin[lit] * inten[lit][:, None]).sum(0)
    colour = colour / max(colour.max(), 1e-12)
    return {"lit": int(lit.sum()), "lit_share": round(float(lit.mean()), 5), "mean_hue": round(mean, 1),
            "spread": round(math.degrees(math.sqrt(max(-2.0 * math.log(max(R, 1e-12)), 0.0))), 1),
            "range90": [round(lo, 1), round(hi, 1)], "beyond_wide": round(float(wc[np.abs(dev) > wide].sum() / tot), 3),
            "mean_saturation": round(float((w * s).sum() / max(w.sum(), 1e-12)), 3),
            "bloomcolor": [round(float(x), 4) for x in colour]}


def folder(path: Path, floor: float, wide: float, share: float) -> list[dict]:
    index = json.loads((path / "images.json").read_text(encoding="utf-8")) if (path / "images.json").is_file() else {}
    rows = []
    for png in sorted(path.glob("*_emissive*.png")):
        meta = index.get(png.stem, {})
        srgb = meta.get("format") in SRGB_FORMATS if meta.get("format") is not None else True
        img = np.asarray(Image.open(png).convert("RGB"))
        m = measure(_linear(img, srgb), floor, wide)
        m.update(image=png.stem, source=meta.get("source"), format=meta.get("format"),
                 shifts=bool(m.get("lit")) and m.get("beyond_wide", 0.0) > share)
        rows.append(m)
    return rows


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folders", nargs="+", type=Path)
    ap.add_argument("--floor", type=float, default=0.05, help="lit above this share of the brightest (0.05)")
    ap.add_argument("--wide", type=float, default=20.0, help="degrees from the mean hue counted as another hue (20)")
    ap.add_argument("--share", type=float, default=0.10, help="share of light beyond --wide that shifts (0.10)")
    ap.add_argument("--json", type=output_arg)
    a = ap.parse_args(argv)
    out = {}
    for f in a.folders:
        out[str(f)] = folder(f, a.floor, a.wide, a.share)
        for r in out[str(f)]:
            if not r.get("lit"):
                print(f"{r['image']:34} unlit")
                continue
            print(f"{r['image']:34} lit {r['lit_share']:7.3%}  hue {r['mean_hue']:5.1f}  spread {r['spread']:5.1f}  "
                  f"90% {r['range90'][0]:+6.1f}..{r['range90'][1]:+6.1f}  beyond {a.wide:.0f} deg {r['beyond_wide']:5.1%}"
                  f"  sat {r['mean_saturation']:.2f}  {'SHIFTS' if r['shifts'] else 'one hue'}")
    if a.json:
        a.json.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
