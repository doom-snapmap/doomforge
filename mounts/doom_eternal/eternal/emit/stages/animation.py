"""The animation layer, the stepping turns carried in place, and 2016's leg rig.

A stage of the Eternal emit: methods of :class:`doomforge.eternal.emit.emitter.Emitter`, moved verbatim
from the one-file emitter (DFA step 8)."""

from __future__ import annotations

import contextlib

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


def _with_pose_alias(body: bytes, anim: str) -> bytes:
    """Bind an existing alias target as the host walk IK reference pose.

    A clip with frame commands also has an earlier anim block outside aliases.
    Only an actual alias can supply the insertion point.
    """
    from mounts.sdk.doom2016.anim.decltree import block, leaf, parse_text, q, write

    root = parse_text(body.decode("utf-8"))
    aliases = root.find("aliases")
    if aliases is None or any(a.find("name", "misc/af_pose") for a in aliases.all("alias")):
        return body
    for index, alias in enumerate(aliases.children):
        if alias.key == "alias" and alias.find("anim", anim):
            aliases.children.insert(index, block("alias", children=[
                leaf("name", q("misc/af_pose")), leaf("anim", q(anim)),
            ]))
            return write(root).encode("utf-8")
    return body


class AnimationStage:
    def _bind_traversal(self):
        from mounts.sdk.core.decl import decltext
        from mounts.sdk.core.decl.decltext import parse, unquote
        from mounts.sdk.doom2016.anim.decltree import parse_text, write
        from mounts.sdk.doom2016.snapmap import traversal

        entity = self.recipe["entity"]["entitydef"]
        actor = self.files[f"generated/decls/entitydef/mods/{self.salt}/{entity}.decl".lower()]
        edit = parse(actor.body.decode()).get("edit")
        behavior = unquote(edit.scalar("aiEditable", "behaviors", "decl"))
        if not behavior:
            return
        behavior_file = self.files.get(f"generated/decls/aibehavior/{behavior}.decl".lower())
        if not behavior_file:
            return
        behavior_decl = parse(behavior_file.body.decode())
        settings = behavior_decl.find("edit", "traversalBehaviors")
        if not settings or unquote(settings.scalar("traversalSubwebName")) != traversal.SUBWEB:
            if settings and unquote(settings.scalar("traversalMonsterType")) == traversal.NONE:
                self.report["traversal"] = dict(profile=traversal.NONE, monster=traversal.NONE,
                                               aas=unquote(edit.scalar("aiConstants", "movement", "aasName")),
                                               selectors={}, unsupported={})
            return
        monster = unquote(settings.scalar("traversalMonsterType"))
        name = unquote(edit.scalar("aiConstants", "animation", "animWebs", "animWebs[0]"))
        file = self.files[f"generated/decls/animweb/{name}.decl".lower()]
        web = parse_text(file.body.decode())
        def path_for(clip):
            return "cooked/anim/" + cooked(clip.removesuffix(".md6anim") + ".bmd6anim")
        def read(clip):
            return self.files[path_for(clip)].body
        def emit(clip, body):
            self._put(Carried(path_for(clip), body, "anim", "converted", clip))
        model_name = unquote(edit.scalar("renderModelInfo", "model"))
        model = self.files[f"generated/decls/md6def/{model_name}.decl".lower()]
        md = parse_text(model.body.decode())
        bindings = traversal.bind(self.stock, monster, web, read, md, emit)
        file.body = write(web).encode()
        model.body = write(md).encode()
        if not bindings["selectors"]:
            settings.remove("traversalSubwebName")
            settings.set("traversalMonsterType", decltext.quote(traversal.NONE))
            behavior_file.body = decltext.write(behavior_decl).encode()
        self.report["traversal"] = dict(profile=monster, monster=monster if bindings["selectors"] else traversal.NONE,
                                       aas=unquote(edit.scalar("aiConstants", "movement", "aasName")), **bindings)

    def _step_turn_clips(self) -> set[str]:
        """Clips the Eternal animWeb plays in a ``stepTransition`` node (the turns
        in place); carried with their root travel removed."""
        from mounts.doom_eternal.eternal.rules.animation.animweb import node_index
        from mounts.doom_eternal.eternal.rules.animation.inplace import step_turn_clips

        table = self._animlayer_table()
        web = table.need("animweb")
        asset = self.by_name.get(f"generated/decls/animweb/{web}.decl")
        if not asset or not asset.get("body"):
            raise EmitError(f"demon {self.recipe['demon']!r}: animlayer table key 'animweb' names {web!r}, "
                            "which the inventory does not hold (the step-turn clips cannot be found; "
                            "emit with --stepping-turns to carry them as they are)")
        return step_turn_clips(node_index(_read_object(asset["body"]).decode("utf-8", "replace")))

    def _animlayer_table(self):
        """The demon's animation-layer table, named by the recipe (``animlayer_table``)."""
        from mounts.doom_eternal.eternal.rules.animation.table import AnimlayerTableError, load_table

        try:
            return load_table(self.recipe.get("animlayer_table"), self.recipe.get("demon"))
        except AnimlayerTableError as exc:
            raise EmitError(str(exc)) from exc

    # ---------------------------------------------------------- animation layer
    def _seeker_mode(self) -> str:
        """The seeker form the recipe gives the decl generator (``--seeker``,
        default ``script``): the animation layer must agree with it, or the
        wave launches twice or never."""

        for spec in self.recipe.get("generators", []):
            args = list(spec.get("args", []))
            if "--seeker" in args and args.index("--seeker") + 1 < len(args):
                return args[args.index("--seeker") + 1]
        return "script"

    def _animlayer(self) -> bool:
        """TY5's animation layer (``python -m doomforge.eternal.rules.animation.build``): md6Defs
        with every clip's frame events, the animWeb, the pain graphs; written
        with the salt token, substituted here."""

        rel = self.recipe.get("animlayer")
        if not rel:
            return False
        from mounts.sdk.core import cachefs

        root = P.resolve(rel, self.recipe.get("demon"))
        if self.build_animlayer:
            from mounts.doom_eternal.eternal.rules.animation.build import build as build_animlayer
            root = P.output_path(root)

            # built in this run's own folder and read from there: the shared folder is the demon's for every emit
            # running at once, so a build into it raced another's (R-RF1: three pack emits on one machine). The
            # shared folder then takes the new layer whole (cachefs.publish_dir), for an emit that carries it as it is
            self.log(f"animlayer: building {rel} from {self.inventory_path.name}")
            src = self._run_folder() / "al"
            work = self._run_folder() / "alw"
            work.mkdir(parents=True, exist_ok=True)
            build_animlayer(self.inventory_path, src, work, seeker=self._seeker_mode(),
                            table=self._animlayer_table(), sync=self._sync_inputs())
            lock = contextlib.nullcontext()
        else:
            src = root
            lock = cachefs.entry_lock(root) if root.resolve().is_relative_to(P.home().resolve()) else contextlib.nullcontext()
        with lock:
            manifest = json.loads((src / "animlayer.manifest.json").read_text(encoding="utf-8"))
            bodies = [(entry, (src / entry["file"]).read_text(encoding="utf-8")) for entry in manifest["decls"]]
        if self.build_animlayer:
            try:
                cachefs.publish_dir(src, root)
            except (PermissionError, TimeoutError) as exc:
                # this emit has read its own layer; only the shared copy (for a later --no-animlayer-build) is stale
                self._degrade(rel, f"the shared animation layer was not replaced ({exc}); this emit used its own")
        count = 0
        companions = self._animlayer_table().get("companions", {})
        for entry, body in bodies:
            if entry.get("eternal") in companions:
                from mounts.sdk.doom2016.model.skeleton_edit import joint_table
                from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
                from mounts.doom_eternal.eternal.rules.animation.pain_location import bind_damage_locations

                # Resolve through the companion's own mesh. Its hierarchy
                # and damage regions are independent of the owner's leg rig.
                source = self.by_name[f"generated/decls/md6def/{entry['eternal']}.decl"]
                model = parse_text(_read_object(source["body"]).decode("utf-8"))
                mesh = unq(model.find("init").value("mesh"))
                skeleton = self.by_name[mesh.lower()]["mesh"]["skeleton"]
                joints = joint_table(self.files[self.names.skeleton_path(skeleton).lower()].body)
                body = bind_damage_locations(body, joints, {})
            table = self._animlayer_table()
            if table.get("automatic_pose") and entry.get("eternal") == table.need("primary_md6def"):
                from mounts.doom_eternal.eternal.read.decls import EternalDecls
                from mounts.doom_eternal.eternal.rules.animation.automatic_pose import bake

                self.report["automatic_pose"] = bake(
                    EternalDecls(self.inventory_path), table, lambda clip: self.files[self.names.anim_path(clip).lower()])
            scale = table.get("additive_scale")
            if scale and entry.get("eternal") == table.need("primary_md6def"):
                from mounts.doom_eternal.eternal.rules.animation.additive_scale import bake

                def source_text(kind, name):
                    asset = self.by_name[f"generated/decls/{kind}/{name}.decl"]
                    return _read_object(asset["body"]).decode()

                self.report["additive_scale"] = bake(
                    source_text("md6def", entry["eternal"]), source_text("aibehavior", scale["behavior"]),
                    scale["keys"], lambda clip: self.files[self.names.anim_path(clip).lower()])
            difficulty = self.recipe.get("animation_rate_difficulty")
            if difficulty and entry.get("eternal") == self._animlayer_table().need("primary_md6def"):
                from mounts.sdk.core import package
                from mounts.doom_eternal.eternal.rules.animation.playback import named_rates, retime

                actor = package.load(self.recipe["demon"]).source["entity"]
                settings = self._eternal_assets().decl_text("aiglobalsettings", "default")
                rates = named_rates(settings, actor, difficulty)
                name = entry["eternal"]
                source = self.by_name[f"generated/decls/md6def/{name}.decl"]
                body, clocks = retime(_read_object(source["body"]).decode(), body, rates,
                                      lambda clip: self.files[self.names.anim_path(clip).lower()])
                self.report["animation_rates"] = {"md6def/" + name: clocks}
            path = self.names.detoken(entry["file"])
            head, _, rest = path.partition("generated/decls/")
            type_folder, _, tail = rest.partition("/")
            path = f"generated/decls/{type_folder.lower()}/{tail}"
            self._put(Carried(path, self.names.detoken(body).encode("utf-8"), "decl", "animlayer", entry["file"]))
            count += 1
        self.report["animlayer"] = {"folder": rel, "decls": count, "rebuilt": self.build_animlayer}
        self.sync_layer = manifest.get("sync")
        self.damage_locations = manifest.get("damage_locations", {})
        self._hold_clips()
        return True

    def _hold_clips(self) -> None:
        """The targets' hold clips of the kills (doomforge.eternal.rules.sync.hold): each is the converted clip the
        animation layer names as its source (the demon's stagger loop), carried again under the hold clip's own
        name, so the events the layer gave that name are the kill's alone."""
        holds = (getattr(self, "sync_layer", None) or {}).get("hold_clips") or {}
        done = {}
        for hold, source in sorted(holds.items()):
            carried = self.files.get(self.names.anim_path(source).lower())
            if carried is None:
                raise EmitError(f"hold clip {hold}: its source clip {source} is not carried")
            self.names.add(hold)
            self._put(Carried(self.names.anim_path(hold), carried.body, "anim", "converted", hold))
            done[hold] = source
        self.report["sync_hold_clips"] = done

    def _sync_expected(self) -> None:
        """``<folder>.sync-expected.json`` beside the mod folder (like the gore table): per kill the 2016 interaction,
        its filter, inputs and validation in units (the decl generator's side), the participants with their clips,
        frame counts and every event with its frame and milliseconds, the wounds named, the kill and ragdoll frames
        and the player's release frame (the animation layer's side), the kills not written and why, and the stagger
        rule.  The inspector's sync trace reads it (work/GK/DESIGN.md section 3)."""
        layer = getattr(self, "sync_layer", None)
        found = sorted(self._run_folder().rglob("sync-expected.json")) if self.run_generators else []
        if layer is None and not found:
            return
        decl_side = json.loads(found[-1].read_text(encoding="utf-8")) if found else {}
        kills = (layer or {}).get("kills", {})
        clip_frames = {}
        for carried in self.files.values():
            if carried.kind == "anim":
                clip_frames[self.names.salted(carried.source).lower()] = carried
        from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
        from mounts.sdk.doom2016.anim.anim_r1 import parse_container

        rows = []
        for it in decl_side.get("interactions", []):
            nodes = []
            for path in it.get("nodes", []):
                k = json.loads(self.names.detoken(json.dumps(kills.get(path, {}))))
                for p in k.get("participants", []):
                    c = clip_frames.get(p["clip"].lower())
                    p["frames"] = AnimBlob(parse_container(c.body)["blob"], ">").h["numFrames"] if c else None
                    p["carried"] = c is not None
                nodes.append(dict(node=path, **k))
            rows.append({**json.loads(self.names.detoken(json.dumps(it))), "kills": nodes})
        from mounts.doom_eternal.eternal.rules.sync.expected import inspector_kills
        from mounts.doom_eternal.eternal.rules.sync import sounds as SN

        voice: dict = {}
        wound_sounds: dict = {}
        for carried in self.files.values():
            path = carried.path.lower()
            if carried.kind != "decl" or not path.endswith(".decl"):
                continue
            if "/aivoiceover/" in path or "/gorewounds/" in path:
                text = carried.body.decode("utf-8", "replace") if isinstance(carried.body, bytes) else str(carried.body)
                if "/aivoiceover/" in path:
                    for cat, decls in SN.voice_decls(text).items():
                        voice.setdefault(cat, []).extend(d for d in decls if d not in voice.get(cat, []))
                else:
                    sound = SN.wound_sound(text)
                    if sound:
                        wound_sounds.setdefault(carried.path.rsplit("/", 1)[-1][:-len(".decl")], sound)
        kill_rows = inspector_kills(rows, voice, wound_sounds)
        doc = {"schema": 1, "format": "doomforge.sync-expected.v1", "demon": self.recipe["demon"], "salt": self.salt,
               "entity_def": self.names.salted(self.recipe["entity"]["entitydef"]),
               "kills": kill_rows,
               "frame_rate_note": "ms = 2016 frame x 1000 / the clip's frame rate (30)",
               "stagger": decl_side.get("stagger"),
               "sync_entity": self.names.detoken(decl_side.get("entity") or "") or None,
               "participants": json.loads(self.names.detoken(json.dumps(decl_side.get("participants", [])))),
               "helpers_left_out": decl_side.get("helpers_left_out", []),
               "interactions": rows,
               "not_written": decl_side.get("not_written", []),
               "web": self.names.detoken((layer or {}).get("web", "")) or None,
               "sync_model": self.names.detoken((layer or {}).get("model", "")) or None,
               "carrier": self.names.detoken((layer or {}).get("carrier", "")) or None,
               "player_clips": [self.names.detoken(c) for c in (layer or {}).get("player_clips", [])],
               "participant_events": (layer or {}).get("participant_events", []),
               "player_clip_carry": self.report.get("game_skeleton_clips", {})}
        path = self.side.with_name(self.side.name + ".sync-expected.json")
        path.parent.mkdir(parents=True, exist_ok=True)   # an --out whose parent is new: written before the folder
        path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        self.report["sync_expected"] = str(path)
        self.report["sync"] = {"interactions": [r["name"] for r in rows], "sync_entity": doc["sync_entity"],
                               "web": doc["web"], "carrier": doc["carrier"], "not_written": doc["not_written"]}

    def _clip_events(self) -> list[str]:
        """Source of ``animation_events`` in gameplay/carriers.json: carrier md6Defs of clips played on game models."""
        out: list[str] = []
        layer = getattr(self, "sync_layer", None) or {}
        name = layer.get("carrier")
        if name:
            salted = self.names.detoken(name)
            if self.names.decl_path("md6def", salted).lower() in self.files:
                out.append(salted)
        for carrier in getattr(self, "weapon_clip_events", ()):
            if carrier not in out:
                out.append(carrier)
        return out

    def _attachment_tags(self) -> list[str]:
        """Source of ``attachment_tags`` in gameplay/carriers.json: carrier md6Defs whose ``props`` give tag info for
        attachments on a game model (arm blade on the player's body or 1P weapon on the player's hands)."""
        blade = getattr(self, "blade_layer", None) or {}
        tags = list(self._clip_events()) if blade.get("props") else []
        for carrier in getattr(self, "weapon_attachment_tags", ()):
            if carrier not in tags:
                tags.append(carrier)
        return tags

    def _interaction_rules(self):
        from mounts.sdk.doom2016.decls.keys2016 import Corpus
        from mounts.doom_eternal.eternal.rules.sync import build as SB
        from mounts.doom_eternal.eternal.rules.sync import interactions as SI

        corpus = Corpus.load_or_build(self.doom_root, P.shared_cache() / "keys2016.json")
        return SI.Rules(stagger_reaction=None, is_length=SB._is_length, has_2016=lambda n: self.stock.has_name(n),
                        corpus_has=lambda path: corpus.has("syncInteractions", path), constant=SB._constant)

    def _sync_inputs(self) -> dict:
        """Source and target data used to build playable sync interactions and their clips."""
        from mounts.sdk.core import package
        from mounts.sdk.doom2016.effects import gorebody

        return {"eternal_entity": package.load(self.recipe["demon"]).source["entity"],
                "carried_skeletons": list(self.recipe["skeletons"]),
                "game_skeleton": lambda name: self.stock.has_name(name, "skeleton"),
                "game_has": lambda name: self.stock.has_name(name) or self.stock.has_path(name),
                "interaction_rules": self._interaction_rules(),
                # how DOOM 2016's own gore bodies end once they ragdoll (doomforge.doom2016.effects.gorebody)
                "body_end": gorebody.stock(self.stock),
                # the arm blade's attachment rows and tag info for the carrier (doomforge.eternal.emit.stages.blade)
                **({"blade": self.blade_layer} if getattr(self, "blade_layer", None) else {}),
                **self._sync_sound_inputs()}

    def _sync_sound_inputs(self) -> dict:
        """The glory kills' host sounds (doomforge.eternal.rules.sync.sounds): Eternal's sound catalogue (the closure's
        ``sfx.pck``) and a reader of a decl outside the closure (the host, the player's entityDef, through the
        installed game's source adapter). Either left out when it cannot be had: the layer then adds no host sound."""
        out: dict = {}
        audio = (getattr(self, "inventory", None) or {}).get("audio") or {}
        if audio.get("sfx_pck"):
            from mounts.doom_eternal.eternal.rules.sync.sounds import catalogue

            out["sound_known"] = catalogue(_read_object(audio["sfx_pck"]))
        try:
            from mounts.doom_eternal.eternal.source import DoomEternal

            src = DoomEternal()
            out["eternal_decl"] = lambda path: src.read_decl(path)
        except Exception:           # no adapter: the host is read from the closure only
            pass
        return out

    # ---------------------------------------------------------- checks
    # ---------------------------------------------------------- leg IK
    def _leg_rig(self) -> None:
        """2016's leg IK for the demon (``doomforge.eternal.rules.animation.legrig``): Eternal's rig decl names the
        legs; the skeleton takes 2016's rig joint names and the rig's target and pole joints, every clip of
        the skeleton takes the tracks of those joints that reproduce its own legs, the texts that name the
        renamed joints are rewritten, and a walkIK decl of the legs is written and named by the entity."""
        from mounts.doom_eternal.eternal.rules.animation import legrig as LR
        from mounts.sdk.doom2016.anim.anim_r1 import parse_container
        from mounts.sdk.doom2016.model import md6_codec as M

        report: dict[str, Any] = {"carried": False}
        self.report["leg_rig"] = report
        base = self.recipe["skeletons"][0]
        rig_text = walk_text = ""
        for asset in self.assets:
            name = asset["name"].lower()
            if name.startswith("generated/decls/rigs/") and asset.get("body"):
                text = _read_object(asset["body"]).decode("utf-8", "replace")
                if f'"{base.lower()}"' in text.lower() and "idRigIKComponent" in text:
                    rig_text, report["rig_decl"] = text, asset["name"]
        walk_joints = self._animlayer_table().get("walk_ik_joints") if self.recipe.get("animlayer_table") else None
        if not rig_text and walk_joints is None:
            report["reason"] = "Eternal has no rig decl with an IK component for the skeleton"
            return
        for asset in self.assets:
            name = asset["name"].lower()
            if name.startswith("generated/decls/walkik/") and asset.get("body"):
                if not rig_text and walk_text:
                    raise EmitError("leg rig: ambiguous walkIK profile")
                walk_text, report["walkik_decl"] = _read_object(asset["body"]).decode("utf-8", "replace"), asset["name"]
        skeleton = self.files[self.names.skeleton_path(base).lower()]
        plan = LR.plan(skeleton.body, rig_text, walk_text=walk_text, walk_joints=walk_joints)
        if not rig_text:
            report["walk_ik_joints"] = walk_joints
        report["skipped"] = plan.skipped
        if not plan.limbs:
            report["reason"] = "the rig decl's limbs are not two legs of three joints"
            self.log("leg rig: not carried (" + "; ".join(plan.skipped) + ")")
            return
        before = len(LR.skeleton_edit.joint_table(skeleton.body))
        salted_base = self.names.salted(base)
        own = [c for c in self.files.values()
               if c.kind == "anim" and parse_container(c.body)["skel"].decode("utf-8") == salted_base]

        def full_frames():
            for carried in own:
                if not int.from_bytes(parse_container(carried.body)["blob"][0x0E:0x10], "big") & LR.ADDITIVE_FLAG:
                    yield from LR.sample(carried.body)
        # the knees bent to the side the clips bend them, before 2016's solve takes its plane from the base pose
        LR.bend_knees(skeleton.body, plan, full_frames())
        report["knees"] = plan.knee_report
        edited = LR.skeleton(skeleton.body, plan)
        # bake every clip of the skeleton first: the rig is carried only when 2016's solve reproduces the clips' own
        # legs (a leg whose knee the base pose bends against its clips came out 180 degrees over at the thigh until
        # bend_knees: R-SO1, R-SO2)
        baker = LR.Baker(edited, plan)
        table = self._animlayer_table()
        idle = (table.get("editor") or {}).get("idle_clip")
        reference = self.files.get(self.names.anim_path(idle).lower()) if idle else None
        if reference is not None:
            baker.set_reference(reference.body)
            report["additive_reference"] = idle
        else:
            report["additive_reference"] = "the skeleton's base pose (the animation-layer table names no idle clip)"
        clips = additive = 0
        worst = {"knee": 0.0, "foot": 0.0, "thigh": 0.0}
        per_clip: list[tuple[float, float, float, str]] = []
        baked: list[tuple[Any, bytes]] = []
        for carried in own:
            body, rep = baker.bake(carried.body)
            baked.append((carried, body))
            clips += 1
            additive += 1 if rep["additive"] else 0
            for key in worst:
                worst[key] = max(worst[key], rep[key])
            if not rep["additive"]:
                per_clip.append((round(rep["knee"], 3), round(rep["foot"], 3), round(rep["thigh"], 2), carried.path))
        report["solve_error"] = {k: round(v, 4) for k, v in worst.items()}
        report["solve_error_clips"] = [{"clip": c, "knee": k, "foot": f, "thigh": t}
                                       for k, f, t, c in sorted(per_clip, reverse=True)[:12]]
        if per_clip:
            mid_knee = sorted(c[0] for c in per_clip)[len(per_clip) // 2]
            mid_thigh = sorted(c[2] for c in per_clip)[len(per_clip) // 2]
            report["solve_error_median"] = {"knee": mid_knee, "thigh": mid_thigh}
            if mid_knee > LR.SOLVE_KNEE_LIMIT or mid_thigh > LR.SOLVE_THIGH_LIMIT:
                report["reason"] = (f"2016's leg solve does not reproduce the clips' legs: the median clip lies "
                                    f"{mid_knee:.1f} units (knee) and {mid_thigh:.1f} degrees (thigh) from its own legs")
                self._degrade(self.recipe["demon"], "leg rig not carried: " + report["reason"] + "; the forward legs "
                              "are kept (the clips' own leg rotations, no ground following)")
                self.log("leg rig: not carried (" + report["reason"] + ")")
                return
        skeleton.body = edited
        after = len(LR.skeleton_edit.joint_table(skeleton.body))
        self.skeleton_joints[base.lower()] = after
        for other in self.recipe["skeletons"][1:]:
            carried = self.files[self.names.skeleton_path(other).lower()]
            carried.body = LR.rename_only(carried.body, plan)
        if ((after + 7) & ~7) != ((before + 7) & ~7):
            # a mesh lists one remap byte per padded joint slot of its skeleton
            for carried in self.files.values():
                if carried.kind != "mesh":
                    continue
                model = M.parse_mesh(carried.body)
                if model.skeleton_name.decode("utf-8") == salted_base:
                    model.joint_remap = bytes(range((after + 7) & ~7))
                    carried.body = M.serialize_mesh(model)
        for carried, body in baked:
            carried.body = body
        rewrites = 0
        salted_model = self.names.salted(self.recipe["entity"]["model"])
        for carried in self.files.values():
            if carried.kind in ("decl", "edit", "script"):
                text = carried.body.decode("utf-8")
                # the rigged model's own articulated figure drives the rig targets through its foot bodies
                figure = "/articulatedfigure/" in carried.path.lower() and f'model "{salted_model}"' in text
                text, n = LR.rename_text(text, plan, figure_bodies=figure)
                if n:
                    carried.body = text.encode("utf-8")
                    rewrites += n
        decl_name = self.recipe["demon"]
        salted = self._decl("walkik", decl_name, LR.walk_ik_decl(plan, walk_text, rig_text), origin="leg rig")
        entity = self.files.get(self.names.decl_path("entitydef", self.recipe["entity"]["entitydef"]).lower())
        if entity is None:
            raise EmitError("leg rig: the entity's entityDef is not carried")
        text = entity.body.decode("utf-8")
        if "walkIKDecl" in text:
            raise EmitError("leg rig: the entityDef already names a walkIKDecl")
        head, sep, rest = text.partition("edit = {")
        if not sep:
            raise EmitError("leg rig: the entityDef has no edit block")
        indent = "\t\t" if "\n\tedit = {" in text else "\t"
        entity.body = (head + sep + "\n" + indent + f'walkIKDecl = "{salted}";' + rest).encode("utf-8")
        # the walk IK animator reads the ankles' places from the pose clip the model's animation set names
        # misc/af_pose (idAnimator_WalkIK::Init, FUN_14170FDD0): the reference clip under that name
        model = self.files.get(self.names.decl_path("md6def", self.recipe["entity"]["model"]).lower())
        posed = False
        if model is not None and reference is not None:
            updated = _with_pose_alias(model.body, self.names.salted(idle))
            posed = updated != model.body
            model.body = updated
        report.update({
            "carried": True,
            "renamed": plan.rename,
            "joints_added": [name for name, _parent, _like in plan.add],
            "joints": [before, after],
            "clips": clips,
            "additive_clips": additive,
            "text_rewrites": rewrites,
            "walkik": salted,
            "pose_alias": posed,

        })
        self.log(f"leg rig: {len(plan.limbs)} legs, {clips} clips ({additive} additive) carry the rig joints' tracks; "
                 f"2016's solve lies {worst['knee']:.3f} units (knee), {worst['foot']:.3f} (foot), "
                 f"{worst['thigh']:.2f} deg (thigh) from the clips' own legs; {rewrites} joint names rewritten")
