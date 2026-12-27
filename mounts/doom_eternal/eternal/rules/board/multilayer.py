"""DOOM Eternal's multilayer character materials and the ember, for the port's lit demon programs.

Since R-G10 a multilayer material is drawn at draw time by Snapmap+'s multilayer render programs (the section "the
draw-time program" at the end: plan_layout gives the material a ``program``, program_parms writes its keys); the
evaluator below (Blend) is the rule's reference, the ember-only bake (an isember material that is not multilayer) and
the program's emissive scale. The rest of this docstring is the rule as R-G8 read it, and its former board bake.

A DOOM Eternal material whose resolved ``Flags`` carry ``MATERIAL_IS_MULTILAYER`` (``template/boss_character`` and
every material inheriting it: nearly every demon's ``*_wounds``, ``*_gore`` and ``*_head``) draws its own render
layer (layer 0) blended with up to four tiled material layers (``BaseBlendLayer`` .. ``FourthBlendLayer``) by the
channels R, G, B, A of its ``layerblendmask``. DOOM 2016 has no program that blends tiled layers by a mask, and the
blend is a pure function of the surface uv (no view, light or instance input), so the converter evaluates Eternal's
formula for every texel and the board carries the result on the stock programs (``skinvmtr`` / ``skinvmtrwounds``).

Eternal's rule, read from ``characteropaque`` (fragment module, build 25216728; report R-G8 section 1):

* every layer L (0 = the material's own render layer, 1..4 the blend layers) is sampled at
  ``uv * (surfacetilingx, surfacetilingy) + time * (surfacescrollx, surfacescrolly)`` of that layer, a blend layer's
  uv first multiplied by ``layerstilingfactor[i]``; its struct is
  albedo = A * albedoScale + albedoBias, specular = S * specularScale + specularBias (renderparms 1 and 0, written
  by no decl), cover C, smoothness G, normal xy N, emissive = bloommask * surfaceemissivecolor *
  surfaceemissivescale (instanceemissivescale when that is above 0), height H;
* layer 0's normal is set aside and its struct normal reset to the flat (0.5, 0.5);
* with the material's multilayer bit set (and the view parm ``skipvertexpainting`` below 2, 0 by default):
  ``M = min(layerblendmask(uv) * multiblendlayerscale, 1)``, ``hb = (H0 - 0.498039) * blendheightmapscale``; for
  i = 0..3 with ``m = M[i] != 0``: ``hi = (H(uv * layerstilingfactor[i]) - 0.498039) * multiblendheightmapscale[i]``,
  ``t0 = clamp(((hi + m) - (hb + 1 - m)) / multiblendsoftness[i], -1, 1) / 2 + 0.5``,
  ``f = saturate((|0.5 - m| - 0.4) / 0.1)``, ``t = mix(t0, m, f)`` when ``m < 0.1 and t0 > m`` or
  ``m > 0.9 and t0 < m``, else ``t0``; then the running struct moves toward layer i + 1: albedo by
  ``t * multiblendalbedoscale[i]``, specular rgb and cover by ``t * multiblendspecularscale[i]``, smoothness by
  ``t * multiblendsmoothnessscale[i]``, normal by ``t * multiblendnormalscale[i]``, emissive by
  ``t * multiblendemissivescale[i]``, height by ``t``;
* the blended normal d is combined with layer 0's normal n0 by reoriented normal mapping: ``t = n0 + (0, 0, 1)``,
  ``u = (-d.x, -d.y, d.z)``, ``n = normalize(t * dot(t, u) - u * t.z)``; a normal is decoded
  ``xy = v * 255 / 128 - 1``, ``z = sqrt(saturate(1 - x^2 - y^2))``.

Textures are sampled the way the GPU would at the board's density: bilinear with wrap, from the image's own mip
chain at ``lod = log2(image texels per board texel)`` (trilinear between mips), sRGB images (BC1/3/7 sRGB)
linearised before any arithmetic. Every board level is evaluated at its own density (level L at lod + L), so the
mips are Eternal's look at that distance, not a box filter of the blend.

The board's planes take the result as they take a plain material's images (doomforge/eternal/rules/board/bake.py): albedo and specular
re-encoded sRGB (the board writes the luma of the specular bytes), the normal at 128 = 0, smoothness as is, the
emissive as sRGB of ``emissive / surfaceemissivescale`` (its colour folded in: the material's ``bloomcolor`` comes
from it). The subsurface mask is layer 0's (the blend does not touch it).

Density (``ask``): the texels per side at which every texture the blend reads is resolved at its own level 0, i.e.
the largest of the layer-0 images, the mask, and for each blend layer whose mask channel is not empty
``image width x layerstilingfactor x the layer's surfacetiling`` over the maps that layer changes (a map whose
scale is 0 changes nothing). The real limit is the virtual-texture square: a material's rectangle lies inside one
square of 61,440 texels per side (product docs/vt-baker.md, Geometry). Anything below the ask is a size decision,
not a rule: the layout names it per material (``multilayer: {"size": N}``) and the bake samples the layers from
their mips at that density.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys

import numpy as np
from mounts.sdk.doom2016.vt.program import (  # noqa: F401 - moved to the writer (DFC); re-exported for this module's users
    BUILTIN,
    DEFAULTS,
    PAGE,
    PROGRAM_PARMS,
    PROGRAM_SLOTS,
    PROGRAM_TEXTURES,
    ProgramRefused,
    SQUARE,
    _builtin,
    pack,
    program_parms,
    round_up,
)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

H_MID = 0.498039        # characteropaque's height midpoint (127 / 255)
EDGE = 0.1              # characteropaque's mask-edge band
LAYER_KEYS = ("BaseBlendLayer", "SecondaryBlendLayer", "ThirdBlendLayer", "FourthBlendLayer")
# material RenderLayers slot -> the resource name's mtlkind
MTLKIND = {"albedo": "albedo", "specular": "specular", "normal": "normal", "smoothness": "smoothness",
           "cover": "cover", "sssmask": "sssmask", "bloommaskmap": "bloommask", "heightmap": "heightmap",
           "layerblendmask": "blendmask"}
SRGB_FORMATS = (33, 34, 35)    # Eternal textureFormat bc1srgb, bc3srgb, bc7srgb
# a decl's texture format option -> the tag of the resource variant the engine cooks for it (resource names carry it
# between '$': burnt_tiling2.tga$bc3$streamed and $bc3srgb$streamed are two cooks of one image)
FORMAT_TAG = {"FMT_BC1": "bc1", "FMT_BC1_SRGB": "bc1srgb", "FMT_BC3": "bc3", "FMT_BC3_SRGB": "bc3srgb",
              "FMT_BC4": "bc4", "FMT_BC5": "bc5", "FMT_BC7": "bc7", "FMT_BC7_SRGB": "bc7srgb", "FMT_RGBA8": "rgba8",
              "FMT_BC1_ZERO_ALPHA": "bc1zeroalpha"}
VEC_PARMS = ("layerstilingfactor", "multiblendlayerscale", "multiblendheightmapscale", "multiblendsoftness",
             "multiblendalbedoscale", "multiblendnormalscale", "multiblendspecularscale",
             "multiblendsmoothnessscale", "multiblendemissivescale", "surfaceemissivecolor")
SCALAR_PARMS = ("blendheightmapscale", "surfaceemissivescale", "surfacetilingx", "surfacetilingy",
                "surfacescrollx", "surfacescrolly", "albedoscale", "albedobias", "specularscale", "specularbias")


# ------------------------------------------------------------------------------------------------ decls
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|//[^\n]*|[{}=;]|[^\s{}=;"]+')


def parse(text):
    """Eternal generated-decl text -> nested dict (key -> str or dict). Tolerates ``};`` and repeated keys (the
    last wins, as an edit does)."""
    toks = [t for t in _TOKEN.findall(text) if not t.startswith("//")]
    pos = 0

    def block():
        nonlocal pos
        out = {}
        while pos < len(toks):
            tok = toks[pos]
            if tok == "}":
                pos += 1
                return out
            if tok == ";":
                pos += 1
                continue
            key = tok
            pos += 1
            if pos < len(toks) and toks[pos] == "=":
                pos += 1
            if pos < len(toks) and toks[pos] == "{":
                pos += 1
                out[key] = block()
                continue
            vals = []
            while pos < len(toks) and toks[pos] not in (";", "}"):
                vals.append(toks[pos])
                pos += 1
            if pos < len(toks) and toks[pos] == ";":
                pos += 1
            out[key] = " ".join(vals).strip('"')
        return out

    while pos < len(toks) and toks[pos] != "{":
        pos += 1
    pos += 1
    return block()


def merge(base, edit):
    """An ``edit`` block over its parent: blocks merge key by key, a value replaces."""
    out = dict(base)
    for k, v in edit.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out


class Decls:
    """material2 / renderparm decls through a reader ``read(path) -> text`` (path ``material2/<name>.decl``)."""

    def __init__(self, read):
        self.read = read
        self._mat = {}
        self._rp = {}
        self._rp_srgb = {}

    @classmethod
    def eternal(cls):
        from mounts.doom_eternal.eternal.source import source
        return cls(source("doom-eternal").read_decl)

    @classmethod
    def from_inventory(cls, src):
        from mounts.doom_eternal.eternal.source import source

        def read(path):
            kind, name = path.removesuffix(".decl").split("/", 1)
            return src.text(kind, name) if src.has(kind, name) else source("doom-eternal").read_decl(path)

        return cls(read)

    def material(self, name):
        """The material's resolved ``edit`` block (inheritance applied, root first)."""
        name = name.lower().replace("\\", "/")
        if name.endswith(".decl"):
            name = name[:-5]
        if name not in self._mat:
            node = parse(self.read("material2/%s.decl" % name))
            parent = node.get("inherit")
            base = self.material(parent) if isinstance(parent, str) and parent else {}
            self._mat[name] = merge(base, node.get("edit", {}) if isinstance(node.get("edit"), dict) else {})
        return self._mat[name]

    def renderparm_srgb(self, name):
        """True when the renderparm decl carries ``srgb`` (or ``srgba``): a value a material writes for it is an
        sRGB number the game decodes to linear when it reads the material's parm block (Material.vec)."""
        name = name.lower()
        if name not in self._rp_srgb:
            try:
                words = self.read("renderparm/%s.decl" % name).replace("{", " ").replace("}", " ").lower().split()
            except Exception:       # noqa: BLE001 - a reader without the decl
                words = []
            self._rp_srgb[name] = "srgb" in words or "srgba" in words
        return self._rp_srgb[name]

    def renderparm(self, name):
        """-> the renderparm decl's default as floats (4 for a Vec, 1 for a Scalar), or None."""
        name = name.lower()
        if name not in self._rp:
            try:
                text = self.read("renderparm/%s.decl" % name)
            except Exception:
                self._rp[name] = None
                return None
            body = text.strip().strip("{}").strip()
            kind = body.split()[0].lower() if body else ""
            nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", body.split(None, 1)[1] if " " in body
                                                   else "")[:4]]
            if kind == "vec":
                nums = (nums * 4)[:4] if len(nums) == 1 else (nums + [0.0] * 4)[:4]
            self._rp[name] = nums or None
        return self._rp[name]


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


