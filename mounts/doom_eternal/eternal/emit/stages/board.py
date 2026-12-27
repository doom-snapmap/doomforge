"""The virtual-texture board, the board materials, the stand-in and effect images.

A stage of the Eternal emit: methods of :class:`doomforge.eternal.emit.emitter.Emitter`, moved verbatim
from the one-file emitter (DFA step 8)."""

from __future__ import annotations

from ..base import (  # noqa: F401 - the names the stage methods use, as in the one-file emitter
    dataclasses,
    hashlib,
    json,
    os,
    re,
    shutil,
    tempfile,
    time,
    Path,
    Any,
    Iterable,
    Mapping,
    BLOCK_KEY,
    folder_salt,
    new_salt,
    read_existing,
    render,
    store_salts,
    NameMap,
    clean_image_name,
    cooked,
    StockIndex,
    P,
    REPO,
    RECIPE_SCHEMA,
    REPORT_SCHEMA,
    _IMAGE_SLOTS,
    _MATERIAL_TAIL,
    CONDUCTOR,
    EmitError,
    Carried,
    _sha,
    _MappedFile,
    _read_object,
    fallback_bimage,
    _layout_images,
    load_recipe,
    _doom_root,
    _append_list_item,
    WOUND_LAYER_KEYS,
    is_wound_layer,
    strip_wound_layer_keys,
    _lua_value,
    destructibles_lua,
)
from mounts.sdk.core.decl.decltext import unquote


def _resized(plane, width: int, height: int):
    """A 2-D float plane resized to ``width`` x ``height`` by area (a map's coverage weights at its own size)."""
    import numpy as np
    from PIL import Image

    if plane.shape == (height, width):
        return plane
    return np.asarray(Image.fromarray(np.asarray(plane, np.float32), "F").resize((width, height), Image.BOX),
                      np.float64)


def sphere_opt_out(kind: str, cut_by_masks: bool) -> dict:
    """The keys that take a board material out of the engine's wound-sphere cut: for a demon whose models are cut
    by its baked wound masks (its wounds hide baked cells and show mesh kits), every body and wound material
    (doomforge.eternal.rules.gore.build.CUT_MODEL_KEYS: prezdrawwound, usewoundclip 0). Read: the engine's wound
    pre-pass clips a surface by the open wounds' spheres at the decl default usewoundclip 1, so a wound material
    on a surface shown from the start (a pre-cut kill body's cut caps, outside its Gore kit) drew nothing outside
    an open sphere (read: the cut caps and the cut model's kit surfaces carry <demon>_cs and gorekit, wound-kind board rows; the demon's other wound layer already wrote usewoundclip 0). R-LV1. A gib piece (its own entity, no gore) keeps its form."""
    from mounts.doom_eternal.eternal.rules.gore.build import CUT_MODEL_KEYS

    return dict(CUT_MODEL_KEYS) if cut_by_masks and kind in ("body", "wound") else {}


def _share_body_pages(members):
    """A pinned plan can omit a mesh material another member already bakes.

    Use that body's existing placement everywhere it is drawn. Leave every
    explicit binding intact so the pack still rejects conflicting materials.
    """
    body = {}
    for member in members:
        for key, row in member.vt_materials.items():
            if row.get("kind") == "body":
                body.setdefault(key, row)
    for member in members:
        for materials in member.mesh_materials.values():
            for name in materials:
                key = name.lower()
                if key in body:
                    member.vt_materials.setdefault(key, body[key])


def _bind_board_materials(members, manifest, names, family):
    """Bind the layout and shader inputs of the page selected by family.merge.

    A shared surface can have a pinned wound layout and a later automatically
    inferred body layout. Mixing the first page with the second layout would
    generate two shaders for the same material.
    """
    by_part = {m["name"]: m for m in manifest["materials"]}
    selected = {}
    for member in members:
        demon = member.recipe["demon"]
        for m in member.vt_layout["materials"]:
            page = names[demon, m["name"]]
            binding = selected.setdefault(page, dict(by_part[page], part=m["name"], layout=m, image_owner=demon))
            member.vt_materials[m["material"].lower()] = binding
        member.vt_family = family
    _share_body_pages(members)


