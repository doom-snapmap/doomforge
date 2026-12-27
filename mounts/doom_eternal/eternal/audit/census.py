"""Particle census frames: where each particle stage draws and how big, measured on screen.

``variant`` copies an emitted mod folder and, in the particle decls named, gives every stage a flat census material
(Snapmap+'s particle program, unlit, on the engine's _white image, no near or soft fade) and one constant colour per
stage index (``PALETTE``), everything else of the stage kept: its count, spawn, motion, size, life and fades. Frames
of that variant are classified by colour (``classify``): per stage, the pixels it covers, their bounding box and
centroid; with the camera and the emitter's world point (``measure``), the stage's extent and offset in world units
at the emitter's depth. Overlapping stages of different colours mix and are left out (the hue tolerance).
``measure_frames`` does that over a run of frames of one particle's play (``project`` puts the emitter on the frame);
``particles.judge_place`` sets the result against Eternal's stage bounds.

    python -m doomforge.eternal.audit census-mod <mod folder> <out folder> <particle decl>...
"""

from __future__ import annotations

import math
import re
import shutil
from pathlib import Path

from mounts.sdk.doom2016.effects.particle_budget import split_of

# stage index -> linear colour (bright enough to keep its hue after the game's tone map)
PALETTE = [(4.0, 0.0, 0.0), (0.0, 4.0, 0.0), (0.0, 0.0, 4.0), (4.0, 4.0, 0.0), (0.0, 4.0, 4.0), (4.0, 0.0, 4.0),
           (4.0, 1.6, 0.0), (1.6, 0.0, 4.0)]
HUES = [0.0, 120.0, 240.0, 60.0, 180.0, 300.0, 24.0, 264.0]          # the hue each colour shows on screen (degrees)
HUE_TOL = 10.0
SAT_MIN = 0.55
VAL_MIN = 0.25

MATERIAL = """{
stageprogram	"snapmapplus/particles/uberparticles"
particleuberparms1	{ 0, 0, 0, 0 }
particleuberparms2	{ 1, 1, 1, 0 }
particleuberparms3	{ 0, 0, 0, 1 }
emissive	{ 1, 0, 0.001, 1 }
smokebrightness	{ 0, 0, 0, 0 }
transmap _white
}
"""

AUTHOR_MATERIAL = "{\ntype particle\ntransmap _white\nsoftdistance 0.001\n}\n"
GPU_MATERIAL = '{\nstageprogram "gpuparticle/add"\ntexturemap _white\n}\n'


def _replace_block(text: str, start: int, key: str, body: str, indent: str) -> str:
    """Replace (or add) `key = { ... }` directly inside the block opened at `start` (the index of its `{`)."""
    depth, i, end = 0, start, None
    child = None
    while i < len(text):
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                end = i
                break
        elif depth == 1 and text.startswith(key, i) and re.match(r"%s\s*=\s*\{" % re.escape(key), text[i:]):
            child = i
        i += 1
    if child is not None:
        j = text.index("{", child)
        d, k = 0, j
        while True:
            if text[k] == "{":
                d += 1
            elif text[k] == "}":
                d -= 1
                if d == 0:
                    break
            k += 1
        return text[:child] + key + " = " + body + text[k + 1:]
    return text[:end] + indent + key + " = " + body + "\n" + text[end:]


def stage_blocks(text: str) -> list[tuple[int, int]]:
    """(index, offset of the `{`) of every stage of a 2016 particle decl's edit.stages."""
    m = re.search(r"stages\s*=\s*\{", text)
    if not m:
        return []
    out, depth, i = [], 0, m.end() - 1
    while i < len(text):
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                break
        elif depth == 1:
            mm = re.match(r"item\[(\d+)\]\s*=\s*\{", text[i:])
            if mm:
                out.append((int(mm.group(1)), i + mm.end() - 1))
        i += 1
    return out


def _close(text: str, brace: int) -> int:
    """The index of the `}` that closes the block opened at `brace`."""
    d = 0
    for k in range(brace, len(text)):
        if text[k] == "{":
            d += 1
        elif text[k] == "}":
            d -= 1
            if d == 0:
                return k
    return len(text)