class Material:
    """One resolved Eternal material: its flags, layer-0 images, parms and blend layers."""

    def __init__(self, decls, name):
        self.decls = decls
        self.name = name
        self.edit = decls.material(name)
        self.parms = self.edit.get("Parms", {}) if isinstance(self.edit.get("Parms"), dict) else {}

    @property
    def flags(self):
        return set(str(self.edit.get("Flags", "")).split())

    @property
    def multilayer(self):
        return "MATERIAL_IS_MULTILAYER" in self.flags

    @property
    def isember(self):
        """characteropaque's surface bool ``isember`` (bit 2 of the BOOLS member): the ember branch of its wound block."""
        return self.scalar("isember") != 0

    def parm_image(self, parm):
        """A Parms image: (filePath, options.format) through inheritance, or (None, None)."""
        v = self.parms.get(parm)
        if not isinstance(v, dict) or not v.get("filePath"):
            return None, None
        opts = v.get("options") if isinstance(v.get("options"), dict) else {}
        return v["filePath"], opts.get("format")

    def images(self):
        """Layer 0's RenderLayers item[0] images: {slot: filePath}."""
        layers = self.edit.get("RenderLayers", {})
        item = layers.get("item[0]", {}) if isinstance(layers, dict) else {}
        parms = item.get("parms", {}) if isinstance(item, dict) else {}
        out = {}
        for slot, v in parms.items():
            if isinstance(v, dict) and v.get("filePath"):
                out[slot.lower()] = v["filePath"]
        return out

    def vec(self, parm):
        """The parm's four floats as the game holds them. A parm declared ``srgb`` (surfaceemissivecolor,
        instanceemissivecolor, bloodcolor, ssscattering: 49 of DOOM Eternal's 2,194 renderparm decls) is written in
        decls as the sRGB number an artist picked: DOOM Eternal's parm-block reader (25216728 FUN_141c50a40) decodes
        each of R, G, B that the material writes with the exact sRGB curve, clamped to 0..1, and never W; a
        component the material leaves out keeps the decl's default as written, and a bare scalar is copied
        undecoded (read in code, R-PK1; the renderparm parser FUN_141c063b0 gives ``srgb`` the mask R, G, B)."""
        v = self.parms.get(parm)
        base = self.decls.renderparm(parm) or [0.0, 0.0, 0.0, 0.0]
        base = (list(base) * 4)[:4] if len(base) == 1 else (list(base) + [0.0] * 4)[:4]
        if isinstance(v, dict):
            out = np.array([_num(v.get(c), base[i]) for i, c in enumerate("xyzw")], np.float64)
            if self.decls.renderparm_srgb(parm):
                for i, c in enumerate("xyz"):
                    if v.get(c) is not None:
                        out[i] = float(srgb_to_linear(np.clip(out[i], 0.0, 1.0)))
            return out
        if v is not None:
            return np.full(4, _num(v, base[0]), np.float64)
        return np.array(base, np.float64)

    def scalar(self, parm):
        v = self.parms.get(parm)
        if v is not None and not isinstance(v, dict):
            return _num(v)
        base = self.decls.renderparm(parm)
        return float(base[0]) if base else 0.0

    def mask(self):
        v = self.parms.get("layerblendmask")
        return v.get("filePath") if isinstance(v, dict) else None

    def blend_layers(self):
        return [self.edit.get(k) or None for k in LAYER_KEYS]


