"""Particle shading census: how much each stage of a played particle adds to the frame, against what DOOM Eternal's
shading formula gives that stage at its brightest.

Expected (``expect_shade``, from the emitted mod: the stage's 2016 decl, its material on Snapmap+'s particle program
and its image). DOOM Eternal's uberparticles for a CPU stage (work/TFX/READS.md section 2, read), at full fade
(vertex alpha 1) and the stage's brightest texel (the 99th percentile of its opacity G with that texel's R, both
through the sRGB polynomial Eternal applies):

    UNLIT      rgb = R c (1 + 200 gp0) E          a = curve(G) (1 + 10 gp1)
    LIT        rgb = R c (L + 200 gp0) w           a = curve(G) (1 + 10 gp1)      L taken as 1 (the light is the
                                                                                 scene's; not judged)
    EXPLOSION  rgb = gradient3 E                   a = curve(curve(G))            (the emissive mask at 1)

with c the stage's colour (baseColor, linear, as Eternal's vertex holds it), gp the genericParm values and E, w the
material's constants. ``peak`` is the luminance of rgb * a, the premultiplied amount the stage adds where it is
densest (scene-linear; 1 is a white surface).

Measured (``measure_shade``): a normal Play and a colour census Play from the same view (census.py), each particle's
frames aligned on its first drawn sample; per stage, the census frame's pixels of that stage's colour (dilated) are
the stage's area, and the normal frame's rise in brightness over the frame before the effect inside it (sRGB 0..255,
its 90th percentile) is what the stage adds; the most over the frames is ``rise``.

Verdict: ``shown`` when the rise is at least 12 of 255; ``faint`` otherwise. Against the expectation: Eternal's
peak at or above 0.05 means the stage should show (``agree`` when shown), under 0.01 that Eternal draws it faint too
(``agree`` when faint), between them is not judged. Stages that overlap share pixels, so a faint stage inside a
bright one reads the bright one's rise: the verdict is per stage area, not per particle.

    python -m doomforge.eternal.audit shade <mod> <normal seq> <normal events> <census seq> <census events>
        <census.json> [--out <dir>]
"""

from __future__ import annotations

import bisect
import json
import math
import re
from pathlib import Path

from mounts.sdk.doom2016.effects.particle_budget import split_of
from mounts.doom_eternal.eternal.audit.census import classify, stage_blocks, _close, windows

SHOWN_RISE = 12.0
SHOULD_SHOW = 0.05
FAINT_TOO = 0.01


def lin(x: float) -> float:
    return x * (x * (x * 0.305306011 + 0.682171111) + 0.012522878)


def _parm(text: str, key: str) -> list[float] | None:
    from mounts.doom_eternal.eternal.audit.particleparms import particle_parm

    return particle_parm(text, key)


def _vals(seg: str, key: str) -> float | None:
    m = re.search(r"%s\s*=\s*\{([^{}]*)\}" % re.escape(key), seg)
    if not m:
        return None
    v = re.search(r"val0\s*=\s*([-0-9.e]+)", m.group(1))
    return float(v.group(1)) if v else 0.0


def texture_peak(planes) -> tuple[float, float]:
    """(R, G) of the image's dense texel: the 99th percentile of G, with the mean R of the texels at or above it."""
    import numpy as np
    r, g = planes
    if g.size == 0:
        return 1.0, 1.0
    t = float(np.percentile(g, 99))
    sel = g >= t
    return float(r[sel].mean()) / 255.0, t / 255.0


def expect_shade(stage_text: str, material_text: str, planes) -> dict:
    """Eternal's peak premultiplied luminance for one stage (see the module text)."""
    ep = _parm(material_text, "eternalparticle") or [0.0, 1.0, 0.0, 0.0]
    c2 = _parm(material_text, "eternalparticlecolor2") or [0.0, 0.0, 0.0, 1.0]
    mode = int(ep[0])
    rr, gg = texture_peak(planes) if planes is not None else (1.0, 1.0)
    R, G = lin(rr), lin(gg)
    c = [_vals(stage_text, "baseColor[%d]" % i) for i in range(3)]
    c = [1.0 if v is None else v for v in c]
    gp = [_vals(stage_text, "genericParm[%d]" % i) or 0.0 for i in range(4)]
    curve = math.sqrt(G) * (1 - gp[3]) + G * gp[3]
    if mode == 1:
        rgb = [R * ci * (1.0 + 200 * gp[0]) * c2[3] for ci in c]
        a = curve * (1 + 10 * gp[1])
        why = "lit (the light taken as 1)"
    elif mode == 4:
        rgb = [g3 * ep[1] for g3 in c2[:3]]
        a = math.sqrt(curve) * (1 - gp[3]) + curve * gp[3]
        why = "explosion (the emissive mask at 1)"
    else:
        rgb = [R * ci * (1.0 + 200 * gp[0]) * ep[1] for ci in c]
        a = curve * (1 + 10 * gp[1])
        why = "unlit"
    a = min(max(a, 0.0), 1.0)
    lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
    return {"mode": mode, "peak": round(lum * a, 4), "R": round(R, 3), "G": round(G, 3), "colour": c,
            "gp0": gp[0], "E": ep[1], "how": why}


