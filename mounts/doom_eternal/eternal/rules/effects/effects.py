"""The demon's own effect materials and images (lane TY10).

Every particle and ribbon material the demon's decls name is the Eternal
material2 of that name, written in DOOM 2016's material grammar under
``mods/{{salt}}/<eternal name>`` and sampling the Eternal image it names,
converted (``fximages``) and carried as ``images/<eternal image>.bimage``.

Program choice (each key and program confirmed against the installed game's own
effect materials, ``StockMaterials``):

* Eternal ``template/effect/cpu_particle`` and ``cpu_particle_light_atlas``
  draw with Eternal's ``uberparticles``; its ``particleuberparms1.x`` selects
  the shading mode exactly as 2016's uber particle programs do (2016 writes
  x = 0 for ``transsortblend``, 1 for ``particleshighq``, 2 and 3 for
  ``liquidhighq``, 4 for ``explosionhighq``; Eternal's smoke writes 1, its
  liquids 2 with z 0.6 / w 0.17, its explosion 4), so the 2016 program is the
  one 2016 pairs with that mode, and ``particleuberparms1`` is Eternal's
  value.  The image is sampled directly (``transmap <image>``), the form 2016's
  own ``turretshells`` / ``megahealth_bubbles_big`` (transsortblend) and
  ``smoke_wispy_lit`` (particleshighq) use; ``texanimdims`` (flipbook
  columns, rows) and ``emissive`` are Eternal's.
* ``template/effect/cpu_distortion`` -> ``particle/distortion`` (the same
  program name in both games), ``transmap <image>``.
* ``template/effect/cpu_ribbon`` (Eternal ``ribbonblend``) -> 2016
  ``ribbonblend``: ``transmap``, ``color2`` = surfacecolor2, ``factor`` =
  surfacefactor.x, ``tiling`` = tiling.
* the rocket's lit model material -> the mod's own virtual-texture board
  (``skinvmtr``, written by the emitter from mounts.sdk/demons/<demon>/board.json);
* decal materials (template decal_albedo_specular) -> 2016's decal form naming
  this mod's own decal-atlas images (``decal``).
"""

from __future__ import annotations

import collections
import hashlib
import json
import re
from pathlib import Path

from mounts.doom_eternal.eternal.rules.effects import emissive as EM
from mounts.doom_eternal.eternal.rules.effects import fximages
from mounts.sdk.core.decl.decltext import Node, num, parse, unquote
from mounts.doom_eternal.eternal.read.assets import EternalAssets, clean
from mounts.sdk.doom2016.effects import materials as M16
from mounts.sdk.doom2016.effects.materials import (  # noqa: F401 - moved to the writer (DFC); re-exported for this module's users
    LIGHT_MATERIALS,
    PROGRAM_CONSTANTS,
    StockMaterials,
    TAIL,
    UBER_PROGRAM,
    _TAIL_KEYS,
    _f,
    _v4,
)

TOKEN = "{{salt}}"
PREFIX = f"mods/{TOKEN}/"


def _vec(node: Node | None, default=(0.0, 0.0, 0.0, 0.0)) -> list[float]:
    out = list(default)
    if node is None:
        return out
    if not node.is_block:
        v = num(node.value)
        return [v if v is not None else out[0]] + out[1:]
    for i, k in enumerate("xyzw"):
        v = num(node.scalar(k))
        if v is not None:
            out[i] = v
    return out