# ------------------------------------------------------------------------------------------------ images
class Images:
    """Eternal image resources by (filePath, slot): every mip decoded to float16 (h, w, 4) in [0, 1], sRGB
    linearised. With ``cache`` (a folder) each decoded chain is kept there as .npy files and read back memory-mapped,
    so bake workers share one copy; ``budget`` bounds the bytes of in-memory chains (least recently used dropped)."""

    def __init__(self, eternal=None, resources=None, cache=None, budget=2 << 30):
        from mounts.doom_eternal.eternal.read import eternal_md6 as E
        self.E = E
        self.eternal = eternal or E.read_paths()["$ETERNAL_INSTALL"]
        self.resources = resources or os.path.join(self.eternal, "base", "gameresources.resources")
        self.cache = cache
        if cache:
            os.makedirs(cache, exist_ok=True)
        self._entries = None
        self._by_base = None
        self._mips = {}
        self._meta = {}
        self.budget = budget

    @property
    def entries(self):
        if self._entries is None:
            self._entries = {n: e for n, t, e in self.E.parse_resources_index(self.resources) if t == "image"}
            self._by_base = {}
            for n in self._entries:
                self._by_base.setdefault(n.split("$")[0].lower(), []).append(n)
        return self._entries

    def _all_archives(self):
        """Index every other .resources archive of the install once (about 30 s): some images ship only in a
        level's or a DLC's archive (bloodangel_wounds in game/dlc2/...). gameresources keeps precedence."""
        if getattr(self, "_archives_done", False):
            return
        import glob
        self._archives_done = True
        base = os.path.dirname(self.resources)
        for path in sorted(glob.glob(os.path.join(base, "**", "*.resources"), recursive=True)):
            if os.path.normcase(path) == os.path.normcase(self.resources):
                continue
            try:
                rows = self.E.parse_resources_index(path)
            except Exception:
                continue
            for n, t, e in rows:
                if t == "image" and n not in self._entries:
                    self._entries[n] = dict(e, archive=path)
                    self._by_base.setdefault(n.split("$")[0].lower(), []).append(n)

    def _stub(self, name):
        e = self.entries[name]
        with open(e.get("archive", self.resources), "rb") as f:
            f.seek(e["data_offset"])
            raw = f.read(e["data_size"])
        if e["data_size"] != e["data_size_unc"]:
            raw = self.E.oodle_decompress(raw, e["data_size_unc"], self.eternal)
        return e, raw

    def _key(self, name):
        import hashlib
        return hashlib.sha1(name.encode("utf-8")).hexdigest()[:20]

    def meta(self, name):
        """{format, width, height, levels, const}: const is the RGBA value of an image whose top mip is one colour."""
        if name.startswith("builtin:"):
            return {"name": name, "format": None, "width": 4, "height": 4, "levels": 1,
                    "const": list(BUILTIN[name[len("builtin:"):]])}
        if name in self._meta:
            return self._meta[name]
        path = os.path.join(self.cache, self._key(name) + ".json") if self.cache else None
        if path and os.path.isfile(path):
            self._meta[name] = json.load(open(path, encoding="utf-8"))
            return self._meta[name]
        self.mips(name)
        return self._meta[name]

    def _chain(self, name):
        """-> (header, [(w, h, payload)]) every mip, as doomforge.eternal.rules.texture._texture_source reads it."""
        from mounts.doom_eternal.eternal.rules import texture as T
        entry, raw = self._stub(name)
        header, mips, tail = T.parse_bim_stub(raw)
        chain = []
        base = self.E.calculate_streamdb_index(entry["stream_hash"], header["streamDBMipCount"])
        for i in range(header["minMip"], header["streamDBMipCount"]):
            mip = mips[i]
            payload = None
            for db in T.streamdbs(self.eternal):
                loc = db.locate(base - i, mip["compressedSize"])
                if loc:
                    payload = db.get_chunk(loc)
                    if mip["isCompressed"]:
                        payload = self.E.oodle_decompress(payload, mip["decompressedSize"], self.eternal)
                    break
            if payload is None:
                raise LookupError("streamdb miss for mip %d of %s" % (i, name))
            chain.append((mip["w"], mip["h"], payload))
        chain += T.split_resident(mips, tail, header["streamDBMipCount"])
        return header, chain

    def resource(self, path, slot, normal=None, fmt=None):
        """The resource name the engine binds for ``path`` in ``slot`` (``$mtlkind=`` of the slot; a smoothness also
        by its ``$smoothnessnormal=`` normal; a material Parms image by its decl's ``options.format``, ``fmt``)."""
        if path.lower() in BUILTIN:
            return "builtin:" + path.lower()
        self.entries
        base = path.lower()

        def find():
            return self._by_base.get(base) or self._by_base.get(base + ".tga") or \
                self._by_base.get(base[:-4] if base.endswith(".tga") else base) or []

        cands = find()
        if not cands and self._entries:
            self._all_archives()
            cands = find()
        if not cands:
            raise LookupError("no Eternal image resource for %s (in no archive of the install)" % path)
        kind = MTLKIND.get(slot, slot)
        tagged = [n for n in cands if ("$mtlkind=%s" % kind) in n.lower()]
        if slot == "smoothness" and normal:
            nn = [n for n in tagged if ("$smoothnessnormal=%s" % normal.lower()) in n.lower()]
            tagged = nn or tagged
        pool = tagged or cands
        tag = FORMAT_TAG.get(str(fmt or "").upper())
        if tag:
            exact = [n for n in pool if tag in n.lower().split("$")[1:]]
            pool = exact or pool
        return sorted(pool, key=lambda n: ("$streamed" not in n, len(n)))[0]

    def mips(self, name):
        """-> list of float16 (h, w, 4) mips, down to 4 x 4."""
        if name.startswith("builtin:"):
            return [np.full((4, 4, 4), BUILTIN[name[len("builtin:"):]], np.float16)]
        if name in self._mips:
            v = self._mips.pop(name)
            self._mips[name] = v
            return v
        key = self._key(name)
        mpath = os.path.join(self.cache, key + ".json") if self.cache else None
        from mounts.sdk.core.cachefs import read_json

        meta = read_json(mpath) if mpath and os.path.isfile(mpath) else None
        if meta is not None:
            out = [np.load(os.path.join(self.cache, "%s_%d.npy" % (key, i)), mmap_mode="r")
                   for i in range(meta["levels"])]
            self._meta[name] = meta
            self._mips[name] = out
            return out
        from mounts.doom_eternal.eternal.read.images import decode_mip
        header, chain = self._chain(name)
        fmt = header["textureFormat"]
        out = []
        for w, h, payload in chain:
            if w < 4 or h < 4:
                break
            img = decode_mip(name, fmt, w, h, payload)
            a = np.asarray(img, dtype=np.float32) / 255.0
            if fmt in SRGB_FORMATS:
                a = a.copy()
                a[..., :3] = srgb_to_linear(a[..., :3])
            out.append(a.astype(np.float16))
        top = out[0].reshape(-1, 4).astype(np.float32)
        lo, hi = top.min(0), top.max(0)
        meta = {"name": name, "format": fmt, "width": int(out[0].shape[1]), "height": int(out[0].shape[0]),
                "levels": len(out), "const": [float(x) for x in lo] if np.all(lo == hi) else None}
        self._meta[name] = meta
        if self.cache:
            # a cache every emit reads at once (cache/_shared/vt-ml-mips): each level written whole, the record that
            # says they are there written last, so a reader that finds the record finds every level (R-RF1)
            from mounts.sdk.core.cachefs import atomic_save, atomic_write_text

            for i, a in enumerate(out):
                def save(tmp, a=a):
                    with open(tmp, "wb") as fh:
                        np.save(fh, a)
                atomic_save(os.path.join(self.cache, "%s_%d.npy" % (key, i)), save)
            atomic_write_text(mpath, json.dumps(meta))
            out = [np.load(os.path.join(self.cache, "%s_%d.npy" % (key, i)), mmap_mode="r") for i in range(len(out))]
        self._mips[name] = out
        self._trim()
        return out

    def _trim(self):
        total = sum(sum(m.nbytes for m in v if not isinstance(m, np.memmap)) for v in self._mips.values())
        while total > self.budget and len(self._mips) > 1:
            k = next(iter(self._mips))
            total -= sum(m.nbytes for m in self._mips.pop(k) if not isinstance(m, np.memmap))

    def size(self, name):
        path = os.path.join(self.cache, self._key(name) + ".json") if self.cache else None
        if name in self._meta or (path and os.path.isfile(path)):
            meta = self.meta(name)
            return meta["width"], meta["height"]
        from mounts.doom_eternal.eternal.rules import texture as T
        _e, raw = self._stub(name)
        h, levels, _t = T.parse_bim_stub(raw)
        top = levels[min(h["minMip"], h["streamDBMipCount"])]
        return top["w"], top["h"]

    def const(self, name):
        c = self.meta(name)["const"]
        return None if c is None else np.asarray(c, np.float32)


def srgb_to_linear(a):
    a = np.asarray(a, np.float32)
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(a):
    a = np.clip(np.asarray(a, np.float32), 0.0, 1.0)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(a, 1.0 / 2.4) - 0.055).astype(np.float32)


# ------------------------------------------------------------------------------------------------ sampling
def _axis(t, n):
    """Texture coordinate(s) t (any shape, wrap) on an axis of n texels -> (i0, i1, frac) for bilinear filtering."""
    x = np.asarray(t, np.float64) * n - 0.5
    x0 = np.floor(x)
    f = (x - x0).astype(np.float32)
    i0 = x0.astype(np.int64) % n
    return i0, (i0 + 1) % n, f


def _bilinear(img, u, v):
    """img (h, w, c); u, v arrays of one shape (texture space, wrap) -> (..., c) float32."""
    h, w = img.shape[:2]
    x0, x1, fx = _axis(u, w)
    y0, y1, fy = _axis(v, h)
    fx = fx[..., None]
    fy = fy[..., None]
    a = img[y0, x0].astype(np.float32)
    b = img[y0, x1].astype(np.float32)
    c = img[y1, x0].astype(np.float32)
    d = img[y1, x1].astype(np.float32)
    top = a + (b - a) * fx
    bot = c + (d - c) * fx
    return top + (bot - top) * fy


