"""The encounter chain SnapMap needs: placeable entity, Toybox row, encounter, score, icon.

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


def _item_text(item) -> str:
    """A list item's value as the conductor writes it (one member per line), for _append_list_item."""
    return "{\n" + "".join(f"\t\t\t\t{c.key} = {c.value};\n" for c in item.children) + "\t\t\t}"


class SnapMapStage:
    def _snapmap_number(self) -> int:
        """The number the demon's SnapMap rows name it by inside its mod: a pack's members take their own in pack
        order (doomforge.doom2016.snapmap.contract.number_for); the product gives each a spawn type per map."""
        from mounts.sdk.doom2016.snapmap.contract import number_for

        pack = getattr(self, "pack", None)
        members = getattr(pack, "members", None) or []
        return number_for(members.index(self) if self in members else 0)

    def _encounter_chain(self) -> None:
        """The demon's strings and entityDef placeholder, and its SnapMap rows in the game's own files: the
        conductor's ``aiTypeList`` and ``globalAIMods`` rows (doomforge.doom2016.snapmap.contract; its other decls are the
        decl generator's). A port joins no wave, director table or group recipe (the owner, 2026-11-23).
        Each edit copy starts from the copy an earlier member of the pack carries, so a pack's members compose."""
        from mounts.sdk.doom2016.snapmap import contract as C
        from mounts.sdk.doom2016.snapmap import stock as S
        from mounts.doom_eternal.eternal.read.decls import EternalDecls
        from mounts.doom_eternal.eternal.rules.snapmap import contract as snapmap
        from mounts.sdk.core import package

        e = self.recipe["entity"]
        names = self.names
        md6 = names.salted(e["model"])
        keys = self.recipe.get("string_keys")
        if not keys or "name" not in keys or "desc" not in keys:
            raise EmitError(f"demon {self.recipe['demon']!r}: the recipe has no string_keys (name, desc): "
                            "the keys of its strings entries for the Toybox name and description")
        for what in ("name", "desc"):
            if keys[what] not in self.recipe["strings"]:
                raise EmitError(f"demon {self.recipe['demon']!r}: string_keys.{what} is {keys[what]!r}, "
                                "which the recipe's strings do not hold")
        src = EternalDecls(self.inventory_path)
        tree_of = lambda t, n: src.tree(t, n) if n and src.has(t, n) else None
        eternal = package.load(self.recipe["demon"]).source["entity"]
        for lang, rows in snapmap.strings(tree_of, eternal, self.recipe).items():
            for key, text in rows.items():
                self.strings.setdefault(lang, {})[names.string_key(key)] = text

        self._decl("entitydef", e["entitydef"], (
            "{\n"
            f"\tinherit = \"{e['chassis_base']}\";\n"
            "\tedit = {\n"
            "\t\trenderModelInfo = {\n"
            f"\t\t\tmodel = \"{md6}\";\n"
            "\t\t}\n"
            "\t}\n"
            "}\n"
        ), "placeholder", "TY4 (the demon's own brain on the scripting layer)")

        icon = self._icon()
        self._toybox_icon_name = icon
        self._entity_size()      # the report's Toybox bounds, and the degrade when Eternal gives none

        # The SnapMap rows in the game's own files (edit copies at game paths: the product derives and composes the
        # edits, and gives the demon's number a spawn type of its own per map).
        index = self.stock
        demons = S.read(index)
        d = snapmap.describe(tree_of, eternal, self.recipe, demons, prefix=f"mods/{self.salt}/",
                             number=self._snapmap_number())
        self.report["snapmap"] = snapmap.report(d, snapmap.facts(tree_of, eternal, self.recipe), self.recipe)
        conductor = self._edit_base(CONDUCTOR)
        conductor = _append_list_item(conductor, "aiTypeList", _item_text(C.conductor_row(d)), CONDUCTOR)
        # A summoned actor has no encounter and no placeable. It still needs
        # a type for SnapMap's two kill-score lookups. Allocate helper numbers
        # after the placed members, in the same stable order as the pack.
        members = getattr(getattr(self, "pack", None), "members", None) or [self]
        offset = len(members)
        for member in members:
            if member is self:
                break
            offset += len(member.recipe.get("helper_standins", {}))
        for index, (helper, flag) in enumerate(sorted(self.recipe.get("helper_standins", {}).items())):
            if not src.has("entitydef", helper):
                raise EmitError(f"missing helper definition {helper}")
            standin = snapmap.standin(tree_of, helper, {"snapmap": {"stands_in_for": flag}}, demons)
            child = dataclasses.replace(d, entitydef=names.salted(helper), standin=standin,
                                        number=C.number_for(offset + index))
            conductor = _append_list_item(conductor, "aiTypeList", _item_text(C.conductor_row(child)), CONDUCTOR)
        mods = C.mods_row(d)
        if mods is not None:
            conductor = _append_list_item(conductor, "globalAIMods", _item_text(mods), CONDUCTOR)
        self._put(Carried(CONDUCTOR, conductor.encode("utf-8"), "edit", "emitter",
                          f"stock conductor + the demon's rows (stands in for {d.standin.row})"))

    def _entity_size(self) -> list[int]:
        """The Toybox entry's bounds (doomforge.eternal.rules.chassis.size): the recipe's, else Eternal's clip
        size converted by the one unit factor, else a default box with a note."""
        from mounts.sdk.core import package
        from mounts.doom_eternal.eternal.read.decls import EternalDecls
        from mounts.doom_eternal.eternal.rules.chassis import size as SZ

        src = EternalDecls(self.inventory_path)
        size, how = SZ.entity_size(self.recipe["entity"],
                                   lambda n: src.text("entitydef", n) if src.has("entitydef", n) else None,
                                   package.load(self.recipe["demon"]).source["entity"])
        if how["from"] == "default":
            self._degrade(self.recipe["demon"], "its Eternal entityDef gives no clipModelInfo.size: the Toybox "
                          "entry's bounds are %d x %d x %d; write entity.size (x, y, z in DOOM 2016 units) in its "
                          "emit.json" % tuple(size))
        if how["from"] != "recipe":
            self.report["entity_size"] = dict(how, units=size)
        return size

    def _toybox_icon(self) -> None:
        """The Toybox row a contribution carries (the decl generator's, which replaces the emitter's) keeps the
        emitter's icon: ``previewImage`` is written into it where the stock demon rows write theirs, after
        ``navMeshType`` (snapeditorentitydef demons/baron_enc and the 17 other stock demon rows; R-DFA F5)."""
        icon = getattr(self, "_toybox_icon_name", None)
        key = self.names.decl_path("snapeditorentitydef", self.recipe["entity"]["toybox"]).lower()
        carried = self.files.get(key)
        if not icon or carried is None or not carried.origin.startswith("contrib"):
            return
        text = carried.body.decode("utf-8")
        if "previewImage" in text:
            return
        m = re.search(r"^([ \t]*)navMeshType\s*=[^\n]*\n", text, re.M)
        if not m:
            return
        text = text[:m.end()] + f'{m.group(1)}previewImage = "{icon}";\n' + text[m.end():]
        carried.body = text.encode("utf-8")
        self.report["toybox_icon"] = icon

    def _edit_base(self, path: str) -> str:
        """The text an edit copy starts from: the copy an earlier member of the pack carries (so every member's row
        is in the one file), else the installed game's."""
        carried = self.files.get(path.lower())
        if carried is not None and carried.kind == "edit":
            return bytes(carried.body).decode("utf-8")
        return self.stock.read(path).decode("utf-8")

    def _icon(self) -> str | None:
        icon = self.recipe.get("icon_material")
        if not icon:
            return None
        parms = self._material2_parms(icon)
        image = next(iter(parms.values()), None)
        salted = self._cook_image(image, f"icon {icon}") if image else None
        if not salted:
            self._degrade(icon, "the recipe's icon_material gives no image in the closure: the Toybox row shows its "
                                "stand-in's icon")
            return None
        text = "{\nstageprogram\tguiblend\n" + f"transmap\t{salted}\n" + _MATERIAL_TAIL
        return self._decl("material", icon, text, "emitter", "TY8 (Toybox icon from the live game)")