def census_stage(text: str, brace: int, material: str, colour: tuple, alpha: float = 1.0) -> str:
    """One stage with the census material and a constant colour (its fades kept); alpha 0 hides it (2016 drops a
    particle under r_particlesMinAlpha)."""
    from mounts.sdk.core.decl.decltext import parse, quote, write
    end = _close(text, brace) + 1
    prefix, body, tail = text[:brace], text[brace:end], text[end:]
    parsed = parse(body)
    if parsed.scalar("gpuStage") == "true":
        parsed.ensure("systemPropertiesGPU").set("material", quote(material))
        ca = parsed.ensure("colorGPU")
        peak = max(colour) or 1.0
        for key in ("initial", "final"):
            ca.set(key + "Overbright", "1")
            rgba = ca.ensure(key + "Color")
            for axis, value in zip("xyzw", [c / peak for c in colour] + [alpha]):
                rgba.set(axis, "%g" % value)
        return prefix + write(parsed).rstrip() + tail
    text, brace = body, 0
    sp = re.compile(r"systemProperties\s*=\s*\{").search(text, brace)
    if sp:
        b = sp.end() - 1
        seg_end = _close(text, b)
        seg = text[b:seg_end]
        if re.search(r"\bmaterial\s*=", seg):
            seg = re.sub(r'material\s*=\s*"[^"]*";', 'material = "%s";' % material, seg, count=1)
        else:
            seg = seg.replace("{", '{\n\t\t\t\t\tmaterial = "%s";' % material, 1)
        text = text[:b] + seg + text[seg_end:]
    else:
        text = _replace_block(text, brace, "systemProperties", '{ material = "%s"; }' % material, "\t")
    ca = re.compile(r"colorAttributes\s*=\s*\{").search(text, brace)
    r, g, b_ = colour
    base = "{ %s }" % " ".join("baseColor[%d] = { val0 = %g; val1 = %g; }" % (i, v, v)
                               for i, v in enumerate((r, g, b_, alpha)))
    fade = "{ x = %g; y = %g; z = %g; }" % (r, g, b_)
    nxt = [o for _, o in stage_blocks(text) if o > brace]
    if ca and (not nxt or ca.start() < nxt[0]):
        at = ca.end() - 1
        text = _replace_block(text, at, "baseColor", base, "\t\t\t\t\t")
        at = re.compile(r"colorAttributes\s*=\s*\{").search(text, brace).end() - 1
        text = _replace_block(text, at, "fadeColor", fade, "\t\t\t\t\t")
    else:
        text = _replace_block(text, brace, "colorAttributes", "{ baseColor = %s fadeColor = %s }" % (base, fade),
                              "\t\t\t\t")
    # no brightness term (1 + 200 genericParm[0]): a stage drawn tens of times over white blooms its hue across the
    # frame, and the measure would read the glow as the stage
    gp = re.compile(r"genericParm\[0\]\s*=\s*\{").search(text, brace)
    nxt = [o for _, o in stage_blocks(text) if o > brace]
    if gp and (not nxt or gp.start() < nxt[0]):
        text = text[:gp.start()] + "genericParm[0] = { val0 = 0; val1 = 0; }" + text[_close(text, gp.end() - 1) + 1:]
    return prefix + text + tail


PASS_SIZE = 3      # stages a pass colours: red, green and blue only, which no overlap of two of them can make


