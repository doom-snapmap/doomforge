"""The recipe's decl generators and the contribution folders, salted.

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


# A list of stringIntegerTuple_t values is data, even when a memory key
# happens to be the exact name of a movement graph. Preserve its spelling
# through the text pass so authoring never turns it into a resource path.
_MEMORY_LIST = re.compile(r'(\btempMemoryData\s*=\s*\{(?:[^{}]|\{[^{}]*\})*\})')
# The enemy contract always inherits the stock stand-in's editor row. The
# mod can carry a row with that exact name, including the child itself.
_EDITOR_PARENT = re.compile(r'(\binherit\s*=\s*"[^"]+"\s*;)')


class DeclsStage:
    # layout kinds a contribution's binaries name (gib pieces, the rocket), written after the contributions
    _CONTRIB_KINDS = ("gib", "projectile")

    # ---------------------------------------------------------- generators
    def _generators(self) -> None:
        """The recipe's contribution generators (``generators``: module, args,
        contrib folder), run in-process before the contributions are read; each
        generated folder is read before any ``--contrib`` folder, so a folder
        given on the command line still wins.  The decl lane's generator
        (``doomforge.eternal.rules.chassis.decls``) writes the entity, weapon, projectile,
        damage and effect decls.

        A generator that runs gets this folder's salt (``--salt``: the binaries
        it writes embed the salt) and writes into a folder private to this run
        (``--out <run folder>``; its contribution is ``<run folder>/<contrib_subdir>``,
        default ``contrib``), so a concurrent emit cannot overwrite it mid-run.
        Without ``--no-generators`` nothing reads the shared folder; with it the
        recipe's ``contrib`` folder is read as it is."""

        import importlib

        rows = []
        generated = []
        if not self.recipe.get("generators"):
            self.log("generators: the recipe has no generators key; stage skipped")
        for spec in self.recipe.get("generators", []):
            contrib = P.resolve(spec["contrib"], self.recipe.get("demon"))
            if self.run_generators:
                module = importlib.import_module(spec["module"])
                private = self._run_folder() / ("gen-%d" % len(rows))
                args = self._stage_args(spec, "generator")
                args += ["--doom", str(self.doom_root), "--salt", self.salt, "--out", str(private)]
                if spec["module"] in self._SNAPMAP_GENERATORS:
                    args += ["--snapmap-number", str(self._snapmap_number())]
                self.log(f"generator: {spec['module']} {' '.join(args)}")
                board = self.recipe.get("vt")
                if spec["module"] in self._SNAPMAP_GENERATORS and board is not None and "layout" not in board:
                    code = module.main(args, board_layout=self.vt_layout)
                else:
                    code = module.main(args)
                if code:
                    raise EmitError(f"generator {spec['module']} failed with exit status {code}")
                contrib = private / spec.get("contrib_subdir", "contrib")
            if not contrib.is_dir():
                raise EmitError(f"generator {spec['module']} left no contribution folder {contrib}")
            generated.append(contrib)
            rows.append({"module": spec["module"], "args": spec.get("args", []), "contrib": str(contrib),
                         "ran": self.run_generators})
        self.contribs = generated + [c for c in self.contribs if c not in generated]
        self.generated_contribs = list(generated)
        self.report["generators"] = rows

    # The generators that write the demon's SnapMap decls: they get the number its rows name it by (a pack member's
    # own, SnapMapStage._snapmap_number).
    _SNAPMAP_GENERATORS = ("mounts.doom_eternal.eternal.rules.chassis.decls",)

    # A stage module whose own defaults are one demon's data: the recipe must state each
    # input explicitly, or the stage would silently run on the first ported demon.
    _EXPLICIT_ARGS = {
        "mounts.doom_eternal.eternal.rules.chassis.decls": ("--inventory", "--sounds", "--recipe"),
        "mounts.doom_eternal.eternal.rules.brain.scripts": ("--brain",),
    }

    def _stage_args(self, spec: dict, stage: str) -> list[str]:
        """``args`` of a generators or scripts entry, plus ``inputs`` (a map of flag to a
        repository path), checked against the flags the module cannot default safely."""
        args = list(spec.get("args", []))
        for flag, path in spec.get("inputs", {}).items():
            args += [flag, str(P.resolve(path, self.recipe.get("demon")))]
        missing = [f for f in self._EXPLICIT_ARGS.get(spec.get("module", ""), ()) if f not in args]
        if missing:
            raise EmitError(f"demon {self.recipe['demon']!r}: the {stage} {spec['module']} has defaults that are "
                            f"another demon's data; the recipe must give {', '.join(missing)} "
                            "(in args, or in inputs as flag: repository path)")
        return args

    def _run_folder(self) -> Path:
        """A folder private to this emit run, under the cache (gitignored)."""

        folder = getattr(self, "_private", None)
        if folder is None:
            parent = Path(self.cache) / "runs"
            parent.mkdir(parents=True, exist_ok=True)
            folder = Path(tempfile.mkdtemp(dir=parent))
            self._private = folder
        return folder

    # ---------------------------------------------------------- contributions
    def _contributions(self) -> None:
        self.contrib_rows: list[dict[str, str]] = []
        contrib_strings: dict[str, dict[str, str]] = {}
        for source in self.contribs:
            root = P.io_path(source)
            if not root.is_dir():
                raise EmitError(f"contribution folder {root} does not exist")
            strings_file = root / "strings.json"
            if strings_file.is_file():
                doc = json.loads(strings_file.read_text(encoding="utf-8"))
                for lang, rows in doc.items():
                    contrib_strings.setdefault(lang, {}).update(rows)
            for path in sorted(p for p in root.rglob("*") if p.is_file()):
                rel = path.relative_to(root).as_posix()
                if rel == "strings.json":
                    continue
                origin = f"contrib:{root.name}"
                head, _, rest = rel.partition("/")
                body = path.read_bytes()
                if head == "decls":
                    type_folder, _, name_file = rest.partition("/")
                    if not name_file.endswith(".decl"):
                        raise EmitError(f"{path}: a contributed decl must be decls/<type>/<name>.decl")
                    name = name_file[: -len(".decl")]
                    self.names.add(name)
                    carried = Carried(self.names.decl_path(type_folder, name), body, "decl", origin, rel)
                elif head == "edits":
                    carried = Carried(rest, body, "edit", origin, rel)
                elif head == "scripts":
                    carried = Carried(f"mods/{self.salt}/scripts/{rest}", body, "script", origin, rel)
                elif head == "virtualtextures":
                    carried = Carried(f"virtualtextures/mods/{self.salt}/{rest}", body, "vt", origin, rel)
                elif head == "sound" and rest.endswith(".bnk") and "/" not in rest:
                    stem = rest[: -len(".bnk")]
                    carried = Carried(f"sound/soundbanks/pc/{self.names.bank_stem(stem)}.bnk", body, "bank", origin, rel)
                elif head == "decalatlas" and rest.endswith(".bimage"):
                    # a decal image: the engine packs it into its decal atlas at material load
                    # (VK 0x1416c7420 / GL 0x1416c8100: decalDiffuseMap, decalSpecularMap and
                    # decalBumpMap are materialized in the decalatlas resource list and the
                    # runtime scale-bias replaces decalsAtlas*ScaleBias)
                    name = rest[: -len(".bimage")] + ".tga"
                    self.names.add(name)
                    carried = Carried(cooked("generated/decalatlas/" + self.names.salted(name)[:-len(".tga")] + ".bimage"),
                                      body, "image", origin, rel)
                    if getattr(self, "recipe", {}).get("decal_image_copy", True):
                        # The product builder resolves a mod's own image need only at generated/image/
                        # (modbundle.c sh_mb_need_requests); its decal-atlas form is tried only for
                        # campaign images (mb_closure_need). Until the builder takes a mod's own
                        # generated/decalatlas/ image for an image need, the same bytes are carried at
                        # the image path too (the engine reads the decal-atlas one).
                        self._put(Carried(self.names.image_path(name), body, "image", origin, rel))
                elif head == "images" and rest.endswith(".bimage"):
                    name = rest[: -len(".bimage")] + ".tga"
                    self.names.add(name)
                    carried = Carried(self.names.image_path(name), body, "image", origin, rel)
                elif head == "binaries":
                    carried = Carried(rest, body, "binary", origin, rel)
                else:
                    raise EmitError(f"{path}: unknown contribution kind {head!r}")
                self._put(carried)
                self.contrib_rows.append({"file": rel, "path": carried.path, "from": str(root)})
        for lang, rows in contrib_strings.items():
            for key, text in rows.items():
                self.strings.setdefault(lang, {})[self.names.string_key(key)] = text
        self._contrib_string_keys = list(dict.fromkeys(k for rows in contrib_strings.values() for k in rows))

    # ---------------------------------------------------------- text pass
    def _rewrite_texts(self) -> None:
        rewrites = 0
        toybox = getattr(self, "recipe", {}).get("entity", {}).get("toybox")
        editor = self.names.decl_path("snapeditorentitydef", toybox).lower() if toybox else None
        for carried in self.files.values():
            if carried.kind not in ("decl", "edit", "script") or not carried.origin.startswith("contrib"):
                continue
            text = self.names.detoken(carried.body.decode("utf-8"))   # lanes writing the {{salt}} token (TY9)
            if carried.path.lower() == editor:
                parts = _EDITOR_PARENT.split(text, maxsplit=1)
            elif "/entitydef/" in carried.path:
                parts = _MEMORY_LIST.split(text)
            else:
                parts = [text]
            for index in range(0, len(parts), 2):
                parts[index], n = self.names.rewrite(parts[index], self._contrib_string_keys)
                rewrites += n
            carried.body = "".join(parts).encode("utf-8")
        self.report["contribution_rewrites"] = rewrites

    def _particle_pool(self) -> None:
        """Each particle decl's CPU vertex demand on DOOM 2016's ordinary pool (doom2016.effects.particle_budget:
        65,532 vertices a frame for every effect), in the report; a decl asking more than its share is drawn with
        fewer particles and says so (a degrade), so no effect silently fails to draw when the pool fills (R-GK5 6,
        R-LK1)."""
        from mounts.sdk.core.decl.decltext import parse, write
        from mounts.sdk.doom2016.effects import particle_budget as PB

        rows = {}
        for carried in self.files.values():
            if carried.kind != "decl" or "/decls/particle/" not in carried.path.lower():
                continue
            try:
                root = parse(carried.body.decode("utf-8"))
            except Exception:       # noqa: BLE001 - a decl the grammar cannot read is the checks' to report
                continue
            stages = root.find("edit", "stages")
            if stages is None:
                continue
            name = carried.path.split("/decls/particle/", 1)[1].rsplit(".", 1)[0]
            capped = PB.cap_to_pool_share(stages)
            if capped is not None:
                carried.body = write(root).encode("utf-8")
                self._degrade(name, f"asks {capped[0]} of DOOM 2016's {PB.POOL_VERTS} particle vertices a frame, more "
                                    f"than one effect's share ({PB.POOL_SHARE}): drawn with fewer particles "
                                    f"({capped[1]} vertices), the same stages")
            rows[name] = PB.demand(stages)
        top = sorted(rows.items(), key=lambda kv: -kv[1])
        self.report["particle_pool"] = {"pool": PB.POOL_VERTS, "share": PB.POOL_SHARE, "decls": len(rows),
                                        "total": sum(rows.values()), "largest": dict(top[:12])}