def stage_texts(mod: Path, particle: str) -> dict:
    """{stage index: (stage text, material text, image planes)} of one emitted 2016 particle decl."""
    from mounts.sdk.doom2016.image import bimage as B
    import numpy as np
    from mounts.sdk.doom2016.modfolder.authoring import EngineView
    view = EngineView(mod)
    text = view.text(f"generated/decls/particle/mods/{view.salt}/{particle}.decl")
    if text is None:
        raise FileNotFoundError(f"{mod}: no particle {particle}")
    out = {}
    for idx, brace in stage_blocks(text):
        seg = text[brace:_close(text, brace)]
        m = re.search(r'material\s*=\s*"([^"]*)";', seg)
        if not m or re.search(r"isLight\s*=\s*true", seg):
            continue
        mt = view.text(f"generated/decls/material/{m.group(1)}.decl") or ""
        planes = None
        tm = re.search(r"^transmap\t(\S+)", mt, re.M)
        if tm and tm.group(1).endswith(".tga"):
            bf = view.path(f"generated/image/{tm.group(1)[:-4]}.bimage")
            if bf is not None and bf.exists():
                im = B.parse(bf.read_bytes())
                mip = next((mp for mp in im.mips if mp.width <= 128 and mp.height <= 128), im.mips[-1])
                try:
                    px = np.array(B.decode_mip(mip.data, mip.width, mip.height, im.fmt), float)
                    planes = (px[:, 0], px[:, 1])
                except Exception:
                    planes = None
        out[idx] = (seg, mt, planes)
    return out


def _frames(seq: Path):
    ck = json.loads((seq / "clock.json").read_text(encoding="utf-8"))["clock"]
    wall = [c[0] for c in ck]

    def game_ms(w):
        i = min(max(bisect.bisect_left(wall, w), 1), len(wall) - 1)
        (w0, g0), (w1, g1) = ck[i - 1], ck[i]
        return g0 + (w - w0) * (g1 - g0) / max(1, w1 - w0)
    return [(game_ms(int(f.stem[1:])), f) for f in sorted(seq.glob("w*.jpg"))]


def measure_shade(normal_seq: Path, normal_events: list, census_seq: Path, census_events: list) -> dict:
    """{particle decl (as recorded): {colour index: {"rise": 0..255, "frames": n}}} (see the module text)."""
    import numpy as np
    from PIL import Image
    nf, cf = _frames(normal_seq), _frames(census_seq)
    nw, cw = windows(normal_events), windows(census_events)
    load = lambda f: np.asarray(Image.open(f).convert("RGB"))  # noqa: E731
    first_n = min((lo for lo, _ in nw.values()), default=0)
    first_c = min((lo for lo, _ in cw.values()), default=0)
    nbg = load([f for t, f in nf if t < first_n - 100][-1])
    cbg = load([f for t, f in cf if t < first_c - 100][-1])
    luma = lambda a: a[..., 0] * 0.2126 + a[..., 1] * 0.7152 + a[..., 2] * 0.0722  # noqa: E731
    out: dict = {}
    for p, (lo, hi) in nw.items():
        if p not in cw:
            continue
        clo, chi = cw[p]
        others_n = [w for q, w in nw.items() if q != p]
        rec: dict = {}
        for t, f in nf:
            if not lo <= t <= hi + 100 or any(a <= t <= b + 100 for a, b in others_n):
                continue
            ct = clo + (t - lo)
            tc, cfile = min(cf, key=lambda x: abs(x[0] - ct))
            if abs(tc - ct) > 60 or not clo <= tc <= chi + 100:
                continue
            cimg = load(cfile)
            nimg = load(f).astype(np.float32)
            rise = luma(nimg) - luma(nbg.astype(np.float32))
            found = classify(cimg, cbg)
            for k in found:
                mask = _mask(cimg, cbg, k)
                if mask.sum() < 20:
                    continue
                v = float(np.percentile(rise[mask], 90))
                r = rec.setdefault(str(k), {"rise": 0.0, "frames": 0})
                r["frames"] += 1
                r["rise"] = round(max(r["rise"], v), 1)
        out[p] = rec
    return out


