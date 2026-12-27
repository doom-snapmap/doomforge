"""Skeletons, meshes and clips re-encoded at the salt, and the md6Defs when there is no animation layer.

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


def _clip_aliases(recipe, by_name):
    """Only byte-identical source skeletons can share all animation channels unchanged."""
    aliases = {}
    for source, target in recipe.get("clip_skeleton_aliases", {}).items():
        first, second = by_name.get(source.lower()), by_name.get(target.lower())
        if (target not in recipe["skeletons"] or source in recipe["skeletons"]
                or not all(r and r["family"] == "skeleton" and r.get("body") for r in (first, second))
                or _read_object(first["body"]) != _read_object(second["body"])):
            raise EmitError(f"clip skeleton alias {source} -> {target} requires identical source skeletons")
        aliases[source.lower()] = target
    return aliases


class ModelStage:
    def _actor_scale_targets(self) -> tuple[float, set[str], set[str]]:
        """Uniform ``renderModelInfo.scale`` of the demon's Eternal entityDef and the primary mesh/skeleton it owns."""
        if getattr(self, "kind", "enemy") != "enemy":
            return 1.0, set(), set()
        from mounts.sdk.core import package
        from mounts.doom_eternal.eternal.read.decls import EternalDecls
        from mounts.doom_eternal.eternal.rules.model import kits as K

        demon = self.recipe.get("demon")
        if not demon or not (package.DEMONS / demon / "package.json").is_file():
            return 1.0, set(), set()
        entity = package.load(demon).source.get("entity")
        if not entity:
            return 1.0, set(), set()
        decls = EternalDecls(self.inventory_path)
        tree_of = lambda t, n: decls.tree(t, n) if n and decls.has(t, n) else None  # noqa: E731
        scale = K.entity_scale(tree_of, entity)
        if abs(scale - 1.0) <= 1e-6:
            return 1.0, set(), set()
        primary_meshes: set[str] = set()
        primary_skels: set[str] = set()
        md6 = K.entity_model(tree_of, entity)
        if md6:
            bare = md6.removeprefix("md6def/")
            chain = K.md6_chain(lambda n: decls._read("md6def", n) if decls.has("md6def", n) else None, bare)
            mesh = K.mesh_of(chain)
            if mesh:
                primary_meshes.add(mesh.lower())
                asset = self.by_name.get(mesh.lower())
                if asset and asset.get("mesh", {}).get("skeleton"):
                    primary_skels.add(asset["mesh"]["skeleton"].lower())
        return scale, primary_meshes, primary_skels

    # ---------------------------------------------------------- binaries
    def _convert_binaries(self) -> None:
        from mounts.doom_eternal.eternal.rules.model import mesh as CM
        from mounts.doom_eternal.eternal.rules.model.animation import convert_clip_bytes
        from mounts.sdk.doom2016.units import UNITS_PER_METRE
        from mounts.doom_eternal.eternal.rules.model.convert import clip_units, convert_skeleton, verify_clip
        from mounts.sdk.doom2016.model import md6_codec as M

        actor_scale, scaled_meshes, scaled_skels = self._actor_scale_targets()
        if actor_scale != 1.0:
            self.report["model_scale"] = actor_scale
        skeletons = {s.lower(): s for s in self.recipe["skeletons"]}
        self.skeleton_joints: dict[str, int] = {}
        for name in self.recipe["skeletons"]:
            asset = self.by_name.get(name.lower())
            if not asset or asset["status"] != "extracted":
                raise EmitError(f"skeleton {name} is not in the inventory")
            sk_scale = actor_scale if name.lower() in scaled_skels else 1.0
            out, check = convert_skeleton(_read_object(asset["body"]), scale=sk_scale)
            if not (check["roundtrip"] and check["joint_count_match"] and check["joint_order_match"]):
                raise EmitError(f"skeleton {name} does not round-trip")
            if joints := self.recipe.get("torso_joints", {}).get(name):
                from mounts.sdk.doom2016.model.skeleton_edit import add_torso_group

                out = add_torso_group(out, joints)
                if M.serialize_skl(M.parse_skl(out)) != out:
                    raise EmitError(f"skeleton {name} with torso group does not round-trip")
            self.skeleton_joints[name.lower()] = check["joints"]
            self.names.add(name)
            self._put(Carried(self.names.skeleton_path(name), out, "skeleton", "converted", name))

        self.mesh_materials: dict[str, list[str]] = {}
        self.mesh_surfaces: dict[str, dict[str, str]] = {}     # recipe mesh -> {surface: Eternal material}
        is_enemy = getattr(self, "kind", "enemy") == "enemy"
        bakes = self._gore_bakes() if is_enemy else {}         # recipe mesh (lower) -> the wound masks baked for it
        self.gore_hides: dict[str, list[str]] = {}             # wound leaf -> the surfaces it hides
        # the same per recipe mesh (lower): each model is told only its own surfaces (a sync helper's cut model gets
        # its cells through <brain>_sync.lua, the demon's model through <brain>_gore.lua)
        self.gore_hides_by_mesh: dict[str, dict[str, list[str]]] = {}
        self.report["gore_masks"] = {}
        for name in self.recipe["meshes"]:
            asset = self.by_name.get(name.lower())
            if not asset:
                raise EmitError(f"mesh {name} is not in the inventory")
            skeleton = asset["mesh"]["skeleton"]
            if skeleton.lower() not in skeletons:
                raise EmitError(f"mesh {name} names skeleton {skeleton}, which the recipe does not carry")
            lod0 = next(s for s in asset["streams"] if s["lod"] == 0 and s.get("status") == "extracted")
            mesh_scale = actor_scale if name.lower() in scaled_meshes else 1.0
            meshes, bindings = CM.decode_lod0_with_materials(_read_object(lod0["decoded"]), _read_object(asset["body"]), scale=mesh_scale)
            for bake in bakes.get(name.lower(), ()):
                # Eternal cuts a wounded model's skin per pixel by a baked per-vertex mask; 2016 shows and hides
                # whole meshes: each piece of skin a wound removes becomes its own surface (doomforge.eternal.rules.gore.masks)
                from mounts.doom_eternal.eternal.rules.gore import masks as GM
                protected = None
                if len(meshes) > GM.MAX_MESHES and bake.get("model_text"):
                    protected = {n.lower() for n in re.findall(r'"([^"]+)"', bake["model_text"])}
                    protected.update(n.lower() for group in bake["whole"].values() for n in group)
                meshes, bindings, rep = GM.split(meshes, dict(bindings), bake["bake"], bake["wounds"],
                                                 live=bake["live"], removed=bake["removed"], protected=protected)
                self.report["gore_masks"][bake["container"]] = rep
                mine = self.gore_hides_by_mesh.setdefault(name.lower(), {})
                present = {m["name"] for m in meshes}
                for table in (self.gore_hides, mine):
                    for wound, surfaces in rep["hides"].items():
                        table.setdefault(wound, [])
                        table[wound] += [s for s in surfaces if s not in table[wound]]
                    for wound, surfaces in bake["whole"].items():
                        table.setdefault(wound, [])
                        table[wound] += [s for s in surfaces if s in present and s not in table[wound]]
                self.log(f"gore masks: {bake['container']} on {name}: {rep['surfaces_before']} -> "
                         f"{rep['surfaces_after']} surfaces, {len(rep['hides'])} wounds hide skin, "
                         f"{len(rep['removed_at_conversion'])} cells removed at conversion")
            # after the wound masks (their bake rows are indexed by the source surfaces): the body the entity shows
            if is_enemy:
                meshes, bindings = self._body_kit(name, meshes, bindings)
            # the model's surfaces in order: bit i of 2016's shown-mesh mask is surface i (the gore trace names them)
            self.mesh_order = getattr(self, "mesh_order", {})
            self.mesh_order[name] = [m["name"] for m in meshes]
            materials = sorted({b.decode("utf-8") for b in bindings.values()})
            from mounts.doom_eternal.eternal.rules.board import blend
            for material in materials:
                view = self._material2_view(material, tracked=False)
                if not blend.program(view):
                    continue
                flags = self._material2_view(material).scalar("edit", "Flags") or ""
                if "MATERIAL_TWOSIDED" in flags:
                    for mesh in meshes:
                        if bindings[mesh["name"]].decode("utf-8") == material:
                            blend.back_faces(mesh)
            self.mesh_materials[name] = materials
            self.mesh_surfaces[name] = {k: v.decode("utf-8") for k, v in bindings.items()}
            salted_bindings = {
                surface: self.names.add(material.decode("utf-8")).encode("utf-8")
                if material.decode("utf-8") not in self.recipe["mesh_material_keep"]
                else material
                for surface, material in bindings.items()
            }
            model, _bounds = CM.build_2016(
                meshes,
                self.names.salted(skeleton).encode("utf-8"),
                next(iter(salted_bindings.values())),
                real_bindings=True,
                num_skl_joints=self.skeleton_joints[skeleton.lower()],
                material_of=salted_bindings,
            )
            body = M.serialize_mesh(model)
            parsed = M.parse_mesh(body)
            if M.serialize_mesh(parsed) != body or parsed.skeleton_name.decode() != self.names.salted(skeleton):
                raise EmitError(f"mesh {name} does not round-trip with its salted skeleton name")
            self.names.add(name)
            self._put(Carried(self.names.mesh_path(name), body, "mesh", "converted", name))

        clips = 0
        step_turns = self._step_turn_clips() if (is_enemy and self.step_turns_in_place) else set()
        self.report["step_turn_clips_in_place"] = {}
        game_clips, observer_clips = self._game_model_clips() if is_enemy else (set(), {})
        self.report["game_skeleton_clips"] = {}
        aliases = _clip_aliases(self.recipe, self.by_name) if self.recipe.get("clip_skeleton_aliases") else {}
        import fnmatch
        anim_exclude = tuple(self.recipe.get("anim_exclude") or ())
        for asset in self.assets:
            if asset["family"] != "anim":
                continue
            if anim_exclude and any(fnmatch.fnmatchcase(asset["name"].lower(), pat.lower()) for pat in anim_exclude):
                self.excluded.append({
                    "name": asset["name"],
                    "reason": "excluded by recipe anim_exclude pattern",
                })
                continue
            skeleton = asset.get("anim", {}).get("skeleton", "")
            if skeleton.lower() in aliases:
                skeleton = aliases[skeleton.lower()]
                self.report.setdefault("clip_skeleton_aliases", {})[asset["name"]] = skeleton
            if asset["status"] == "extracted" and asset["name"] in observer_clips:
                self._carry_on_game_skeleton(asset, skeleton, observer_clips[asset["name"]])
                clips += 1
                continue
            if (skeleton.lower() not in skeletons and asset["name"] in game_clips and asset["status"] == "extracted"
                    and self.stock.has_name(skeleton, "skeleton")):
                self._carry_on_game_skeleton(asset, skeleton)
                clips += 1
                continue
            if asset["status"] == "missing" and (not skeleton or skeleton.lower() in skeletons):
                if hasattr(self, "_degrade"):
                    self._degrade(
                        asset["name"],
                        "clip named in Eternal source data is absent from all archives: skipped quietly",
                    )
                continue
            if skeleton.lower() not in skeletons:
                self.excluded.append({
                    "name": asset["name"],
                    "reason": f"plays on {skeleton}, a skeleton the demon's mod does not carry (prop and "
                              "third-person sync clips; a clip the sync web plays on the player is carried onto the "
                              "game's skeleton of the same name)",
                })
                continue
            if asset["status"] != "extracted":
                self.failures.append({"name": asset["name"], "cause": f"inventory status {asset['status']}"})
                continue
            clip_scale = actor_scale if skeleton.lower() in scaled_skels else 1.0
            source = _read_object(asset["body"])
            target = self.files[self.names.skeleton_path(skeleton).lower()].body
            units = clip_units(source, target, actor_scale=clip_scale)
            body = convert_clip_bytes(source, self.names.salted(skeleton).encode("utf-8"),
                                      scale=clip_scale * (units / UNITS_PER_METRE))
            if units != UNITS_PER_METRE:
                result = verify_clip(source, body, self.skeleton_joints[skeleton.lower()], all_frames=True,
                                     units=clip_scale * units)
                if not (result["codec_roundtrip"] and result["joint_maps_equal"] and result["joints_within_skeleton"]
                        and result["max_rotation_residual_deg"] < 1e-3 and result["max_position_residual_in"] < 1e-3
                        and result["max_root_delta_error"] < 1e-3):
                    raise EmitError(f"legacy clip verification failed on {asset['name']}: {result}")
                self.report.setdefault("legacy_unit_clips", {})[asset["name"]] = result
            name_len = int.from_bytes(body[0x0C:0x10], "little")
            if body[0x10:0x10 + name_len].decode("utf-8") != self.names.salted(skeleton):
                raise EmitError(f"clip {asset['name']} does not carry its salted skeleton name at 0x0C")
            if asset["name"] in step_turns:
                # the engine selects only a step-transition turn whose root does not
                # travel (doomforge.eternal.rules.animation.inplace): the demon's own clip, in place
                from mounts.doom_eternal.eternal.rules.animation.inplace import remove_origin_travel
                body, rep = remove_origin_travel(body)
                self.report["step_turn_clips_in_place"][asset["name"]] = rep["end_before"]
            self.names.add(asset["name"])
            self._put(Carried(self.names.anim_path(asset["name"]), body, "anim", "converted", asset["name"]))
            clips += 1
        self.report["clips"] = clips

    def _body_kit(self, name: str, meshes: list, bindings):
        """The surfaces of the body the demon's entityDef shows (doomforge.eternal.rules.model.kits): a mesh whose
        md6Def has an Eternal ``Body`` kit group leaves out the surfaces of the kits the entity does not pick. The
        report's ``body_kits`` says which kit each such mesh carries and what it left out."""
        from types import MappingProxyType

        from mounts.doom_eternal.eternal.read.decls import EternalDecls
        from mounts.doom_eternal.eternal.rules.model import kits as K

        if not hasattr(self, "_mesh_kits"):
            from mounts.sdk.core import package

            entity = package.load(self.recipe["demon"]).source["entity"]
            self._material_remaps = {}
            source = EternalDecls(self.inventory_path)
            self._mesh_kits = K.mesh_kits(source, entity, remaps=self._material_remaps)
            self._absent_armor = K.absent_armor(
                lambda t, n: source.tree(t, n) if source.has(t, n) else None,
                entity, self.recipe.get("missing_armor_surfaces"))
        remap = getattr(self, "_material_remaps", {}).get(name.lower())
        if remap:
            user, mapping = remap
            used = {b.decode().lower() for b in bindings.values()} & mapping.keys()
            self.report.setdefault("material_remaps", {})[name] = {
                "entity": user, "bindings": {key: mapping[key] for key in sorted(used)}}
            bindings = MappingProxyType({k: mapping[v.decode().lower()].encode() if v.decode().lower() in used else v
                                         for k, v in bindings.items()})
        row = self._mesh_kits.get(name.lower())
        surfaces = [m["name"] for m in meshes]
        missing = getattr(self, "_absent_armor", ())
        gone = {s for s in surfaces if re.split(r"[$@]", s, 1)[0] in missing} if missing else set()
        if gone:
            self.report.setdefault("missing_armor", {})[name] = sorted(gone)
        if row is not None:
            kits, kit, users = row
            gone.update(K.dropped(surfaces, kits, kit))
            self.report.setdefault("body_kits", {})[name] = {"kit": kit, "kits": sorted(kits), "entities": users,
                                                             "left_out": sorted(gone)}
        if not gone:
            return meshes, bindings
        if not hasattr(self, "dropped_mesh_surfaces"):
            self.dropped_mesh_surfaces: dict[str, set[str]] = {}
        self.dropped_mesh_surfaces.setdefault(name.lower(), set()).update(gone)
        for table in (self.gore_hides, self.gore_hides_by_mesh.get(name.lower(), {})):
            for wound in table:
                table[wound] = [s for s in table[wound] if s not in gone]
        return ([m for m in meshes if m["name"] not in gone],
                MappingProxyType({k: v for k, v in bindings.items() if k not in gone}))

    def _sync_plan(self):
        """The demon's Eternal sync plan (doomforge.eternal.rules.sync.plan), read once."""
        if not hasattr(self, "_sync_plan_value"):
            from mounts.sdk.core import package
            from mounts.doom_eternal.eternal.read.decls import EternalDecls
            from mounts.doom_eternal.eternal.rules.sync import plan as SP

            src = EternalDecls(self.inventory_path)
            self._sync_plan_value = SP.read(lambda t, n: src.text(t, n) if src.has(t, n) else None,
                                            package.load(self.recipe["demon"]).source["entity"])
        return self._sync_plan_value

    def _game_model_clips(self) -> tuple[set[str], dict[str, str]]:
        """Only playable syncs can contribute clips and blade aliases to the shared player model."""
        from mounts.doom_eternal.eternal.read.decls import EternalDecls
        from mounts.doom_eternal.eternal.rules.sync import plan as SP
        from mounts.doom_eternal.eternal.rules.sync import web as SW

        plan = self._sync_plan()
        if plan is None:
            return set(), {}
        if not self.recipe.get("animlayer_table"):
            return SP.game_model_clips(plan), {}
        src = EternalDecls(self.inventory_path)
        avail = SP.availability(plan, lambda t, n: src.text(t, n) if src.has(t, n) else None,
                                self._animlayer_table().need("md6def_sources"),
                                lambda c: (self.by_name.get(c.lower(), {}).get("anim") or {}).get("skeleton", ""),
                                self.recipe["skeletons"], lambda n: self.stock.has_name(n, "skeleton"))
        status = SW.statuses(plan, avail, self._interaction_rules())
        clips = {t.clip for st in status.values() if st["playable"] for t, _ in st["kept"] if t.model in SP.GAME_MODELS}
        from mounts.doom_eternal.eternal.rules.sync import observer
        def extracted_rig(clip):
            asset = self.by_name.get(clip)
            return (asset["anim"].get("skeleton", "") if asset and asset.get("status") == "extracted"
                    and asset.get("body") and asset.get("anim") else "")
        playable = {n for n, st in status.items() if st["playable"]}
        obs = observer.supported(plan, playable, extracted_rig,
                                 lambda n: self.stock.has_name(n, "skeleton"))
        fp_saw = observer.first_person_saw_nodes(plan, playable, extracted_rig,
                                                 lambda n: self.stock.has_name(n, "skeleton"))
        from mounts.doom_eternal.eternal.rules.model import observer_rig
        observers = {}
        for roles in obs.values():
            observers[roles[observer.PLAYER]] = observer_rig.DEST
            if observer.HELPER in roles:
                observers[roles[observer.HELPER]] = observer.SAW_DEST
        for clip in fp_saw.values():
            observers[clip] = observer.SAW_DEST
        conflicts = set(observers).intersection(c.lower() for c in clips)
        if conflicts:
            raise EmitError(f"clips shared by primary and observer rigs: {sorted(conflicts)}")
        return clips, observers

    def _carry_on_game_skeleton(self, asset: Mapping[str, Any], skeleton: str, observer_dest: str = "") -> None:
        """Carry a sync clip onto its recipient's stock skeleton."""
        from mounts.doom_eternal.eternal.rules.model.animation import convert_clip_bytes
        from mounts.doom_eternal.eternal.rules.model.convert import convert_skeleton
        from mounts.doom_eternal.eternal.rules.model import retarget as RT

        cache = self.__dict__.setdefault("_game_skeletons", {})
        key = (skeleton, observer_dest or skeleton)
        if key not in cache:
            source = self.by_name.get(skeleton.lower())
            if not source or source.get("status") != "extracted":
                raise EmitError(f"clip {asset['name']}: its Eternal skeleton {skeleton} is not in the inventory")
            cache[key] = (convert_skeleton(_read_object(source["body"]))[0], self.stock.read(key[1]))
        eternal, game = cache[key]
        clip = convert_clip_bytes(_read_object(asset["body"]), skeleton.encode("utf-8"))
        from mounts.doom_eternal.eternal.rules.model import observer_rig
        from mounts.doom_eternal.eternal.rules.sync import observer
        if observer_dest == observer_rig.DEST:
            body, rep = observer_rig.carry(clip, eternal, game)
        else:
            body, rep = RT.carry(
                clip,
                eternal,
                game,
                observer_dest or skeleton,
                promote_origin_to_root=(observer_dest == observer.SAW_DEST),
            )
        self.names.add(asset["name"])
        self._put(Carried(self.names.anim_path(asset["name"]), body, "anim", "converted", asset["name"]))
        self.report["game_skeleton_clips"][asset["name"]] = rep

    # ---------------------------------------------------------- decls
    def _md6defs(self) -> None:
        for md6, spec in self.recipe["md6defs"].items():
            mesh = spec["mesh"]
            skeleton = self.by_name[mesh.lower()]["mesh"]["skeleton"]
            aliases = []
            for asset in sorted(self.assets, key=lambda a: a["name"]):
                if asset["family"] != "anim" or asset.get("anim", {}).get("skeleton", "").lower() != skeleton.lower():
                    continue
                if self.names.anim_path(asset["name"]).lower() not in self.files:
                    continue
                alias = asset["name"].rsplit("/motion/", 1)[-1][: -len(".md6anim")]
                aliases.append(
                    "\t\talias {\n"
                    f"\t\t\tname \"{alias}\"\n"
                    f"\t\t\tanim \"{self.names.salted(asset['name'])}\"\n"
                    "\t\t}\n"
                )
            text = (
                "{\n"
                "\tinit {\n"
                f"\t\tmesh \"{self.names.salted(mesh)}\"\n"
                "\t\toffset ( 0 0 0 )\n"
                "\t\tcalcRefBoundsFromJoints 0\n"
                "\t}\n"
                "\tuserProps {\n\t}\n"
                "\tjointGroups {\n\t}\n"
                "\tevents {\n\t}\n"
                "\taliases {\n"
                + "".join(aliases)
                + "\t}\n"
                "}\n"
            )
            self._decl("md6def", md6, text, "placeholder", "TY5 (md6Def events, jointGroups and aliases)")
