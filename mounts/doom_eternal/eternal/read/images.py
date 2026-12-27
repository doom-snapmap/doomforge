"""Decode a demon's DOOM Eternal material images to RGBA PNG files (inputs for doomforge/eternal/rules/board/bake.py).

Reads the BIM stubs from $ETERNAL_INSTALL/base/gameresources.resources and the top mip from the
stream databases through Doomforge's codec (doomforge/eternal/rules/texture.py), then decodes the BCn
blocks with Pillow's BCn decoder. Game bytes: write only to a gitignored or scratch folder.

usage: python -m doomforge.eternal.read.images --prefix models/monsters/<demon>/<demon>_ --out <dir>
                                        [--parts gun,head,...]
A prefix ending in "/" takes the folder's file names as part names (models/monsters/gorekit/ ->
part gorekit). decode_sources() runs a layout's "sources" list (the one-shape emitter); a source
may instead name images one by one, {"images": {"eyes_albedo": "<the resource's full name>"}}, for an
image whose name carries no kind (an eye material's maps, a blood image in another folder).
Writes <out>/<part>_<kind>.png and <out>/images.json (source names, formats, sizes). Kinds: the
four maps, emissive (bloommask), sss (sssmask), mask (layer blendmask), and the material Parms images
blood (woundcapblood), glow (woundglow), heat and heatmask. A name's ``mtlkind`` option decides its
kind (rocket_local is a normal, rocket_pm a smoothness); names without one go by suffix.
"""
import argparse
import json
import os
import re
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mounts.sdk.core.cachefs import atomic_save   # noqa: E402
from mounts.doom_eternal.eternal.rules import texture as T   # noqa: E402
from mounts.doom_eternal.eternal.read import eternal_md6 as E       # noqa: E402

# Eternal textureFormat -> (Pillow mode, BCn index).  The ``$bc*`` option a name carries agrees:
# 33 bc1srgb, 34 bc3srgb, 35 bc7srgb (<demon>_cs_blood.tga$bc7srgb is 35, <demon>_meat_gibs_blood.tga$bc3srgb
# is 34), 23 and 41 BC7, 10 BC1, 11 BC3, 24 BC4, 25 BC5.
BCN = {33: ("RGBA", 1), 10: ("RGBA", 1), 34: ("RGBA", 3), 11: ("RGBA", 3), 35: ("RGBA", 7),
       24: ("L", 4), 25: ("RGB", 5), 23: ("RGBA", 7), 41: ("RGBA", 7), 54: ("RGBA", 1)}
# a name's mtlkind option -> the kind written (the material2 RenderLayers slot it serves)
MTLKIND = {"albedo": "albedo", "normal": "normal", "specular": "specular", "smoothness": "smoothness",
           "bloommask": "emissive", "sssmask": "sss", "blendmask": "mask"}
# file-name suffixes per kind (the Eternal spellings: <demon>_gun_n, rocket_local, rocket_pm, ...)
SUFFIXES = {"normal": ("_n", "_local"), "specular": ("_s",), "smoothness": ("_g", "_pm"), "emissive": ("_e",),
            "sss": ("_sss",), "mask": ("_mask",), "albedo": ("",),
            # Parms images (no mtlkind): wound-cap blood, wound glow, heat
            "blood": ("_blood",), "glow": ("_glow",), "heat": ("_heat",), "heatmask": ("_heat_mask",)}
NO_MTLKIND = ("heatmask", "blood", "glow", "heat", "sss")   # longest suffix first
KINDS = {k: v[0] for k, v in SUFFIXES.items()}


def decode_mip(name, fmt, w, h, payload):
    """Decode one material image for both ordinary and layered surfaces.

    Format 54 is FMT_BC1_ZERO_ALPHA. Read on the layer masks and on a
    constant subsurface mask. The fourth channel is independent of RGB.
    """
    if fmt == 3:
        return Image.frombytes("RGBA", (w, h), bytes(payload)[:w * h * 4])
    if fmt not in BCN:
        raise ValueError("%s: textureFormat %d has no decoder" % (name, fmt))
    mode, n = BCN[fmt]
    img = Image.frombytes(mode, (w, h), bytes(payload), "bcn", n).convert("RGBA")
    if fmt == 54:
        img.putalpha(0)
    return img