class BoardStage:
    def _board_source(self, row):
        """The selected layout owns its relative wound PNGs and fallback inventory."""
        owner = row.get("image_owner")
        pack = getattr(self, "pack", None)
        if not owner or not pack or owner == self.recipe["demon"]:
            return self
        return next(member for member in pack.members if member.recipe["demon"] == owner)

    # ---------------------------------------------------------- images
    def _cook_image(self, image_name: str, reason: str, max_dim: int | None = None,
                    prefer: str | None = None, *, inventory=None) -> str | None:
        """Cook one inventory image, carried at its salted path; with
        ``max_dim`` only the mips at most that size are kept (a fallback image).
        An image the inventory lacks is read from the Eternal archives
        (``prefer``: the variant option to pick, e.g. ``mtlkind=albedo``)."""
        from mounts.sdk.doom2016.image import bimage as B
        from mounts.doom_eternal.eternal.rules import texture as T

        asset = (self.by_name if inventory is None else inventory).get(clean_image_name(image_name).lower())
        if not asset and prefer:
            asset = self._eternal_assets().image(image_name, prefer)
        if not asset:
            self._fail(image_name, f"no such image in the inventory ({reason})")
            return None
        if asset["status"] not in ("extracted", "extracted-partial"):
            self._fail(asset["name"], f"inventory status {asset['status']} ({reason})")
            return None
        name = clean_image_name(asset["name"])
        if max_dim:
            name = f"vt/fallback/{max_dim}/{name}"
        target = self.names.image_path(name)
        if target.lower() in self.files:
            return self.names.raw_name(name)
        try:
            chain = tuple(
                (mip["w"], mip["h"], _read_object(mip["decoded"]))
                for mip in asset.get("mips", [])
                if mip.get("status") == "extracted"
            )
            stub = _read_object(asset["body"])
            if asset["status"] == "extracted-partial":
                header, mips, _ = T.parse_bim_stub(stub)
                first = header["minMip"]
                levels = [m["level"] for m in asset["mips"] if m.get("status") == "extracted"]
                if not 0 < first <= header["streamDBMipCount"] or levels != list(range(first, len(mips))):
                    raise ValueError("missing image levels outside the authored minimum mip")
                self.report.setdefault("minimum_mips", {})[asset["name"]] = first
            body = T.cook_from_bytes(stub, chain)
            if B.serialize(B.parse(body)) != body:
                raise ValueError("bimage round-trip differs")
            if max_dim:
                body = fallback_bimage(body, max_dim)
        except Exception as exc:  # recorded, the material lane decides
            cause = exc.__cause__ or exc
            self._fail(asset["name"], f"image conversion failed: {cause!r}")
            return None
        self.names.add(name)
        self._put(Carried(target, body, "image", "fallback" if max_dim else "converted", asset["name"]))
        return self.names.raw_name(name)

    def _material2_parms(self, material: str) -> dict[str, str]:
        asset = self.by_name.get(f"generated/decls/material2/{material}.decl".lower())
        if not asset:
            return {}
        return self._material2_slots(_read_object(asset["body"]).decode("utf-8", "replace"))

    @staticmethod
    def _material2_slots(text: str) -> dict[str, str]:
        parms: dict[str, str] = {}
        for slot, path in re.findall(r"\b(\w+)\s*=\s*\{\s*filePath\s*=\s*\"([^\"]+)\"", text):
            parms.setdefault(slot.lower(), path)
        return parms

    # ---------------------------------------------------------- virtual textures
    def _virtual_textures(self) -> None:
        """The demon's board as a family of its own: planned (_board_plan) and baked (_bake_board) under
        ``mods/<salt>/<slots.vt_family>``. The materials follow in _materials. A pack bakes its members' plans
        into one family instead (doomforge.eternal.emit.pack)."""

        if self._board_plan() is None:
            return
        self._bake_board([self], f"mods/{self.salt}/{self.recipe['slots']['vt_family']}")

    def _board_plan(self):
        """This demon's board, planned: its layout (``vt.layout``) without the rows nothing of the demon draws,
        its Eternal images decoded (cached; they do not depend on the salt), and DOOM Eternal's multilayer and
        ember materials sized and placed inside the demon's own squares (doomforge/eternal/rules/board/multilayer.py
        plan_layout). None when the recipe has no board. Sets ``_planned`` (the layout, image paths absolute),
        ``_ml_rows``, ``vt_layout`` and ``vt_images``."""

        spec = self.recipe.get("vt")
        if spec is None:
            self._planned = None
            return None
        from mounts.sdk.doom2016.vt import family as VF
        from mounts.doom_eternal.eternal.read import images as VI
        from mounts.doom_eternal.eternal.rules.board import layout as BL, multilayer as ML
        from mounts.doom_eternal.eternal.read.decls import EternalDecls

        self._ml_images = ML.Images(cache=str(self.cache.parent / "vt-ml-mips"))
        self._ml_decls = (ML.Decls.eternal() if "layout" in spec
                          else ML.Decls.from_inventory(EternalDecls(self.inventory_path)))
        materials = {name for names in self.mesh_materials.values() for name in names}
        layout = self._layout_drawn(BL.read(self.recipe, REPO, materials, self._ml_decls, self._ml_images))
        from mounts.doom_eternal.eternal.rules.board import blend

        # A pinned layout can predate support for a blend pass. Keep its mesh UVs and
        # let the blend program draw it independently of the board's opaque lighting.
        standalone = {m for m in materials if blend.program(self._material2_view(m, tracked=False))}
        layout["materials"] = [m for m in layout["materials"] if m["material"] not in standalone]
        images = self.cache / "vt-images"
        wanted = sorted(_layout_images(layout))
        if not all((images / name).is_file() for name in wanted):
            self.log(f"vt: decoding Eternal images into {images}")
            VI.decode_sources(layout["sources"], str(images), log=lambda *a: None)
        missing = {name for name in wanted if not (images / name).is_file()}
        if missing:
            # an image the Eternal install does not hold: the row is drawn without it (the slot's constant,
            # doomforge.eternal.rules.board.slots), never refused
            for m in layout["materials"]:
                for k in ("albedo", "normal", "specular", "smoothness", "sss", "emissive_mask", "blood"):
                    if m.get(k) in missing:
                        self._degrade(m.get("material") or m["name"],
                                      f"the Eternal install gave no image {m[k]} for its {k}: drawn without it")
                        del m[k]
                if m.get("emissive"):
                    keep = [i for i in m["emissive"] if (i if isinstance(i, str) else i[0]) not in missing]
                    if len(keep) != len(m["emissive"]):
                        self._degrade(m.get("material") or m["name"],
                                      "the Eternal install gave no image for one of its emissive maps: drawn without it")
                        m["emissive"] = keep
        # DOOM Eternal's multilayer materials (doomforge/eternal/rules/board/multilayer.py): every board material whose Eternal material
        # resolves MATERIAL_IS_MULTILAYER is drawn from Eternal's blend at the blend's own density (or the layout's
        # size decision); its decls and layer images come from the DOOM Eternal install, decoded once into a cache
        # every demon shares
        self.vt_images = images
        self.vt_layout = layout
        planned, rows = ML.plan_layout(VF.absolute_images(layout, str(images)), self._ml_decls, self._ml_images,
                                       log=lambda *a: None)
        self._planned, self._ml_rows = planned, rows
        for path, why in sorted(getattr(self._ml_images, "absent", {}).items()):
            self._degrade(path, f"a layer image the Eternal install does not give ({why}): its slot reads the default")
        return planned

    def _layout_drawn(self, layout: dict) -> dict:
        """The layout without the rows nothing of the demon draws: a page-owning row is kept when a carried mesh
        names its material, when a kept row draws its pages (``pages_of``), or when it is of a kind a
        contribution's models name (gib pieces, the projectile) and the recipe has contributions to come. A row
        left out costs no pages; the report says which (``degraded``)."""

        named = {m.lower() for ms in self.mesh_materials.values() for m in ms}
        contribs = bool(self.recipe.get("generators")) or bool(self.contribs)

        def drawn(m):
            return ((m.get("material") or "").lower() in named
                    or (contribs and m.get("kind") in self._CONTRIB_KINDS))

        rows = layout["materials"]
        keep = {m["name"] for m in rows if drawn(m)}
        keep |= {m["pages_of"] for m in rows if m.get("pages_of") and m["name"] in keep}
        out = dict(layout)
        out["materials"] = [m for m in rows if m["name"] in keep]
        for m in rows:
            if m["name"] not in keep:
                self._degrade(m.get("material") or m["name"],
                              "the board layout names it but no carried model draws it: left off the board")
        return out

    def _bake_board(self, members, family: str) -> None:
        """Bake one family for the planned boards of ``members`` (emitters, in the pack's order; ``self`` is the
        first): the plans merged into one layout (doomforge.doom2016.vt.family: a material several members name
        placed once, each member's rows a block of whole pages), baked under ``family``, validated (member, pages,
        coverage, names, and every page through the game's decoder on both renderers against the baked composite)
        and carried by ``self``. Every member gets its ``vt_materials`` rows."""

        from mounts.sdk.doom2016.vt import family as VF
        from mounts.doom_eternal.eternal.rules.board import bake as VB
        from mounts.doom_eternal.eternal.rules.board import validate as VV

        spec = self.recipe["vt"]
        merged, names, placement = VF.merge([(m.recipe["demon"], m._planned) for m in members], family)
        work = Path(tempfile.mkdtemp(prefix="vt-", dir=self._scratch()))
        self._vt_work = work
        renderers = tuple(spec.get("renderers", ("vulkan", "opengl")))
        ml_rows = [row for m in members for row in m._ml_rows]
        manifest, kept, comp = VB.bake(merged, str(work / "out"), jobs=int(spec.get("jobs", 8)),
                                       log=lambda *a: None, images=str(self.vt_images), family=family,
                                       multilayer=True, ml_images=self._ml_images, ml_decls=self._ml_decls,
                                       work=str(work / "composite"), keep_planes=True)
        planned = json.loads((work / "out" / "layout.json").read_text(encoding="utf-8"))
        rows = []
        try:
            for mem in manifest["members"]:
                rel = mem["member"]
                expected = f"virtualtextures/{family}_sq{mem['square']}.mega2"
                if rel != expected:
                    raise EmitError(f"vt: the baker wrote {rel}, the product serves {expected}")
                path = work / "out" / rel
                check = VV.validate(str(path), images=str(self.vt_images), renderers=renderers,
                                    threshold=float(spec.get("psnr", 25.0)), log=lambda *a: None,
                                    lay=planned, levels=kept[mem["square"]])
                if not check["ok"]:
                    raise EmitError("vt: the baked family fails validation: " + "; ".join(check["errors"][:5]))
                body = _MappedFile(path)        # a large board's member is gigabytes: carried from its file
                self._put(Carried(rel, body, "vt", "vt", spec.get("layout", "source mesh materials")))
                rows.append({
                    "square": mem["square"], "member": rel, "member_bytes": len(body),
                    "member_sha256": body.sha256(), "pages": mem["pages"],
                    "pages_per_level": mem["pages_per_level"],
                    "validation": {
                        "renderers": {r: {k: v for k, v in row.items() if k != "worst"}
                                      for r, row in check["renderers"].items()},
                        "stream_bytes_max": check["stream_bytes_max"],
                    },
                })
        finally:
            import gc

            del kept
            gc.collect()        # the composite files are mapped until their arrays are gone
            shutil.rmtree(work / "composite", ignore_errors=True)
        _bind_board_materials(members, manifest, names, family)
        first = rows[0]
        report = {
            "family": family,
            "member": first["member"],
            "member_bytes": sum(m["member_bytes"] for m in rows),
            "member_sha256": first["member_sha256"],
            "pages": manifest["pages"],
            "pages_per_level": manifest["pages_per_level"],
            "members": rows,
            "multilayer": ml_rows,
            "materials": [m["material"] for member in members for m in member.vt_layout["materials"]],
            "validation": first["validation"],
        }
        if len(members) > 1:
            report["placement"] = placement
        for member in members:
            member.report["virtual_texture"] = report if member is self else {
                "family": family, "in": self.recipe["demon"],
                "materials": [m["material"] for m in member.vt_layout["materials"]]}

    def _eternal_assets(self):
        """The Eternal archives beyond the inventory (doomforge.eternal.read.assets,
        its own content-addressed cache): a board material whose material2 decl and
        images the TY1 inventory never followed (the rocket)."""

        if getattr(self, "_assets", None) is None:
            from mounts.doom_eternal.eternal.read.assets import EternalAssets
            from mounts.doom_eternal.eternal.read.decls import EternalDecls

            # in this emit's cache (the demon's by default, the --cache folder otherwise)
            self._assets = EternalAssets(EternalDecls(self.inventory_path), cache=Path(self.cache) / "eternal_assets",
                                         log=lambda *a: None)
        return self._assets

    def _material2_text(self, material: str) -> str:
        asset = self.by_name.get(f"generated/decls/material2/{material}.decl".lower())
        if asset:
            return _read_object(asset["body"]).decode("utf-8", "replace")
        return self._eternal_assets().decl_text("material2", material) or ""

    def _blood_blend(self, material: str, png: str, images=None) -> str | None:
        """2016's woundbloodblend image from Eternal's woundcapblood image: the
        stock blends are grey masks (mancubus_body_blood, cyberdemon_wound_blood_blend);
        Eternal's keep red at 255 and carry the level in green (characteropaque: ``woundcap > 0`` takes the blood
        level from ``woundcapblood.g``, 1 = full blood; R-G4R). 2016 reads the blend's RED as the blood sphere mask
        of APPLY_GORE_WOUND (skinvmtrwounds: ``woundBloodBlend.x``), in the other sense: 0 is the most blood
        (``sat(3 w)``), 1 the least (``sat(3 (w - 0.5))``) (decls/renderprogs/includes/gore.inc, read). So the mask
        is 1 - green on all three channels (GAPS-A gap 5, R-LK1; the channel and sense read, the curve between the
        two ends inferred). An image Eternal stores in an _SRGB format (a wound layer's cap blood is bc7srgb; a gun's
        bc3 one is not) is read decoded, so its level is decoded before it is turned (images.json's format); 2016's
        BC1 blend is read as it is stored. Cooked BC1 at Eternal's size."""

        from mounts.sdk.doom2016.image import bimage as B
        from PIL import Image

        images = self.vt_images if images is None else images
        path = Path(images) / png
        if not path.is_file():
            self._fail(png, f"no decoded woundcapblood image for {material}")
            return None
        img = Image.open(path).convert("RGBA")
        from mounts.doom_eternal.eternal.rules.board.bake import _png_srgb
        srgb = _png_srgb(images, png)     # Eternal's format of the image: an _SRGB one is read decoded

        def turned(v: int) -> int:
            c = v / 255.0
            level = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) if srgb else c
            return int(round(255 * (1.0 - level)))
        g = img.getchannel("G").point(turned)
        grey = Image.merge("RGBA", (g, g, g, Image.new("L", img.size, 255)))
        pixels = grey.get_flattened_data()
        body = B.cook(pixels, img.size[0], img.size[1], fmt=B.FMT_BC1)
        body = body if isinstance(body, bytes) else B.serialize(body)
        name = clean_image_name(material.rsplit("/", 1)[0] + "/" + png[:-len(".png")] + "_blend.tga")
        self.names.add(name)
        self._put(Carried(self.names.image_path(name), body, "image", "vt", png))
        return self.names.raw_name(name)

    def _vt_material(self, material: str, row: Mapping[str, Any]) -> None:
        """The lit demon material on the family: doomforge/doom2016/vt/material.py's form
        (the program stock demons use for the layout's kind of surface, the
        shipped Cyberdemon and archvile_wounds subsurface parameters,
        ``packedspec 1``, Eternal's emissive colour and scale, blood colour and
        wound-cap blood) naming the salted images this folder carries."""

        from mounts.doom_eternal.eternal.rules.gore.build import BLOOD_KEYS, CUT_MODEL_KEYS
        from mounts.sdk.doom2016.vt import material as VM

        spec = self.recipe["vt"]
        lay = row.get("layout", {})
        source_mat = lay.get("source_material") or material
        text2 = self._material2_text(source_mat)
        parms: dict[str, str] = {}
        for slot, path in re.findall(r"\b(\w+)\s*=\s*\{\s*filePath\s*=\s*\"([^\"]+)\"", text2):
            parms.setdefault(slot.lower(), path)
        family = self.vt_family
        fallback = int(spec.get("fallback_max", 128))
        maps: dict[str, str] = {}
        for slot, key in (("albedo", "diffusemap"), ("normal", "bumpmap"), ("specular", "specularmap"),
                          ("smoothness", "powermap")):
            # the material's own image for the slot; else the one its template chain gives under the template's own
            # parm name (an eye's eyealbedomap; doomforge.eternal.rules.board.slots); else the slot's constant. A
            # material with no image for a slot is drawn with what it has, never refused
            source = parms.get(slot) or self._slot_image(source_mat, slot)
            name = self._cook_image(source, f"{slot} fallback of {material}", max_dim=fallback,
                                    prefer=f"mtlkind={slot}") if source else None
            if not name:
                name = self._constant_image(slot)
                self._degrade(material, f"no {slot} image: the material form names the slot's constant "
                                        "(doomforge.eternal.rules.board.slots.ABSENT)")
            maps[key] = name
        kind = row.get("kind") or ("wound" if row["part"] in spec.get("wounds", ["wounds"]) else "body")
        layer = is_wound_layer(material, kind)
        # A wound layer writes no bloom keys (stock form) only when its pages carry no emissive mask: the program
        # adds bloommaskscale * mask^2 * bloomcolor for every texel either way, at the renderparm decls' defaults 8
        # and white when the material names neither (G3: the woundglow baked there glowed white). A wound layer with
        # Eternal's own bloommaskmap (<demon>_wounds_e: 0.7 % of its texels) writes its colour and scale.
        emissive = bool(row.get("emissive"))
        bloom = parms.get("bloommaskmap", "")
        if emissive and bloom and not bloom.startswith("textures/system/constant_color/"):
            name = self._cook_image(bloom, f"emissive fallback of {material}", max_dim=fallback,
                                    prefer="mtlkind=bloommask")
            if name:
                maps["bloommask"] = name
        if emissive and "bloommask" not in maps:
            maps["bloommask"] = "_black"      # the pages carry the mask; the key only names the fallback
        # a second material on another's pages (pages_of: a gib piece) whose own Eternal material names no
        # bloommaskmap draws that owner's mask too; it is written with bloommaskscale 0 (leaving the key out would
        # be the decl default 8): <demon>_gun_destructable has no emissive in Eternal, the gun's lights do not glow
        # on its pieces
        unlit = emissive and bool(row.get("pages_of")) and (not bloom or bloom.startswith("textures/system/constant_color/"))
        sss = None
        mask = parms.get("sssmask", "")
        owner = self._board_source(row)
        if mask and not layer and not mask.startswith("textures/system/constant_color/") and owner.by_name.get(clean_image_name(mask).lower()):
            sss = self._cook_image(mask, f"subsurface fallback of {material}", max_dim=fallback, inventory=owner.by_name)
        blood = self._blood_blend(material, lay["blood"], owner.vt_images) if lay.get("blood") else None
        # an Eternal isember material's whole wound block (the cap's charcoal, its embers, the blood's specular and
        # smoothness; doomforge/eternal/rules/board/multilayer.py Blend._ember) is baked into its own pages: Eternal draws no blood colour on
        # it, so 2016's wound program must add none either (woundtexture with a zero alpha makes APPLY_GORE_WOUND's
        # mask 0 for any woundbloodblend), and its pages are lit at the scale the bake divided the ember by
        ember = bool(row.get("ember"))
        ember_keys = {}
        if ember and row.get("ember_cap"):
            blood = None
            ember_keys["woundtexture"] = self._no_wound_texture(material)
        bc = re.search(r"bloodcolor\s*=\s*\{([^}]*)\}", text2)
        bloodcolor = None
        if bc:
            comp = dict(re.findall(r"\b([xyz])\s*=\s*([-0-9.e]+)", bc.group(1)))
            bloodcolor = [float(comp.get(c, 0.0)) for c in "xyz"]
        # a body of a model cut by its baked wound masks opts out of the sphere cut, pre-pass included
        # (doomforge.eternal.rules.gore.build.CUT_MODEL_KEYS); so does a wound material of such a demon: its surfaces
        # are shown and hidden by the mesh kits and the baked cells, never by spheres, and a surface the model shows
        # from the start (a pre-cut kill body's cut caps: Eternal's <demon>_cs and gorekit materials on the
        # *_csbase cap surfaces outside the Gore kit) would otherwise be clipped away by the wound pre-pass at the
        # decl default usewoundclip 1, leaving a hole through the body (R-LV1, the owner's see-through kills)
        keys = dict(BLOOD_KEYS.get(row["part"], {}), **sphere_opt_out(kind, bool(self.gore_hides)))
        keys.update(ember_keys)
        look = None
        if row.get("program"):
            # DOOM Eternal's multilayer material as a layered look (Graphics SDK, doom2016/graphics): its pages are
            # layer 0's (packedspec 0), the look carries the blend; the product picks the program
            look = self._program_look(material, row["program"], VM.KINDS[kind][0] == "skinvmtrwounds")
            keys["packedspec"] = "0.000000"
        programs = dict(zip(("ambientprogram", "shadowprogram", "zprepassprogram"), VM.KINDS[kind][:3]))
        programs.update({k: v for k, v in keys.items() if k in programs})
        # the scale the board's pages are lit at (doomforge/eternal/rules/board/bake.py manifest): Eternal's resolved surfaceemissivescale
        # of the material, the program's emissive scale, or an ember bake's range; a layout or recipe value only for a
        # material Eternal's decls do not resolve, else characteropaque's template default 1
        if row.get("bloomscale") is not None:
            bloomscale = float(row["bloomscale"])
        else:
            bloomscale = float(lay.get("bloomscale", spec.get("bloomscale", 1.0)))
        text = VM.decl_text(
            row["part"], row["virtualmapping"], family, "", "",
            kind=kind, emissive=emissive, sss=sss, bloomcolor=row.get("bloomcolor"),
            surfacetype=lay.get("surfacetype") or self.recipe.get("surfacetype", "surftype_flesh"),
            bloomscale=0.0 if unlit else bloomscale,
            # a layered wound material carries Eternal's cap blood as every stock wound layer does (78 of the 159 stock
            # skinvmtrwounds materials name woundbloodblend, none with usesphereblood; the layered program is the
            # stock wound program with the layers added, so it reads the key the same way): Eternal draws it where
            # woundcap > 0 (the first demon's wound layer: woundcap 1), and without the key 2016 draws the default white blend, the
            # least blood (R-LK1, R-PG1 4)
            maps=maps, bloodblend=blood,
            # the blood colour is DOOM 2016's (borrowed, owner 2026-11-16): 315 of the 323 stock demon materials
            # write no bloodcolor and draw the render parm's default; Eternal's is kept in the board row only
            bloodcolor=None,
            keys=keys,
        )
        if layer:
            text = strip_wound_layer_keys(text, keep_bloom=True)
        if look is not None:
            from mounts.sdk.doom2016.graphics import layered_material_lines

            base = [ln for ln in text.splitlines()[1:-1] if not ln.startswith("ambientprogram\t")]
            text = "{\n" + "\n".join(layered_material_lines(look, base)) + "\n}\n"
        self._decl("material", material, text, "vt")
        self.board_rows.append({"material": material, "part": row["part"], "kind": kind,
                                "programs": tuple(programs.values()), "emissive": emissive,
                                "bloomcolor": row.get("bloomcolor"), "woundbloodblend": blood,
                                "eternal_bloodcolor": bloodcolor,
                                "eternal_woundcap": (lambda m: float(m.group(1)) if m else None)(
                                    re.search(r"\bwoundcap\s*=\s*\{?\s*(?:x\s*=\s*)?([-0-9.]+)", text2)),
                                "pages_of": row.get("pages_of"), "ember": ember,
                                "bloomscale": 0.0 if unlit else bloomscale})

    def _program_look(self, material: str, program: Mapping[str, Any], wounds: bool):
        """The layered look of one multilayer material (doom2016.vt.program.program_look): each Eternal image carried
        once per mod (_program_image); a constant is a value, a colour or (where a field needs an image) a
        constant image."""
        from mounts.sdk.doom2016.vt import program as ML

        notes: list[str] = []
        look = ML.program_look(program["spec"], self._ml_images, float(program["emissive_scale"]),
                               lambda image: self._program_image(image, material), wounds, notes)
        if notes:       # images past the program's two extra ones, drawn as their mean colour (never a refusal)
            self.__dict__.setdefault("_program_packed", {})[material] = notes
        return look

    # Eternal textureFormat -> DOOM 2016 bimage format for the images whose blocks are carried as they are (linear
    # BC data; 2016's GL table 0x141885353: 0x0a DXT1, 0x0b DXT5, 0x17 BPTC, 0x18 RGTC1, 0x19 RGTC2); every other image
    # (the sRGB ones) is carried as 2016 format 2 (GL_RGBA16F) holding the linear values the evaluator reads
    _PROGRAM_BLOCKS = {10: 0x0a, 11: 0x0b, 23: 0x17, 24: 0x18, 25: 0x19, 54: 0x0a}

    def _program_image(self, image: Any, material: str) -> str:
        """A program image carried in the mod: an Eternal resource (its mips down to 4 x 4, as the evaluator reads
        them) or a constant (a 4 x 4 RGBA16F image of that value). One file per image per mod."""
        import numpy as np
        from mounts.sdk.doom2016.image import bimage as B

        cache = self.__dict__.setdefault("_program_images", {})
        key = json.dumps(image)
        if key in cache:
            return cache[key]
        ims = self._ml_images
        if isinstance(image, (list, tuple)) and image and image[0] == "const":
            value = [float(x) for x in image[1]]
            stem = "ml/const_" + "_".join("%04x" % int(np.float16(v).view(np.uint16)) for v in value)
            mips = [(4, 4, np.full((4, 4, 4), value, np.float16).astype("<f2").tobytes())]
            fmt = 2
        else:
            header, chain = ims._chain(image)
            src_fmt = header["textureFormat"]
            base = image.split("$")[0].rsplit(".", 1)[0]
            tag = "$".join(t for t in image.split("$")[1:] if t.startswith("mtlkind=")).replace("mtlkind=", "")
            stem = "ml/" + base + ("_" + tag if tag else "")
            if src_fmt in self._PROGRAM_BLOCKS:
                fmt = self._PROGRAM_BLOCKS[src_fmt]
                mips = [(w, h, bytes(p)) for w, h, p in chain if w >= 4 and h >= 4]
            else:
                fmt = 2
                mips = [(int(a.shape[1]), int(a.shape[0]), np.asarray(a, np.float16).astype("<f2").tobytes())
                        for a in ims.mips(image)]
        img = B.Bimage(width=mips[0][0], height=mips[0][1], fmt_block=bytes([fmt, 0, 0, 0, 5, 0, 0, 0, 0, 0]),
                       mips=[B.BimageMip(level=i, dest_z=0, width=w, height=h, data=d)
                             for i, (w, h, d) in enumerate(mips)])
        body = B.serialize(img)
        name = clean_image_name(stem + ".tga")
        target = self.names.image_path(name)
        if target.lower() not in self.files:
            self.names.add(name)
            self._put(Carried(target, body, "image", "vt", image if isinstance(image, str) else "constant"))
        cache[key] = self.names.raw_name(name)
        return cache[key]

    def _slot_image(self, material: str, slot: str) -> str | None:
        """The image Eternal's material gives a surface slot through its inherit chain (doomforge.eternal.rules.
        board.slots), or None when the decl does not resolve or names none."""
        from mounts.doom_eternal.eternal.rules.board import multilayer as ML, slots as BS
        from mounts.doom_eternal.eternal.source import source

        decls = self.__dict__.get("_slot_decls")
        if decls is None:
            decls = self._slot_decls = ML.Decls(source("doom-eternal").read_decl)
        try:
            return BS.slot_image(ML.Material(decls, material), slot)
        except Exception:        # noqa: BLE001 - a material the install does not hold has no template to ask
            return None

    def _constant_image(self, slot: str) -> str:
        """A 4 x 4 image of the constant an absent slot reads (doomforge.eternal.rules.board.slots.ABSENT), carried
        once per mod: the name a material form writes for a map its Eternal material does not have."""
        from mounts.sdk.doom2016.image import bimage as B
        from mounts.doom_eternal.eternal.rules.board import slots as BS

        name = clean_image_name("constant/absent_%s.tga" % slot)
        target = self.names.image_path(name)
        if target.lower() not in self.files:
            body = B.cook([tuple(BS.ABSENT[slot])] * 16, 4, 4, fmt=B.FMT_BC3)
            body = body if isinstance(body, bytes) else B.serialize(body)
            self.names.add(name)
            self._put(Carried(target, body, "image", "vt", "constant"))
        return self.names.raw_name(name)

    def _no_wound_texture(self, material: str) -> str:
        """A 4 x 4 woundtexture with a zero alpha (rgb 128: no normal push) for a material whose wound block is baked
        into its pages: 2016's APPLY_GORE_WOUND mask is sat((1 - sat(b / 2) - (1 - w)) * 3) with w the tile's alpha, 0
        for w = 0 whatever the blood blend b. Cooked BC3, carried beside the material."""
        from mounts.sdk.doom2016.image import bimage as B

        name = clean_image_name(material.rsplit("/", 1)[0] + "/" + material.rsplit("/", 1)[-1] + "_nowound.tga")
        target = self.names.image_path(name)
        if target.lower() not in self.files:
            body = B.cook([(128, 128, 128, 0)] * 16, 4, 4, fmt=B.FMT_BC3)
            body = body if isinstance(body, bytes) else B.serialize(body)
            self.names.add(name)
            self._put(Carried(target, body, "image", "vt", material))
        return self.names.raw_name(name)

    def _scratch(self) -> Path:
        path = self.cache / "work"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _materials(self) -> None:
        keep = set(self.recipe["mesh_material_keep"])
        wanted = sorted({m for ms in self.mesh_materials.values() for m in ms if m not in keep})
        surfacetype = self.recipe.get("surfacetype", "surftype_flesh")
        self.board_rows: list[dict[str, Any]] = []
        for material in wanted:
            if material.lower() in self.vt_materials:
                self._vt_material(material, self.vt_materials[material.lower()])
                continue
            if self._blend_material(material):
                continue
            if self._hair_material(material, surfacetype):
                continue
            if self._pbr_gun_material(material, surfacetype):
                continue
            parms = self._material2_parms(material)
            # a material of a model read beyond the closure (doomforge.eternal.emit.stages.blade): its material2 decl
            # and images from the installed game's archives, as its model was; an image the archives lack is a degrade
            archive = material in getattr(self, "archive_materials", ()) and not parms
            if archive:
                parms = self._material2_slots(self._material2_text(material))
                for slot in list(parms):
                    if (not self.by_name.get(clean_image_name(parms[slot]).lower())
                            and self._eternal_assets().image(parms[slot], f"mtlkind={slot}") is None):
                        self._degrade(material, f"the installed game gives no image {parms[slot]} for its {slot}: "
                                                "drawn without it")
                        del parms[slot]
            lines = [
                "{",
                "ambientprogram\toutsidenonvmtr",
                "shadowprogram\tshadownonvmtr",
                f"surfacetype\t{surfacetype}",
            ]
            for slot, key in _IMAGE_SLOTS.items():
                if slot not in parms:
                    continue
                salted = self._cook_image(parms[slot], f"{slot} of {material}",
                                          prefer=f"mtlkind={slot}" if archive else None)
                if salted and key:
                    lines.append(f"{key}\t{salted}")
            text = "\n".join(lines) + "\n" + _MATERIAL_TAIL
            self._decl("material", material, text, "placeholder", "TY3 (lit demon material on virtual-texture pages)")
        self.report["materials"] = wanted

    def _blend_material(self, material: str) -> bool:
        from mounts.doom_eternal.eternal.rules.board import blend
        from mounts.doom_eternal.eternal.rules.effects.effects import Effects, StockMaterials, PREFIX

        if not blend.program(self._material2_view(material, tracked=False)):
            return False
        view = self._material2_view(material)
        program = blend.program(view)
        assets = self._eternal_assets()
        effects = Effects(None, assets, StockMaterials(self.stock, self.cache / "stock-effect-materials.json"))
        if program == "glass_refraction":
            blend.glass(effects, material, view.get("edit"))
        elif program == "ghost":
            meshes = {mesh.lower() for mesh, mats in self.mesh_materials.items() if material in mats}
            entities = [*self.recipe.get("helper_standins", {})]
            if self.kind == "enemy":
                from mounts.sdk.core import package
                entities.append(package.load(self.recipe["demon"]).source["entity"])
            blend.ghost(effects, material, view.get("edit"), blend.model_tint(assets.src, entities, meshes))
        else:
            parms = {c.key: c for c in view.find("edit", "Parms").children}
            if not effects.fx_model_material(material, blend_parms=parms):
                raise EmitError(f"{material} has no usable blend pass: {effects.failures}")
        record = effects.materials[material]
        text = record["text"]
        for stem, image in effects.images.items():
            name = stem + ".tga"
            self.names.add(name)
            target = self.names.image_path(name)
            text = text.replace(PREFIX + name, self.names.raw_name(name))
            if target.lower() not in self.files:
                self._put(Carried(target, image["blob"], "image", "converted", image["eternal"]))
            elif self.files[target.lower()].body != image["blob"]:
                raise EmitError(f"conflicting blend images at {target}")
        self._decl("material", material, text, "converted")
        self.report.setdefault("blend_surfaces", {})[material] = {
            "source": program, "program": record["program"], "notes": record["notes"]}
        return True

    def _pbr_gun_material(self, material: str, surfacetype: str) -> bool:
        """A standalone weapon or pickup material inheriting ``template/pbr_gun`` or ``template/pbr_pickup``."""
        from mounts.doom_eternal.eternal.rules.board import slots as BS

        variants = self.recipe.get("material_variants") or {}
        variant = variants.get(material) or {}
        source_mat = variant.get("source") or material
        text2 = self._material2_text(source_mat)
        if not text2:
            return False
        inh = re.search(r'\binherit\s*=\s*"([^"]+)"', text2)
        template = inh.group(1) if inh else None
        kind = variant.get("kind") or BS.template_kind(template, default="")
        if template == "template/glass_refraction_gun":
            slots = self._material2_slots(text2)
            lines = ["{", "stageprogram\tlitglassreflection", "surfacetype\tsurftype_glass"]
            for src, dest in (("glassalbedomap", "sparediffusemap"), ("glassnormalmap", "sparebumpmap"),
                              ("glasssmoothnessmap", "sparepowermap")):
                if name := slots.get(src):
                    image = self._cook_image(name, f"{src} of {material}", prefer=src)
                    if image:
                        lines.append(f"{dest}\t{image}")
            lines.extend(["sparespecularmap\ttextures/system/pbr_ref/glass.tga$bc7", "glassopacity\t0.7"])
            self._decl("material", material, "\n".join(lines) + "\n" + _MATERIAL_TAIL, "converted")
            return True
        if kind not in ("gun", "pickup", "arcade_pickup"):
            return False
        parms = self._material2_slots(text2)
        maps: dict[str, str] = {}
        for slot in ("albedo", "normal", "specular", "smoothness"):
            if slot in parms:
                salted = self._cook_image(parms[slot], f"{slot} of {material}", prefer=f"mtlkind={slot}")
                if salted:
                    maps[slot] = salted
        bloom = parms.get("bloommaskmap", "")
        bloommask = None
        if bloom and not bloom.startswith("textures/system/constant_color/"):
            bloommask = self._cook_image(bloom, f"emissive of {material}", prefer="mtlkind=bloommask")
        bloomcolor = None
        ec = re.search(r"surfaceemissivecolor\s*=\s*\{([^}]*)\}", text2)
        if ec:
            comp = dict(re.findall(r"\b([xyz])\s*=\s*([-0-9.e]+)", ec.group(1)))
            bloomcolor = (float(comp.get("x", 1.0)), float(comp.get("y", 1.0)), float(comp.get("z", 1.0)))
        es = re.search(r"\bsurfaceemissivescale\s*=\s*([-0-9.e]+)", text2)
        bloomscale = float(es.group(1)) if es else None
        st = re.search(r'\bSurfaceType\s*=\s*"([^"]+)"', text2)
        resolved_st = BS.SURFACE_TYPES.get(st.group(1), surfacetype) if st else (
            "surftype_metal" if kind in ("gun", "pickup", "arcade_pickup") else surfacetype
        )
        text = BS.pbr_gun_material_text(
            maps,
            surfacetype=resolved_st,
            bloommask=bloommask,
            bloomcolor=bloomcolor,
            bloomscale=bloomscale,
            pickup=(kind in ("pickup", "arcade_pickup")),
            arcade=(kind == "arcade_pickup"),
        )
        self._decl("material", material, text, "converted")
        return True

    def _material2_view(self, material: str, tracked: bool = True):
        """The material's decl with its inherit chain laid under it (doomforge.core.decl.inherit); ``tracked``: read
        through the tracked trees (each value a rule reads is credited to the decl that wrote it), else as plain
        text (a look that decides nothing).  None when the closure lacks it."""
        from mounts.sdk.core.decl.decltext import DeclSyntaxError, parse
        from mounts.sdk.core.decl.inherit import chain, overlay

        src = self._eternal_assets().src
        read = src.tree if tracked else (lambda t, n: parse(src._read(t, n)))
        try:
            return overlay(chain(lambda t, n: read(t, n) if src.has(t, n) else None, "material2", material))
        except DeclSyntaxError:         # a decl the strict reader cannot parse is no hair card's (all 55 parse)
            return None

    def _hair_material(self, material: str, surfacetype: str) -> bool:
        """A hair card (its passes draw with Eternal's hair programs) written on 2016's hair programs
        (doomforge.eternal.rules.board.hair); False for any other material."""
        import numpy as np
        from mounts.sdk.doom2016.image import bimage as B
        from mounts.doom_eternal.eternal.read.images import inventory_top
        from mounts.doom_eternal.eternal.rules.board import hair as H

        look_at = self._material2_view(material, tracked=False)
        passes = look_at.find("edit", "Passes") if look_at is not None else None
        if passes is None or not H.is_hair({p.key: unquote(p.scalar("prog") or "") for p in passes.children
                                           if p.is_block}):
            return False
        view = self._material2_view(material)
        for p in view.find("edit", "Passes").children:
            if p.is_block and p.key in H.ETERNAL_PASSES:
                p.scalar("prog")            # the passes are what the rule is keyed on
        node = view.find("edit", "Parms")
        values = {}
        for child in node.children:
            if child.is_block and child.key == "tiling":
                values.update({f"tiling.{c.key}": c.value for c in child.children if not c.is_block})
            elif not child.is_block:
                values[child.key] = child.value
        look = H.look(values)

        def texels(slot):
            """(path, the top mip as a float array h x w x 4 in 0..1, whether its format is sRGB) of a map."""
            path = unquote(node.scalar(slot, "filePath") or "")
            srgb = (unquote(node.scalar(slot, "options", "format") or "")).upper().endswith("_SRGB")
            fixed = H.constant(path)
            if fixed is not None:
                return path, fixed, srgb
            asset = self.by_name.get(clean_image_name(path).lower())
            img = inventory_top(asset, _read_object) if asset else None
            return path, (np.asarray(img, np.float64) / 255.0 if img is not None else None), srgb

        albedo_path, albedo, _srgb = texels("hairalbedomap")
        albedo_name = self._cook_image(albedo_path, f"albedo of {material}")
        if albedo_name is None or not isinstance(albedo, np.ndarray):
            self._degrade(material, f"its hair albedo {albedo_path} is not in the closure: drawn on 2016's hair "
                                    "programs without it")
            albedo = np.ones((4, 4, 4))
        cover = albedo[:, :, 3]

        def mean_over_cover(slot, fallback):
            path, tex, srgb = texels(slot)
            if not isinstance(tex, np.ndarray):
                if tex is None:
                    self._degrade(material, f"its {slot} {path} is not in the closure: drawn with {fallback}")
                    return fallback
                return float(tex)
            rgb = tex[:, :, :3]
            if srgb:
                rgb = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
            h, w = rgb.shape[:2]
            weights = np.asarray(_resized(cover, w, h))
            m = H.coverage_mean(rgb.mean(axis=2).ravel(), weights.ravel())
            return fallback if m is None else float(m)

        look.specular = mean_over_cover("hairspecularmap", look.specular)
        look.smoothness = mean_over_cover("hairsmoothnessmap", look.smoothness)
        normal_path = unquote(node.scalar("hairnormalmap", "filePath") or "")
        look.dropped.append(f"2016's hair program reads no normal, specular or smoothness map: drawn with its vertex "
                            f"normals (Eternal's {normal_path} not carried), the specular {look.specular:.4f} and the "
                            f"smoothness {look.smoothness:.4f} its maps average over the card's coverage")
        mask_path, mask, _srgb = texels("hairspecularshiftmaskmap")
        scale = float(values.get("hairspecularshiftscale", 1))
        if isinstance(mask, np.ndarray):
            h, w = mask.shape[:2]
            raw = (mask[:, :, 0] * 255.0).round().astype(int).ravel().tolist()
        else:
            h = w = 4
            raw = [int(round((mask or 0.0) * 255.0))] * 16
            if mask is None:
                self._degrade(material, f"its shift mask {mask_path} is not in the closure: drawn unshifted")
        shifted = H.shift_mask_values(raw, scale)
        name = clean_image_name(material + "_hairshift.tga")
        target = self.names.image_path(name)
        if target.lower() not in self.files:
            body = B.serialize(B.cook([(v, v, v, 255) for v in shifted], w, h, fmt=B.FMT_BC1))
            self.names.add(name)
            self._put(Carried(target, body, "image", "converted", mask_path or material))
        for sentence in look.dropped:
            self._degrade(material, sentence)
        lines = look.lines(albedo_name or "_white", self.names.raw_name(name))
        lines.insert(len(H.PROGRAM_LINES) + 1, f"surfacetype\t{surfacetype}")
        text = "\n".join(lines) + "\n" + _MATERIAL_TAIL
        self._decl("material", material, text, "hair", "R-SO2 (Eternal's hair card on 2016's hair programs)")
        return True

    def _board_materials(self) -> None:
        """The board materials a contribution's binaries name (the breakables'
        gib pieces, the rocket's mesh), written after the contributions so they
        replace any material a contribution carries under the same name; each
        must be named by a carried binary."""

        if not self.vt_materials:
            return
        bodies = [c.body for c in self.files.values() if c.kind in ("binary", "mesh")]
        for key, row in sorted(self.vt_materials.items()):
            if row.get("kind") not in self._CONTRIB_KINDS:
                continue
            material = row["material"]
            salted = self.names.salted(material).encode("utf-8")
            if not any(salted in b for b in bodies):
                # its pages are on the board and nothing draws them: no material is written (a size, not a failure)
                self._degrade(material, "the board bakes it but no carried model names it: no material written")
                continue
            self._vt_material(material, row)
        self.report["board"] = self.board_rows
        if self.__dict__.get("_program_packed"):
            self.report["board_packed"] = self.__dict__["_program_packed"]