def variant(mod: Path, out: Path, particles: list[str], salt: str, census_pass: int | None = None) -> dict:
    """The census copy of an emitted mod: returns {particle: {stage: colour index}}. With ``census_pass`` P only the
    stages P x 3 .. P x 3 + 2 of each particle draw, in red, green and blue, and the rest are hidden: where stages
    overlap, two of the eight hues blend into a third (red over green reads yellow), so a full census needs
    ceil(drawn stages / 3) passes for a clean place and size of every stage (lights and split copies are not counted:
a copy draws with its stage)."""
    shutil.copytree(mod, out)
    # the mod's layout decides the spelling: the author's folders and names (materials/census/sK) or, for a folder
    # still in the engine's layout, assets/ at the engine's paths and mods/<salt>/census/sK
    from mounts.sdk.doom2016.modfolder.authoring import author_path, is_engine_folder
    engine = is_engine_folder(out)

    def place(request: str) -> Path:
        return out / "assets" / request if engine else out / author_path(salt, request)

    def mat_name(k: int, gpu=False) -> str:
        tip = "gpu" if gpu else "s%d" % k
        return ("mods/%s/census/" % salt if engine else "materials/census/") + tip

    mat_dir = place(f"generated/decls/material/mods/{salt}/census/s0.decl").parent
    mat_dir.mkdir(parents=True, exist_ok=True)
    for k in range(len(PALETTE)):
        (mat_dir / ("s%d.decl" % k)).write_text(MATERIAL if engine else AUTHOR_MATERIAL, encoding="utf-8")
    done = {}
    for name in particles:
        p = place(f"generated/decls/particle/mods/{salt}/{name}.decl")
        text = p.read_text(encoding="utf-8")
        stages = stage_blocks(text)
        colours = {}
        # the drawn stages in order (lights and split copies left out): a pass colours three of them
        drawn = [i for i, b in stages if not re.search(r"isLight\s*=\s*true", text[b:_close(text, b)])
                 and not re.search(r'stageName\s*=\s*"[^"]*~\d+"', text[b:_close(text, b)])]
        for idx, _ in sorted(stages, reverse=True):
            brace = dict(stage_blocks(text))[idx]
            gpu = bool(re.search(r"\bgpuStage\s*=\s*true\b", text[brace:_close(text, brace)]))
            if gpu and not (mat_dir / "gpu.decl").exists():
                (mat_dir / "gpu.decl").write_text(GPU_MATERIAL, encoding="utf-8")
            if re.search(r"isLight\s*=\s*true", text[brace:_close(text, brace)]):
                # a light stage draws no particle; its light would tint the room in the census hues: put out
                text = _replace_block(text, brace, "colorAttributes", "{ brightness = { val0 = 0; val1 = 0; } }",
                                      "				")
                continue
            nm = re.search(r'stageName\s*=\s*"([^"]*)"', text[brace:_close(text, brace)])
            src = split_of(nm.group(1)) if nm else None     # a copy of a split stage takes its stage's colour
            stage = idx if src is None else src
            if census_pass is not None:
                pos = drawn.index(stage) if stage in drawn else -1
                if pos // PASS_SIZE != census_pass:
                    text = census_stage(text, brace, mat_name(0, gpu), (0.0, 0.0, 0.0), alpha=0.0)
                    continue
                k = pos % PASS_SIZE
            else:
                k = stage % len(PALETTE)
            text = census_stage(text, brace, mat_name(k, gpu), PALETTE[k])
            colours[idx] = k
        p.write_text(text, encoding="utf-8")
        done[name] = dict(sorted(colours.items()))
    return done


def _hsv(r, g, b):
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if mx <= 0:
        return 0.0, 0.0, 0.0
    if d == 0:
        h = 0.0
    elif mx == r:
        h = (60 * ((g - b) / d)) % 360
    elif mx == g:
        h = 60 * ((b - r) / d) + 120
    else:
        h = 60 * ((r - g) / d) + 240
    return h, d / mx, mx


BG_DIFF = 30          # a pixel counts only where it differs from the frame before the effect by more (0..255)


def classify(img, bg=None) -> dict:
    """Per palette index: pixels, bounding box (x0, y0, x1, y1) and centroid of a frame (a numpy RGB array 0..255).
    With `bg` (the same view before the effect), only pixels that changed count: the room's own hues are not stages."""
    import numpy as np
    a = img.astype(np.float32) / 255.0
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx, mn = np.max(a, axis=2), np.min(a, axis=2)
    d = mx - mn
    sat = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        h = np.where(mx == r, (60 * (g - b) / d) % 360, np.where(mx == g, 60 * (b - r) / d + 120, 60 * (r - g) / d + 240))
    ok = (sat >= SAT_MIN) & (mx >= VAL_MIN) & (d > 0)
    if bg is not None:
        ok &= np.abs(img.astype(np.int16) - bg.astype(np.int16)).max(axis=2) > BG_DIFF
    out = {}
    for k, hue in enumerate(HUES):
        dh = np.abs(((h - hue + 180) % 360) - 180)
        m = ok & (dh <= HUE_TOL)
        n = int(m.sum())
        if n == 0:
            continue
        ys, xs = np.nonzero(m)
        out[k] = {"pixels": n, "box": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())],
                  "centroid": [float(xs.mean()), float(ys.mean())]}
    return out


def measure(found: dict, width: int, height: int, hfov_deg: float, depth: float, emitter_px: tuple) -> dict:
    """World units at the emitter's depth: each stage's extent (width, height) and its centroid's offset from the
    emitter (right, up), by the pinhole camera of horizontal field of view hfov_deg."""
    f = (width / 2.0) / math.tan(math.radians(hfov_deg) / 2.0)
    s = depth / f
    out = {}
    for k, v in found.items():
        x0, y0, x1, y1 = v["box"]
        cx, cy = v["centroid"]
        out[k] = {"pixels": v["pixels"], "width": round((x1 - x0 + 1) * s, 1), "height": round((y1 - y0 + 1) * s, 1),
                  "right": round((cx - emitter_px[0]) * s, 1), "up": round((emitter_px[1] - cy) * s, 1)}
    return out