def _bilinear_grid(img, us, vs):
    """img (h, w, c); us (W,), vs (H,) texture coordinates of a separable grid -> (H, W, c) float32."""
    h, w = img.shape[:2]
    x0, x1, fx = _axis(us, w)
    y0, y1, fy = _axis(vs, h)
    Y0, Y1, X0, X1 = y0[:, None], y1[:, None], x0[None, :], x1[None, :]
    fx = fx[None, :, None]
    fy = fy[:, None, None]
    a = img[Y0, X0].astype(np.float32)
    b = img[Y0, X1].astype(np.float32)
    c = img[Y1, X0].astype(np.float32)
    d = img[Y1, X1].astype(np.float32)
    top = a + (b - a) * fx
    bot = c + (d - c) * fx
    return top + (bot - top) * fy


def _lods(mips, lod):
    lod = max(0.0, float(lod))
    top = len(mips) - 1
    l0 = min(int(math.floor(lod)), top)
    frac = lod - l0 if l0 < top else 0.0
    return l0, frac


def sample(mips, u, v, lod):
    """Trilinear sample of a mip chain at a constant ``lod`` (>= 0 minifies), wrap; u, v arrays of one shape."""
    l0, frac = _lods(mips, lod)
    s0 = _bilinear(mips[l0], u, v)
    if frac <= 1e-6:
        return s0
    return s0 + (_bilinear(mips[l0 + 1], u, v) - s0) * np.float32(frac)


def sample_grid(mips, us, vs, lod):
    """sample() over the separable grid us x vs -> (len(vs), len(us), 4)."""
    l0, frac = _lods(mips, lod)
    s0 = _bilinear_grid(mips[l0], us, vs)
    if frac <= 1e-6:
        return s0
    return s0 + (_bilinear_grid(mips[l0 + 1], us, vs) - s0) * np.float32(frac)


def decode_normal(xy):
    """characteropaque's decode of a stored normal (0..1 channels) -> unit vector (..., 3), z >= 0."""
    n = xy * (255.0 / 128.0) - 1.0
    z = np.sqrt(np.clip(1.0 - n[..., 0] ** 2 - n[..., 1] ** 2, 0.0, 1.0))
    return np.concatenate([n, z[..., None]], axis=-1)


# ------------------------------------------------------------------------------------------------ the rule
SLOTS = ("albedo", "specular", "normal", "smoothness", "cover", "bloommaskmap", "heightmap", "sssmask")


def _resource(images, path, slot, **kw):
    """``images.resource``, or None for an image the material names that no archive of the install holds, or whose
    header cannot be read (8 of DOOM Eternal's 190 multilayer and ember monster materials name one): the slot then
    reads what an absent slot reads (DEFAULTS), and ``images.absent`` keeps the name and the reason for the report.
    Never a refusal. What DOOM Eternal's own image manager draws for a missing image was not read (inferred: its
    default)."""
    try:
        name = images.resource(path, slot, **kw)
        if not name.startswith("builtin:"):
            images.size(name)
        return name
    except Exception as e:      # noqa: BLE001 - in no archive (LookupError) or an unreadable header
        if not hasattr(images, "absent"):
            images.absent = {}
        images.absent[path] = "%s: %s" % (type(e).__name__, str(e)[:160])
        return None


def layer_spec(mat, images):
    """One layer's images and its material-layer table entries (G1593: scale and bias, emissive, tiling, scroll)."""
    paths = mat.images()
    res = {}
    for slot in SLOTS:
        p = paths.get(slot)
        if p:
            r = _resource(images, p, slot, normal=paths.get("normal") if slot == "smoothness" else None)
            if r is not None:
                res[slot] = r
    return {"material": mat.name, "res": res,
            "albedo_scale": mat.scalar("albedoscale"), "albedo_bias": mat.scalar("albedobias"),
            "spec_scale": mat.scalar("specularscale"), "spec_bias": mat.scalar("specularbias"),
            "emissive_scale": mat.scalar("surfaceemissivescale"),
            "emissive_colour": [float(x) for x in mat.vec("surfaceemissivecolor")[:3]],
            "tiling": [mat.scalar("surfacetilingx"), mat.scalar("surfacetilingy")],
            "scroll": [mat.scalar("surfacescrollx"), mat.scalar("surfacescrolly")]}


def blend_spec(decls, name, images):
    """The resolved, serialisable description of a multilayer material (everything evaluate() reads)."""
    mat = Material(decls, name)
    if not mat.multilayer:
        raise ValueError("%s is not MATERIAL_IS_MULTILAYER" % name)
    path = mat.mask()
    spec = {"material": name, "base": layer_spec(mat, images),
            "layers": [layer_spec(Material(decls, n), images) if n else None for n in mat.blend_layers()],
            "mask": _resource(images, path, "layerblendmask") if path and path != "_default" else None,
            "blendheightmapscale": mat.scalar("blendheightmapscale")}
    for k, parm in (("tiling", "layerstilingfactor"), ("layerscale", "multiblendlayerscale"),
                    ("hscale", "multiblendheightmapscale"), ("soft", "multiblendsoftness"),
                    ("s_albedo", "multiblendalbedoscale"), ("s_normal", "multiblendnormalscale"),
                    ("s_spec", "multiblendspecularscale"), ("s_smooth", "multiblendsmoothnessscale"),
                    ("s_emissive", "multiblendemissivescale")):
        spec[k] = [float(x) for x in mat.vec(parm)]
    return spec


# ------------------------------------------------------------------------------------------------ the ember
# characteropaque's wound block, ember branch (surface bool isember; fragment module lines 2994-3518 of the listing in
# R-GAPS-A / R-G9): constants of the program
EMBER_COLOUR = (1.0, 0.07, 0.0)     # the ember's colour, linear (%2981, %3003)
EMBER_GAIN = 25.0                   # %3005
EMBER_FLICKER_BIAS = 0.12           # %3064: flicker = saturate(n1^2 n2^2 + 0.12)
CHARCOAL = ((0.01, 0.01, 0.01), (0.12, 0.11, 0.10))    # albedo mix by the burnt tile's blue (%2917)
EMBER_SMOOTH = (0.1, 0.7)           # smoothness mix by the burnt tile's blue (%2922)
EMBER_SPEC = 0.048                  # %2971
BLOOD_SPEC, BLOOD_SMOOTH = 0.02, 0.75     # the wound block's blood (%2856, %2862), by coverage squared
# the flicker's noise: separately bound image of set 0 binding 24, the view parm magnificationclouds (its decl default)
NOISE_PARM = "magnificationclouds"
NOISE_IMAGE = "textures/effects/misc/mask_small_soft"


def renderparm_image(decls, name, default=None):
    """The image a Tex renderparm decl names (``{ Tex2D uncompressed textures/x/y view }``), else ``default``."""
    try:
        text = decls.read("renderparm/%s.decl" % name)
    except Exception:       # noqa: BLE001 - a reader without the decl
        return default
    for tok in text.replace("{", " ").replace("}", " ").split():
        if "/" in tok or "\\" in tok:
            return tok.replace("\\", "/").strip('"')
    return default


def ember_spec(decls, mat, images):
    """The ember branch's inputs of an ``isember`` material (None for any other): the wound cap's blood image (its
    green is the blood level g when ``woundcap`` > 0; a material without a cap reads the per-vertex blood level, 0 on
    a surface no hit has reached, g = 1), the burnt tile at ``uv * tiling.xy``, and the flicker's noise at
    ``uv * emissivenoisetiling.x / .y`` scrolled by ``time * .z / -.w``. Images resolve by their decl's format option
    (the engine binds the cook of that format: burnt_tiling2's $bc3srgb, not its $bc3)."""
    if not mat.isember:
        return None
    burnt, bfmt = mat.parm_image("burnttile")
    cap, cfmt = mat.parm_image("woundcapblood")
    woundcap = float(mat.vec("woundcap")[0])
    noise = renderparm_image(decls, NOISE_PARM, NOISE_IMAGE)
    return {"woundcap": woundcap,
            "capblood": _resource(images, cap, "woundcapblood", fmt=cfmt) if cap and woundcap > 0 else None,
            "burnt": _resource(images, burnt, "burnttile", fmt=bfmt) if burnt else None,
            "tiling": [float(x) for x in mat.vec("tiling")[:2]],
            "noise": images.resource(noise, "noise", fmt="FMT_RGBA8"),
            "noise_tiling": [float(x) for x in mat.vec("emissivenoisetiling")],
            "colour": list(EMBER_COLOUR), "gain": EMBER_GAIN, "bias": EMBER_FLICKER_BIAS}