class Effects:
    def __init__(self, ctx, assets: EternalAssets, stock_materials: StockMaterials, *,
                 stock_impact_decals: bool = False):
        self.ctx = ctx
        self.assets = assets
        self.stock = stock_materials
        # A weapon's bullet-hole decals borrow 2016's atlas entries, because Eternal's give a "Null decal" console
        # error live; a demon keeps its own decals and borrows only 2016's blood (owner, 2026-11-16), so only the
        # weapon stage asks.
        self.stock_impact_decals = stock_impact_decals
        self.materials: dict[str, dict] = {}        # eternal material -> record (out name, text, ...)
        self.images: dict[str, dict] = {}           # out image name -> record (blob, rule)
        self.failures: list[dict] = []
        self.board: dict[str, dict] = {}            # lit model materials the mod's board carries (the emitter writes)
        self.decals: dict[str, dict] = {}           # eternal decal material -> record
        self.decal_images: dict[str, dict] = {}     # out image name -> decal-atlas image record
        self.fx_models: dict[str, dict] = {}        # eternal .lwo -> record (out stem, material, why not, ...)
        self.particle_models: dict[str, dict] = {}  # eternal .lwo -> record (out name, blob) or {"skip": why}
        self.board_layout: set[str] = set()         # Eternal materials the mod's virtual-texture layout bakes

    # ------------------------------------------------------------ material2
    def _merged(self, name: str) -> tuple[str | None, dict[str, Node], Node | None]:
        """(template name, merged Parms by key, Passes) along the inherit chain."""

        chain, cur, template = [], name, None
        while cur:
            text = self.assets.decl_text("material2", cur)
            if text is None:
                raise KeyError(f"material2 {cur} not in the Eternal archives")
            tree = parse(text)
            chain.append(tree)
            parent = unquote(tree.scalar("inherit"))
            if parent and parent.startswith("template/") and template is None:
                template = parent
            cur = parent
        parms: dict[str, Node] = {}
        passes = None
        for tree in reversed(chain):
            edit = tree.get("edit")
            if edit is None:
                continue
            p = edit.get("Parms")
            for c in (p.children if p is not None else []):
                if c.is_block and c.key in parms and parms[c.key].is_block:
                    base = parms[c.key].copy()
                    for sub in c.children:
                        old = base.get(sub.key)
                        if old is not None:
                            base.children.remove(old)
                        base.children.append(sub)
                    parms[c.key] = base
                else:
                    parms[c.key] = c
            if edit.get("Passes") is not None:
                passes = edit.get("Passes")
        return template, parms, passes

    def _image(self, file_path: str, kind: str, prefer: str = "mtlkind=particle") -> str | None:
        out = clean(file_path).lower() + ("_ribbon" if kind == "ribbon" else "")
        if out in self.images:
            return out
        row = self.assets.image(file_path, prefer)
        if row is None:
            self.failures.append({"image": file_path, "cause": "in no Eternal archive"})
            return None
        try:
            stub = self.assets.read(row["body"])
            mips = [(m["w"], m["h"], self.assets.read(m["decoded"])) for m in row.get("mips", [])
                    if m.get("status") == "extracted"]
            if kind == "model":
                # a lit model map: the emitter's own image cooker (codecs.texture)
                from mounts.sdk.doom2016.image import bimage as B
                from mounts.doom_eternal.eternal.rules import texture as T

                blob = T.cook_from_bytes(stub, tuple(mips))
                im = B.parse(blob)
                rec = {"eternal_format": None, "format": im.fmt, "rule": "codecs.texture.cook_from_bytes (the "
                       "emitter's model-image cooker)", "width": im.width, "height": im.height, "mips": len(im.mips)}
            else:
                blob, rec = fximages.cook(stub, mips, kind)
        except Exception as exc:  # recorded; the material falls back to nothing
            self.failures.append({"image": row["name"], "cause": repr(exc)})
            return None
        self.images[out] = {"name": out, "eternal": row["name"], "kind": kind, "blob": blob, **rec}
        return out

    def particle(self, name: str) -> str | None:
        """``mods/{{salt}}/<name>`` for an Eternal particle material, or None
        (light materials and anything without a 2016 form)."""

        if name in self.materials:
            return PREFIX + self.materials[name]["out"]
        template, parms, passes = self._merged(name)
        tex = parms.get("particletexturemap")
        file_path = unquote(tex.scalar("filePath")) if tex is not None else None
        notes = []
        prog = (passes.find("MATERIALPASS_BLEND", "prog") if passes is not None else None)
        prog = unquote(prog.value) if prog is not None and not prog.is_block else None
        if template == "template/effect/cpu_distortion" or prog == "particle/distortion":
            img = self._image(file_path, "pass") if file_path else None
            if img is None:
                return None
            # quoted: the engine reads a bare program name only up to '/' (the product builder's rule)
            lines = ['stageprogram\t"particle/distortion"', f"transmap\t{PREFIX}{img}.tga"]
            program = "particle/distortion"
        elif template in ("template/effect/cpu_particle", "template/effect/cpu_particle_light_atlas") \
                or prog == "uberparticles":
            img = self._image(file_path, "particle") if file_path else None
            if img is None:
                return None
            uber = _vec(parms.get("particleuberparms1"))
            mode = int(uber[0])
            program = UBER_PROGRAM.get(mode)
            if program is None:
                self.failures.append({"material": name, "cause": f"uber mode {mode} has no 2016 program"})
                return None
            anim = parms.get("texanimdims")
            flipbook = anim is not None and any(_vec(anim)[:2])
            if flipbook and "texanimdims" not in self.stock.keys.get(program, {}):
                # 2016's program for this mode cannot play a flipbook (no installed
                # material of it writes texanimdims): the standard uber blend can
                notes.append(f"Eternal uber mode {mode} ({program}) with a {_vec(anim)[0]:g}x{_vec(anim)[1]:g} "
                             f"flipbook: 2016's {program} has no texanimdims key, so transsortblend (mode 0) "
                             "plays the flipbook")
                program, uber = "transsortblend", [0.0] + uber[1:]
            lines = [f"stageprogram\t{program}", f"transmap\t{PREFIX}{img}.tga"]
            if anim is not None:
                ax, ay = _vec(anim)[:2]
                if ax or ay:
                    lines.append(f"texanimdims\t{_v4([ax, ay, 0, 0])}")
            em = parms.get("emissive")
            if em is not None:
                ev = _vec(em, (1.0, 1.0, 1.0, 1.0)) if em.is_block else [num(em.value) or 0.0]
                lines.append(f"emissive\t{_v4(ev) if em.is_block else _f(ev[0])}")
            else:
                lines.append("emissive\t1.000000")
                notes.append("emissive 1: Eternal writes no emissive (its unlit particles draw at full brightness); "
                             "2016's own materials of these programs write 1")
            lines.append(f"particleuberparms1\t{_v4(uber)}")
            for key in PROGRAM_CONSTANTS[program]:
                value = self.stock.values.get(program, {}).get(key)
                if value is not None:
                    lines.append(f"{key}\t{value}")
            if template == "template/effect/cpu_particle_light_atlas":
                notes.append("Eternal's particle light-atlas pass: 2016 lights its uber particles by mode "
                             "(particleuberparms1.x) with no material key")
            if "particletranslucencyscale" in parms:
                notes.append("particletranslucencyscale has no 2016 key")
            if "particledecal" in parms:
                notes.append("particledecal (screen-space decal projection) has no 2016 key")
            em_map = parms.get("particleemissivemap")
            if em_map is not None and em_map.is_block:
                fp = unquote(em_map.scalar("filePath"))
                if fp and "constant_color/white" not in fp:
                    notes.append(f"separate emissive map {fp}: 2016's uber particles have no emissive-map key; "
                                 "the program's own emissive constants apply")
            if passes is not None and passes.find("MATERIALPASS_BLEND", "common", "sortValue") is not None:
                notes.append("absolute sortValue " + passes.find("MATERIALPASS_BLEND", "common", "sortValue").value +
                             " has no 2016 form (stagesortadjust is relative)")
        else:
            self.failures.append({"material": name, "cause": f"template {template} is not an effect template"})
            return None
        text = "{\n" + "\n".join(lines) + "\n" + TAIL + "}\n"
        bad = self.stock.check(text)
        if bad:
            raise ValueError(f"effect material {name}: " + "; ".join(bad))
        self.materials[name] = {"out": name, "text": text, "program": program, "image": img,
                                "template": template, "notes": notes, "kind": "particle"}
        return PREFIX + name

    # The particle templates Snapmap+'s particle program draws (their stages' shading modes 0, 1 and 4); a liquid or
    # lava stage keeps 2016's own blood program (liquidhighq), a distortion its distortion program.
    PROGRAM_TEMPLATES = ("template/effect/cpu_particle", "template/effect/cpu_particle_light_atlas")

    def _mesh_sheet(self, image: str, columns: int, rows: int) -> str:
        stem = f"{image}_strip_{columns}x{rows}"
        if stem not in self.images:
            source = self.images[image]
            blob, record = fximages.horizontal_frames(source["blob"], columns, rows)
            self.images[stem] = {**source, **record, "name": stem, "blob": blob}
        return stem

    def particle_stage(self, name: str, shading: dict) -> str | None:
        """``mods/{{salt}}/<name>_ep<digest>``: the Eternal particle material ``name`` drawn by Snapmap+'s particle program
        with one stage's shading (``fxbuild.stage_shading``: mode 0 unlit, 1 lit, 4 explosion; the stage's emissive
        multiplier, emissive mask multiplier and colour, explosion gradients, near fade, soft distance and depth
        offset, lengths in units). Stages with the same shading share one material. None when the material is not a
        CPU particle material of Eternal's uber program (the caller keeps ``particle``).

        The variant is named by its shading (the digest of the key below), not by the order an emit met its stages:
        two demons of a pack that draw one stage the same way write one material of one name, and a stage drawn
        another way never takes a name another demon gave its own (R-SK1: a counter gave the pack's members 49
        materials of one name and different bytes, and their particles named the first member's)."""
        template, parms, passes = self._merged(name)
        prog = (passes.find("MATERIALPASS_BLEND", "prog") if passes is not None else None)
        prog = unquote(prog.value) if prog is not None and not prog.is_block else None
        if template not in self.PROGRAM_TEMPLATES and prog != "uberparticles":
            return None
        tex = parms.get("particletexturemap")
        file_path = unquote(tex.scalar("filePath")) if tex is not None else None
        img = self._image(file_path, "particle") if file_path else None
        if img is None:
            return None
        mode = int(shading["mode"])
        em_map = parms.get("particleemissivemap")
        em_path = unquote(em_map.scalar("filePath")) if em_map is not None and em_map.is_block else None
        sheet = None
        if em_path and "constant_color/white" not in em_path and (mode == 4 or (mode == 1 and shading["mask_mult"])):
            sheet = self._image(em_path, "particle")
        key = (mode,) + tuple(round(float(shading[k]), 6) for k in ("emissive_mult", "mask_mult", "depth_offset",
                                                                     "near_begin", "near_end", "soft", "lit_scale")) \
            + tuple(round(float(x), 6) for x in tuple(shading["colour"]) + tuple(shading["colour2"])) + (sheet,)
        strip = shading.get("mesh_sheet")
        if strip:
            key += (strip,)
            img = self._mesh_sheet(img, *strip)
            if sheet:
                sheet = self._mesh_sheet(sheet, *strip)
        second = shading.get("glowmaskcolour2")
        if not sheet and second == shading["colour"]:
            second = None
        farfade = shading.get("farfade")
        if second is not None or farfade is not None:
            key += (second is not None, tuple(round(float(x), 6) for x in farfade) if farfade else None)
        variants = self.__dict__.setdefault("stage_variants", {}).setdefault(name, {})
        if key in variants:
            return PREFIX + variants[key]
        out = f"{name}_ep{hashlib.sha256(repr(key).encode('utf-8')).hexdigest()[:8]}"
        anim = parms.get("texanimdims")
        lines = M16.particle_program_lines(
            f"{PREFIX}{img}.tga", mode, shading["emissive_mult"], shading["mask_mult"], shading["depth_offset"],
            shading["near_begin"], shading["near_end"], shading["soft"], shading["colour"], shading["colour2"],
            f"{PREFIX}{sheet}.tga" if sheet else None,
            (strip[0] * strip[1], 1) if strip else tuple(_vec(anim)[:2]) if anim is not None else None,
            shading["lit_scale"], glowmaskcolour2=second, farfade=farfade)
        text = "{\n" + "\n".join(lines) + "\n}\n"          # a look: the stage's own lines, the tail, the fields
        bad = self.stock.check(M16.particle_check_text(lines))
        if bad:
            raise ValueError(f"particle material {out}: " + "; ".join(bad))
        notes = [f"Snapmap+'s particle program, Eternal shading mode {mode} ({shading.get('why', '')})"]
        if shading.get("notes"):
            notes += shading["notes"]
        self.materials[out] = {"out": out, "text": text, "program": M16.PARTICLE_LOOK, "image": img,
                               "template": template, "notes": notes, "kind": "particle"}
        variants[key] = out
        return PREFIX + out

    def ribbon(self, name: str, pan: float = 0.0, lengthfade=(0.0, 0.0), age=None) -> str | None:
        """The 2016 ribbonblend material of an Eternal cpu_ribbon material. ``pan`` is a ribbon's texturePanSpeed
        (texture units a second along the ribbon): 2016's ribbonblend scrolls its texture by time x tiling.zw
        (`tex2D( $transMap, uv * $tiling.xy + myTime * $tiling.zw )`, myTime = $time.x plus a per-ribbon offset;
        the program's text, read), so a ribbon that pans takes a variant of its material with the pan added to
        tiling.z (along the ribbon's u). Which way u runs against Eternal's texture coordinate is inferred."""
        if any(lengthfade) or age is not None:
            base = self.ribbon(name, pan)
            if base is None:
                return None
            variant = base.removeprefix(PREFIX)
            identity = lengthfade if age is None else (lengthfade, age)
            key = variant + "_fade" + hashlib.sha256(repr(identity).encode()).hexdigest()[:8]
            if key not in self.materials:
                rec = dict(self.materials[variant], out=key)
                fields = [("lengthfade", lengthfade)] if any(lengthfade) else []
                if age is not None:
                    start, end, life = age
                    fields.extend((("colour", start), ("deathcolour", end), ("lifefade", life)))
                look = "type\tribbon" + "".join(
                    "\n%s\t{ %s }" % (key, ", ".join(_f(x) for x in values)) for key, values in fields
                )
                rec["text"] = rec["text"].replace("stageprogram\tribbonblend", look, 1)
                self.materials[key] = rec
            return PREFIX + key
        if pan:
            base = self.ribbon(name)
            if base is None:
                return None
            key = "%s_pan%s" % (name, ("%g" % pan).replace("-", "m").replace(".", "p"))
            if key not in self.materials:
                rec = dict(self.materials[name])
                tiling = _vec(self._merged(name)[1].get("tiling"), (1.0, 1.0, 0.0, 0.0))
                tiling = [tiling[0], tiling[1], tiling[2] + pan, tiling[3]]
                rec["text"] = rec["text"].replace(
                    "tiling\t" + _v4(_vec(self._merged(name)[1].get("tiling"), (1.0, 1.0, 0.0, 0.0))), "tiling\t" + _v4(tiling))
                rec["out"] = key
                rec["notes"] = list(rec["notes"]) + [f"texture pan {_f(pan)} texture units a second along the ribbon "
                                                    f"as tiling.z (2016's ribbonblend scrolls by time x tiling.zw)"]
                self.materials[key] = rec
            return PREFIX + key
        if name in self.materials:
            return PREFIX + self.materials[name]["out"]
        template, parms, _passes = self._merged(name)
        # A directly authored additive pass stores the ribbon image in
        # transmap. No CPU template or particletexturemap is involved.
        direct = (template is None and _passes is not None
                  and unquote(_passes.scalar("MATERIALPASS_BLEND", "prog")) == "basicadd"
                  and "transmap" in parms)
        emissive = template in self.EFFECT_MODEL_TEMPLATES and "surfaceemissivemask" in parms
        if template != "template/effect/cpu_ribbon" and not direct and not emissive:
            self.failures.append({"material": name, "cause": f"ribbon template {template}"})
            return None
        color2 = _vec(parms.get("surfacecolor2"), (1.0, 1.0, 1.0, 1.0))
        factor = _vec(parms.get("surfacefactor"), (1.0, 1.0, 1.0, 1.0))
        if emissive:
            img = self._emissive_ribbon(name, parms)
            color2 = [1., 1., 1., 1.]
            factor[0] = self._scalar(parms, "surfaceemissivescale", 1.)
        else:
            tex = parms["transmap" if direct else "particletexturemap"]
            img = self._image(unquote(tex.scalar("filePath")), "ribbon")
        if img is None:
            return None
        tiling = _vec(parms.get("tiling"), (1.0, 1.0, 0.0, 0.0))
        lines = ["stageprogram\tribbonblend", f"transmap\t{PREFIX}{img}.tga", f"color2\t{_v4(color2)}",
                 f"factor\t{_f(factor[0])}", f"tiling\t{_v4(tiling)}"]
        notes = (["ribbon bakes the two tinted masks and opacity at time zero, with HDR scale on factor"]
                 if emissive else [])
        if factor[1:] != [1.0, 1.0, 1.0]:
            notes.append(f"surfacefactor y z w {factor[1:]} have no 2016 ribbon key")
        text = "{\n" + "\n".join(lines) + "\n" + TAIL + "}\n"
        bad = self.stock.check(text)
        if bad:
            raise ValueError(f"ribbon material {name}: " + "; ".join(bad))
        self.materials[name] = {"out": name, "text": text, "program": "ribbonblend", "image": img,
                                "template": template, "notes": notes, "kind": "ribbon"}
        return PREFIX + name

    def _emissive_ribbon(self, name, parms):
        """A model-style emissive on a tracer. Its second tile can also supply the opacity."""
        import numpy as np
        from mounts.sdk.doom2016.effects import distortedclouds as dc

        path = unquote(parms["surfaceemissivemask"].scalar("filePath"))
        mask = self._decoded(path)
        if mask is None:
            return None
        layers = []
        for suffix in ("", "2"):
            key = "surfaceemissivetilingmask" + suffix
            tiling = tuple(self._scalar(parms, key + "_tiling" + axis, 1.) for axis in "xy")
            if suffix and min(tiling) <= 0:
                layers.append(None)
                continue
            slot = parms.get("surfaceemissivetiledmask" + suffix)
            tile = unquote(slot.scalar("filePath") or "") if slot else ""
            if not tile or tile.removesuffix(".tga") == "textures/system/constant_color/white":
                image = np.ones((1, 1, 4))
            else:
                image = mask if tile == path else self._decoded(tile)
                if image is None:
                    return None
            rgb = _vec(parms.get("surfaceemissivecolor" + suffix), (1., 1., 1., 1.))
            layers.append(EM.Layer(image, tiling, colour=tuple(dc.srgb_to_linear(c) for c in rgb[:3]),
                                   use_alpha=bool(self._scalar(parms, "usetiledmaskalpha" + suffix))))
        h, w = mask.shape[:2]
        u, v = np.meshgrid((np.arange(w) + .5) / w, (np.arange(h) + .5) / h)
        rgb, alpha = EM.eternal_output(EM.Layer(mask), *layers, 1., u, v)
        pixels = np.concatenate((dc.degamma_inverse(rgb), alpha[..., None]), axis=2)
        blob, rec = fximages.cook_rgba(pixels.astype("f"))
        stem = name + "_ribbon"
        self.images[stem] = dict(rec, name=stem, eternal=path, kind="ribbon", blob=blob,
                                 rule="emissive tile mix and mask opacity on a ribbon, BC3")
        return stem

    def model_material(self, name: str, surfacetype: str = "surftype_metal") -> str:
        """A lit model material: the mod's own virtual-texture board carries it
        (tools/vt/layouts/<demon>.json, kind projectile: ``skinvmtr`` on the
        mod's board, written by the emitter, which reads the images from the
        board's own decode).  Nothing is written here; the reference is the
        board material's name."""

        if name not in self.board:
            self.board[name] = {"material": PREFIX + name, "surfacetype": surfacetype,
                                "writer": "the emitter (tools/vt board, kind projectile)"}
        return PREFIX + name

    # ------------------------------------------------------------ fx models
    def fx_model(self, lwo: str, *, shield=None, variant="", tier=-1) -> dict:
        """An fx ``FX_MODEL`` item's static model, carried as this mod's own ``.lwo``.

        Returns the record: ``{"out": "<name>.lwo" (under mods/{{salt}}/), "material": mods/{{salt}}/...}`` or
        ``{"skip": reason}`` when the model or its material has no 2016 form here.  The cooked ``.bmodel`` is
        written by :meth:`write` (it names the salted material, so it needs the salt)."""

        from . import shield_surface

        out = lwo
        if shield is not None:
            tint = shield_surface.tint(shield, tier)
            out = f"{lwo.removesuffix('.lwo')}_{shield_surface.key(variant, tint)}.lwo"
        if out in self.fx_models:
            return self.fx_models[out]
        rec: dict = {"eternal": lwo}
        self.fx_models[out] = rec
        row = self.ctx.src.asset(lwo)
        if row is None or row.get("asset_type") != "model" or row.get("status") != "extracted":
            rec["skip"] = "the model is not in the Eternal inventory"
            return rec
        from mounts.doom_eternal.eternal.read import staticmodel as SM

        stub = self.assets.read(row["body"])
        try:
            names = SM.parse_stub(stub)["materials"]
        except SM.StaticModelError as exc:
            rec["skip"] = f"the stub does not parse: {exc}"
            return rec
        if not names:
            rec["skip"] = "no surfaces in the model"
            return rec
        rec["eternal_material"] = names[0] if len(names) == 1 else names
        try:
            if shield is None:
                materials = [self.fx_model_material(name) for name in names]
            else:
                rec["omit"] = tuple(n for n in names if n.startswith("physics/"))
                names = [n for n in names if n not in rec["omit"]]
                if not names:
                    rec["skip"] = "no visible shield surfaces"
                    return rec
                materials = [shield_surface.material(self, n, tint) for n in names]
            # The host's blend programs cull back faces, including those of
            # unattached FX_MODEL surfaces. Keep the source's winding policy.
            rec["two_sided"] = tuple(n for n in names if shield_surface.two_sided(self, n))
        except KeyError as exc:
            rec["skip"] = f"the material is not in the Eternal archives ({exc})"
            return rec
        except Exception as exc:    # a lit character material's layered grammar is not read here (the board's job)
            if shield is not None:
                raise ValueError(f"shield material conversion failed for {lwo}: {exc}") from exc
            rec["skip"] = (f"material {names[0]} is a lit character surface the mod's virtual-texture layout does not "
                           f"bake (its layered material2 is not read here: {exc})")
            return rec
        if None in materials:
            rec["skip"] = f"material {names[materials.index(None)]} is a lit surface or has no convertible image (needs the virtual-texture board; see the effects report failures)"
            return rec
        rec.update(out=out, material=materials[0] if len(names) == 1 else materials, row=row)
        return rec

    # Eternal ``template/emissive_rt`` writes no albedo, normal or specular: the surface is a scrolling
    # emissive mask drawn additively, so it is an effect surface (2016's ``basicadd``, the program 2016's
    # own additive model effects use, e.g. ``models/weapons/tracer/hellified_shotgun_tracer``:
    # stageprogram basicadd, transmap, color, factor), not a surface for the virtual-texture board.
    EFFECT_MODEL_TEMPLATES = ("template/emissive_rt", "template/emissive")

    def fx_model_material(self, name: str, *, blend_parms=None) -> str | None:
        if name in self.materials:
            return PREFIX + self.materials[name]["out"]
        if name in self.board_layout:
            # a lit surface the mod's own board already bakes (the rocket's way): the emitter writes its decl
            return self.model_material(name)
        if blend_parms is None:
            template, parms, _passes = self._merged(name)
        else:
            template, parms = "template/emissive", blend_parms
        if template not in self.EFFECT_MODEL_TEMPLATES:
            self.failures.append({"material": name, "cause": f"template {template} is a lit surface (the board's job)"})
            return None
        mask = parms.get("surfaceemissivemask")
        path = unquote(mask.scalar("filePath")) if mask is not None else None
        colour = _vec(parms.get("surfaceemissivecolor"), (1.0, 1.0, 1.0, 1.0))
        scale = parms.get("surfaceemissivescale")
        factor = num(scale.value) if scale is not None and not scale.is_block else 1.0
        factor = factor if factor is not None else 1.0
        tiled = [(k, unquote(parms[k].scalar("filePath"))) for k in ("surfaceemissivetiledmask", "surfaceemissivetiledmask2")
                 if parms.get(k) is not None and not (unquote(parms[k].scalar("filePath")) or "").startswith(
                     "textures/system/constant_color/")]
        if path and tiled:
            made = self._emissive_blend(name, path, dict(tiled), parms, factor)
            if made is not None:
                lines, img, notes = made
                return self._effect_model_material(name, lines, EM.PROGRAM, img, template, notes + [self.BLEND_NOTE])
        img = self._image(path, "pass") if path else None
        if img is None:
            self.failures.append({"material": name, "cause": "its emissive mask image is not convertible"})
            return None
        lines = ["stageprogram\tbasicadd", f"transmap\t{PREFIX}{img}.tga",
                 f"color2\t{_v4([colour[0], colour[1], colour[2], 1.0])}", f"factor\t{_f(factor)}"]
        notes = ["Eternal's emissive mask is drawn once, unscrolled (the material names no tiled mask)",
                 "color2 = surfaceemissivecolor, factor = surfaceemissivescale; additive: the fx item's fade is "
                 "not carried (basicAdd reads no instance alpha)"]
        return self._effect_model_material(name, lines, "basicadd", img, template, notes)

    # Eternal's `emissive` program (template/emissive, MATERIALPASS_BLEND, alphablendingmode 3) is alpha blended with
    # the colour premultiplied in the fragment program, its emission (surfaceemissivescale times the tinted masks) in
    # linear HDR before the premultiply, and it does not read the alpha of `Color`, which is where the fx item's fade
    # goes: the surface is drawn at full strength while the model is shown (R-M15R sections 2 and 6).  2016's stock
    # `distortedclouds` ends in the same macro (PREMULTIPLY_ALPHA_BLENDED, blend GL_ONE GL_ONE_MINUS_SRC_ALPHA), scales
    # the emission in its fragment program and reads no `$color` there either; doomforge.eternal.rules.effects.emissive has the two
    # programs side by side and the bake.  M13's form (`hellknight_projectile`) was additive and faded with the item.
    BLEND_NOTE = ("alpha blended, colour premultiplied (distortedclouds): Eternal's emissive at full strength; the fx "
                  "item's fade is not drawn, as in Eternal (its program does not read Color's alpha)")

    @staticmethod
    def _scroll(sx: float, sy: float) -> list[str]:
        """The texture matrix's translation as material expressions (stock: `tmatrix.w time * temp4`)."""
        lines, n = [], 1
        for key, speed in (("smatrix.w", sx), ("tmatrix.w", sy)):
            if speed:
                lines += [f"temp{n}\t{_f(speed)}", f"{key}\ttime * temp{n}"]
                n += 1
        return lines

    def _effect_model_material(self, name, lines, program, img, template, notes) -> str:
        text = "{\n" + "\n".join(lines) + "\n" + TAIL + "}\n"
        bad = self.stock.check(text)
        if bad:
            raise ValueError(f"fx model material {name}: " + "; ".join(bad))
        self.materials[name] = {"out": name, "text": text, "program": program, "image": img,
                                "template": template, "notes": notes, "kind": "model-effect"}
        return PREFIX + name

    @staticmethod
    def _scalar(parms, key: str, default: float = 0.0) -> float:
        n = parms.get(key)
        v = num(n.value) if n is not None and not n.is_block else None
        return default if v is None else float(v)

    def _decoded(self, file_path: str, prefer="pass"):
        """An Eternal image as (h, w, 4) floats, or None (recorded)."""

        row = self.assets.image(file_path, prefer)
        if row is None:
            self.failures.append({"image": file_path, "cause": "in no Eternal archive"})
            return None
        try:
            stub = self.assets.read(row["body"])
            mips = [(m["w"], m["h"], self.assets.read(m["decoded"])) for m in row.get("mips", [])
                    if m.get("status") == "extracted"]
            return fximages.decode_rgba(stub, mips)
        except Exception as exc:
            self.failures.append({"image": row["name"], "cause": repr(exc)})
            return None

    def _emissive_blend(self, name: str, mask_path: str, tiled: dict[str, str], parms, scale: float):
        """Eternal's emissive material as two baked images and the lines of a `distortedclouds` material
        (doomforge.eternal.rules.effects.emissive): (lines, the first image's name, notes), or None when an image is missing."""

        import numpy as np

        out = clean(name).lower() + "_emissive"

        def sc(key, default=0.0):
            return self._scalar(parms, key, default)

        base = self._decoded(mask_path)
        if base is None:
            return None
        opacity = EM.Layer(base, (sc("surfaceopacitymask_tilingx", 1.0), sc("surfaceopacitymask_tilingy", 1.0)),
                           (sc("surfaceopacitymask_speedx"), sc("surfaceopacitymask_speedy")))
        layers = []
        for key, colour_key, flag in (("surfaceemissivetiledmask", "surfaceemissivecolor", "usetiledmaskalpha"),
                                      ("surfaceemissivetiledmask2", "surfaceemissivecolor2", "usetiledmaskalpha2")):
            stem = "surfaceemissivetilingmask" + ("2" if key.endswith("2") else "")
            tx, ty = sc(stem + "_tilingx", 1.0), sc(stem + "_tilingy", 1.0)
            # the colours are `srgb` render parms: authored sRGB, linear in the program
            colour = tuple(EM.srgb_to_linear(c) for c in _vec(parms.get(colour_key), (1.0, 1.0, 1.0, 1.0))[:3])
            if key not in tiled or (key.endswith("2") and (tx <= 0 or ty <= 0)):
                layers.append(None)             # the program skips the second mask when its tiling is not above zero
                continue
            img = self._decoded(tiled[key])
            if img is None:
                return None
            layers.append(EM.Layer(img, (tx, ty), (sc(stem + "_speedx"), sc(stem + "_speedy")), colour, sc(flag) != 0))
        first, second = layers
        if first is None:
            return None
        b = EM.bake(opacity, first, second, scale)
        notes = [f"opacity: alpha of {mask_path}, tiling {opacity.tiling}, speed {opacity.speed}",
                 f"first tiled mask {tiled['surfaceemissivetiledmask']}: tiling {first.tiling}, speed {first.speed}, linear colour "
                 + " ".join(f"{c:.4f}" for c in first.colour) + ("; its alpha in the opacity" if first.use_alpha else "")]
        if second is not None:
            notes.append(f"second tiled mask {tiled['surfaceemissivetiledmask2']}: tiling {second.tiling}, speed {second.speed}, "
                         "linear colour " + " ".join(f"{c:.4f}" for c in second.colour)
                         + ("; its alpha in the opacity" if second.use_alpha else "") + f"; drawn in the {b.second_in} image")
        notes += b.notes
        notes.append(f"both images span {b.period[0]} by {b.period[1]} uv units; the texture matrix moves them "
                     f"{b.matrix_speed[0]:.4f} {b.matrix_speed[1]:.4f} a second, the colour image a further "
                     f"{b.scroll_speed[0]:.4f}; color2 {b.color2[0]:.6f}, factor {b.factor:.3f} (emission scale {scale:g})")
        for which, stem in (("scroll", out), ("still", out + "_mask")):
            blob, rec = fximages.cook_rgba(b.stored(which))
            self.images[stem] = {"name": stem, "eternal": mask_path, "kind": "baked-emissive", "blob": blob, "notes": notes,
                                 "rule": "Eternal's emissive program drawn once into the two images of distortedclouds "
                                         f"(the {'moving colour' if which == 'scroll' else 'opacity'} image), BC3, stored "
                                         "so that the program's degamma gives the linear value", **rec}
        # the flow map: Eternal offsets every lookup by (flowmap.xy * 2 - 1) * strength; the program has the same
        # form with its own strength (0.025) times tiling.xy on the colour image and 0.025 on the opacity image, and
        # looks the map up by each triangle's corner coordinates instead of the mesh's uv
        flow = parms.get("surfaceemissiveflowmap")
        flow_path = unquote(flow.scalar("filePath")) if flow is not None else None
        ft = (sc("surfaceemissiveflowmap_tilingx"), sc("surfaceemissiveflowmap_tilingy"))
        fs = (sc("surfaceemissiveflowmap_strengthx"), sc("surfaceemissiveflowmap_strengthy"))
        flow_img = self._image(flow_path, "pass") if flow_path and ft[0] > 0 and ft[1] > 0 else None
        if flow_img is None:
            flow_img, ft, fs = out + "_noflow", (0.0, 0.0), (0.0, 0.0)
            blob, rec = fximages.cook_rgb(np.full((4, 4, 3), 0.5, np.float32))
            self.images[flow_img] = {"name": flow_img, "eternal": mask_path, "kind": "baked-emissive", "blob": blob,
                                     "notes": ["mid grey: no flow (the material has no flow map)"],
                                     "rule": "a flow map of no flow, BC1", **rec}
            notes.append("no flow map: the program's flow lookup reads mid grey (no offset)")
        else:
            notes.append(f"flow map {flow_path}: tiling {ft}, speed ({sc('surfaceemissiveflowmap_speedx'):g}, "
                         f"{sc('surfaceemissiveflowmap_speedy'):g}), strength {fs} on the colour image; the opacity image "
                         f"takes the program's own {EM.FLOW_UNIT:g}; looked up per triangle corner, not along the mesh's uv")
        for key in ("edgefalloff", "fresnelfalloff"):
            if sc(key) > 0:
                notes.append(f"{key} {sc(key):g} is not carried (the program has a depth falloff in its own units and no fresnel term)")
        lines = EM.material_lines(b, f"{PREFIX}{out}.tga", f"{PREFIX}{out}_mask.tga", f"{PREFIX}{flow_img}.tga", flow_tiling=ft,
                                  flow_speed=(sc("surfaceemissiveflowmap_speedx"), sc("surfaceemissiveflowmap_speedy")),
                                  flow_strength=fs)
        return lines, out, notes

    def _write_fx_models(self, contrib: Path, salt: str | None) -> list[dict]:
        from mounts.sdk.doom2016.modfolder.names import cooked
        from mounts.doom_eternal.eternal.read import staticmodel as SM

        rows = []
        for lwo, rec in self.fx_models.items():
            if "skip" in rec:
                rows.append({"model": lwo, "carried": False, "reason": rec["skip"]})
                continue
            row = rec["row"]
            stored = self.assets.read(row["streams"][0]["stored"])
            stub = self.assets.read(row["body"])
            size = SM.lod0_decompressed_size(stub, len(stored))
            geometry = self._decoder()(stored, size, 2)
            targets = rec["material"]
            material = ([m.replace(TOKEN, salt or "tokensal") for m in targets] if isinstance(targets, list)
                        else targets.replace(TOKEN, salt or "tokensal"))
            body, info = SM.convert(stub, geometry, material, omit=rec.get("omit", ()),
                                    two_sided=rec.get("two_sided", ()))
            if rec.get("two_sided") or rec.get("omit"):
                info.update(two_sided=rec["two_sided"], physics_only=rec.get("omit", ()))
            stem = lwo[:-len(".lwo")] if lwo.endswith(".lwo") else lwo
            rel = cooked(f"cooked/model/mods/{salt or 'tokensal'}/{stem}.bmodel")
            # without a salt the model is kept beside the contribution for the record (as the rocket's binaries are)
            path = (contrib / "binaries" if salt else contrib.parent / "fx-model-binaries-pending") / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            rows.append({"model": rec["eternal"], "carried": bool(salt), "out": rec["out"], "path": rel, "material": material, **info})
        return rows

    # ------------------------------------------------------------ particle meshes
    #: the engine opens ``generated/<name>.pmodel``; the game's own archive splits a longer name with a slash
    PMODEL_NAME_MAX = 80

    def particle_model(self, lwo: str) -> str | None:
        """The mesh a particle stage draws per particle, carried as the mod's own (``mods/{{salt}}/<name>.lwo``), or
        None with the reason recorded when it has no 2016 form here."""

        rec = self.particle_models.get(lwo)
        if rec is None:
            rec = self.particle_models[lwo] = {"eternal": lwo}
            row = self.ctx.src.asset(lwo) or self.assets.particle_model(lwo)
            if row is None or row.get("asset_type") != "staticParticleModel" or row.get("status") != "extracted":
                rec["skip"] = "the particle mesh is not in the Eternal inventory"
            else:
                from mounts.doom_eternal.eternal.read import staticmodel as SM

                try:
                    rec["blob"], rec["info"] = SM.particle_model(self.assets.read(row["body"]))
                except SM.StaticModelError as exc:
                    rec["skip"] = str(exc)
                stem = lwo[:-len(".lwo")] if lwo.endswith(".lwo") else lwo
                if "skip" not in rec and len(f"generated/mods/tokensal/{stem}.pmodel") > self.PMODEL_NAME_MAX:
                    rec["skip"] = "its file name is longer than the engine's unsplit resource names"
                rec["out"] = lwo
            if "skip" in rec:
                self.failures.append({"particle model": lwo, "cause": rec["skip"]})
        return None if "skip" in rec else PREFIX + rec["out"]

    def _write_particle_models(self, contrib: Path, salt: str | None) -> list[dict]:
        from mounts.sdk.doom2016.modfolder.names import cooked

        rows = []
        for lwo, rec in self.particle_models.items():
            if "skip" in rec:
                rows.append({"model": lwo, "carried": False, "reason": rec["skip"]})
                continue
            stem = lwo[:-len(".lwo")] if lwo.endswith(".lwo") else lwo
            rel = cooked(f"generated/mods/{salt or 'tokensal'}/{stem}.pmodel")
            path = (contrib / "binaries" if salt else contrib.parent / "fx-model-binaries-pending") / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(rec["blob"])
            rows.append({"model": lwo, "carried": bool(salt), "out": rec["out"], "path": rel, **rec["info"]})
        return rows

    def _decoder(self):
        from mounts.doom_eternal.eternal.read.archives import OodleKrakenDecoder
        from mounts.sdk.local_paths import resolve_local_path

        return OodleKrakenDecoder(str(Path(resolve_local_path("ETERNAL_INSTALL")) / "oo2core_8_win64.dll"))

    # ------------------------------------------------------------ decals
    # 2016 decal keys an Eternal decal material's Parms carry over (same names in both games)
    DECAL_PARMS = ("decalsthresholdblend", "decalssmoothnessopacity", "decalsnormalsopacity", "decalsalbedoopacity")
    DECAL_SLOTS = (("decalalbedo", "decaldiffusemap"), ("decalspecular", "decalspecularmap"),
                   ("decalnormal", "decalbumpmap"))

    def _decal_image(self, file_path: str, slot: str) -> str | None:
        """An Eternal decal image as a 2016 decal-atlas image: BC7 blocks carried
        as they are (every Eternal decal image is BC7; all 1,237 installed 2016
        decal-atlas images are BC7, filter 5, mips down to 4 x 4)."""

        from mounts.sdk.doom2016.image import bimage as B

        out = clean(file_path).lower()
        if out in self.decal_images:
            return out
        row = self.assets.image(file_path, f"mtlkind={slot}")
        if row is None:
            self.failures.append({"image": file_path, "cause": "in no Eternal archive"})
            return None
        fmt = row.get("image", {}).get("format")
        if fmt is None:
            from mounts.doom_eternal.eternal.rules.texture import parse_bim_stub

            fmt = parse_bim_stub(self.assets.read(row["body"]))[0]["textureFormat"]
        if fmt not in (23, 35, 41):
            self.failures.append({"image": row["name"], "cause": f"decal image format {fmt} is not BC7"})
            return None
        im = B.Bimage(source_file_time=0x11111111, width=0, height=0,
                      fmt_block=bytes([B.FMT_BC7, 0, 0, 0, 5, 0, 0, 0, 0, 0]))
        for m in row.get("mips", []):
            if m.get("status") != "extracted" or m["w"] < 4 or m["h"] < 4:
                continue
            im.mips.append(B.BimageMip(level=len(im.mips), dest_z=0, width=m["w"], height=m["h"],
                                       data=self.assets.read(m["decoded"])))
        if not im.mips:
            self.failures.append({"image": row["name"], "cause": "no decal mip of at least 4 x 4"})
            return None
        im.width, im.height = im.mips[0].width, im.mips[0].height
        blob = B.serialize(im)
        if B.serialize(B.parse(blob)) != blob:
            raise ValueError(f"decal image {out} does not round-trip")
        self.decal_images[out] = {"name": out, "eternal": row["name"], "blob": blob,
                                  "size": f"{im.width}x{im.height}", "mips": len(im.mips)}
        return out

    #: Eternal's blood decals take their colour from the blood reference image (decalalbedo
    #: textures/system/pbr_ref/blood_color_enemies on every blood splatter and pool the first two demons use)
    BLOOD_ALBEDO = "textures/system/pbr_ref/blood"

    def _stock_blood_decal(self, name: str, parms: dict) -> str | None:
        """DOOM 2016's own blood decal for an Eternal blood decal (one whose albedo is Eternal's blood reference
        colour): blood colour, splatters and pools are borrowed from 2016 (owner, 2026-11-16;
        doom2016.decls.blood.blood_decal_for); None for any other decal, or when the installed game lists none."""
        node = parms.get("decalalbedo")
        path = unquote(node.scalar("filePath")) if node is not None and node.is_block else None
        if not path or not path.lower().startswith(self.BLOOD_ALBEDO):
            return None
        from mounts.sdk.doom2016.decls.blood import blood_decal_for, stock_blood_decals
        if not hasattr(self, "_stock_blood_names"):
            self._stock_blood_names = stock_blood_decals(getattr(self.ctx, "stock", None))
        return blood_decal_for(name, self._stock_blood_names)

    def _stock_impact_decal(self, name: str) -> str | None:
        """DOOM 2016's own pre-baked atlas impact decal for an Eternal ``effect/decal/impact/`` material.

        Stock DOOM 2016 impact decals under ``textures/effects/decals/impacts/`` already carry baked
        ``decalsatlas*scalebias`` entries in the engine's deferred decal atlas, preventing
        ``Null decal passed in to idDeferredDecalManager::AddDecalFromPoint`` at projectile impact."""
        low = name.lower()
        prefix = "effect/decal/impact/"
        if not self.stock_impact_decals or not low.startswith(prefix):
            return None
        stock = getattr(self.ctx, "stock", None)
        if stock is None:
            return None
        leaf = low[len(prefix):]
        candidates = [f"textures/effects/decals/impacts/{leaf}"]
        if "_med_0" in leaf:
            candidates.append(f"textures/effects/decals/impacts/{leaf.replace('_med_0', '_med_')}")
        if "_sm_0" in leaf:
            candidates.append(f"textures/effects/decals/impacts/{leaf.replace('_sm_0', '_sm_')}")
        for cand in candidates:
            if stock.has_name(cand, "material"):
                return cand
        return None

    def decal(self, name: str) -> str | None:
        """``mods/{{salt}}/<name>`` for an Eternal decal material (template
        decal_albedo_specular): 2016's decal material form (the stock blood and
        bullet-hole decals: decaldiffusemap, decalspecularmap, decalbumpmap and
        the opacity parameters) naming this mod's own decal-atlas images.  The
        engine packs those images into its decal atlas when it loads the
        material and writes the atlas scale-bias itself (VK 0x1416c7420 /
        GL 0x1416c8100), so the text's scale-bias is zero."""

        if name in self.decals:
            rec = self.decals[name]
            return rec["stock"] if rec.get("stock") else PREFIX + name
        stock_impact = self._stock_impact_decal(name)
        if stock_impact:
            self.decals[name] = {"out": None, "stock": stock_impact, "images": {}, "template": "stock_impact"}
            return stock_impact
        try:
            template, parms, _passes = self._merged(name)
        except KeyError:
            self.failures.append({"material": name, "cause": "decal material in no Eternal archive"})
            return None
        stock = self._stock_blood_decal(name, parms)
        if stock:
            self.decals[name] = {"out": None, "stock": stock, "images": {}, "template": template}
            return stock
        lines = ["{"]
        for key in self.DECAL_PARMS:
            node = parms.get(key)
            if node is None:
                continue
            v = num(node.value) if not node.is_block else num(node.scalar("x"))
            if v is not None:
                lines.append(f"{key}\t{v:.6f}")
        images = {}
        for eslot, key in self.DECAL_SLOTS:
            node = parms.get(eslot)
            path = unquote(node.scalar("filePath")) if node is not None and node.is_block else None
            if not path:
                continue           # a normal-only decal (template/decal), as 938 stock decals are
            img = self._decal_image(path, eslot)
            if img is None:
                return None
            images[eslot] = img
            lines.append(f'{key}\t"{PREFIX}{img}.tga"')
        if not images:
            self.failures.append({"material": name, "cause": "decal material names no image"})
            return None
        body = "\n".join(lines) + "\n" + TAIL + "}\n"
        self.decals[name] = {"out": name, "text": body, "images": images, "template": template}
        self.materials[name] = {"out": name, "text": body, "program": "decal", "image": images,
                                "template": template or "", "kind": "decal",
                                "notes": ["own decal-atlas images (generated/decalatlas/mods/<salt>/...)"]}
        return PREFIX + name

    # ------------------------------------------------------------ output
    def write(self, contrib: Path, salt: str | None) -> dict:
        n_bytes = 0
        for rec in self.materials.values():
            text = rec["text"]
            if salt:
                text = text.replace(PREFIX, f"mods/{salt}/")
            path = contrib / "decls" / "material" / (rec["out"] + ".decl")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        for rec in self.images.values():
            path = contrib / "images" / (rec["name"] + ".bimage")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(rec["blob"])
            n_bytes += len(rec["blob"])
        for rec in self.decal_images.values():
            path = contrib / "decalatlas" / (rec["name"] + ".bimage")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(rec["blob"])
            n_bytes += len(rec["blob"])
        fx_models = self._write_fx_models(contrib, salt)
        return {
            "fx_models": fx_models,
            "particle_models": self._write_particle_models(contrib, salt),
            "materials": len(self.materials),
            "images": len(self.images),
            "image_bytes": n_bytes,
            "by_program": dict(collections.Counter(r["program"] for r in self.materials.values())),
            "rows": [{"material": PREFIX + r["out"], "program": r["program"], "image": r["image"],
                      "eternal_template": r["template"], "notes": r["notes"]} for r in self.materials.values()],
            "image_rows": [{"image": PREFIX + r["name"] + ".tga", "eternal": r["eternal"], "rule": r["rule"],
                            "size": f"{r['width']}x{r['height']}", "mips": r["mips"], "bytes": len(r["blob"])}
                           for r in self.images.values()],
            "board_materials": list(self.board.values()),
            "decals": [{"material": PREFIX + r["out"], "images": r["images"]} for r in self.decals.values()
                       if not r.get("stock")],
            "stock_blood_decals": {k: r["stock"] for k, r in sorted(self.decals.items()) if r.get("stock")},
            "decal_images": [{"image": PREFIX + r["name"] + ".tga", "eternal": r["eternal"], "size": r["size"],
                              "mips": r["mips"], "bytes": len(r["blob"])} for r in self.decal_images.values()],
            "failures": self.failures,
        }


__all__ = ["Effects", "StockMaterials", "LIGHT_MATERIALS", "UBER_PROGRAM"]