def project(eye: tuple, yaw_deg: float, hfov_deg: float, width: int, height: int, point: tuple) -> tuple[float, float, float]:
    """The pixel (x, y) and the view depth of a world point for a level camera at `eye` facing yaw_deg (DOOM's axes:
    x forward at yaw 0, y left, z up; square pixels)."""
    yaw = math.radians(yaw_deg)
    fwd = (math.cos(yaw), math.sin(yaw), 0.0)
    right = (math.sin(yaw), -math.cos(yaw), 0.0)
    d = [p - e for p, e in zip(point, eye)]
    depth = sum(a * b for a, b in zip(d, fwd))
    f = (width / 2.0) / math.tan(math.radians(hfov_deg) / 2.0)
    x = width / 2.0 + f * sum(a * b for a, b in zip(d, right)) / depth
    y = height / 2.0 - f * d[2] / depth
    return x, y, depth


HUD = ((0.0, 0.84, 0.16, 1.0), (0.72, 0.82, 1.0, 1.0))   # the player's health and ammo panels (x0, y0, x1, y1)


def measure_frames(frames, eye: tuple, yaw_deg: float, hfov_deg: float, emitter: tuple, bg=None,
                   only: set | None = None) -> dict:
    """Over census frames (an iterable of numpy RGB arrays of one particle's window), per palette index: the frames it
    showed in, its largest width and height in units at the emitter's depth, and the centroid offset (right, up) of
    the frame where it covered most pixels. Run with the game's screen-space reflections off (r_SSR 0): a glossy
    floor or wall mirrors a stage's colour where the stage is not. The HUD's panels are left out (their bars change
    colour). ``only`` limits the palette indices read, frame by frame: an iterable of (frame, indices) pairs then."""
    out: dict = {}
    for item in frames:
        img, keep = item if only is True else (item, None)
        h, w = img.shape[:2]
        img = img.copy()
        for x0, y0, x1, y1 in HUD:
            img[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)] = 0
        ex, ey, depth = project(eye, yaw_deg, hfov_deg, w, h, emitter)
        for k, m in measure(classify(img, bg), w, h, hfov_deg, depth, (ex, ey)).items():
            if keep is not None and k not in keep:
                continue
            o = out.setdefault(k, {"frames": 0, "width": 0.0, "height": 0.0, "pixels": 0, "right": 0.0, "up": 0.0})
            o["frames"] += 1
            o["width"] = max(o["width"], m["width"])
            o["height"] = max(o["height"], m["height"])
            if m["pixels"] > o["pixels"]:
                o.update(pixels=m["pixels"], right=m["right"], up=m["up"])
    return out


def windows(events: list[dict]) -> dict:
    """Per particle decl of the recording, the game ms span over which any of its stages drew (fx.stages)."""
    out: dict = {}
    for e in events:
        if e.get("kind") == "fx.stages" and e.get("prt") and any((s[1] or 0) > 0 for s in e.get("stages") or []):
            lo, hi = out.get(e["prt"], (e["t"], e["t"]))
            out[e["prt"]] = (min(lo, e["t"]), max(hi, e["t"]))
    return out


def timed_images(seq: Path):
    """Recording frames in game milliseconds, interpolated against the recorder clock."""
    import bisect
    import json
    ck = json.loads((seq / "clock.json").read_text(encoding="utf-8"))["clock"]
    wall = [c[0] for c in ck]
    if len(ck) < 2 or any(a >= b for a, b in zip(wall, wall[1:])):
        raise ValueError(f"{seq}: expected two or more ordered recorder clock samples")
    def wall_ms(f):
        return int(f.stem[1:])
    out = []
    for f in sorted(seq.glob("w*.jpg"), key=wall_ms):
        w = wall_ms(f)
        i = min(max(bisect.bisect_left(wall, w), 1), len(wall) - 1)
        (w0, g0), (w1, g1) = ck[i - 1:i + 1]
        out.append((g0 + (w - w0) * (g1 - g0) / (w1 - w0), f))
    return out


