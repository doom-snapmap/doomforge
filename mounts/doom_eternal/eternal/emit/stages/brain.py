"""The mod's scripts folder (the brain), with the gore and destructible tables it reads.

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


def _inventory_effects(recipe, inventory, names):
    """Register each carried timed modifier for damage that actually landed.

    The player's inventory has to own the item before its removeAfter fires.
    The native damage field alone only adds an actor modifier, so its expiry
    would send a DropItem for an item the player never received.
    """
    damage = recipe.get("inventory_modifiers", ())
    if not damage:
        return ""
    from mounts.sdk.core.decl.decltext import unquote
    from mounts.doom_eternal.eternal.read.decls import EternalDecls

    src = EternalDecls(inventory)
    lines = ['if not (net and net.is_client and net.is_client()) then']
    for name in damage:
        row = src.tree("damage", name)
        item = unquote(row.scalar("edit", "damageParms", "actorModifier") or "")
        if not item or not src.has("actormodifier", item):
            raise EmitError(f"timed on-hit item missing for {name}")
        key, effect = json.dumps(names.salted(name)), json.dumps(names.salted(item))
        lines.extend([
            f'  on.after_damage({key}, function(victim, hit)',
            '    local decl = hit.damage_decl or hit.damage',
            f'    if decl == {key} and (hit.dealt or 0) > 0 then',
            f'      victim:run_event("giveInventoryItem", {effect}, 1)',
            '    end',
            '  end)',
        ])
    lines.append('end')
    return "\n".join(lines)


class BrainStage:
    # ---------------------------------------------------------- scripts
    def _scripts(self) -> None:
        """The scripts slot (``scripts``: module, args, folder): the mod's
        ``scripts`` folder (entry files and ``lib/``), carried at
        ``mods/<salt>/scripts/<path>`` as written (scripts name the mod's own
        content mod-relative, so no text rewrite) with LF line ends.  With generators running the
        module assembles the folder into this run's private folder; with
        ``--no-generators`` the recipe's ``folder`` is read as it is."""

        spec = self.recipe.get("scripts")
        if not spec:
            self.log("scripts: the recipe has no scripts key; stage skipped")
            self.report["scripts"] = {"skipped": "the recipe has no scripts key"}
            return
        folder = P.resolve(spec["folder"], self.recipe.get("demon"))
        if self.run_generators and spec.get("module"):
            import importlib

            module = importlib.import_module(spec["module"])
            folder = self._run_folder() / "scripts"
            args = self._stage_args(spec, "scripts module") + ["--out", str(folder)]
            self.log(f"scripts: {spec['module']} {' '.join(args)}")
            code = module.main(args)
            if code:
                raise EmitError(f"scripts module {spec['module']} failed with exit status {code}")
        if not folder.is_dir():
            raise EmitError(f"no scripts folder {folder}")
        from mounts.doom_eternal.eternal.rules.gore.owner_fx import registration
        found = sorted(self._run_folder().rglob("gore-expected.json")) if self.run_generators else []
        routes = json.loads(found[-1].read_text(encoding="utf-8")).get("owner_effects", {}) if found else {}
        entry = next(iter(sorted(folder.glob("*.lua"))), None)
        hooks = [registration(routes, self.recipe["entity"]["entitydef"])] if routes else []
        if self.run_generators:
            for path in sorted(self._run_folder().rglob("summon-effects.json")):
                profile = json.loads(path.read_text(encoding="utf-8"))
                hooks.append('require("eternal_summon").effects(' + _lua_value(profile) + ')')
        if self.recipe.get("inventory_modifiers"):
            hooks.append(_inventory_effects(self.recipe, self.inventory_path, self.names))
        if hooks and entry is None:
            raise EmitError("the effect hooks need the demon's script entry")
        rows = []
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            rel = path.relative_to(folder).as_posix()
            if not rel.endswith(".lua"):
                continue
            # Every script the mod carries is written with LF line ends: a Lua file's bytes as checked out depend on
            # the checkout (core.autocrlf), and an emit must not (R-AR1 section 11).
            body = path.read_bytes().replace(b"\r\n", b"\n")
            if self.names.TOKEN.encode() in body:
                # a generated module that names the mod's own decls: the salt token is this mod's salt
                body = self.names.detoken(body.decode("utf-8")).encode("utf-8")
            if hooks and path == entry:
                header, nl, tail = body.partition(b"\n")
                if not nl or not re.fullmatch(rb"\s*api\s*=\s*1\s*(?:--.*)?", header):
                    raise EmitError(f"{path.name} has no version 1 script header")
                body = header + b"\n" + "\n".join(hooks).encode("utf-8") + b"\n" + tail
            self._put(Carried(f"mods/{self.salt}/scripts/{rel}", body, "script", "scripts", rel))
            rows.append(rel)
        table_names: dict = {}
        written = {}

        def generated(kind: str) -> str:
            # the brain's name for a table, read once the stage writes one
            if not table_names:
                table_names.update(self._generated_names())
            written[kind] = table_names[kind]
            return table_names[kind]

        main_hides = self._demon_gore_hides()
        if main_hides:
            # the wound -> hidden meshes table of the cut model (doomforge.eternal.rules.gore.masks), named to the engine at
            # spawn by the brain (ai:wound_hides)
            from mounts.doom_eternal.eternal.rules.gore import graph as GG
            lines = ["-- Generated by doomforge.eternal.emit from Eternal's baked wound masks (doomforge.eternal.rules.gore.masks). Do not edit.",
                     "-- gorewounds decl (relative to the mod) -> the meshes of the demon's model that go when the wound is shown.",
                     "return {"]
            for wound in sorted(main_hides):
                names = ", ".join('"%s"' % s for s in main_hides[wound])
                lines.append('  ["%s%s"] = { %s },' % (GG.wound_dir(self.recipe["demon"]), wound, names))
            lines.append("}")
            rel = f"lib/{generated('gore')}.lua"
            self._put(Carried(f"mods/{self.salt}/scripts/{rel}", ("\n".join(lines) + "\n").encode("utf-8"), "script",
                              "emitter", "the wound -> hidden meshes table"))
            rows.append(rel)
        helpers = self._sync_bodies_lua()
        if helpers is not None:
            rel = f"lib/{generated('sync')}.lua"
            self._put(Carried(f"mods/{self.salt}/scripts/{rel}", helpers.encode("utf-8"), "script", "emitter",
                              "the bodies a glory kill plays in the demon's place and their gore nodes"))
            rows.append(rel)
        dd = self._destructibles_lua()
        if dd is not None:
            rel = f"lib/{generated('destructibles')}.lua"
            self._put(Carried(f"mods/{self.salt}/scripts/{rel}", dd.encode("utf-8"), "script", "emitter",
                              "the breakables and their Eternal destructible activation"))
            rows.append(rel)
        pains = self._wound_pains_lua()
        if pains is not None:
            rel = f"lib/{generated('wound_pains')}.lua"
            self._put(Carried(f"mods/{self.salt}/scripts/{rel}", pains.encode("utf-8"), "script", "emitter",
                              "the pain each wound requests when it opens (Eternal's requestedPainType)"))
            rows.append(rel)
        # the tables generated beside the brain, by kind: what the gate's requires row holds the entries to loading
        self.report["scripts"] = {"folder": str(folder), "files": rows, "generated": written}
        self._gore_expected()

    def _wound_pains_lua(self) -> str | None:
        """The ``<brain>_wound_pains`` module (doomforge.eternal.rules.gore.pains) from the gore pass's expected wound
        table, or None when no wound of the demon requests a pain its living body plays."""
        from mounts.doom_eternal.eternal.rules.gore import pains as GP
        found = sorted(self._run_folder().rglob("gore-expected.json")) if self.run_generators else []
        if not found:
            return None
        table, _notes, _unmapped = GP.carried(json.loads(found[-1].read_text(encoding="utf-8")).get("wounds") or [])
        return GP.lua(table) if table else None

    def _generated_names(self) -> dict:
        """The module name of each table generated beside the brain (kind -> name): the brain's own name and the kind
        (doomforge.eternal.rules.brain.scripts.generated_module), the names its spec and entry ask for. A recipe with
        no brain description (a bench emit of scripts alone) names them by the demon."""
        from mounts.doom_eternal.eternal.rules.brain import scripts as BS

        from .ledger import _brain_description

        brain = _brain_description(self.recipe)
        if brain is None:
            return {k: f"{self.recipe['demon']}_{k}" for k in BS.GENERATED_KINDS}
        return {k: BS.generated_module(brain, k) for k in BS.GENERATED_KINDS}

    def _sync_helpers(self) -> list:
        """The helper bodies of the gore pass (gore-expected.json ``helpers``), or []."""
        found = sorted(self._run_folder().rglob("gore-expected.json")) if self.run_generators else []
        return (json.loads(found[-1].read_text(encoding="utf-8")).get("helpers") or []) if found else []

    def _demon_gore_hides(self) -> dict[str, list[str]]:
        """{wound leaf: surfaces} for the demon's own model: the cut surfaces of every recipe mesh except a sync
        helper's mesh (a helper's cells are its own, written in <brain>_sync.lua: a name the demon's model lacks is
        refused by ``wound_hides``)."""
        by_mesh = getattr(self, "gore_hides_by_mesh", None)
        if by_mesh is None:
            return dict(getattr(self, "gore_hides", None) or {})
        helper_meshes = {(h.get("mesh") or "").lower() for h in self._sync_helpers()}
        out: dict[str, list[str]] = {}
        for mesh, table in by_mesh.items():
            if mesh in helper_meshes:
                continue
            for wound, surfaces in table.items():
                out.setdefault(wound, [])
                out[wound] += [s for s in surfaces if s not in out[wound]]
        return out

    def _sync_bodies_lua(self) -> str | None:
        """The ``<brain>_sync`` table doomforge/eternal/lua/eternal_sync.lua binds: each helper body the decl generator
        wrote (its gore pass's ``helpers``: the entityDef relative to the mod) -> the nodes of its gore graph. None
        when the generators wrote none."""
        found = sorted(self._run_folder().rglob("gore-expected.json")) if self.run_generators else []
        helpers = json.loads(found[-1].read_text(encoding="utf-8")).get("helpers") if found else None
        if not helpers:
            return None
        from mounts.doom_eternal.eternal.rules.gore import graph as GG

        lines = ["-- Generated by doomforge.eternal.emit from the gore pass (doomforge.eternal.rules.gore.build). Do not edit.",
                 "-- helper body entityDef (relative to the mod) -> the gore nodes of its graph and the meshes each of its",
                 "-- wounds hides (eternal_sync.lua).",
                 "return {"]
        self.report.setdefault("sync_helper_hides", {})
        for h in helpers:
            nodes = ", ".join('"%s"' % n for n in h["wounds"])
            hides = self.helper_kit_hides(h)
            self.report["sync_helper_hides"][h["entity"]] = hides
            extra = ""
            if hides:
                extra = ", hides = { %s }" % ", ".join(
                    '["%s%s"] = { %s }' % (GG.wound_dir(self.recipe["demon"]), w, ", ".join('"%s"' % s for s in ss))
                    for w, ss in sorted(hides.items()))
            lines.append('  ["%s"] = { graph = "%s", nodes = { %s }%s },' % (h["entity"], h["graph"], nodes, extra))
        lines.append("}")
        return "\n".join(lines) + "\n"

    def helper_kit_hides(self, helper: dict) -> dict[str, list[str]]:
        """{wound leaf: the surfaces of the helper's own mesh it hides}: each mesh kit a listed wound disables
        (Eternal's ``visuals.disableMeskKits``, carried as the gore pass's ``kits``) is the surface of that name, or
        the surfaces the mask split cut from it (``<kit>$<n>``). Only the helper's mesh is searched, so a name the
        engine would refuse on that model (``wound_hides`` refuses a mesh the model lacks) is never written.
        Keyed on the container's wounds and the helper's md6Def mesh; grade read (R-GK3: a berserk kill's armour
        plates stayed on the pre-cut body, channel row R44)."""
        mesh = (helper.get("mesh") or "").lower()
        order = next((v for k, v in (getattr(self, "mesh_order", None) or {}).items() if k.lower() == mesh), None)
        if not order:
            return {}
        out = {}
        for leaf, kits in (helper.get("kits") or {}).items():
            surfaces = [s for s in order for k in kits if s == k or s.startswith(k + "$")]
            if surfaces:
                out[leaf] = list(dict.fromkeys(surfaces))
        # the chunk holes: the cells the mask split cut from the helper's own mesh for each wound of its container
        # (doomforge.eternal.rules.gore.masks; channel row R48, R-GK4); only surfaces of that mesh are named
        present = set(order)
        nodes = set(helper.get("wounds") or ())     # only wounds of the helper's own graph (a decl the mod carries)
        for leaf, surfaces in ((getattr(self, "gore_hides_by_mesh", None) or {}).get(mesh) or {}).items():
            if nodes and leaf not in nodes:
                continue
            keep = [s for s in surfaces if s in present]
            if keep:
                out[leaf] = list(dict.fromkeys(out.get(leaf, []) + keep))
        return out

    def _destructibles_lua(self) -> str | None:
        """The brain's ``<brain>_destructibles`` table from the decl generator's ``destructibles.json``
        (doomforge.eternal.rules.gore.destructibles.destructible_spec): breakable entityDef (relative to the mod) -> what the
        product's destructible(def, spec) takes. None when the generators did not write one."""
        found = sorted(self._run_folder().rglob("destructibles.json")) if self.run_generators else []
        if not found:
            return None
        specs = json.loads(found[-1].read_text(encoding="utf-8"))
        if not specs:
            return None
        return destructibles_lua(specs)