def decode_top(name, eternal, resources):
    stub, header, chain = T._texture_source(name, eternal, resources)
    fmt = header["textureFormat"]
    w, h, payload = chain[0]
    return decode_mip(name, fmt, w, h, payload), fmt, w, h


def classify(name, prefix):
    """-> (part, kind) of an image name under ``prefix``, or (None, None)."""
    base = name.split("$")[0].rsplit("/", 1)[-1][len(prefix.rsplit("/", 1)[-1]):]
    if base.endswith(".tga"):
        base = base[:-4]
    m = re.search(r"\$mtlkind=([a-z]+)", name)
    if m:
        kind = MTLKIND.get(m.group(1))
        if kind is None:
            return None, None
        for suf in SUFFIXES[kind]:
            if suf and base.endswith(suf):
                return base[:-len(suf)], kind
        return (base, kind) if kind == "albedo" else (None, None)
    for kind in NO_MTLKIND:
        suf = SUFFIXES[kind][0]
        if base.endswith(suf):
            return base[:-len(suf)], kind
    return None, None


_OTHER = {}


def _other_archives(eternal, resources):
    """(image name, archive path) of every image in the install's archives other than ``resources``, indexed once
    a process (about 30 s the first time)."""
    if eternal not in _OTHER:
        import glob

        rows = []
        base = os.path.dirname(resources)
        for path in sorted(glob.glob(os.path.join(base, "**", "*.resources"), recursive=True)):
            if os.path.normcase(path) == os.path.normcase(resources):
                continue
            try:
                index = E.parse_resources_index(path)
            except Exception:       # noqa: BLE001 - a placeholder archive
                continue
            rows += [(n, path) for n, t, _ in index if t == "image"]
        _OTHER[eternal] = rows
    return _OTHER[eternal]


def decode_parts(prefix, out, parts=(), log=print, required=("albedo", "normal", "specular", "smoothness")):
    """Decode every image under ``prefix`` (optionally only ``parts``) to
    <out>/<part>_<kind>.png; -> {"<part>_<kind>": {source, format, width, height}}.
    A kind outside ``required`` that has no decoder is listed under "skipped"."""
    eternal = E.read_paths()["$ETERNAL_INSTALL"]
    resources = os.path.join(eternal, "base", "gameresources.resources")
    names = [n for n, t, _ in E.parse_resources_index(resources) if t == "image" and n.startswith(prefix)]
    # one image may ship in two encodings (gorekit_heat $bc1srgb and $bc7): the BC7 one is decoded last
    names.sort(key=lambda n: ("bc7" in n, n))
    want = [p for p in parts if p]
    # an image may ship only in a patch or level archive (one demon's right-arm emissive is in
    # gameresources_patch1 alone: R-DFA F6): every other archive is asked for the (part, kind) images that
    # gameresources does not hold. gameresources keeps precedence, so nothing it gives changes.
    held = {classify(n, prefix) for n in names}
    where = {n: resources for n in names}
    for n, path in _other_archives(eternal, resources):
        if n.startswith(prefix) and n not in where:
            pk = classify(n, prefix)
            if pk[1] is not None and pk not in held and (not want or pk[0] in want):
                where[n] = path
                names.append(n)
    os.makedirs(out, exist_ok=True)
    report = {}
    for n in names:
        part, kind = classify(n, prefix)
        if kind is None or (want and part not in want):
            continue
        try:
            img, fmt, w, h = decode_top(n, eternal, where[n])
        except ValueError as exc:
            if kind in required:
                raise
            report.setdefault("skipped", {})["%s_%s" % (part, kind)] = str(exc)
            continue
        path = os.path.join(out, "%s_%s.png" % (part, kind))
        atomic_save(path, lambda tmp, img=img: img.save(tmp, format="PNG"))
        report["%s_%s" % (part, kind)] = {"source": n, "format": fmt, "width": w, "height": h}
        log("%-28s %4dx%-4d fmt %d" % ("%s_%s" % (part, kind), w, h, fmt))
    return report


