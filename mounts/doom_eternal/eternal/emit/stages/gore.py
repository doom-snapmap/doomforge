"""The baked wound masks, the gore expected table, and the gore hit groups and kits.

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


def _replaced_bake(container, model, mesh, body, *, selected, active_bake, ancestors, replaced):
    return (container != selected and model.removeprefix("md6def/") in ancestors
            and (mesh.lower() in replaced or body == active_bake))


class GoreStage:
    # ---------------------------------------------------------- gore masks
    def _gore_bakes(self) -> dict[str, list[dict[str, Any]]]:
        """The baked wound masks of every gorecontainer decl of the demon's closure, by the md6mesh each bake
        names (doomforge.eternal.rules.gore.masks).  ``live``: the wounds the converted gore graph opens on the model (their
        skin becomes surfaces a wound hides); ``removed``: wounds shown from the model's spawn (their skin is
        left out); ``whole``: wound -> the whole surfaces its decl hides (disableMeskKits). The live wounds are the
        damage wounds and the wounds the model's own clips open by name (doomforge.eternal.rules.gore.graph.event_wounds:
        the kills' wounds, hidden by the brain's wound table like the others)."""
        from mounts.doom_eternal.eternal.rules.gore import build as GB, graph as GG, masks as GM
        from mounts.doom_eternal.eternal.read.gore import EternalGore, items, strings
        from mounts.doom_eternal.eternal.rules.model.inputs import gore_models
        from mounts.sdk.core.decl.decltext import unquote

        if self.recipe.get("gore_masks") is False:
            return {}
        g = EternalGore(self.inventory_path)
        cache = self.cache / "gore-masks"
        wanted = {m.lower() for m in self.recipe["meshes"]}
        carried = None
        out: dict[str, list[dict[str, Any]]] = {}
        folders: dict[tuple, tuple] = {}
        containers = g.names("gorecontainer")
        primary = (g.main_md6def or "").removeprefix("md6def/")
        ancestors, replaced = set(), set()
        selected, active_bake = "", None
        if primary:
            # A child can ship a complete replacement container for the
            # inherited mesh. Its animation ancestor supplies no second
            # set of living wounds on the child's skin.
            chain = g.md6def_chain("md6def/" + primary)
            if len(chain) > 1:
                ancestors = {n.removeprefix("md6def/") for n, _ in chain[1:]}
                # A variant may name the ancestor MD6 in *both* source containers.
                # In that case the entity's own selection determines whose wound
                # declarations apply to a byte-identical bake of the same skin.
                from mounts.sdk.core import package
                from mounts.sdk.core.decl.inherit import resolved

                def tree(kind, name):
                    return g.decl(kind, name) if g.has_decl(kind, name) else None

                actor = resolved(tree, "entitydef", package.load(self.recipe["demon"]).source["entity"])
                if actor:
                    selected = unquote(actor.scalar("edit", "goreComponent", "goreContainer") or "")
                    if selected in containers:
                        active_bake = GM.load(selected, cache)
                for c in containers:
                    owner = unquote(g.model_container(c).scalar("edit", "model") or "")
                    if owner.removeprefix("md6def/") == primary:
                        primary_body = GM.load(c, cache)
                        if primary_body is not None:
                            replaced.add(GM.parse(primary_body)["mesh"].lower())
        for container in containers:
            marker = cache / (container.replace("/", "__") + ".none")
            if marker.is_file():
                continue
            body = GM.load(container, cache)
            if body is None:
                from mounts.sdk.core.cachefs import atomic_write_text

                atomic_write_text(marker, "the Eternal install has no binaryGoreContainer of this name\n")
                continue
            bake = GM.parse(body)
            if bake["mesh"].lower() not in wanted:
                continue
            container_tree = g.model_container(container)
            model = unquote(container_tree.scalar("edit", "model") or "")
            if _replaced_bake(container, model, bake["mesh"], body, selected=selected, active_bake=active_bake,
                              ancestors=ancestors, replaced=replaced):
                self.excluded.append({"name": f"gorecontainer/{container}",
                                      "reason": f"{primary} replaces this inherited model's wound table"})
                continue
            if model and carried is None:
                carried = gore_models(self.recipe, g)
            if model and model.lower().removeprefix("md6def/") not in carried:
                # another entity's container on a mesh it shares with the demon (a shielded variant's container on the
                # third ported demon's mesh, named for the variant's own md6Def): its cut is that variant's, not the
                # demon's
                self.excluded.append({"name": f"gorecontainer/{container}",
                                      "reason": f"bakes {bake['mesh']} for {model}, an md6Def the demon does not "
                                                "carry (another entity of the same mesh)"})
                continue
            names = strings(container_tree.find("edit", "wounds"))
            listed = [GG.wound_key(n) for n in names]
            row_names = listed
            if len(bake["wounds"]) != len(listed) and self.recipe.get("gore_mask_order") == "parent_then_children":
                mesh = self.by_name[bake["mesh"].lower()]["mesh"]
                expanded = GM.expanded_rows(bake, names, lambda n: g.decl("gorewounds", n)
                                            if g.has_decl("gorewounds", n) else None,
                                            mesh_materials=mesh.get("materials"))
                if expanded:
                    row_names = [GG.wound_key(n) for n in expanded]
            if len(bake["wounds"]) != len(row_names):
                # An unresolved row order cannot be read by name. Only hide whole surfaces.
                self._degrade(f"gorecontainer/{container}",
                              f"its bake has {len(bake['wounds'])} rows for the {len(listed)} wounds its decl lists: "
                              "no wound mask is cut on its model")
                continue
            sources = GG.wound_sources(g, container_tree)
            group = tuple(sorted(sources.items()))
            live, removed, whole = set(), set(), {}
            md6_text = g.model_text(model) if model else ""
            named = GG.event_names(md6_text) if md6_text else {}
            if group not in folders:
                every = {key: g.decl("gorewounds", source) for key, source in sources.items()
                         if g.has_decl("gorewounds", source)}
                models: dict = {}
                folders[group] = (every, GB._gore_entity_wounds(g, every, models), models,
                                  self._demon_container_wounds(g, GG.wound_folder(container_tree)) or listed)
            every, entities, models, living = folders[group]
            trees = {key: every[key] for key in listed if key in every}
            reach = GG.Reach(every, living, entities, models)
            events = set(GG.event_wounds(listed, trees, named, reach))
            for leaf in listed:
                if leaf not in trees:
                    continue
                e = trees[leaf].find("edit")
                if e is None:
                    continue
                flags = unquote(e.scalar("woundFlags") or "").split()
                if "WOUND_FLAGS_ENABLED_BY_DEFAULT" in flags:
                    # shown from the spawn: its skin is left out, when its bake row takes any skin. A default wound
                    # that cuts nothing (the pre-cut kill model's `bogus_wound`: 0 vertices past the cut) does not
                    # make the model a frozen look, so its other wounds are still cut (R-GK4, channel row R48)
                    if any(GM.cut_vertices(bake, i) for i, name in enumerate(row_names) if name == leaf):
                        removed.add(leaf)
                elif leaf in events:
                    live.add(leaf)
                elif (reach.why(leaf) is None and not (leaf in reach.signature and reach.entity)
                      and e.find("damageRequirements") is not None):
                    # a damage wound 2016 reaches, and the full-body gib when it opens on this model itself
                    live.add(leaf)
                    # the whole meshes it hides: the model's own Gore kits only (GG.disabled_kits)
                    hide = GG.disabled_kits(trees[leaf], md6_text)
                    if hide:
                        whole[leaf] = hide
            # a cut wound's skin is Eternal's baked masks of its woundMasks (and the mask slots its visuals name): the
            # bake row is that wound's masks, so the cut carries them (the coverage ledger credits this read)
            for leaf in live | removed:
                tree = trees.get(leaf)
                e = tree.find("edit") if tree is not None else None
                if e is None:
                    continue
                for m in items(e.find("woundMasks")):
                    for k in ("baseMaterial", "woundTexture", "jointFilter"):
                        m.scalar(k)
                strings(e.find("visuals", "woundMasks"))
            if removed and all(reach.why(leaf) is not None for leaf in removed):
                # the model of a gore entity the port does not spawn (the frozen signature death): its cut is
                # another entity's look of the same mesh
                continue
            if removed:
                # a model shown with a wound from its spawn is a gore entity's (the signature death model): no
                # script names hides for it and its graph opens no other wound, so nothing of it is cut for later
                live, whole = set(), {}
            out.setdefault(bake["mesh"].lower(), []).append(
                {"container": container, "bake": bake, "wounds": row_names, "live": live, "removed": removed,
                 "whole": whole, "model_text": md6_text})
        return out

    @staticmethod
    def _demon_container_wounds(g, prefix: str) -> list[str]:
        """The leaves the demon's own gore container lists (the container on the demon's main md6Def), for the wound
        folder ``prefix``; [] when no container of that folder is on it."""
        from mounts.doom_eternal.eternal.rules.gore.graph import wound_key, wound_folder
        from mounts.doom_eternal.eternal.read.gore import strings
        from mounts.sdk.core.decl.decltext import unquote

        main = (g.main_md6def or "").lower()
        for container in g.names("gorecontainer"):
            c = g.model_container(container)
            names = strings(c.find("edit", "wounds"))
            if names and wound_folder(c) == prefix and unquote(c.scalar("edit", "model") or "").lower() == main:
                return [wound_key(n) for n in names]
        return []

    def _gore_expected(self) -> None:
        """``<folder>.gore-expected.json`` beside the mod folder (like the emit report): the decl generator's Eternal
        wound table (doomforge.eternal.rules.gore.expected) with the port's side added to each row (the 2016 gorewounds decl, and
        the meshes the cut model hides when it is shown); the entity inspector's gore trace reads it."""
        found = sorted(self._run_folder().rglob("gore-expected.json")) if self.run_generators else []
        if not found:
            return
        from mounts.doom_eternal.eternal.rules.gore import graph as GG
        doc = json.loads(found[-1].read_text(encoding="utf-8"))
        # the meshes the demon's own model hides (what <brain>_gore.lua names to the engine); a sync helper's cut
        # model gets its cells through <brain>_sync.lua and is listed apart, by its mesh (R-LK1: the combined table
        # put the helper's cells under the demon's wounds, and the gore trace counted them missing on its model)
        own = getattr(self, "_demon_gore_hides", None)
        hides = own() if callable(own) else (getattr(self, "gore_hides", None) or {})
        by_mesh = getattr(self, "gore_hides_by_mesh", None) or {}
        helper_meshes = {(h.get("mesh") or "").lower() for h in doc.get("helpers") or []}

        def port_hides(wound: str) -> dict:
            out = {"hidden_meshes": list(hides.get(wound, []))}
            helper = {m: list(t[wound]) for m, t in sorted(by_mesh.items()) if m in helper_meshes and t.get(wound)}
            if helper:
                out["helper_hidden_meshes"] = helper
            return out

        decls = {c.path.lower() for c in self.files.values() if c.kind == "decl"}
        for row in doc.get("wounds", []):
            name = GG.wound_dir(self.recipe["demon"]) + row["wound"]
            ported = any(p.endswith("/gorewounds/mods/%s/%s.decl" % (self.salt, name)) for p in decls)
            row["port"] = {"decl": "mods/%s/%s" % (self.salt, name) if ported else None, **port_hides(row["wound"])}
        for row in doc.get("event_wounds", []):
            ported = any(p.endswith("/gorewounds/mods/%s/%s.decl" % (self.salt, row["decl"])) for p in decls)
            row["port"] = {"decl": "mods/%s/%s" % (self.salt, row["decl"]) if ported else None,
                           "graph": "mods/%s/%s" % (self.salt, row["graph"]), **port_hides(row["wound"])}
        doc["salt"] = self.salt
        doc["entity_def"] = self.names.salted(self.recipe["entity"]["entitydef"])
        doc["meshes"] = dict(getattr(self, "mesh_order", {}))
        path = self.side.with_name(self.side.name + ".gore-expected.json")
        path.parent.mkdir(parents=True, exist_ok=True)   # an --out whose parent is new: written before the folder
        path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        self.report["gore_expected"] = str(path)

    def _prune_gore_hit_groups(self) -> None:
        """Keep only the ``gore_*`` hit-test groups a carried wound names.

        2016 resolves a hit's joint from every hitTestGroup sphere of the md6Def
        (the gore code reads it from the trace: FUN_14076c770, hit type 4, joint at
        +0x68).  An unused Eternal gore group is not inert: ``gore_full_body`` is a
        138 unit sphere on the root joint that caught every shot (TL3: 666 x "model
        ... has no damage group containing joint 'origin'", no pain, no damage
        zone), and the Destroyer Blade groups are 39 unit spheres on the neck and
        spine.  Stock gore groups (Baron, Hell Knight, soldier, zombie) are small
        spheres on body joints that a wound names."""
        used: set[str] = set()
        for carried in self.files.values():
            if carried.kind == "decl" and "/gorewounds/" in carried.path.lower():
                used.update(re.findall(r'hitTestGroup\s*=\s*"(gore_[^"]+)"', carried.body.decode("utf-8", "replace")))
        pruned: dict[str, list[str]] = {}
        block = re.compile(r'(?m)^(\t*)hitTestGroup "(gore_[^"]+)" \{\n(?:.*\n)*?\1\}\n')
        for carried in self.files.values():
            if carried.kind != "decl" or "/md6def/" not in carried.path.lower():
                continue
            text = carried.body.decode("utf-8")
            dropped = []

            def keep(m: re.Match) -> str:
                if m.group(2) in used:
                    return m.group(0)
                dropped.append(m.group(2))
                return ""

            text = block.sub(keep, text)
            if dropped:
                carried.body = text.encode("utf-8")
                pruned[carried.path] = sorted(dropped)
        self.report["gore_hit_groups"] = {"named_by_wounds": sorted(used), "pruned": pruned}
        self._align_critical_groups()
        self._check_wound_commands()

    def _check_wound_commands(self) -> None:
        """Do not send leftover animation commands for wounds the source body never had.

        Check the source containers too. A missing conversion of a real wound
        must fail the build, even if a different death clip usually plays.
        """
        from mounts.doom_eternal.eternal.read.gore import EternalGore
        from mounts.doom_eternal.eternal.rules.gore.graph import model_wounds

        decls = [c for c in self.files.values() if c.kind == "decl"]
        graphs = [c for c in decls if "/goregraph/" in c.path.lower()]
        if not graphs:
            return
        names = {name for c in graphs for name in re.findall(r'\bname\s*=\s*"([^"]+)"', c.body.decode("utf-8"))}
        event = re.compile(r'(?m)^[ \t]*event "ae_goreEnableByName"\s*\{[^{}]*?\bstring "([^"]+)"[^{}]*\}[ \t]*\n?')
        containers = None
        removed = []
        for model in decls:
            if "/md6def/" not in model.path.lower() or b"ae_goreEnableByName" not in model.body:
                continue
            text = model.body.decode("utf-8")
            absent = {m[1] for m in event.finditer(text)} - names
            if not absent:
                continue
            if containers is None:
                g = EternalGore(self.inventory_path)
                containers = [g.model_container(container) for container in g.names("gorecontainer")]
            name = model.path.lower().split("/md6def/", 1)[1].removesuffix(".decl")
            source = model_wounds(containers, name.removeprefix(f"mods/{self.salt.lower()}/"))
            if source & absent:
                raise EmitError(f"{model.path}: named wounds missing from gore graphs: {sorted(source & absent)}")
            for m in event.finditer(text):
                if m[1] in absent:
                    removed.append({"model": model.path, "name": m[1], "line": text.count("\n", 0, m.start()) + 1,
                                    "reason": "no such wound on this source model or in output graphs"})
            model.body = event.sub(lambda m: "" if m[1] in absent else m[0], text).encode("utf-8")
        self.report["absent_wound_commands"] = removed

    def _align_critical_groups(self) -> None:
        """Give a headshot-enabled face the host's head damage and trace name.

        Preserve pain, twitch and death location names. Their web aliases use
        the original location and may point at the renamed damage group.
        """
        from mounts.sdk.core.decl.decltext import parse, write

        decls = [c for c in self.files.values() if c.kind == "decl"]
        damage = []
        for c in decls:
            if "/entitydamage/" not in c.path.lower():
                continue
            root = parse(c.body.decode("utf-8"))
            groups = root.find("edit", "damageGroups")
            if not groups:
                continue
            names = {g.scalar("groupName"): g for g in groups.children if g.is_block}
            face = names.get('"face"')
            if not face or '"head"' in names:
                continue
            info = face.get("damageGroupScalarInfo")
            if info and any(r.scalar("damageFlags", "headShot") == "true" for r in info.children):
                damage.append((c, root, face))
        if not damage:
            return
        group = re.compile(r'\b(damageGroup|hitTestGroup) "face"')
        models = []
        for c in decls:
            if "/md6def/" not in c.path.lower():
                continue
            body = c.body.decode("utf-8")
            if 'damageGroup "face" {' not in body:
                continue
            if re.search(r'\b(?:damageGroup|hitTestGroup) "head"', body):
                return  # The model already distinguishes these locations.
            models.append((c, body))
        if not models:
            return
        for c, root, face in damage:
            face.get("groupName").value = '"head"'
            c.body = write(root).encode("utf-8")
        for c, body in models:
            c.body = group.sub(r'\1 "head"', body).encode("utf-8")
        changed = []
        for c in decls:
            if "/gorewounds/" not in c.path.lower() or b'"face"' not in c.body:
                continue
            root = parse(c.body.decode("utf-8"))
            req = root.find("edit", "damageRequirements")
            if not req:
                continue
            groups = req.get("damageGroups")
            refs = [req.get("hitTestGroup"), *(groups.children if groups else [])]
            matches = [r for r in refs if r and r.value == '"face"']
            if matches:
                for r in matches:
                    r.value = '"head"'
                c.body = write(root).encode("utf-8")
                changed.append(c.path)
        self.report["critical_groups"] = {"face": "head", "wounds": changed, "models": [c.path for c, _ in models]}

    def _check_gore_kits(self) -> None:
        """Every wound-layer surface (material ``*_wounds``) of an emitted mesh must be named by the ``Gore`` kit of each
        emitted md6Def that draws it (runtime and SnapMap editor): a surface in no kit draws at spawn.  The recipe's
        ``gore_kit_gate`` makes a gap fail the emit; otherwise it is reported (``report["gore_kit_gaps"]``)."""
        from mounts.doom_eternal.eternal.rules.animation.md6def import wound_gore_gaps

        from mounts.doom_eternal.eternal.rules.animation.md6def import (
            add_duplicate_surface_names,
            empty_gore_kits,
            prune_dropped_gore_kits,
        )

        by_mesh = {re.sub(r"^md6/", "", n).lower(): n for n in self.mesh_surfaces}
        gaps: dict[str, list[str]] = {}
        added: dict[str, list[str]] = {}
        pruned_map: dict[str, list[str]] = {}
        empty: dict[str, list[str]] = {}
        dropped_by_mesh = getattr(self, "dropped_mesh_surfaces", None) or {}
        for carried in self.files.values():
            m = re.fullmatch(r"generated/decls/md6def/(.+)\.decl", carried.path)
            if not m:
                continue
            text = carried.body.decode("utf-8", "replace")
            mesh = re.search(r'init\s*\{\s*mesh\s+"([^"]+)"', text)
            if not mesh:
                continue
            key = re.sub(rf"^md6/mods/{re.escape(self.salt)}/", "", mesh.group(1)).lower()
            name = by_mesh.get(key)
            if name is None:
                continue
            dropped = dropped_by_mesh.get(name.lower())
            if dropped:
                text, pruned = prune_dropped_gore_kits(text, dropped)
                if pruned:
                    carried.body = text.encode("utf-8")
                    pruned_map[m.group(1)] = pruned
            hides = (getattr(self, "gore_hides_by_mesh", None) or {}).get(name.lower(), {})
            cells = {surface for group in hides.values() for surface in group}
            text, extra = add_duplicate_surface_names(text, self.mesh_surfaces[name], cut_cells=cells)
            if extra:
                carried.body = text.encode("utf-8")
                added[m.group(1)] = extra
            missing = wound_gore_gaps(self.mesh_surfaces[name], text)
            if missing:
                gaps[m.group(1)] = missing
            hollow = empty_gore_kits(text, self.mesh_surfaces[name])
            if hollow:
                empty[m.group(1)] = hollow
        self.report["gore_kit_gaps"] = gaps
        self.report["gore_kit_duplicate_surfaces_added"] = added
        self.report["gore_kit_dropped_pruned"] = pruned_map
        # a kit pair that names no surface of its mesh: the wound that shows it draws no flesh where its skin is gone
        # (R-GW1). Reported, not refused: Eternal's own data may name a surface its mesh lacks
        self.report["gore_kit_empty"] = empty
        for decl, keys in empty.items():
            self._degrade("gore_kit_empty", f"{decl}: the Gore kit pairs {', '.join(keys)} name no surface of the "
                                            "mesh; a wound that shows one shows no flesh")
        if gaps and self.recipe.get("gore_kit_gate"):
            raise EmitError("wound-layer surfaces missing from an md6Def's Gore kit (they would draw at spawn):\n  " +
                            "\n  ".join(f"{k}: {', '.join(v)}" for k, v in gaps.items()))