def surface_spec(decls, name, images):
    """What Blend evaluates for a material whose characteropaque result is a function of uv beyond its layer-0 images:
    a MATERIAL_IS_MULTILAYER material's blend (blend_spec), and for an ``isember`` one its ember branch (``ember``).
    A multilayer material without the ember is exactly blend_spec."""
    mat = Material(decls, name)
    if mat.multilayer:
        spec = blend_spec(decls, name, images)
    elif mat.isember:
        spec = {"material": name, "base": layer_spec(mat, images), "layers": [None] * 4, "mask": None,
                "blendheightmapscale": mat.scalar("blendheightmapscale")}
        for k in ("tiling", "layerscale", "hscale", "soft", "s_albedo", "s_normal", "s_spec", "s_smooth",
                  "s_emissive"):
            spec[k] = [1.0, 1.0, 1.0, 1.0]
    else:
        raise ValueError("%s is neither MATERIAL_IS_MULTILAYER nor isember" % name)
    if mat.isember:
        spec["ember"] = ember_spec(decls, mat, images)
    return spec


def evaluated(mat):
    """True for a material the board bakes from its Eternal evaluation (multilayer blend or ember branch)."""
    return mat.multilayer or mat.isember


def _scroll_pair(ez, ew):
    """The smallest integers (p, q) with p * ez = q * ew (the two scrolls' harmonics that stay correlated over time),
    or None when the ratio is not a small rational."""
    from fractions import Fraction
    r = ew / ez
    f = Fraction(r).limit_denominator(256)
    if abs(float(f) - r) > 1e-6 * max(1.0, abs(r)):
        return None
    return f.numerator, f.denominator