OPTION_BCN = {"bc1": 10, "bc1srgb": 33, "bc3": 11, "bc3srgb": 34,
              "bc4": 24, "bc5": 25, "bc7": 23, "bc7srgb": 35, "bc1zeroalpha": 54}


def inventory_top(asset, read):
    """The top mip of an extracted inventory image (its row: ``name`` with the ``$bc*`` option, ``mips`` with the
    stored blocks) as a Pillow RGBA image; ``read`` reads an object reference.  None when the name carries no BCn
    option this decodes or the top mip is not extracted."""
    option = next((o for o in asset["name"].lower().split("$")[1:] if o in OPTION_BCN), None)
    top = next((m for m in asset.get("mips", []) if m.get("level") == 0 and m.get("status") == "extracted"), None)
    if option is None or top is None:
        return None
    return decode_mip(asset["name"], OPTION_BCN[option], top["w"], top["h"], read(top["decoded"]))


def decode_named(images, out, log=print):
    """{"<file stem>": "<resource name>"} -> <out>/<stem>.png each; the report rows decode_parts gives."""
    eternal = E.read_paths()["$ETERNAL_INSTALL"]
    resources = os.path.join(eternal, "base", "gameresources.resources")
    os.makedirs(out, exist_ok=True)
    report = {}
    held = {n for n, t, _ in E.parse_resources_index(resources) if t == "image"}
    for stem, name in sorted(images.items()):
        if name.startswith("builtin:"):
            from mounts.sdk.doom2016.vt.program import BUILTIN

            rgba = tuple(round(x * 255) for x in BUILTIN[name.removeprefix("builtin:")])
            img = Image.new("RGBA", (1, 1), rgba)
            atomic_save(os.path.join(out, stem + ".png"), lambda tmp, img=img: img.save(tmp, format="PNG"))
            report[stem] = {"source": name, "width": 1, "height": 1}
            continue
        where = resources
        if name not in held:
            # an image only a patch or level archive holds, as decode_parts takes it (R-DFA F6)
            where = next((path for n, path in _other_archives(eternal, resources) if n == name), resources)
        img, fmt, w, h = decode_top(name, eternal, where)
        # the decoded images are a cache other emits read at once (cache/<demon>/vt-images): written whole (R-RF1)
        atomic_save(os.path.join(out, stem + ".png"), lambda tmp, img=img: img.save(tmp, format="PNG"))
        report[stem] = {"source": name, "format": fmt, "width": w, "height": h}
        log("%-28s %4dx%-4d fmt %d" % (stem, w, h, fmt))
    return report


def decode_sources(sources, out, log=print):
    """A layout's ``sources`` list ({prefix, parts}) -> one images folder and its
    images.json."""
    report = {}
    for s in sources:
        if "images" in s:
            report.update(decode_named(s["images"], out, log=log))
            continue
        parts = s.get("parts", "")
        parts = parts.split(",") if isinstance(parts, str) else list(parts)
        got = decode_parts(s["prefix"], out, parts, log=log)
        report.setdefault("skipped", {}).update(got.pop("skipped", {}))
        report.update(got)
    with open(os.path.join(out, "images.json"), "w") as f:
        json.dump(report, f, indent=1, sort_keys=True)
    return report


def main(argv=None):
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--out", type=output_arg, required=True)
    ap.add_argument("--parts", default="")
    a = ap.parse_args(argv)
    decode_sources([{"prefix": a.prefix, "parts": a.parts}], a.out)


if __name__ == "__main__":
    main()