def measure_run(seq: Path, events: list[dict], eye: tuple, yaw: float, hfov: float, emitter: tuple,
                colours: dict | None = None) -> dict:
    """A census run (grabseq frames with their clock.json, and the inspector recording of the same Play): per particle,
    measure_frames over the frames inside its drawing window. Where two particles' windows overlap, a colour counts
    for a particle only if no other live particle draws a stage in it (``colours``: {particle as recorded or its
    Eternal name: {stage: colour index}}, the census mod's census.json); without ``colours`` such frames are left
    out."""
    from mounts.doom_eternal.eternal.audit.particles import eternal_name

    import numpy as np
    from PIL import Image
    spans = windows(events)
    files = timed_images(seq)
    first = min((lo for lo, _ in spans.values()), default=0)
    before = [f for t, f in files if t < first - 100]
    bg = np.asarray(Image.open(before[-1]).convert("RGB")) if before else None
    used = {p: set((colours or {}).get(eternal_name(p), (colours or {}).get(p, {})).values()) for p in spans}
    own: dict = {p: [] for p in spans}
    for t, f in files:
        live = [p for p, (lo, hi) in spans.items() if lo <= t <= hi + 100]
        for p in live:
            others = set().union(*[used[q] for q in live if q != p]) if len(live) > 1 else set()
            if len(live) > 1 and colours is None:
                continue
            own[p].append((f, used[p] - others if colours is not None else None))
    out = {}
    for p, fs in own.items():
        frames = ((np.asarray(Image.open(f).convert("RGB")), keep) for f, keep in fs)
        out[p] = {str(k): v for k, v in measure_frames(frames, eye, yaw, hfov, emitter, bg, only=True).items()}
        out[p]["_frames"] = len(fs)
    return out


def measure_main(argv=None) -> int:
    """python -m doomforge.eternal.audit census-measure <seq dir> <events.json> <out.json> --eye x,y,z --yaw Y
    --fov F --emitter x,y,z [--scale particle=size ...] [--stages <census.json>]: the placement file of the particles
    comparator, by Eternal particle name and stage index (colour index -> stage by the census mod's census.json)."""
    from mounts.sdk.core.paths import output_arg

    import argparse
    import json
    from mounts.doom_eternal.eternal.audit.particles import eternal_name
    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit census-measure")
    ap.add_argument("seq", type=Path)
    ap.add_argument("events", type=Path)
    ap.add_argument("out", type=output_arg)
    ap.add_argument("--eye", required=True)
    ap.add_argument("--yaw", type=float, required=True)
    ap.add_argument("--fov", type=float, default=90.0)
    ap.add_argument("--emitter", required=True)
    ap.add_argument("--scale", action="append", default=[])
    ap.add_argument("--stages", type=Path, default=None)
    a = ap.parse_args(argv)
    vec = lambda s: tuple(float(v) for v in s.split(","))  # noqa: E731
    stages = json.loads(a.stages.read_text(encoding="utf-8"))["stages"] if a.stages else {}
    raw = measure_run(a.seq, json.loads(a.events.read_text(encoding="utf-8")), vec(a.eye), a.yaw, a.fov,
                      vec(a.emitter), stages or None)
    out: dict = {"_scale": dict((kv.split("=", 1)[0], float(kv.split("=", 1)[1])) for kv in a.scale)}
    for p, rec in raw.items():
        name = eternal_name(p)
        colour_of = stages.get(name)               # {stage: colour index}
        row = {"_frames": rec.pop("_frames")}
        for k, v in rec.items():
            idxs = [s for s, c in colour_of.items() if str(c) == k] if colour_of else [k]
            for s in idxs:
                row[str(s)] = v
        out[name] = row
    a.out.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1)[:3000])
    return 0


def main(argv=None) -> int:
    from mounts.sdk.core import cachefs
    from mounts.sdk.core.paths import io_path, output_arg, resolved_path

    import argparse
    import json
    ap = argparse.ArgumentParser(prog="python -m doomforge.eternal.audit census-mod")
    ap.add_argument("mod", type=Path)
    ap.add_argument("out", type=output_arg)
    ap.add_argument("particles", nargs="+")
    ap.add_argument("--pass", dest="census_pass", type=int, default=None,
                    help="colour only stages 3P..3P+2 (red, green, blue), hide the rest")
    a = ap.parse_args(argv)
    mod = resolved_path(a.mod)
    if mod.is_relative_to(a.out) or a.out.is_relative_to(mod):
        ap.error("Use separate folders for the source mod and census copy.")
    salt = json.loads((a.mod / "mod.json").read_text(encoding="utf-8"))["snapmap-plus"]["salt"]
    with cachefs.build_directory(a.out, "census.json") as work:
        done = variant(io_path(mod), work, a.particles, salt, a.census_pass)
        (work / "census.json").write_text(json.dumps({"palette": PALETTE, "hues": HUES, "stages": done}, indent=1),
                                          encoding="utf-8")
    print(json.dumps(done))
    return 0