def _mask(img, bg, k: int):
    """The pixels of palette index k (classify's rule), dilated by 3 pixels."""
    import numpy as np
    from mounts.doom_eternal.eternal.audit import census as C
    a = img.astype(np.float32) / 255.0
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx, mn = np.max(a, axis=2), np.min(a, axis=2)
    d = mx - mn
    sat = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        h = np.where(mx == r, (60 * (g - b) / d) % 360, np.where(mx == g, 60 * (b - r) / d + 120, 60 * (r - g) / d + 240))
    m = (sat >= C.SAT_MIN) & (mx >= C.VAL_MIN) & (d > 0)
    m &= np.abs(img.astype(np.int16) - bg.astype(np.int16)).max(axis=2) > C.BG_DIFF
    m &= np.abs(((h - C.HUES[k] + 180) % 360) - 180) <= C.HUE_TOL
    out = m.copy()
    for dy in range(-3, 4):
        for dx in range(-3, 4):
            out |= np.roll(np.roll(m, dy, axis=0), dx, axis=1)
    return out


def verdict(peak: float, rise: float | None) -> tuple[str, str]:
    """(what the frame shows, whether that agrees with Eternal's peak)."""
    if rise is None:
        return "unmeasured", "-"
    shown = "shown" if rise >= SHOWN_RISE else "faint"
    if peak >= SHOULD_SHOW:
        return shown, "agree" if shown == "shown" else "DIFFERS"
    if peak < FAINT_TOO:
        return shown, "agree" if shown == "faint" else "DIFFERS"
    return shown, "not judged"


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    import argparse
    from mounts.doom_eternal.eternal.audit.particles import eternal_name
    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit shade")
    ap.add_argument("mod", type=Path)
    ap.add_argument("normal_seq", type=Path)
    ap.add_argument("normal_events", type=Path)
    ap.add_argument("census_seq", type=Path)
    ap.add_argument("census_events", type=Path)
    ap.add_argument("census_json", type=Path)
    ap.add_argument("--out", type=output_arg, default=None)
    a = ap.parse_args(argv)
    colours = json.loads(a.census_json.read_text(encoding="utf-8"))["stages"]
    meas = measure_shade(a.normal_seq, json.loads(a.normal_events.read_text(encoding="utf-8")),
                         a.census_seq, json.loads(a.census_events.read_text(encoding="utf-8")))
    rows = []
    for prt, rec in sorted(meas.items()):
        name = eternal_name(prt)
        if name not in colours:
            continue
        texts = stage_texts(a.mod, name)
        for st, colour in sorted(colours[name].items(), key=lambda kv: int(kv[0])):
            if int(st) not in texts:
                continue
            seg, mt, planes = texts[int(st)]
            nm = re.search(r'stageName\s*=\s*"([^"]*)"', seg)
            if nm and split_of(nm.group(1)) is not None:
                continue                                  # a split stage's copy: its stage's row stands for it
            e = expect_shade(seg, mt, planes)
            m = rec.get(str(colour))
            shown, agree = verdict(e["peak"], m["rise"] if m else None)
            rows.append({"particle": name, "stage": int(st), **e, "rise": m["rise"] if m else None,
                         "frames": m["frames"] if m else 0, "shown": shown, "agree": agree})
    head = ("| particle | stage | mode | R, G at peak | colour | 1+200 gp0 | E | Eternal peak | rise (of 255) | frame | "
            "against Eternal |")
    lines = [head, "|" + "---|" * 11]
    for r in rows:
        lines.append("| %s | %d | %s | %.2f, %.2f | %s | %g | %g | %.3f | %s | %s | %s |" % (
            r["particle"], r["stage"], r["how"], r["R"], r["G"], ", ".join("%.2f" % v for v in r["colour"]),
            1 + 200 * r["gp0"], r["E"], r["peak"], "-" if r["rise"] is None else r["rise"], r["shown"], r["agree"]))
    text = "\n".join(lines)
    print(text)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "shade.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        (a.out / "shade.md").write_text(text + "\n", encoding="utf-8")
    return 0
