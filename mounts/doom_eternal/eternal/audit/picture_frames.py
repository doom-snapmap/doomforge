"""Offline inputs for picture measure. See doomforge/eternal/audit/picture-measure.md."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np
from PIL import Image

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.audit import census
from mounts.doom_eternal.eternal.audit.particles import eternal_name
from mounts.doom_eternal.eternal.audit.picture import bloom_display, native_gpu_rows, srgb_to_lin


def read(path):
    return json.loads(path.read_bytes())


def rgb(path, box=None):
    with Image.open(path) as im:
        if box is not None:
            x, y, r, b = box
            if not (0 <= x < r <= im.width and 0 <= y < b <= im.height):
                raise ValueError(f"{path}: ROI {box} is outside the frame")
            im = im.crop(box)
        return np.asarray(im.convert("RGB"))


def spatial_bloom(scene, kernel, game, xy, factor, ratio=0.03, exposure=1.0, threshold=None):
    """Sample a five-tap bright pass convolved with the supplied effective kernel, then the native SDR blend."""
    if scene.ndim != 3 or scene.shape[2] != 3 or kernel.ndim != 2 or any(n % 2 != 1 for n in kernel.shape):
        raise ValueError("expected an HxWx3 scene and an odd-sized 2-D bloom kernel")
    if np.any(scene < 0) or np.any(kernel < 0) or not np.isfinite(scene).all() or not np.isfinite(kernel).all():
        raise ValueError("invalid linear HDR scene or bloom kernel")
    if not isinstance(factor, int) or factor < 1:
        raise ValueError("downsample must be a positive integer")
    h, w = scene.shape[:2]
    if h % factor or w % factor:
        raise ValueError("the reference scene dimensions must be divisible by the downsample factor")
    def sample(image, x, y):
        ix = np.clip(x, 0, image.shape[1]-1)
        iy = np.clip(y, 0, image.shape[0]-1)
        l, t = np.floor(ix).astype(int), np.floor(iy).astype(int)
        r, b = np.minimum(l+1, image.shape[1]-1), np.minimum(t+1, image.shape[0]-1)
        fx, fy = (ix-l)[...,None], (iy-t)[...,None]
        return ((1-fy)*((1-fx)*image[t,l]+fx*image[t,r]) + fy*((1-fx)*image[b,l]+fx*image[b,r]))
    yy, xx = np.indices((h//factor, w//factor), dtype=float)
    xx, yy = (xx+0.5)*factor-0.5, (yy+0.5)*factor-0.5
    taps = ((0,0), (0.86,0.50), (-0.50,0.86), (-0.86,-0.50), (0.50,-0.86))
    avg = sum(sample(scene, xx+dx, yy+dy) for dx, dy in taps) * 0.2
    if game == "2016":
        v, cut = avg @ np.array([0.2126,0.7152,0.0722]), 0.0
    elif game == "eternal":
        v, cut = avg.max(axis=2), 2.0
    else:
        raise ValueError("unknown post chain: " + game)
    a = np.clip(v - (cut if threshold is None else threshold), 0, 1)
    bright = avg * (a*a*(3-2*a))[...,None]
    # Evaluate just the requested samples. The kernel carries its measured gain and spatial support.
    samples = []
    ky, kx = np.indices(kernel.shape)
    ky, kx = ky-kernel.shape[0]//2, kx-kernel.shape[1]//2
    for x,y in xy:
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError("sample lies outside the HDR scene")
        blur = np.sum(sample(bright, (x+.5)/factor-.5-kx, (y+.5)/factor-.5-ky)*kernel[...,None], axis=(0,1))
        direct = sample(scene, x, y)
        samples.append({"xy":[x,y], "scene_hdr":direct.tolist(), "blurred_hdr":blur.tolist(),
                        "display_srgb":bloom_display(direct, blur, game, ratio, exposure)})
    return samples


def stage_frames(seq, events, colours, window=None):
    spans = census.windows(events)
    frames = census.timed_images(seq)
    first = min((lo for lo, _ in spans.values()), default=None)
    if first is None:
        raise ValueError("no active native fx.stages in the recording")
    before = [f for t, f in frames if t < first - 100]
    if not before:
        raise ValueError("a census pass needs a frame before the effect")
    bg = rgb(before[-1])
    owners = {}
    for name in spans:
        mapping = colours.get(eternal_name(name), colours.get(name))
        if mapping is not None:
            groups = defaultdict(list)
            for stage, colour in mapping.items():
                if colour not in range(census.PASS_SIZE):
                    raise ValueError("use an isolated red/green/blue census pass")
                groups[colour].append(int(stage))
            owners[name] = groups
    rows = []
    for t, f in frames:
        if window and not window[0] <= t <= window[1]:
            continue
        live = [p for p, (lo, hi) in spans.items() if lo <= t <= hi + 100]
        if not any(p in owners for p in live):
            continue
        actual = rgb(f)
        if actual.shape != bg.shape:
            raise ValueError(f"{f}: frame dimensions changed during the census pass")
        found = census.classify(actual, bg)
        for name in live:
            for c, stages in owners.get(name, {}).items():
                ambiguous = any(other != name and (other not in owners or c in owners[other]) for other in live)
                measured = found.get(c, {"pixels": 0, "box": None, "centroid": None})
                rows.append({"frame": f.name, "game_ms": round(t, 2), "particle": name, "stages": sorted(stages),
                             "marker": c, "status": "ambiguous" if ambiguous else "measured",
                             **({} if ambiguous else dict(measured, coverage=measured["pixels"] / (bg.shape[0]*bg.shape[1])))})
    return {"background": before[-1].name, "rows": rows}


def surface_rows(base, spec):
    box = spec["roi"]
    before = rgb(base / spec["before"], box)
    level = spec.get("rise", 0)
    if not 0 <= level <= 255:
        raise ValueError("rise must be a display-code threshold from 0 to 255")
    kind = spec["kind"]
    if kind == "scorch" and spec["control"] not in ("before-impact", "emissive-off"):
        raise ValueError("declare whether the control shows the undecaled wall or the same decal with its glow off")
    if kind == "ribbon":
        axis, bins = spec["axis"], spec["bins"]
        if axis not in ("x", "-x", "y", "-y") or not 1 <= bins <= before.shape[1 if axis.endswith("x") else 0]:
            raise ValueError("ribbon bands need an oriented image axis and a positive bin count within the ROI")
    rows = []
    for frame in spec["frames"]:
        a = rgb(base / frame["file"], box)
        delta = a.astype(np.int16) - before
        mask = delta.max(axis=2) > level
        yy, xx = np.nonzero(mask)
        row = {"file": frame["file"], "phase": frame["phase"], "pixels": int(mask.sum()),
               "coverage": float(mask.mean()), "rise_sum_rgb": np.maximum(delta, 0).sum(axis=(0, 1)).tolist(),
               "box": [int(xx.min())+box[0], int(yy.min())+box[1], int(xx.max())+box[0], int(yy.max())+box[1]]
                      if len(xx) else None}
        if kind == "ribbon":
            pos = xx if axis.endswith("x") else yy
            extent = a.shape[1 if axis.endswith("x") else 0]
            if axis.startswith("-"):
                pos = extent - 1 - pos
            band = pos * bins // extent
            row["bands"] = []
            for i in range(bins):
                use = band == i
                px = a[yy[use], xx[use]]
                row["bands"].append({"pixels": int(use.sum()), "rgb": np.median(px, axis=0).tolist() if len(px) else None})
        rows.append(row)
    return {"roi": box, "rise_codes": level, "control": spec.get("control", "before"), "rows": rows}


def scorch_reference(source, port, sample):
    """The two world shaders applied to one specified decal sample, before tone mapping."""
    opacity, angle, time = (sample[k] for k in ("opacity", "angle_weight", "time_weight"))
    if not all(0 <= x <= 1 for x in (opacity,angle,time)):
        raise ValueError("decal blend weights must be in [0,1]")
    under, albedo = sample["under_hdr"], sample["decal_albedo"]
    if len(under) != 3 or len(albedo) != 3:
        raise ValueError("expected RGB for the receiver and decal albedo")
    out = {}
    for game, tint, channels in (("eternal", source, "rgba"), ("2016", port, "xyzw")):
        if tint is None:
            raise ValueError(f"{game}: selected impact entry has no emissive tint")
        v = [float(tint.scalar(ch, default="1" if i == 3 else "0")) for i,ch in enumerate(channels)]
        if game == "eternal":
            v[:3] = [srgb_to_lin(min(max(c,0),1)) for c in v[:3]]
        v[3] /= 16
        packed = [int(min(max(c,0),1)*255) for c in v]
        emission = [c / 255 * (16 * packed[3] / 255) * opacity * angle * time for c in packed[:3]]
        if game == "eternal":
            hdr = [old*(1-opacity) + new*opacity for old,new in zip(under,emission)]
        else:
            hdr = [old + new*colour for old,new,colour in zip(under,emission,albedo)]
        out[game] = {"packed_rgba": packed, "emissive_hdr": hdr}
    return out


def run(plan, base):
    results = []
    for s in plan["observations"]:
        kind = s["kind"]
        if kind == "census":
            r = stage_frames(base / s["seq"], read(base / s["events"]), read(base / s["pass"])["stages"], s.get("game_ms"))
        elif kind in ("scorch", "ribbon"):
            r = surface_rows(base, s)
        elif kind == "scorch-reference":
            from mounts.doom_eternal.eternal.read.decls import EternalDecls
            source = EternalDecls(base / s["inventory"]).tree("impacteffect",s["source"])
            port = parse((base / s["file"]).read_text(encoding="utf-8"))
            src = source.find("edit", *s["source_surface"], "decalEmmissiveTint")
            dst = port.find("edit", *s["port_surface"], "decalEmmissiveTint")
            r = {"sample":s["sample"], **scorch_reference(src, dst, s["sample"])}
        elif kind == "bloom":
            if "scene_file" in s:
                scene = np.load(base / s["scene_file"], allow_pickle=False)
                kernel = np.load(base / s["kernel"], allow_pickle=False)
                r = {"samples":spatial_bloom(scene, kernel, s["game"], s["xy"], s["downsample"],
                                             s.get("ratio", 0.03), s.get("exposure", 1), s.get("threshold"))}
            else:
                r = {"display_srgb": bloom_display(s["scene_hdr"], s["blurred_hdr"], s["game"],
                                                   s.get("ratio", 0.03), s.get("exposure", 1))}
        elif kind == "gpu":
            r = {"stages": native_gpu_rows(s["file"], parse((base / s["file"]).read_text(encoding="utf-8")))}
        else:
            raise ValueError("unknown picture observation " + kind)
        results.append({"kind": kind, "name": s["name"], **r})
    return results


def main(argv=None):
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(prog="doomforge audit picture measure")
    ap.add_argument("plan", type=Path)
    ap.add_argument("--out", required=True, type=output_arg)
    a = ap.parse_args(argv)
    result = run(read(a.plan), a.plan.parent)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    return 0
