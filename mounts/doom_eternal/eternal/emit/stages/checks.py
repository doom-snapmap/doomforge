"""The offline gates and the report's reference, placeholder and collision sections.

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


class ChecksStage:
    def _check(self) -> None:
        bad = []
        for carried in self.files.values():
            path = carried.path
            if carried.kind == "edit":
                if not self.stock.has_path(path):
                    bad.append(f"{path}: an edit copy must be at a game path")
                continue
            if carried.kind == "bank":
                if not path.lower().startswith(f"sound/soundbanks/pc/{self.salt}_"):
                    bad.append(f"{path}: a bank stem must start with {self.salt}_")
                continue
            segments = re.findall(r"(?:^|/)mods/([^/]+)/", path.lower())
            if not segments or any(s != self.salt for s in segments):
                bad.append(f"{path}: not under mods/{self.salt}/")
            if len(path) > 400 or not re.fullmatch(r"[A-Za-z0-9._\-$+@~()/ ]+", path):
                bad.append(f"{path}: not a request path the builder accepts")
        if bad:
            raise EmitError("emitted paths break the one shape:\n  " + "\n  ".join(bad[:20]))
        missing = [n for n in self.recipe.get("engine_generic", ()) if not self.stock.has_name(n)]
        if missing:
            raise EmitError("engine-generic names the installed game does not hold: " + ", ".join(missing))
        self._check_fx_tags()
        if getattr(self, "kind", "enemy") == "enemy":
            self._check_gore_kits()

    def _check_fx_tags(self) -> None:
        """An fx item's tag is looked up only in the ``_info`` prop of its owner's md6Def (2016 starts the item at the
        feet otherwise): fail the emit on any item whose owner's md6Def lacks the tag (doomforge.eternal.audit.fxtags).
        The recipe's ``fx_script_raised`` lists the FX_CINEMATIC conditions its script starts itself."""
        from mounts.doom_eternal.eternal.audit import fxtags
        from mounts.doom_eternal.eternal.audit.core import DictMod

        decls: dict[tuple[str, str], str] = {}
        for carried in self.files.values():
            m = re.fullmatch(r"generated/decls/([^/]+)/(.+)\.decl", carried.path)
            if m:
                decls[(m.group(1), m.group(2))] = carried.body.decode("utf-8", "replace")
        bad = fxtags.failures(DictMod(decls, self.salt), **fxtags.script_starts(self))
        # a tag the owner's Eternal md6Def lacks too is Eternal's own: both games start the item at the owner's origin
        # (Eternal prints "FX Unable to find tag"), so the port draws it where Eternal does (a degrade, not a fault)
        own = [r for r in bad if self._eternal_lacks_tag(r)]
        for r in own:
            self._degrade(f"{r['fx']}:{r['item']}", f"tag '{r['tag']}' is on no md6Def of its owner in Eternal either: "
                                                    "the item starts at the owner's origin, as in Eternal")
        bad = [r for r in bad if r not in own]
        if bad:
            raise EmitError("fx items name tags their owner's md6Def does not define (2016 would start them at the "
                            "entity origin):\n" + fxtags.render(bad[:40]))
        self.report["fx_tag_gate"] = {"checked_fx": len([1 for (t, _r) in decls if t == "fx"]), "failures": 0,
                                      "eternal_own": len(own)}

    def _eternal_lacks_tag(self, row: dict) -> bool:
        """Whether no Eternal md6Def of the row's owner models (the port's md6Def names without the mod's prefix)
        has the row's tag among its ``_info`` tags (doomforge.eternal.audit.fxtags.info_tags)."""
        from mounts.doom_eternal.eternal.audit import fxtags
        from mounts.doom_eternal.eternal.read.decls import EternalDecls

        src = self.__dict__.get("_eternal_md6")
        if src is None:
            src = self._eternal_md6 = EternalDecls(self.inventory_path)
        prefix = f"mods/{self.salt}/"
        models = row["md6"] if isinstance(row["md6"], list) else [row["md6"]]
        names = ["md6def/" + m[len(prefix):] for m in models if isinstance(m, str) and m.startswith(prefix)]
        texts = [src.text("md6def", n) for n in names if src.has("md6def", n)]
        return bool(texts) and not any(row["tag"] in set(fxtags.info_tags(t)) for t in texts)

    def _references(self, carried_files: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Every ``mods/<salt>/`` name the carried text references that nothing
        carries (a slot another lane still has to fill).  A name is carried
        when a file of the folder is it: a decl, an image (with or without
        ``.tga``), an md6 resource, the family, a script; an animWeb's node
        paths (``<animWeb>/<subweb>/<node>``) count as the animWeb's."""

        salt = self.salt.lower()
        known: set[str] = set()
        webs: set[str] = set()
        # a member of a pack names what any member carries: ``carried_files`` is then the pack's whole folder
        for carried in (carried_files if carried_files is not None else self.files).values():
            path = carried.path.lower()
            m = re.match(r"generated/decls/([^/]+)/(.+)\.decl$", path)
            if m:
                known.add(m.group(2))
                if m.group(1) == "animweb":
                    webs.add(m.group(2))
                if m.group(1) == "breakable":
                    # an entityDef's renderModelInfo names a breakable decl as "<decl>.break"
                    known.add(m.group(2) + ".break")
                continue
            # a breakable decl's model "<x>.lwo" is the discreteAnimation model
            # generated/discreteanimation/<x>.dmodel (idDeclBreakable, the engine's binary name)
            m = re.match(r"generated/discreteanimation/(.+)\.dmodel$", path)
            if m:
                known.update({m.group(1) + ".lwo", cooked(m.group(1) + ".lwo")})
            # an fx FX_MODEL item's modelName "<x>.lwo" is the cooked static model cooked/model/<x>.bmodel
            m = re.match(r"cooked/model/(.+)\.bmodel$", path)
            if m:
                known.update({m.group(1) + ".lwo", cooked(m.group(1) + ".lwo")})
            # a particle stage's staticData "<x>.lwo" is the cooked particle mesh generated/<x>.pmodel
            m = re.match(r"generated/(mods/.+)\.pmodel$", path)
            if m:
                known.update({m.group(1) + ".lwo", cooked(m.group(1) + ".lwo")})
            m = re.match(r"generated/(?:image|decalatlas)/(.+)\.bimage$", path)
            if m:
                known.update({m.group(1), m.group(1) + ".tga"})
                continue
            m = re.match(r"virtualtextures/(.+)_sq\d+\.mega2$", path)
            if m:
                known.add(m.group(1))
                continue
            # a binary model or skeleton (converted or contributed) carries its md6 name
            m = re.match(r"generated/basemodel/(.+)\.bmd6model$", path)
            if m:
                known.update({m.group(1) + ".md6mesh", cooked(m.group(1) + ".md6mesh")})
            m = re.match(r"generated/skeleton/(.+)\.bmd6skl$", path)
            if m:
                known.update({m.group(1) + ".md6skl", cooked(m.group(1) + ".md6skl")})
            # Traversal variants are named after the salted clip during binding,
            # after the inventory has populated the name map.
            m = re.match(r"cooked/anim/(.+)\.bmd6anim$", path)
            if m:
                known.add(m.group(1) + ".md6anim")
            known.add(path)
        for salted in self.names.carried().values():
            known.update({salted.lower(), cooked(salted)})
        token = re.compile(r"(?<![A-Za-z0-9_./$\-])((?:md6/)?mods/" + re.escape(salt) + r"/[A-Za-z0-9_./$\-]+)", re.I)
        sound = re.compile(r"mods/" + re.escape(salt) + r"/[a-z0-9_]+_" + re.escape(salt) + r"$")
        dangling: dict[str, set[str]] = {}
        sounds: set[str] = set()
        for carried in self.files.values():
            if carried.kind not in ("decl", "edit", "script"):
                continue
            text = carried.body.decode("utf-8", "replace")
            for match in token.finditer(text):
                name = match.group(1).rstrip(".").lower()
                if sound.fullmatch(name) and not carried.path.lower().startswith("generated/decls/sound/"):
                    sounds.add(name)
                if name in known or cooked(name) in known:
                    continue
                if any(name.startswith(web + "/") for web in webs):
                    continue
                kind = carried.path.split("/")[2] if carried.path.startswith("generated/decls/") else carried.kind
                dangling.setdefault(name, set()).add(kind)
        rows = [{"name": n, "named_by": sorted(k)} for n, k in sorted(dangling.items())]
        return {"count": len(rows), "names": rows,
                "sound_decls_named": len(sounds), "sound_decls_missing": sorted(sounds & set(dangling))}

    def _remaining(self, placeholders: list[dict[str, str]], references: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Everything the folder still lacks, one row per slot: placeholder
        files, names referenced but not carried, slots nothing fills yet."""

        rows: list[dict[str, Any]] = []
        for slot in sorted({p["slot"] for p in placeholders}):
            paths = [p["path"] for p in placeholders if p["slot"] == slot]
            rows.append({"what": "placeholder files", "slot": slot, "count": len(paths), "items": paths})
        by_kind: dict[str, list[str]] = {}
        for row in references["names"]:
            for kind in row["named_by"]:
                by_kind.setdefault(kind, []).append(row["name"])
        if references["names"]:
            rows.append({
                "what": "names the carried decls reference that nothing carries",
                "slot": self.recipe.get("reference_slot", "the decl lane (--contrib): entity, weapon, projectile, damage, effect decls"),
                "count": references["count"],
                "items": [r["name"] for r in references["names"]],
                "named_by": {k: len(v) for k, v in sorted(by_kind.items())},
            })
        kinds = {c.kind for c in self.files.values()}
        if "script" not in kinds:
            rows.append({"what": "scripts", "slot": f"mods/{self.salt}/scripts/*.lua (brain and scripting lanes)",
                         "count": 0, "items": [],
                         "note": "the product builder refuses .lua (modbundle.c sh_mb_extension_allowed) until the "
                                 "scripting builder change lands"})
        slots = self.recipe.get("slots") or {}
        if "bank" not in kinds and "bank" in slots and not getattr(self, "report", {}).get("sound", {}).get("banks"):
            rows.append({"what": "sound bank", "slot": f"sound/soundbanks/pc/{self.names.bank_stem(slots['bank'])}.bnk",
                         "count": 0, "items": []})
        if "vt" not in kinds and "vt_family" in slots:
            rows.append({"what": "virtual-texture family", "slot": f"virtualtextures/mods/{self.salt}/{slots['vt_family']}_sq1.mega2",
                         "count": 0, "items": []})
        for row in self.recipe.get("known_open", []):
            rows.append(dict(row, what=row.get("what", "open"), count=row.get("count", 0), items=row.get("items", [])))
        return rows

    def _collisions(self) -> dict[str, Any]:
        rows = []
        for asset in self.assets:
            name = asset["name"]
            match = re.match(r"generated/decls/([^/]+)/(.+)\.decl$", name)
            logical = clean_image_name(match.group(2) if match else name)
            types = sorted(self.stock.types_of(logical))
            if types:
                rows.append({"eternal": logical, "family": asset["family"], "stock_types": types})
        return {"count": len(rows), "names": rows}