def flicker_mean(images, spec, u, v, dens, grid):
    """The ember flicker's time mean at material coordinates (u, v): E_t[saturate(n1^2 n2^2 + bias)] with
    n1 = noise.r(u * ex, v * ex + t * ez), n2 = noise.r(u * ey, v * ey - t * ew), the noise read from its mip chain at
    the lod each tiling gives at ``dens`` board texels per uv. The time average is exact through the columns' Fourier
    series: with P1, P2 the squared column profiles (period 1), only harmonics k of P1 and m of P2 with k ez = m ew stay,
    E(v) = sum_j A[p j] B[q j] exp(2 pi i j (p ex + q ey) v). The saturate never acts when max(P1) max(P2) + bias <= 1
    (mask_small_soft: at most 0.66 + 0.12); the result is then exact, otherwise the mean of the unclamped sum.
    -> float32 of the grid's shape ((len(v), len(u)) for a grid)."""
    ex, ey, ez, ew = spec["noise_tiling"]
    mips = images.mips(spec["noise"])
    h, w = mips[0].shape[:2]
    lod1 = math.log2(max(w * abs(ex) / dens[0], h * abs(ex) / dens[1], 1e-12))
    lod2 = math.log2(max(w * abs(ey) / dens[0], h * abs(ey) / dens[1], 1e-12))
    ns = 8 * h
    ys = np.arange(ns, dtype=np.float64) / ns
    cols = np.asarray(u, np.float64).ravel() if not grid else np.asarray(u, np.float64)
    rows = np.asarray(v, np.float64).ravel() if not grid else np.asarray(v, np.float64)
    U1 = np.broadcast_to(((cols * ex) % 1.0)[:, None], (len(cols), ns))
    U2 = np.broadcast_to(((cols * ey) % 1.0)[:, None], (len(cols), ns))
    Y = np.broadcast_to(ys[None, :], (len(cols), ns))
    P1 = sample(mips, U1, Y, lod1)[..., 0].astype(np.float64) ** 2
    P2 = sample(mips, U2, Y, lod2)[..., 0].astype(np.float64) ** 2
    bias = float(spec["bias"])
    A = np.fft.fft(P1, axis=1) / ns
    B = np.fft.fft(P2, axis=1) / ns
    # coordinates per column: a grid reads every row in every column, a scattered point its own row in its own column
    rr = np.broadcast_to(rows[None, :], (len(cols), len(rows))) if grid else rows[:, None]

    def profile(P, t):
        """P (C, ns) periodic profiles at coordinates t (C, R) -> (C, R), linear between the samples."""
        x = (np.asarray(t) % 1.0) * ns
        i0 = np.floor(x).astype(np.int64) % ns
        f = x - np.floor(x)
        ci = np.arange(P.shape[0])[:, None]
        return P[ci, i0] * (1 - f) + P[ci, (i0 + 1) % ns] * f

    if ez == 0 and ew == 0:              # nothing scrolls: the flicker is the static product
        E = profile(P1, rr * ex) * profile(P2, rr * ey)
    elif ez == 0:                        # only n2 scrolls: it averages to its column mean
        E = profile(P1, rr * ex) * B[:, :1].real
    elif ew == 0:
        E = A[:, :1].real * profile(P2, rr * ey)
    else:
        pair = _scroll_pair(ez, ew)
        E = np.broadcast_to((A[:, 0] * B[:, 0]).real[:, None], rr.shape).copy()
        if pair:
            p, q = pair
            freq = p * ex + q * ey
            for j in range(1, (ns // 2) // max(abs(p), abs(q)) + 1):
                c = A[:, (p * j) % ns] * B[:, (q * j) % ns]
                if np.abs(c).max() < 1e-9:
                    continue
                E += 2.0 * (c[:, None] * np.exp(2j * np.pi * freq * j * rr)).real
    E = E.T if grid else E[:, 0].reshape(np.shape(u))
    E = E + bias
    if P1.max() * P2.max() + bias > 1.0:
        E = np.minimum(E, 1.0)
    return np.asarray(E, np.float32)


class _Grid:
    """The texels being evaluated: a separable grid (us, vs) or scattered (u, v) of one shape; fetches are memoised
    per (uv scale, image size, lod) so maps of one size share their filter taps."""

    def __init__(self, u, v, dens, grid):
        self.u, self.v, self.dens, self.grid = u, v, dens, grid
        self.shape = (len(v), len(u)) if grid else np.shape(u)

    def fetch(self, images, name, su, sv, default):
        if not name:
            return np.broadcast_to(np.asarray(default, np.float32), self.shape + (4,))
        c = images.const(name)
        if c is not None:
            return np.broadcast_to(c, self.shape + (4,))
        mips = images.mips(name)
        w, h = mips[0].shape[1], mips[0].shape[0]
        lod = math.log2(max(w * abs(su) / self.dens[0], h * abs(sv) / self.dens[1], 1e-12))
        if self.grid:
            return sample_grid(mips, (self.u * su) % 1.0, (self.v * sv) % 1.0, lod)
        return sample(mips, (self.u * su) % 1.0, (self.v * sv) % 1.0, lod)


class Blend:
    """A multilayer material's evaluation from its spec (blend_spec)."""

    def __init__(self, spec, images):
        self.spec = spec
        self.images = images
        self.base = spec["base"]
        self.layers = spec["layers"]
        for k in ("tiling", "layerscale", "hscale", "soft", "s_albedo", "s_normal", "s_spec", "s_smooth",
                  "s_emissive"):
            setattr(self, k, np.asarray(spec[k], np.float64))
        self.blendh = spec["blendheightmapscale"]
        self.mask_res = spec["mask"]
        self.ember = spec.get("ember")
        self._coverage = None

    @classmethod
    def resolve(cls, decls, name, images):
        return cls(blend_spec(decls, name, images), images)

    def coverage(self):
        """Per channel, the share of mask texels (top mip) with ``min(mask * layerscale, 1) > 0``."""
        if self._coverage is None:
            if not self.mask_res:
                self._coverage = np.zeros(4)
            else:
                M = np.minimum(np.asarray(self.images.mips(self.mask_res)[0], np.float32) *
                               self.layerscale.astype(np.float32), 1.0)
                self._coverage = (M > 0).reshape(-1, 4).mean(0)
        return self._coverage

    def scrolls(self):
        """Layers (0 = the material's own) whose uv scrolls with time: a moving blend the pages cannot hold."""
        return [i for i, L in enumerate([self.base] + self.layers) if L is not None and any(L["scroll"])]

    def _used(self, i, slot):
        scale = {"albedo": self.s_albedo, "specular": self.s_spec, "normal": self.s_normal,
                 "smoothness": self.s_smooth, "bloommaskmap": self.s_emissive}.get(slot)
        return scale is None or scale[i] != 0

    def asks(self):
        """-> rows (what, texels per side x, y): the board density at which each texture the blend reads is
        resolved at its level 0 (a constant image asks nothing)."""
        rows = []
        B = self.base
        for slot in ("albedo", "specular", "normal", "smoothness", "bloommaskmap", "sssmask"):
            name = B["res"].get(slot)
            if name and self.images.meta(name)["const"] is None:
                w, h = self.images.size(name)
                rows.append(("layer0 %s" % slot, w * abs(B["tiling"][0]), h * abs(B["tiling"][1])))
        if self.mask_res:
            w, h = self.images.size(self.mask_res)
            rows.append(("mask", w, h))
        cov = self.coverage()
        for i, L in enumerate(self.layers):
            if L is None or cov[i] <= 0:
                continue
            for slot in ("albedo", "specular", "normal", "smoothness", "bloommaskmap", "heightmap"):
                name = L["res"].get(slot)
                if not name or not self._used(i, slot) or self.images.meta(name)["const"] is not None:
                    continue
                w, h = self.images.size(name)
                tx = self.tiling[i] * (abs(L["tiling"][0]) if slot != "heightmap" else 1.0)
                ty = self.tiling[i] * (abs(L["tiling"][1]) if slot != "heightmap" else 1.0)
                rows.append(("layer%d %s (%s)" % (i + 1, slot, L["material"]), w * abs(tx), h * abs(ty)))
        E = self.ember
        if E:
            if E["capblood"] and self.images.meta(E["capblood"])["const"] is None:
                w, h = self.images.size(E["capblood"])
                rows.append(("ember woundcapblood", w, h))
            if E["burnt"] and self.images.meta(E["burnt"])["const"] is None:
                w, h = self.images.size(E["burnt"])
                rows.append(("ember burnttile", w * abs(E["tiling"][0]), h * abs(E["tiling"][1])))
            if E["noise"]:
                w, h = self.images.size(E["noise"])
                t = max(abs(E["noise_tiling"][0]), abs(E["noise_tiling"][1]))
                rows.append(("ember flicker noise", w * t, h * t))
        return rows

    def ask(self):
        """The full-fidelity board size (texels per side, x, y): every texture the blend reads at its level 0."""
        rows = self.asks() or [("layer0", 1, 1)]
        return (int(math.ceil(max(r[1] for r in rows))), int(math.ceil(max(r[2] for r in rows))))

    # -- the formula
    def evaluate(self, W, H, x0=0, y0=0, w=None, h=None, level=0):
        """The blend for board texels [x0, x0 + w) x [y0, y0 + h) of a W x H board at ``level`` (whose texels are
        2^level level-0 texels). -> dict of float32 fields (h, w, ...): albedo, specular (linear rgb), cover,
        smoothness, normal (unit xyz), emissive (linear rgb, with layer 0's surfaceemissivescale), sss."""
        Wl = W / float(1 << level)
        Hl = H / float(1 << level)
        w = int(w if w is not None else math.ceil(Wl))
        h = int(h if h is not None else math.ceil(Hl))
        us = (np.arange(x0, x0 + w, dtype=np.float64) + 0.5) / Wl
        vs = (np.arange(y0, y0 + h, dtype=np.float64) + 0.5) / Hl
        return self._evaluate(_Grid(us, vs, (Wl, Hl), True))

    def evaluate_grid(self, us, vs, dens):
        """The blend over the grid of material coordinates us (columns) x vs (rows), ``dens`` = (x, y) board
        texels per uv unit."""
        return self._evaluate(_Grid(np.asarray(us, np.float64), np.asarray(vs, np.float64), dens, True))

    def evaluate_uv(self, u, v, dens):
        """The blend at scattered material coordinates (arrays u, v of one shape)."""
        return self._evaluate(_Grid(np.asarray(u, np.float64), np.asarray(v, np.float64), dens, False))

    def _evaluate(self, g):
        im = self.images
        B = self.base
        su, sv = B["tiling"]
        bres = B["res"]

        def base(slot):
            return g.fetch(im, bres.get(slot), su, sv, DEFAULTS[slot])

        a0, s0, n0, g0, c0, e0, h0 = (base(s) for s in ("albedo", "specular", "normal", "smoothness", "cover",
                                                         "bloommaskmap", "heightmap"))
        f_alb = a0[..., :3] * np.float32(B["albedo_scale"]) + np.float32(B["albedo_bias"])
        f_spec = s0[..., :3] * np.float32(B["spec_scale"]) + np.float32(B["spec_bias"])
        f_cov = np.array(c0[..., 0], np.float32)
        f_smooth = np.array(g0[..., 0], np.float32)
        base_n = np.array(n0[..., :2], np.float32)
        f_n = np.full(g.shape + (2,), 0.5, np.float32)
        f_em = e0[..., :3] * np.asarray(B["emissive_colour"], np.float32) * np.float32(B["emissive_scale"])
        if self.mask_res:
            M = g.fetch(im, self.mask_res, 1.0, 1.0, (0, 0, 0, 0))
            M = np.minimum(M * self.layerscale.astype(np.float32), 1.0)
            hb = (h0[..., 0] - np.float32(H_MID)) * np.float32(self.blendh)
            for i, L in enumerate(self.layers):
                if L is None:
                    continue
                m = M[..., i]
                if not (m != 0).any():
                    continue
                tl = float(self.tiling[i])
                lres = L["res"]
                # the height that selects the layer is read at uv * layerstilingfactor (no layer surface tiling)
                hi = (g.fetch(im, lres.get("heightmap"), tl, tl, DEFAULTS["heightmap"])[..., 0] - np.float32(H_MID)) \
                    * np.float32(self.hscale[i])
                a = hb + 1.0 - m
                b = hi + m
                t0 = np.clip((b - a) / np.float32(self.soft[i]), -1.0, 1.0) / 2.0 + 0.5
                f = np.clip((np.abs(0.5 - m) - (0.5 - EDGE)) / EDGE, 0.0, 1.0)
                mixd = t0 + (m - t0) * f
                t = np.where(((m < EDGE) & (t0 > m)) | ((m > 1.0 - EDGE) & (t0 < m)), mixd, t0)
                t = np.where(m != 0, t, 0.0).astype(np.float32)
                lu, lv = tl * L["tiling"][0], tl * L["tiling"][1]

                def lay(slot):
                    return g.fetch(im, lres.get(slot), lu, lv, DEFAULTS[slot])

                k = t[..., None]
                if self.s_albedo[i]:
                    l_alb = lay("albedo")[..., :3] * np.float32(L["albedo_scale"]) + np.float32(L["albedo_bias"])
                    f_alb = f_alb + (l_alb - f_alb) * (k * np.float32(self.s_albedo[i]))
                lc = lay("cover")[..., 0]
                if self.s_spec[i]:
                    l_spec = lay("specular")[..., :3] * np.float32(L["spec_scale"]) + np.float32(L["spec_bias"])
                    f_spec = f_spec + (l_spec - f_spec) * (k * np.float32(self.s_spec[i]))
                if self.s_smooth[i]:
                    f_smooth = f_smooth + (lay("smoothness")[..., 0] - f_smooth) * (t * np.float32(self.s_smooth[i]))
                f_cov = f_cov + (lc - f_cov) * t
                if self.s_normal[i]:
                    f_n = f_n + (lay("normal")[..., :2] - f_n) * (k * np.float32(self.s_normal[i]))
                if self.s_emissive[i]:
                    l_em = lay("bloommaskmap")[..., :3] * np.asarray(L["emissive_colour"], np.float32) * \
                        np.float32(L["emissive_scale"])
                    f_em = f_em + (l_em - f_em) * (k * np.float32(self.s_emissive[i]))
        # reoriented normal mapping onto layer 0's normal
        n_base = decode_normal(base_n)
        d = decode_normal(f_n)
        tt = n_base + np.array([0.0, 0.0, 1.0], np.float32)
        uu = d * np.array([-1.0, -1.0, 1.0], np.float32)
        r = tt * np.sum(tt * uu, axis=-1, keepdims=True) - uu * tt[..., 2:3]
        r = r / np.maximum(np.linalg.norm(r, axis=-1, keepdims=True), 1e-12)
        sss = base("sssmask") if bres.get("sssmask") else None
        if self.ember:
            f_alb, f_spec, f_smooth, r, f_em = self._ember(g, np.asarray(f_alb, np.float32),
                                                           np.asarray(f_spec, np.float32),
                                                           np.asarray(f_smooth, np.float32), r.astype(np.float32),
                                                           np.asarray(f_em, np.float32))
        return {"albedo": np.asarray(f_alb, np.float32), "specular": np.asarray(f_spec, np.float32),
                "cover": f_cov, "smoothness": f_smooth, "normal": r.astype(np.float32),
                "emissive": np.asarray(f_em, np.float32), "sss": None if sss is None else np.asarray(sss, np.float32)}

    def _ember(self, g, alb, spec, smooth, n, em):
        """characteropaque's wound block for an ``isember`` material, after the layers (the listing's lines 2994-3518):
        g = the cap's blood level (woundcapblood.g with ``woundcap`` > 0, else 1: no blood), w = sat(1 - g^2); the
        blood coverage m = sat(16 sat(w^3 B.b (2 - w) - (1 - w^3) + sat(8 w^2 - 7))) takes the specular toward 0.02 and
        the smoothness toward 0.75 by m^2 (an ember material skips the blood's albedo); then by 1 - g the normal's xy
        toward the burnt tile's xy (the struct's encoded normal), the albedo toward charcoal mix(0.01, (0.12, 0.11,
        0.10), B.b), the smoothness toward mix(0.1, 0.7, B.b), the specular toward 0.048; the emissive becomes
        E1 = mix(B.b^2 c, E0, g) plus mix(s, E1, g) c 25 N.x N.y flicker, c = (1, 0.07, 0), s = (1 - g) mix(B.a, B.b,
        1 - g), N the encoded normal; the flicker is held at its time mean (flicker_mean). B = burnttile(uv * tiling.xy),
        sRGB images linearised. Nothing here reads an instance parm: the term is the same for the piece's whole life."""
        E = self.ember
        im = self.images
        tx, ty = E["tiling"]
        B = np.asarray(g.fetch(im, E["burnt"], tx, ty, (0.5, 0.5, 0.0, 0.0)), np.float32)
        if E["capblood"]:
            gg = np.asarray(g.fetch(im, E["capblood"], 1.0, 1.0, (1.0, 1.0, 1.0, 1.0))[..., 1], np.float32)
        else:
            gg = np.ones(g.shape, np.float32)
        ig = 1.0 - gg
        bb = B[..., 2]
        w = np.clip(1.0 - gg * gg, 0.0, 1.0)
        w2 = w * w
        w3 = w2 * w
        m = np.clip(w3 * bb * (2.0 - w) - (1.0 - w3) + np.clip(8.0 * w2 - 7.0, 0.0, 1.0), 0.0, 1.0)
        m = np.clip(16.0 * m, 0.0, 1.0)
        m2 = m * m
        spec = spec + (np.float32(BLOOD_SPEC) - spec) * m2[..., None]
        smooth = smooth + (np.float32(BLOOD_SMOOTH) - smooth) * m2
        N = (n + 1.0) * 0.5
        nxy = N[..., :2] + (B[..., :2] - N[..., :2]) * ig[..., None]
        lo, hi = np.asarray(CHARCOAL[0], np.float32), np.asarray(CHARCOAL[1], np.float32)
        char = lo + (hi - lo) * bb[..., None]
        alb = alb + (char - alb) * ig[..., None]
        smooth = smooth + ((EMBER_SMOOTH[0] + (EMBER_SMOOTH[1] - EMBER_SMOOTH[0]) * bb) - smooth) * ig
        spec = spec + (np.float32(EMBER_SPEC) - spec) * ig[..., None]
        c = np.asarray(E["colour"], np.float32)
        hot = (bb * bb)[..., None] * c
        e1 = hot + (em - hot) * gg[..., None]
        s = (B[..., 3] + (bb - B[..., 3]) * ig) * ig
        k = (s[..., None] + (e1 - s[..., None]) * gg[..., None]) * c * np.float32(E["gain"]) * \
            (nxy[..., 0] * nxy[..., 1])[..., None]
        fl = flicker_mean(im, E, g.u, g.v, g.dens, g.grid)
        em = e1 + k * fl[..., None]
        x = nxy[..., 0] * 2.0 - 1.0
        y = nxy[..., 1] * 2.0 - 1.0
        n = np.stack([x, y, np.sqrt(np.clip(1.0 - x * x - y * y, 0.0, 1.0))], axis=-1)
        return alb, spec, smooth, n, em

    def emissive_max(self, W, H, band=128):
        """The largest emissive channel over the level-0 board of W x H texels (the bake's emissive scale for a
        material whose emissive is not bounded by its own surfaceemissivescale: the ember reaches 25 x)."""
        mx = 0.0
        total = np.zeros(3)
        for y0 in range(0, H, band):
            e = self.evaluate(W, H, 0, y0, W, min(band, H - y0))
            mx = max(mx, float(np.max(e["emissive"])))
            total += e["emissive"].reshape(-1, 3).astype(np.float64).sum(0)
        self.emissive_total = total          # the bloom colour's brightest channel (to_planes' double_add)
        return mx


def to_planes(e, emissive_scale, sss=True, double_add=None):
    """Evaluated fields -> uint8 (3, h, w, 4) board planes (bake.material_planes' layout): 0 = albedo sRGB, normal X;
    1 = subsurface/thickness, the luma of the specular's sRGB bytes, 0, normal Y; 2 = emissive mask (sqrt of the
    brightest channel of ``emissive / emissive_scale``), subsurface, 255, smoothness. ``sss`` False writes no
    subsurface mask (a layout material without one). ``double_add`` (the bloom colour's brightest channel): the mask
    is divided by 1 + the albedo in that channel, 2016's double add of a page's emissive (bake.double_add_divisor)."""
    alb = np.round(linear_to_srgb(e["albedo"]) * 255.0).astype(np.uint8)
    spec = np.round(linear_to_srgb(e["specular"]) * 255.0)
    grey = np.round(spec @ np.array([0.2126, 0.7152, 0.0722], np.float32)).astype(np.uint8)
    n = e["normal"]
    nx = np.clip(np.round(n[..., 0] * 128.0 + 128.0), 0, 255).astype(np.uint8)
    ny = np.clip(np.round(n[..., 1] * 128.0 + 128.0), 0, 255).astype(np.uint8)
    pw = np.clip(np.round(e["smoothness"] * 255.0), 0, 255).astype(np.uint8)
    em = e["emissive"] / max(emissive_scale, 1e-9)
    em_max = em.max(axis=-1)
    if double_add is not None:
        em_max = em_max / (1.0 + e["albedo"][..., int(double_add)])
    # the byte the program decodes from sRGB and squares (tools/vt/bake.mask_bytes)
    emi = np.round(linear_to_srgb(np.sqrt(np.clip(em_max, 0.0, 1.0))) * 255.0).astype(np.uint8)
    if sss and e.get("sss") is not None:
        # the value Eternal reads (decoded by its format), written sRGB-encoded: 2016 reads the page through the sRGB
        # view, as it does the specular above and the emissive mask (R-G11 open check, R-LK1)
        s = np.round(linear_to_srgb(np.clip(e["sss"][..., :3].max(axis=-1), 0, 1)) * 255.0).astype(np.uint8)
    else:
        s = np.zeros(alb.shape[:2], np.uint8)
    h, w = alb.shape[:2]
    out = np.empty((3, h, w, 4), np.uint8)
    out[0, ..., :3] = alb
    out[0, ..., 3] = nx
    out[1, ..., 0] = s
    out[1, ..., 1] = grey
    out[1, ..., 2] = 0
    out[1, ..., 3] = ny
    out[2, ..., 0] = emi
    out[2, ..., 1] = s
    out[2, ..., 2] = 255
    out[2, ..., 3] = pw
    return out


def bloom_colour(e, emissive_scale):
    """The intensity-weighted mean colour of the evaluated emissive (bake.emissive_plane's bloomcolor), or None."""
    em = e["emissive"].reshape(-1, 3).astype(np.float64) / max(emissive_scale, 1e-9)
    i = em.max(axis=1)
    if not i.any():
        return None
    c = (em * i[:, None]).sum(0)
    c = c / max(c.max(), 1e-9)
    return [round(float(x), 6) for x in c]


def plan_layout(lay, decls, images, log=print):
    """-> (layout, rows): a copy of the board layout in which every page-owning material whose Eternal material is
    MATERIAL_IS_MULTILAYER (resolved through inheritance) carries ``blend`` (its blend_spec) and a rectangle of its
    board size, placed by pack(); every other material is unchanged. The size is the blend's ask (its slot is whole
    pages, padded by its edge, as any material's), or the layout's own ``multilayer: {"size": N or [W, H]}`` (a size
    decision), and never more than a square,
    the virtual-texture system's limit for one material. ``rows`` reports each multilayer material: ask, size,
    coverage, whether the square limited it."""
    import copy
    out = copy.deepcopy(lay)
    rows = []
    original = {m["name"]: copy.deepcopy(m) for m in out["materials"]}

    def _source_material(m):
        return m.get("source_material") or m["material"]

    def evaluate(m, mat):
        """Give layout row ``m`` its Eternal evaluation (``blend``) and the board size it asks (or its decision)."""
        b = Blend(surface_spec(decls, _source_material(m), images), images)
        if b.scrolls():
            raise ValueError("%s: blend layer(s) %s scroll with time; a baked page cannot hold a moving blend"
                             % (m["material"], b.scrolls()))
        ask = b.ask()
        decided = (m.get("multilayer") or {}).get("size")
        if decided:
            want = (decided, decided) if isinstance(decided, (int, float)) else tuple(decided)
        else:
            want = ask
        size = [min(int(math.ceil(want[0])), SQUARE), min(int(math.ceil(want[1])), SQUARE)]
        if b.ember:
            # the ember's emissive reaches 25 x its colour: the bake divides by the largest value it evaluates (so no
            # texel clips) and the material writes that scale as its bloommaskscale (rounded up, never below Eternal's
            # surfaceemissivescale)
            mx = b.emissive_max(size[0], size[1])
            scale = max(float(b.base["emissive_scale"]) or 1.0, math.ceil(mx * 1000.0) / 1000.0)
            b.spec["bake_emissive_scale"] = scale
            b.spec["emissive_channel"] = int(np.argmax(b.emissive_total))
        m["blend"] = b.spec
        m["rect"] = [0, 0, size[0], size[1]]
        m.pop("square", None)
        row = {"name": m["name"], "material": m["material"], "ask": list(ask), "size": size,
               "decided": bool(decided), "square_limited": max(want) > SQUARE,
               "coverage": [round(float(c), 4) for c in b.coverage()],
               "layers": [L["material"] if L else None for L in b.layers],
               "multilayer": mat.multilayer, "ember": bool(b.ember)}
        if b.ember:
            row["emissive_scale"] = b.spec["bake_emissive_scale"]
        log("  %s %-12s ask %s -> board %s%s" % ("multilayer" if mat.multilayer else "ember", m["name"], list(ask),
                                                  size, " (layout's size decision)" if decided else ""))
        return row

    def program(m, mat):
        """Give layout row ``m`` the draw-time program (its spec, the board's emissive scale): its pages stay layer 0's
        own, at the layout's size."""
        spec = surface_spec(decls, _source_material(m), images)
        size = m["rect"][2:]
        escale = program_emissive_scale(spec, images, size)
        program_parms(spec, images, escale)         # a material the program cannot draw stops the plan here
        m["program"] = {"spec": spec, "emissive_scale": escale}
        m.pop("blend", None)
        row = {"name": m["name"], "material": m["material"], "program": True, "size": list(size),
               "layers": [L["material"] if L else None for L in spec["layers"]],
               "multilayer": True, "ember": bool(spec.get("ember")), "emissive_scale": escale}
        log("  multilayer %-12s drawn by the program, board %s (layer 0)%s" % (
            m["name"], list(size), " with the ember" if spec.get("ember") else ""))
        return row

    for m in out["materials"]:
        if m.get("pages_of") or not (m.get("source_material") or m.get("material")):
            continue
        mat = Material(decls, _source_material(m))
        if mat.multilayer:
            rows.append(program(m, mat))
            continue
        if not evaluated(mat):
            continue
        rows.append(evaluate(m, mat))
    # a material drawing another's pages (pages_of: a gib piece's copy of a body part) keeps them only while the two
    # draw the same thing in Eternal: a piece of a program owner keeps the owner's pages (and its program) when its
    # own Eternal material is the owner's multilayer material, else it gets pages of its own (the owner's pages hold
    # layer 0 with packedspec 0, which a plain material does not read); a piece of an evaluated owner gets its own when
    # its Eternal material is not that same evaluation; a piece whose own material is evaluated or multilayer gets its
    # own evaluated or program pages (the demon's gun pieces: isember)
    by_name = {m["name"]: m for m in out["materials"]}
    for m in out["materials"]:
        if not m.get("pages_of"):
            continue
        owner = by_name.get(m["pages_of"])
        mat = Material(decls, _source_material(m))
        own = evaluated(mat)
        if owner is None or (not owner.get("blend") and not owner.get("program") and not own):
            continue
        if owner.get("program") and mat.multilayer and                 surface_spec(decls, _source_material(m), images) == owner["program"]["spec"]:
            m["program"] = owner["program"]
            rows.append({"name": m["name"], "material": m["material"], "program": True, "pages_of": owner["name"]})
            continue
        if own and owner.get("blend") and surface_spec(decls, _source_material(m), images) == owner["blend"]:
            continue
        src = original[owner["name"]]
        m.pop("pages_of")
        for k in IMAGE_KEYS:
            if k in src and k not in m:
                m[k] = copy.deepcopy(src[k])
        m["rect"] = [0, 0, src["rect"][2], src["rect"][3]]
        if mat.multilayer:
            row = program(m, mat)
            m["place"] = True
            row.update(own_pages=True, was_pages_of=owner["name"])
            rows.append(row)
            continue
        if own:
            row = evaluate(m, mat)
            row.update(own_pages=True, was_pages_of=owner["name"])
            rows.append(row)
            log("  %-12s own pages: its Eternal material is evaluated (ember)" % m["name"])
            continue
        m["place"] = True
        rows.append({"name": m["name"], "material": m["material"], "own_pages": True, "was_pages_of": owner["name"],
                     "size": m["rect"][2:]})
        log("  %-12s own pages: its Eternal material is not %s's" % (m["name"], owner["name"]))
    if rows:
        pack(out)
    return out, rows


IMAGE_KEYS = ("albedo", "normal", "specular", "smoothness", "emissive", "emissive_colour", "emissive_mask", "sss")


def flicker_max(images, spec):
    """The ember flicker's largest value: saturate(max(n^2)^2 + bias) over the noise's top mip (both noise reads
    sample the same image)."""
    top = np.asarray(images.mips(spec["noise"])[0], np.float64)[..., 0]
    p = float((top ** 2).max())
    return min(1.0, p * p + float(spec["bias"]))


def program_emissive_scale(spec, images, size):
    """The board's emissive scale of a program material: layer 0's surfaceemissivescale; for an isember material the
    largest emissive its ember reaches (Blend.emissive_max at the board ``size``, the flicker at its largest because
    the program animates it), never below surfaceemissivescale (the bake's rule, plan_layout)."""
    s = float(spec["base"]["emissive_scale"]) or 1.0
    if not spec.get("ember"):
        return s
    global flicker_mean
    keep = flicker_mean
    fmax = flicker_max(images, spec["ember"])

    def at_max(im, sp, u, v, dens, grid):
        return np.full(np.shape(u) if not grid else (len(v), len(u)), fmax, np.float32)
    try:
        flicker_mean = at_max
        mx = Blend(spec, images).emissive_max(int(size[0]), int(size[1]))
    finally:
        flicker_mean = keep
    return max(s, math.ceil(mx * 1000.0) / 1000.0)


