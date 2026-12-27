"""Weapon-specific stages of the Eternal emit (static pickup models, weapon md6Defs, hands prop
carrier, two-model hands subweb + retargeted hands clips, player weapon/ammo/projectile/damage
decls, pickup chains, HUD icons/reticles, and Lua scripts).

Used when ``recipe.get("kind") == "weapon"``; enemy emits never call these methods.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..base import (
    Any,
    Carried,
    EmitError,
    P,
    _read_object,
    clean_image_name,
    cooked,
)


def _strip_type_prefix(decl_type: str, name: str) -> str:
    prefix = decl_type.lower() + "/"
    return name[len(prefix):] if name.lower().startswith(prefix) else name


class WeaponStage:
    def _hands_subwebs(self) -> list[str]:
        """The gameplay/carriers.json ``hands_subwebs`` author key: standalone G1 hands_subweb decl names."""
        return list(getattr(self, "weapon_hands_subwebs", []))

    def _weapon_decl_reader(self):
        from mounts.doom_eternal.eternal.read.decls import EternalDecls

        src = self.__dict__.get("_weapon_decls_src")
        if src is None:
            src = self._weapon_decls_src = EternalDecls(self.inventory_path)

        def read(kind: str, name: str):
            if not name:
                return None
            if src.has(kind, name):
                return src.tree(kind, name)
            stripped = _strip_type_prefix(kind, name)
            if stripped != name and src.has(kind, stripped):
                return src.tree(kind, stripped)
            return None

        return src, read

    def _weapon_resolved_tree(self, read, kind: str, name: str):
        from mounts.sdk.core.decl.inherit import resolved

        tree = resolved(read, kind, name)
        if tree is not None:
            return tree
        stripped = _strip_type_prefix(kind, name)
        if stripped != name:
            return resolved(read, kind, stripped)
        return None

    def _weapon_static_models(self) -> None:
        """Convert multi-surface Eternal static ``.lwo`` models (e.g. pickup models) into DOOM 2016
        ``.bmodel`` binaries and register their surface materials before ``_materials`` runs."""
        from mounts.doom_eternal.eternal.read import staticmodel as SM

        entries = self.recipe.get("static_models") or []
        if not entries:
            return
        keep = set(self.recipe.get("mesh_material_keep") or ())
        rows: list[dict[str, Any]] = []
        for entry in entries:
            if isinstance(entry, str):
                src_name = entry
                out_name = entry[:-4] + ".bmodel" if entry.lower().endswith(".lwo") else entry + ".bmodel"
                mat_remap: dict[str, str] = {}
            else:
                src_name = entry["source"]
                out_name = entry.get("out") or (
                    src_name[:-4] + ".bmodel" if src_name.lower().endswith(".lwo") else src_name + ".bmodel"
                )
                mat_remap = dict(entry.get("material_remap") or {})
            asset = self.by_name.get(src_name.lower())
            if not asset or asset.get("status") != "extracted":
                self._degrade(src_name, "static model is absent from inventory: skipped")
                continue
            streams = asset.get("streams") or []
            lod0 = next((s for s in streams if s.get("lod") == 0 and s.get("status") == "extracted"), None)
            if lod0 is None:
                self._degrade(src_name, "static model has no extracted LOD0 stream: skipped")
                continue
            stub_bytes = _read_object(asset["body"])
            if lod0.get("decoded"):
                geom_bytes = _read_object(lod0["decoded"])
            else:
                stored_bytes = _read_object(lod0["stored"])
                decomp_sz = SM.lod0_decompressed_size(stub_bytes, len(stored_bytes))
                from mounts.doom_eternal.eternal.read.archives import EternalInstall
                from mounts.sdk.local_paths import resolve_local_path

                inst = EternalInstall(resolve_local_path("ETERNAL_INSTALL"))
                geom_bytes = inst.decode(stored_bytes, decomp_sz)
            stub = SM.parse_stub(stub_bytes)
            mats = list(dict.fromkeys(stub["materials"]))
            resolved_mats = [mat_remap.get(m, m) for m in mats]
            mat_map = {
                m: (mat_remap.get(m, m) if mat_remap.get(m, m) in keep else self.names.add(mat_remap.get(m, m)))
                for m in mats
            }
            bmodel_bytes, rep = SM.convert(stub_bytes, geom_bytes, mat_map)
            logical_lwo = out_name[:-len(".bmodel")] + ".lwo" if out_name.lower().endswith(".bmodel") else out_name
            salted_lwo = self.names.add(logical_lwo)
            salted_bmodel = salted_lwo[:-len(".lwo")] + ".bmodel" if salted_lwo.lower().endswith(".lwo") else salted_lwo + ".bmodel"
            req = cooked("cooked/model/" + salted_bmodel)
            self._put(Carried(req, bmodel_bytes, "mesh", "converted", src_name))
            mesh_key = src_name if src_name not in self.mesh_materials else f"{src_name}::{out_name}"
            self.mesh_materials[mesh_key] = list(dict.fromkeys(resolved_mats))
            rows.append({
                "source": src_name,
                "request": req,
                "logical": salted_lwo,
                "materials": list(dict.fromkeys(resolved_mats)),
                **rep,
            })
        self.report["weapon_static_models"] = rows

    def _weapon_sound_namer(self):
        """Return a ``md6def.DeclNamer`` that salts mod sound events while preserving stock 2016
        decls (such as ``base/misc/reload``)."""
        from mounts.sdk.doom2016.anim import naming
        from mounts.doom_eternal.eternal.rules.animation.md6def import DeclNamer

        stock = self.stock
        requested = self.__dict__.setdefault("weapon_sound_requests", [])

        class _WeaponDeclNamer(DeclNamer):
            def __call__(self, kind: str, value: str) -> str:
                if not value:
                    return value
                if kind == "sound":
                    if value not in requested:
                        requested.append(value)
                    out = naming.sound_decl(value)
                    self.seen[(kind, value)] = out
                    return out
                if stock.has_name(value):
                    self.seen[(kind, value)] = value
                    return value
                return super().__call__(kind, value)

        return _WeaponDeclNamer({})

    def _clip_frame_counts(self) -> dict[str, int]:
        """Frame count per extracted clip in the inventory (for last-frame event clamping)."""
        counts: dict[str, int] = {}
        for asset in self.assets:
            if asset.get("family") != "anim":
                continue
            verify = asset.get("verify")
            if isinstance(verify, dict):
                frames = verify.get("frames")
                if isinstance(frames, int) and frames > 0:
                    counts[asset["name"]] = frames
        return counts

    def _weapon_models_and_md6(self) -> None:
        """Convert weapon md6Defs from Eternal source (preserving tags, aliases, and frame events)
        and emit the G1 hands prop carrier md6Def registering ``tag "right_hand"`` on
        ``parent "righthandattach"``."""
        from mounts.sdk.doom2016.weapon import hands as WH
        from mounts.doom_eternal.eternal.rules.animation import md6def as MD6

        self.weapon_attachment_tags: list[str] = []
        self.weapon_clip_events: list[str] = []
        self.weapon_hands_subwebs: list[str] = []
        self.weapon_sound_requests: list[str] = self.__dict__.get("weapon_sound_requests", [])
        spec = self.recipe.get("weapon") or {}
        md6_specs = self.recipe.get("md6defs") or {}
        converted_clips = {
            a["name"]
            for a in self.assets
            if a.get("family") == "anim"
            and a.get("status") == "extracted"
            and self.names.anim_path(a["name"]).lower() in self.files
        }
        frame_counts = self._clip_frame_counts()
        namer = self._weapon_sound_namer()
        md6_reports: dict[str, Any] = {}
        fallback_md6s: dict[str, Any] = {}

        for md6_out, mspec in md6_specs.items():
            src_md6 = mspec.get("source")
            src_asset = self.by_name.get(f"generated/decls/md6def/{src_md6}.decl".lower()) if src_md6 else None
            if src_asset and src_asset.get("body"):
                raw_text = _read_object(src_asset["body"]).decode("utf-8", "replace")
                text, rep, _rows = MD6.convert_md6def(
                    raw_text,
                    converted_clips,
                    frame_counts,
                    namer,
                    engine_tags=False,
                    actor=False,
                    body=False,
                    clip_event_supplements=mspec.get("clip_event_supplements"),
                    script_sound_events=frozenset(mspec.get("script_sound_events", ())),
                )
                text = self.names.detoken(text)
                self._decl("md6def", md6_out, text, origin="weapon")
                md6_reports[md6_out] = {
                    "source": src_md6,
                    "aliases_kept": rep["aliases"]["kept"],
                    "aliases_dropped": rep["aliases"]["dropped_missing_clip"],
                    "emitted_events": rep["events"]["stats"].get("emitted_events", 0),
                    "supplemented_events": rep.get("supplemented_events", 0),
                    "script_sound_events": rep["events"]["stats"].get("script_sound_events", 0),
                }
            else:
                fallback_md6s[md6_out] = mspec

        if fallback_md6s:
            saved = self.recipe.get("md6defs")
            self.recipe = dict(self.recipe, md6defs=fallback_md6s)
            try:
                self._md6defs()
            finally:
                self.recipe = dict(self.recipe, md6defs=saved)

        if md6_reports:
            self.report["weapon_md6defs"] = md6_reports

        primary_md6 = spec.get("hands_model_md6")
        if not primary_md6:
            return
        salted_weapon_md6 = self.names.add(primary_md6)
        carrier_name = spec.get("hands_carrier_md6") or f"player/{self.owner}_hands_carrier.md6"
        carrier_text = WH.hands_prop_md6def(
            salted_weapon_md6,
            base_md6=spec.get("hands_base_md6", WH.DEFAULT_HANDS_BASE),
            tag_name=spec.get("attach_tag", WH.DEFAULT_ATTACH_TAG),
            parent_joint=spec.get("parent_joint", WH.DEFAULT_PARENT_JOINT),
        )
        salted_carrier = self._decl("md6def", carrier_name, carrier_text, origin="weapon")
        self.weapon_attachment_tags.append(salted_carrier)
        self._weapon_carrier_info = {
            "name": carrier_name,
            "salted": salted_carrier,
            "weapon_md6": salted_weapon_md6,
            "base_md6": spec.get("hands_base_md6", WH.DEFAULT_HANDS_BASE),
            "tag": spec.get("attach_tag", WH.DEFAULT_ATTACH_TAG),
            "parent": spec.get("parent_joint", WH.DEFAULT_PARENT_JOINT),
        }
        self.report["weapon_hands_prop"] = {
            "carrier": salted_carrier,
            "weapon_md6": salted_weapon_md6,
            "tag": spec.get("attach_tag", WH.DEFAULT_ATTACH_TAG),
            "parent": spec.get("parent_joint", WH.DEFAULT_PARENT_JOINT),
        }

        third_person_md6 = spec.get("third_person_md6")
        if third_person_md6:
            salted_3p_md6 = self.names.add(third_person_md6)
            tp_carrier_name = spec.get("third_person_carrier_md6") or f"player/{self.owner}_3p_carrier.md6"
            tp_carrier_text = WH.third_person_prop_md6def(
                salted_3p_md6,
                base_md6=spec.get("third_person_base_md6", WH.DEFAULT_3P_PLAYER_BASE),
            )
            salted_tp_carrier = self._decl("md6def", tp_carrier_name, tp_carrier_text, origin="weapon")
            self.weapon_attachment_tags.append(salted_tp_carrier)
            self.report["weapon_3p_prop"] = {
                "carrier": salted_tp_carrier,
                "weapon_3p_md6": salted_3p_md6,
                "base_md6": spec.get("third_person_base_md6", WH.DEFAULT_3P_PLAYER_BASE),
            }

    def _stock_weapon_tree(self, name: str):
        """A stock DOOM 2016 weapon decl as its inherit chain gives it, or None."""
        from mounts.sdk.core.decl import decltext
        from mounts.sdk.core.decl.inherit import resolved

        def read(kind: str, decl: str):
            path = f"generated/decls/{kind}/{decl}.decl"
            if not self.stock.has_path(path):
                return None
            return decltext.parse(self.stock.read(path).decode("utf-8", "replace"))

        return resolved(read, "weapon", name) if name else None

    def _weapon_host_subweb(self, spec):
        """The stock subweb whose states complete the port's (``doom2016.weapon.hands``): the subweb the 2016 weapon
        the port inherits names (``subweb_normal``) in the SnapMap player's hands web, and the md6Def that weapon
        animates (``upgradeModel``, the name the web's ``modelInfos`` lists). ``(None, None)`` with a degrade when
        the recipe names no 2016 weapon or the game lacks the web."""
        from mounts.sdk.core.decl.decltext import unquote
        from mounts.sdk.doom2016.weapon import hands as WH

        base = spec.get("base_inherit")
        tree = self._stock_weapon_tree(base) if base else None
        edit = tree.find("edit") if tree is not None else None
        subweb = unquote(edit.scalar("subweb_normal")) if edit is not None else None
        web_path = f"generated/decls/animweb/{WH.HANDS_WEB}.decl"
        if not subweb or not self.stock.has_path(web_path):
            self._degrade(base or "weapon.base_inherit",
                          "no stock weapon names a hands subweb for this port: the hands web has only the source "
                          "game's states")
            return None, None
        host = WH.read_host_subweb(self.stock.read(web_path).decode("utf-8", "replace"), subweb)
        model = unquote(edit.scalar("upgradeModel")) or unquote(edit.scalar("handsModelMD6"))
        return host, model

    def _weapon_hands_web(self) -> None:
        """Build standalone G1 ``hands_subweb`` fragment decl(s), retarget referenced 1P hands clips
        onto DOOM 2016's hands skeleton, and attach converted hands clip events to the carrier."""
        from mounts.sdk.doom2016.weapon import hands as WH
        from mounts.doom_eternal.eternal.rules.model.animation import convert_clip_bytes
        from mounts.doom_eternal.eternal.rules.model.convert import convert_skeleton
        from mounts.doom_eternal.eternal.rules.weapon import handsweb as HW

        spec = self.recipe.get("weapon") or {}
        src_web_name = spec.get("source_animweb")
        src_subweb = spec.get("source_subweb")
        primary_md6 = spec.get("hands_model_md6")
        if not (src_web_name and src_subweb and primary_md6):
            return

        web_asset = self.by_name.get(f"generated/decls/animweb/{src_web_name}.decl".lower())
        if not web_asset or not web_asset.get("body"):
            self._degrade(src_web_name, "source hands animWeb is absent from inventory: no hands_subweb emitted")
            return
        web_text = _read_object(web_asset["body"]).decode("utf-8", "replace")
        available = {
            a["name"]
            for a in self.assets
            if a.get("family") == "anim" and a.get("status") == "extracted"
        }
        salted_weapon_md6 = self.names.add(primary_md6)
        source_weapon_md6 = spec.get("source_weapon_md6") or primary_md6

        variants = spec.get("subweb_variants") or [{"name": spec.get("subweb_name") or src_subweb, "mod_index": 0}]
        host, host_weapon_model = self._weapon_host_subweb(spec)
        self.weapon_subweb_states: dict[str, set[str]] = {}
        built_rows: list[dict[str, Any]] = []
        built_results: list[tuple[str, Any, tuple[str, ...]]] = []
        all_hands_clips: list[str] = []
        seen_hands: set[str] = set()
        borrowed_stock_clips: list[str] = []
        seen_borrowed: set[str] = set()
        degraded_once: set[str] = set()

        def degrade_once(name: str, what: str) -> None:
            if (name, what) not in degraded_once:
                degraded_once.add((name, what))
                self._degrade(name, what)

        for entry in variants:
            out_subweb = entry["name"]
            mod_index = int(entry.get("mod_index", 0))
            res = HW.build_hands_subweb(
                web_text,
                src_subweb,
                weapon_md6=salted_weapon_md6,
                out_subweb=out_subweb,
                mod_index=mod_index,
                source_weapon_md6=source_weapon_md6,
                available_clips=available,
                hands_clip_namer=lambda c: self.names.add(c),
                weapon_clip_namer=lambda c: self.names.add(c),
                fallback_weights={**spec.get("fallback_blend_weights", {}), **entry.get("fallback_blend_weights", {})},
                host=host,
                host_weapon_model=host_weapon_model,
            )
            self.weapon_subweb_states[out_subweb] = {node.name for node in res.nodes}
            for clip in res.missing_clips:
                degrade_once(clip, "clip named by hands animWeb is absent from source archives: skipped quietly")
            taken = (res.host or {}).get("states_taken") or ()
            if taken:
                degrade_once(res.host["host"],
                             f"{len(taken)} hands states DOOM 2016 asks of every weapon and the source game's "
                             f"subweb lacks ({', '.join(taken)}) are this stock subweb's, "
                             f"{len(res.host['stock_clips_kept'])} of their clips stock hands clips posed for the "
                             "stock weapon")
                for sclip in (res.host.get("stock_clips_kept") or ()):
                    if sclip.lower() not in seen_borrowed:
                        seen_borrowed.add(sclip.lower())
                        borrowed_stock_clips.append(sclip)
            for clip in res.hands_clips:
                if clip.lower() not in seen_hands:
                    seen_hands.add(clip.lower())
                    all_hands_clips.append(clip)
            extra_models = tuple((res.host or {}).get("stock_models_kept") or ())
            built_results.append((out_subweb, res, extra_models))
            built_rows.append({
                "subweb": WH.hands_subweb_path(out_subweb, salt=self.salt),
                "mod_index": mod_index,
                "nodes": len(res.nodes),
                "hands_clips": len(res.hands_clips),
                "weapon_clips": len(res.weapon_clips),
                "missing_clips": len(res.missing_clips),
                "collapsed_equations": len(res.collapsed_equations),
                "filters_cleared": res.cleared_filters,
                "blend_parms_dropped": res.dropped_blend_parms,
                "host": res.host,
            })

        # Retarget every referenced 1P hands clip onto DOOM 2016's stock hands skeleton.
        hands_skl_name = spec.get("hands_skeleton") or "md6/player/human/base/assets/mesh/marine.md6skl"
        retargeted_count = 0
        retargeted: dict[str, bytes] = {}
        game_skl: bytes | None = None
        if all_hands_clips and self.stock.has_name(hands_skl_name, "skeleton"):
            e_skl_asset = self.by_name.get(hands_skl_name.lower())
            if e_skl_asset is None:
                e_skl_asset = self._eternal_assets().skeleton(hands_skl_name)
            if e_skl_asset is not None and e_skl_asset.get("body"):
                eternal_skl = convert_skeleton(_read_object(e_skl_asset["body"]))[0]
                game_skl = self.stock.read(hands_skl_name)
                clips_2016: dict[str, bytes] = {}
                for clip in all_hands_clips:
                    c_asset = self.by_name.get(clip.lower())
                    if not c_asset or c_asset.get("status") != "extracted":
                        continue
                    clips_2016[clip] = convert_clip_bytes(
                        _read_object(c_asset["body"]),
                        hands_skl_name.encode("utf-8"),
                    )
                if clips_2016:
                    retargeted, _reps = HW.retarget_hands_clips(
                        clips_2016, eternal_skl, game_skl, hands_skl_name
                    )
                    for clip, body in retargeted.items():
                        self.names.add(clip)
                        self._put(Carried(self.names.anim_path(clip), body, "anim", "converted", clip))
                        retargeted_count += 1
            else:
                self._degrade(hands_skl_name, "Eternal hands skeleton absent: 1P hands clips not retargeted")

        # Rebase borrowed host locomotion/melee hands clips (jump/fall/land/melee_into/melee_out)
        # from the stock host weapon's idle pose onto this ported weapon's retargeted idle pose so
        # jumping and melee recovery never push the weapon forward to the stock weapon's rest pose.
        rebased_clip_map: dict[str, str] = {}
        frame_sounds = spec.get("borrowed_frame_sounds", {})
        if host is not None and game_skl is not None and borrowed_stock_clips and retargeted:
            host_idle_clip = next(
                (t.anims[0].clip for n in host.nodes if n.name == "idle" for t in n.trees if t.model_index == 0 and t.anims),
                None,
            )
            port_idle_clip = next(
                (c for c in retargeted if c.replace("\\", "/").rsplit("/", 1)[-1].lower() == "idle.md6anim"),
                None,
            )
            if host_idle_clip and port_idle_clip and self.stock.has_name(host_idle_clip, "anim"):
                host_idle_bytes = self.stock.read(host_idle_clip)
                port_idle_bytes = retargeted[port_idle_clip]
                for sclip in borrowed_stock_clips:
                    wmode = WH.borrowed_clip_rebase_mode(sclip)
                    if (wmode is None and sclip not in frame_sounds) or not self.stock.has_name(sclip, "anim"):
                        continue
                    rebased_bytes = self.stock.read(sclip)
                    if wmode is not None:
                        rebased_bytes = WH.rebase_borrowed_hands_clip(
                            rebased_bytes, host_idle_bytes, port_idle_bytes, game_skl, weight_mode=wmode,
                        )
                    leaf = sclip.replace("\\", "/").rsplit("/", 1)[-1]
                    owner_slug = self.owner.replace("-", "_")
                    logical_out = f"md6/player/human/base/motion/rebased/{owner_slug}/{leaf}"
                    salted_out = self.names.add(logical_out)
                    self._put(Carried(self.names.anim_path(logical_out), rebased_bytes, "anim", "converted", sclip))
                    rebased_clip_map[sclip] = salted_out
                    retargeted_count += 1
        if rebased_clip_map:
            self.report["weapon_hands_clips_rebased"] = sorted(rebased_clip_map.keys())

        # Optional recipe-driven extra subweb states (e.g. baked additive secondary reload animations).
        variants_by_name = {v["name"]: v for v in variants}
        baked_weapon_clips: dict[tuple[str, str, str], str] = {}
        baked_event_clones: dict[str, str] = {}  # salted_src_clip -> salted_baked_clip
        primary_md6 = spec.get("hands_model_md6")
        wep_skl_bytes: bytes | None = None
        for sk_name in (self.recipe.get("skeletons") or ()):
            sk_path = self.names.skeleton_path(sk_name).lower()
            if sk_path in self.files:
                wep_skl_bytes = self.files[sk_path].body
                break

        def _resolve_extra_weapon_clip(st_spec: dict[str, Any]) -> str | None:
            wclip = st_spec.get("weapon_clip")
            if not wclip:
                return None
            if not st_spec.get("bake_additive"):
                return self.names.add(wclip)
            base_clip = st_spec.get("weapon_base_clip")
            st_name = st_spec["name"]
            cache_key = (st_name, wclip.lower(), (base_clip or "").lower())
            if cache_key in baked_weapon_clips:
                return baked_weapon_clips[cache_key]
            if not base_clip or wep_skl_bytes is None:
                return None
            add_carried = self.files.get(self.names.anim_path(wclip).lower())
            base_carried = self.files.get(self.names.anim_path(base_clip).lower())
            if not add_carried or not base_carried:
                return None
            baked_bytes = WH.bake_additive_weapon_clip(base_carried.body, add_carried.body, wep_skl_bytes)
            owner_slug = self.owner.replace("-", "_")
            logical_baked = f"md6/objects/weapons/{owner_slug}/baked/{st_name}.md6anim"
            salted_baked = self.names.add(logical_baked)
            self._put(Carried(self.names.anim_path(logical_baked), baked_bytes, "anim", "converted", wclip))
            baked_weapon_clips[cache_key] = salted_baked
            baked_event_clones[self.names.add(wclip)] = salted_baked
            return salted_baked

        # Emit final hands_subweb fragments with any rebased borrowed clip paths and extra states applied.
        for out_subweb, res, extra_models in built_results:
            final_nodes = list(WH.rewrite_subweb_clips(res.nodes, rebased_clip_map) if rebased_clip_map else res.nodes)
            extra_states = (variants_by_name.get(out_subweb) or {}).get("extra_states") or ()
            if extra_states:
                existing_names = {n.name for n in final_nodes}
                immediate_bp = {
                    "srcAnim": "",
                    "exceptSrcAnim": "",
                    "destAnim": "",
                    "sourceStartFrame": 0,
                    "sourceDuration": 32767,
                    "destStartFrame": 0,
                    "destDuration": 3,
                }
                end_to_idle_bp = {
                    "srcAnim": "",
                    "exceptSrcAnim": "",
                    "destAnim": "",
                    "sourceStartFrame": 0,
                    "sourceDuration": 3,
                    "destStartFrame": 0,
                    "destDuration": 3,
                    "sourceEndRelative": True,
                }
                for st_spec in extra_states:
                    st_name = st_spec["name"]
                    if st_name in existing_names:
                        continue
                    hclip_src = st_spec.get("hands_clip")
                    wclip_salted = _resolve_extra_weapon_clip(st_spec)
                    if not hclip_src or not wclip_salted:
                        continue
                    hclip_salted = self.names.add(hclip_src)
                    # Match modelIndex 0 duration to the weapon clip and use WRAP_CLAMP so
                    # idAnimWeb's sourceEndRelative edge back to idle actually fires when the
                    # weapon clip completes (WRAP_REPEAT on modelIndex 0 never finishes).
                    hands_rate: float | None = None
                    wclip_file = self.files.get(self.names.anim_path(wclip_salted).lower())
                    if wclip_file is None and st_spec.get("bake_additive"):
                        owner_slug = self.owner.replace("-", "_")
                        logical_baked = f"md6/objects/weapons/{owner_slug}/baked/{st_name}.md6anim"
                        wclip_file = self.files.get(self.names.anim_path(logical_baked).lower())
                    hclip_file = self.files.get(self.names.anim_path(hclip_src).lower())
                    if wclip_file is not None and hclip_file is not None:
                        from mounts.sdk.doom2016.anim import anim_tracks as AT

                        wf = len(AT.sample(wclip_file.body))
                        hf = len(AT.sample(hclip_file.body))
                        if wf > 0 and hf > 0 and abs(hf - wf) > 1:
                            hands_rate = round(hf / wf, 4)
                    out_edges: list[WH.HandsEdgeSpec] = [
                        WH.HandsEdgeSpec(to_state="idle", blend_parms=dict(end_to_idle_bp))
                    ]
                    seen_targets = {"idle"}
                    for target in (
                        *(st_spec.get("interrupt_states") or ()),
                        "zoom_in",
                        "bringdown_instant",
                        "bringdown_empty",
                    ):
                        if target in existing_names and target not in seen_targets:
                            seen_targets.add(target)
                            out_edges.append(WH.HandsEdgeSpec(to_state=target, blend_parms=dict(immediate_bp)))
                    new_node = WH.HandsNodeSpec(
                        name=st_name,
                        trees=(
                            WH.HandsTreeSpec(
                                model_index=0,
                                blend_eq="anim0",
                                anims=(WH.HandsAliasSpec(clip=hclip_salted, wrap="WRAP_CLAMP", rate=hands_rate),),
                            ),
                            WH.HandsTreeSpec(
                                model_index=1,
                                blend_eq="anim0",
                                anims=(WH.HandsAliasSpec(clip=wclip_salted, wrap="WRAP_CLAMP"),),
                            ),
                        ),
                        edges=tuple(out_edges),
                    )
                    from_set = set(st_spec.get("from_states") or ("idle",))
                    for idx, node in enumerate(final_nodes):
                        if node.name in from_set and not any(
                            e.to_subweb is None and e.to_state == st_name for e in node.edges
                        ):
                            final_nodes[idx] = WH.HandsNodeSpec(
                                name=node.name,
                                trees=node.trees,
                                edges=(*node.edges, WH.HandsEdgeSpec(to_state=st_name, blend_parms=dict(immediate_bp))),
                                delta=node.delta,
                                custom_flags=node.custom_flags,
                            )
                    final_nodes.append(new_node)
                    existing_names.add(st_name)
                    self.weapon_subweb_states.setdefault(out_subweb, set()).add(st_name)
            decl_text = WH.hands_subweb_decl(out_subweb, salted_weapon_md6, final_nodes, extra_models=extra_models)
            req = WH.hands_subweb_path(out_subweb, salt=self.salt)
            self._put(Carried(req, decl_text.encode("utf-8"), "decl", "weapon", "hands_subweb"))
            self.weapon_hands_subwebs.append(req)

        # Clone frame events from source additive clips onto any baked weapon clips on the weapon md6Def.
        if baked_event_clones and primary_md6:
            from mounts.doom_eternal.eternal.rules.animation import decltree as DT

            md6_req = f"generated/decls/md6def/{salted_weapon_md6}.decl".lower()
            md6_carried = self.files.get(md6_req)
            if md6_carried is not None:
                md6_root = DT.parse_text(md6_carried.body.decode("utf-8", "replace"))
                ev_block = md6_root.find("events")
                if ev_block is not None:
                    clones_lower = {k.lower(): v for k, v in baked_event_clones.items()}
                    existing_ev_anims = {DT.unq(a.head[1]).lower() for a in ev_block.all("anim") if len(a.head) >= 2}
                    added_ev = False
                    for anim in list(ev_block.all("anim")):
                        if len(anim.head) < 2:
                            continue
                        apath = DT.unq(anim.head[1]).lower()
                        if apath in clones_lower and clones_lower[apath].lower() not in existing_ev_anims:
                            cloned = DT.parse_text("{\n" + DT.write(anim) + "\n}").find("anim")
                            if cloned is not None:
                                cloned.head[1] = DT.q(clones_lower[apath])
                                ev_block.children.append(cloned)
                                existing_ev_anims.add(clones_lower[apath].lower())
                                added_ev = True
                    if added_ev:
                        self._decl("md6def", primary_md6, DT.write(md6_root), origin="weapon")
        self.report["weapon_hands_subwebs"] = built_rows
        self.report["weapon_hands_clips_retargeted"] = retargeted_count
        self.report["clips"] = int(self.report.get("clips", 0)) + retargeted_count

        # Carry frame events for our retargeted hands clips from Eternal's fp_hands.md6 onto the carrier,
        # plus any stock fp_hands.md6 frame events belonging to rebased borrowed clips.
        src_hands_md6 = spec.get("source_hands_md6")
        carrier_info = getattr(self, "_weapon_carrier_info", None)
        if carrier_info and retargeted_count > 0:
            from mounts.doom_eternal.eternal.rules.animation import decltree as DT, md6def as MD6, md6grammar as legacy

            event_blocks: list[str] = []
            emitted_ev_count = 0
            if src_hands_md6:
                h_asset = self.by_name.get(f"generated/decls/md6def/{src_hands_md6}.decl".lower())
                if h_asset and h_asset.get("body"):
                    raw_h = _read_object(h_asset["body"]).decode("utf-8", "replace")
                    blocks = legacy._top_level_blocks(raw_h)
                    if "events" in blocks:
                        ev_node = DT.parse_text("{\n" + blocks["events"] + "\n}").find("events")
                        namer = self._weapon_sound_namer()
                        ev_out, ev_rep, _rows = MD6.convert_events(
                            ev_node,
                            set(all_hands_clips),
                            self._clip_frame_counts(),
                            namer,
                            actor=False,
                            body=False,
                        )
                        if ev_out.children:
                            ev_text = self.names.detoken(DT.write(ev_out))
                            event_blocks.append(ev_text[ev_text.find("{") + 1:ev_text.rfind("}")].strip("\r\n"))
                            emitted_ev_count += ev_rep["stats"].get("emitted_events", 0)
            if rebased_clip_map:
                stock_fp = f"generated/decls/md6def/{carrier_info['base_md6']}.decl"
                if self.stock.has_path(stock_fp):
                    raw_stock = self.stock.read(stock_fp).decode("utf-8", "replace")
                    sblocks = legacy._top_level_blocks(raw_stock)
                    if "events" in sblocks:
                        sev_node = DT.parse_text("{\n" + sblocks["events"] + "\n}").find("events")
                        rebased_lower = {k.lower(): v for k, v in rebased_clip_map.items()}
                        copied = DT.block("events")
                        sound_aliases = spec.get("borrowed_sound_aliases", {})
                        namer = self._weapon_sound_namer()
                        for anim in (sev_node.all("anim") if sev_node is not None else ()):
                            apath = DT.unq(anim.head[1]).lower()
                            if apath in rebased_lower:
                                for event in anim.all("event"):
                                    sound = event.find("sound")
                                    if sound and (replacement := sound_aliases.get(sound.name)):
                                        sound.head[1] = DT.q(self.names.detoken(namer("sound", replacement)))
                                for cue in frame_sounds.get(apath, ()):
                                    sound_name = self.names.detoken(namer("sound", cue["sound"]))
                                    anim.children.append(DT.block("event", DT.q("ae_soundWeapon"), children=[
                                        DT.leaf("frame", cue["frame"]), DT.leaf("row", len(anim.all("event"))),
                                        DT.leaf("locked", 0), DT.leaf("sound", DT.q(sound_name)),
                                    ]))
                                anim.head[1] = DT.q(rebased_lower[apath])
                                copied.children.append(anim)
                                emitted_ev_count += len(anim.all("event"))
                        if copied.children:
                            ctext = DT.write(copied)
                            event_blocks.append(ctext[ctext.find("{") + 1:ctext.rfind("}")].strip("\r\n"))
            if event_blocks:
                inner = "\n".join(b for b in event_blocks if b) + "\n"
                carrier_text = WH.hands_prop_md6def(
                    carrier_info["weapon_md6"],
                    base_md6=carrier_info["base_md6"],
                    tag_name=carrier_info["tag"],
                    parent_joint=carrier_info["parent"],
                    events_body=inner,
                )
                self._decl("md6def", carrier_info["name"], carrier_text, origin="weapon")
                self.weapon_clip_events.append(carrier_info["salted"])
                self.report["weapon_hands_clip_events"] = emitted_ev_count

    def _weapon_key_corpus(self):
        from mounts.sdk.doom2016.decls.keys2016 import Corpus

        corpus = self.__dict__.get("_weapon_keys2016")
        if corpus is None:
            corpus = self._weapon_keys2016 = Corpus.load_or_build(
                self.doom_root, P.shared_cache() / "keys2016.json"
            )
        return corpus

    def _weapon_ref_resolver(self, decl_map: dict[str, str], sound_events: set[str], sound_aliases=None):
        """Map Eternal decl/sound references inside weapon/ammo/projectile/damage decls onto either
        our salted emitted decls, our salted sound decls, or existing DOOM 2016 stock decls."""
        stock = self.stock
        salt = self.salt
        requested = self.__dict__.setdefault("weapon_sound_requests", [])
        aliases = sound_aliases or {}

        def resolve(raw: str, path: str) -> str | None:
            low = raw.lower()
            if low in aliases:
                replacement = aliases[low]
                if replacement is None:
                    return ""
                if replacement.lower() not in sound_events:
                    raise EmitError(f"Weapon sound alias {raw} needs an extracted event: {replacement}")
                raw = replacement
                low = raw.lower()
            if low.startswith("#str_"):
                return self._weapon_text(raw)
            if low in decl_map:
                return decl_map[low]
            # Strip Eternal type prefix when matching against decl_map
            if "/" in low:
                _, rest = low.split("/", 1)
                if rest in decl_map:
                    return decl_map[rest]
            # Sound event fields: ported mod sounds take priority over stock DOOM 2016 SP names
            # (which exist in stock archives but belong to SP-only banks silent in SnapMap).
            leaf = raw.rsplit("/", 1)[-1]
            if leaf.lower() in sound_events or path.lower().endswith("sound"):
                if raw.startswith("mods/"):
                    return raw
                if leaf.lower() in sound_events and raw.lower().startswith(("play_", "stop_")):
                    if raw not in requested:
                        requested.append(raw)
                    return f"mods/{salt}/{leaf}_{salt}"
                if raw.startswith("ui/") or stock.has_name(raw):
                    return raw
                if raw.lower().startswith(("play_", "stop_")):
                    if raw not in requested:
                        requested.append(raw)
                    return f"mods/{salt}/{leaf}_{salt}"
            return raw

        return resolve

    def _weapon_effects(self, spec, source, corpus, sound_events):
        """Convert the authored weapon, projectile, impact and beam effects with the shared FX writer."""
        from types import SimpleNamespace

        from mounts.sdk.core.decl.decltext import Node, quote, write
        from mounts.doom_eternal.eternal.rules.chassis.core import Ctx, TYPE_FOLDER
        from mounts.doom_eternal.eternal.rules.chassis.decls import eternal_loop_events, eternal_sound_events
        from mounts.doom_eternal.eternal.rules.effects import fxbuild
        from mounts.doom_eternal.eternal.rules.effects.effects import Effects, StockMaterials

        plans = spec.get("effects")
        if not plans:
            return {}
        ctx = Ctx(source, corpus, self.stock, sound_events)
        ctx.eternal_events = eternal_sound_events(self.inventory_path)
        ctx.loop_events = eternal_loop_events(self.inventory_path)
        ctx.names = SimpleNamespace(lasers=None, animweb=spec["source_animweb"].removeprefix("animweb/"),
                                    md6=spec["source_weapon_md6"].removeprefix("md6def/"))
        ctx.plan = {key: list(plans.get(key, ())) for key in ("fx", "ribbons", "impacts")}
        ctx.effects = Effects(ctx, self._eternal_assets(),
                              StockMaterials(self.stock, P.shared_cache() / "stock-effect-materials.json"),
                              stock_impact_decals=True)
        for key, kind in (("fx", "fx"), ("ribbons", "ribbon2"), ("impacts", "impacteffect")):
            for name in ctx.plan[key]:
                if not source.has(kind, name):
                    raise EmitError(f"Source inventory lacks {kind}/{name} required by weapon.effects")
                ctx.carry(kind, name)
        fxbuild.build_fx(ctx)
        fxbuild.build_impacts(ctx)
        fxbuild.build_particles(ctx)
        fxbuild.build_ribbons(ctx)
        for (kind, name), decl in ctx.out.items():
            self._decl(TYPE_FOLDER[kind], name, self.names.detoken(write(decl.root)), origin="weapon")
        for (kind, name), body in getattr(ctx, "raw_decls", {}).items():
            self._decl(TYPE_FOLDER[kind], name, self.names.detoken(body), origin="weapon")
        for entity, ribbon in plans.get("ribbon_emitters", {}).items():
            if ("ribbon", ribbon) not in ctx.out:
                raise EmitError(f"Ribbon emitter {entity} needs an emitted ribbon named {ribbon}")
            root = Node("", children=[])
            root.set("inherit", quote("func/ribbonemitter"))
            edit = root.ensure("edit")
            edit.set("declRibbon", quote(self.names.add(ribbon)))
            edit.set("startOff", "false")
            self._decl("entitydef", entity, write(root), origin="weapon")
        for entity, configured in plans.get("fx_emitters", {}).items():
            fx = configured if isinstance(configured, str) else configured["fx"]
            if ("fx", fx) not in ctx.out:
                raise EmitError(f"Effect emitter {entity} needs an emitted effect named {fx}")
            if isinstance(configured, dict):
                from mounts.sdk.core.decl.decltext import unquote
                from mounts.sdk.doom2016.decls.build import fix_lists

                effect = ctx.out["fx", fx].root.copy()
                effect.remove("inherit")
                events = effect.find("edit", "editEvents")
                trigger = configured["condition"]
                selected = []
                for event in events.children:
                    start = event.get("startCondition")
                    if not start or not any(unquote(n.value) == trigger for n in start.children if n.value):
                        continue
                    # The spawned idEntityFx plays its selected actions at the supplied world transform.
                    event.remove("tagNames")
                    event.remove("extraCondition")
                    start.children.clear()
                    start.set("item[0]", quote("FX_NONE"))
                    start.set("num", "1")
                    event.key = f"item[{len(selected)}]"
                    selected.append(event)
                if not selected:
                    raise EmitError(f"No {trigger} actions in {fx} for {entity}")
                events.children = selected
                events.set("num", str(len(selected)))
                fix_lists(effect)
                fx = f"{entity}_actions"
                self._decl("fx", fx, self.names.detoken(write(effect)), origin="weapon")
            root = Node("", children=[])
            root.set("inherit", quote("func/fx"))
            field = "fxEffect" if isinstance(configured, dict) else "fxDecl"
            root.ensure("edit").set(field, quote(self.names.add(fx)))
            self._decl("entitydef", entity, write(root), origin="weapon")
        run = self._run_folder() / "weapon-effects"
        contrib = run / "contrib"
        report = ctx.effects.write(contrib, self.salt)
        run.mkdir(parents=True, exist_ok=True)
        (run / "conversion-table.json").write_text(json.dumps(ctx.table), encoding="utf-8")
        (run / "decls-report.json").write_text(
            json.dumps({"not_expressible": {"rows": ctx.dropped}}), encoding="utf-8")
        self.report.setdefault("generators", []).append({"name": "weapon effects", "ran": True,
                                                         "contrib": str(contrib)})
        self._eternal_assets().save()
        self.contribs.append(contrib)
        self.report["weapon_effects"] = report
        self.weapon_sound_requests = sorted(set(getattr(self, "weapon_sound_requests", ())) | ctx.sound_requests)
        return {source_name.lower(): self.names.add(out_name) for (_, source_name), out_name in ctx.carried.items()}

    def _weapon_text(self, tag: str) -> str:
        """A ``#str_`` key a carried decl names, as the mod's own key holding the source game's text in every
        language both games ship (the languages a demon's codex text is carried in). DOOM 2016's tables hold none of
        the source game's keys, and an unresolved key is drawn as the key itself. A key of the mod's own, or one the
        source game has no text for, is left as written."""
        key = tag[len("#str_"):]
        if key.lower().startswith(self.salt + "_"):
            return tag
        from mounts.sdk.doom2016.strings import LANGUAGES
        from mounts.doom_eternal.eternal.read.game import GAME
        from mounts.doom_eternal.eternal.rules.snapmap.contract import ETERNAL_LANGUAGES

        mod_key = self.names.string_key(key)
        carried = False
        for stem in GAME.languages():
            code = ETERNAL_LANGUAGES.get(stem)
            text = GAME.text(tag, stem) if code in LANGUAGES else None
            if text:
                self.strings.setdefault(code, {})[mod_key] = text
                carried = True
        return f"#str_{mod_key}" if carried else tag

    def _weapon_pickups(self) -> list[dict[str, Any]]:
        """The recipe's pickups with every name resolved once: the weapon each gives, its pickup chain's decl names
        and the tags the Toybox, the picker and the weapon itself show."""
        spec = self.recipe.get("weapon") or {}
        pickup_list = list(spec.get("pickups") or ())
        if spec.get("pickup"):
            pickup_list.insert(0, spec["pickup"])
        rows: list[dict[str, Any]] = []
        for idx, pickup_spec in enumerate(pickup_list):
            suffix = "" if idx == 0 else f"_{idx}"
            name_key = pickup_spec.get("display_name_key") or f"{self.owner}{suffix}_name"
            desc_key = pickup_spec.get("description_key") or f"{self.owner}{suffix}_desc"
            rows.append({
                "spec": pickup_spec,
                "weapon": pickup_spec["weapon_decl"],
                "propitem": pickup_spec.get("propitem") or f"weapon/coop/{self.owner}{suffix}",
                "static": pickup_spec.get("pickup_static") or f"coop/pickup/{self.owner}{suffix}_one_use",
                "drop": pickup_spec.get("pickup_drop") or f"coop/pickup/{self.owner}{suffix}_drop",
                "spawner": pickup_spec.get("spawner") or f"snapmaps/pickups/weapons/{self.owner}{suffix}",
                "toybox": pickup_spec.get("toybox") or f"weapons/{self.owner}{suffix}",
                "display_tag": pickup_spec.get("display_name_tag") or f"#str_{self.names.string_key(name_key)}",
                "desc_tag": pickup_spec.get("description_tag") or f"#str_{self.names.string_key(desc_key)}",
            })
        return rows

    def _weapon_family(self, spec) -> str:
        """The SnapMap weapon family the port's weapons carry (``doom2016.weapon.family``): a deterministic
        custom bit in ``1 << 16 .. 1 << 30`` (decimal string) that never collides with stock DOOM 2016
        weapon families (bits 0..15) or ``WEAPON_FAMILY_POWER_WEAPONS`` (32). A recipe that explicitly
        names a stock weapon's family is refused."""
        from mounts.sdk.doom2016.weapon import family as WF

        use = WF.stock_use(self.stock)
        named = spec.get("snap_weapon_family")
        if named:
            holders = [*use["weapons"].get(named, ()),
                       *(f"the Weapon Mod list {n}" for n in use["mod_lists"].get(named, ()))]
            if holders:
                raise EmitError(
                    f"weapon.snap_weapon_family {named} is a stock weapon's family ({', '.join(holders[:3])}"
                    f"{', ...' if len(holders) > 3 else ''}): the weapon would be offered inside that stock weapon's "
                    "Weapon Mod list and would take it from the player's hands on pickup. Leave snap_weapon_family "
                    "out: the emit assigns a dedicated custom bit in 1<<16..1<<30.")
            return str(named)
        family_id = spec.get("family_id") or self.owner
        preferred = WF.custom_family_value(family_id)
        return self.pack.weapon_family(family_id, preferred) if getattr(self, "pack", None) else preferred

    def _weapon_decls(self) -> None:
        """Resolve Eternal weapon variants and emit the full player-side decl graph: damage,
        projectile entities, projectiles, ammo, secondary weapons, primary weapon variants, and strings."""
        from mounts.sdk.core.decl.decltext import Node, quote, unquote
        from mounts.doom_eternal.eternal.rules.weapon import decls as WD, meshvis as MV, variants as WV

        # Populate mod strings from recipe["strings"] (en) so Toybox / picker display names resolve.
        for key, text in (self.recipe.get("strings") or {}).items():
            self.strings.setdefault("en", {})[self.names.string_key(key)] = str(text)

        spec = self.recipe.get("weapon") or {}
        base_weapon = spec.get("base_weapon")
        if not base_weapon:
            if self.recipe.get("generators"):
                self._generators()
            return

        _src, read = self._weapon_decl_reader()
        corpus = self._weapon_key_corpus()
        audio = self.inventory.get("audio") or {}
        known_sounds = {e.lower() for e in (audio.get("events_recovered") or ())}
        decl_plan = spec.get("decl_plan") or {}

        # Pre-register every planned output decl name so cross-references resolve cleanly in one pass.
        decl_map = self._weapon_effects(spec, _src, corpus, known_sounds)
        for section in ("damages", "projectile_entities", "projectiles", "ammos", "secondary_weapons"):
            for entry in decl_plan.get(section) or ():
                src_name = entry["source"]
                out_name = entry.get("out") or src_name
                salted = self.names.add(out_name)
                decl_map[src_name.lower()] = salted
                decl_map[out_name.lower()] = salted
        for entry in decl_plan.get("projectile_fxs") or ():
            out_name = entry["out"]
            salted = self.names.add(out_name)
            decl_map[out_name.lower()] = salted
        for md6_out, mspec in (self.recipe.get("md6defs") or {}).items():
            salted_md6 = self.names.add(md6_out)
            decl_map[md6_out.lower()] = salted_md6
            if mspec.get("source"):
                decl_map[mspec["source"].lower()] = salted_md6
                decl_map[_strip_type_prefix("md6def", mspec["source"]).lower()] = salted_md6
        for ret in (spec.get("hud") or {}).get("reticles") or ():
            salted_ret = self.names.add(ret["name"])
            decl_map[ret["name"].lower()] = salted_ret
            if ret.get("source"):
                decl_map[ret["source"].lower()] = salted_ret

        resolve = self._weapon_ref_resolver(decl_map, known_sounds, spec.get("sound_aliases"))
        counts: dict[str, int] = {}
        self.weapon_decl_texts: dict[str, str] = {}
        family = self._weapon_family(spec)
        # a weapon a pickup gives is named as its pickup is, and dropping it leaves that pickup's dropped entity
        # (the stock coop weapons write displayName and entityDef on both fire modes' decls)
        pickup_fields: dict[str, dict[str, object]] = {}
        for row in self._weapon_pickups():
            fields = {"displayName": row["display_tag"], "description": row["desc_tag"],
                      "entityDef": self.names.add(row["drop"])}
            pickup_fields[row["weapon"].lower()] = fields
            ov = next((o for o in (spec.get("variant_overrides") or {}).values() if o.get("out") == row["weapon"]), None)
            if ov and ov.get("secondary_weapon"):
                pickup_fields.setdefault(ov["secondary_weapon"].lower(),
                                         {k: fields[k] for k in ("displayName", "entityDef")})

        # 1. Damage decls
        for entry in decl_plan.get("damages") or ():
            tree = self._weapon_resolved_tree(read, "damage", entry["source"])
            if tree is None:
                tree = Node("", children=[Node("edit", children=[])])
            out_name = entry.get("out") or entry["source"]
            built = WD.build_player_damage(
                tree,
                out_name,
                src_decl=f"damage/{entry['source']}",
                inherit=entry.get("inherit"),
                extra_fields=entry.get("extra_fields"),
                resolve=resolve,
                key_corpus=corpus,
            )
            self._decl("damage", out_name, built.text, origin="weapon")
            counts["damage"] = counts.get("damage", 0) + 1

        # 2. Non-hitscan projectile entityDefs (e.g. sticky grenade)
        for entry in decl_plan.get("projectile_entities") or ():
            tree = self._weapon_resolved_tree(read, "entitydef", entry["source"])
            if tree is None:
                tree = Node("", children=[Node("edit", children=[])])
            out_name = entry.get("out") or entry["source"]
            model_ref = decl_map.get((entry.get("model") or "").lower(), entry.get("model"))
            proj_ref = decl_map.get((entry.get("projectile") or "").lower(), entry.get("projectile"))
            built = WD.build_player_projectile_entity(
                tree,
                out_name,
                src_decl=f"entitydef/{entry['source']}",
                inherit=entry.get("inherit"),
                model=model_ref,
                projectile_decl=proj_ref,
                extra_fields=entry.get("extra_fields"),
                resolve=resolve,
                key_corpus=corpus,
            )
            self._decl("entitydef", out_name, built.text, origin="weapon")
            counts["projectile_entity"] = counts.get("projectile_entity", 0) + 1

        # 2b. Delayed-detonation projectile FX decls (e.g. sticky bombs)
        for entry in decl_plan.get("projectile_fxs") or ():
            fx_text = WD.sticky_explosion_fx_decl(
                explosion_particle=entry.get("explosion_particle", "explosions/shotgun_pop_rocket"),
                explosion_size=float(entry.get("explosion_size", 1.0)),
                decal_size=float(entry.get("decal_size", 150.0)),
                light_radius=float(entry.get("light_radius", 450.0)),
                ribbon_decl=entry.get("ribbon_decl", "shotgun_pop_rocket"),
                blink_particle=entry.get("blink_particle", "weapons/grenade_launcher/gl_blink"),
                shake_decl=entry.get("shake_decl", "screenviewshake/mp/loadout/adv_shotgun_pop_rocket_explosion"),
            )
            self._decl("fx", entry["out"], fx_text, origin="weapon")
            counts["projectile_fx"] = counts.get("projectile_fx", 0) + 1

        # 3. Projectile decls
        sticky_ent_names = {
            (e.get("out") or e["source"]).lower()
            for e in (decl_plan.get("projectile_entities") or ())
            if (e.get("extra_fields") or {}).get("stickOnImpact")
            and not (e.get("extra_fields") or {}).get("explodeOnImpact", True)
        }
        for entry in decl_plan.get("projectiles") or ():
            tree = self._weapon_resolved_tree(read, "projectile", entry["source"])
            if tree is None:
                tree = Node("", children=[Node("edit", children=[])])
            out_name = entry.get("out") or entry["source"]
            dmg_ref = decl_map.get((entry.get("damage") or "").lower(), entry.get("damage"))
            splash_ref = decl_map.get((entry.get("splash_damage") or "").lower(), entry.get("splash_damage"))
            ent_raw = entry.get("entity_def") or ""
            ent_ref = decl_map.get(ent_raw.lower(), entry.get("entity_def"))
            fx_ref = decl_map.get((entry.get("fx") or "").lower(), entry.get("fx"))
            built = WD.build_player_projectile(
                tree,
                out_name,
                src_decl=f"projectile/{entry['source']}",
                inherit=entry.get("inherit"),
                damage_decl=dmg_ref,
                splash_damage_decl=splash_ref,
                fx_decl=fx_ref,
                entity_def=ent_ref,
                stick_on_impact=(ent_raw.lower() in sticky_ent_names),
                extra_fields=entry.get("extra_fields"),
                resolve=resolve,
                key_corpus=corpus,
            )
            self._decl("projectile", out_name, built.text, origin="weapon")
            counts["projectile"] = counts.get("projectile", 0) + 1

        # 4. Ammo decls
        base_tree_probe = self._weapon_resolved_tree(read, "weapon", base_weapon)
        stock_base_tree = self._stock_weapon_tree(spec.get("base_inherit") or "")
        default_no_ammo_cache = (
            (base_tree_probe is not None and base_tree_probe.scalar("edit", "noAmmoCache") == "true")
            or (stock_base_tree is not None and stock_base_tree.scalar("edit", "noAmmoCache") == "true")
        )
        if "no_ammo_cache" in spec:
            default_no_ammo_cache = bool(spec["no_ammo_cache"])

        ammo_clip_sizes: dict[str, int] = {}
        for entry in decl_plan.get("ammos") or ():
            tree = self._weapon_resolved_tree(read, "ammo", entry["source"])
            if tree is None:
                tree = Node("", children=[Node("edit", children=[])])
            out_name = entry.get("out") or entry["source"]
            proj_ref = decl_map.get((entry.get("projectile") or "").lower(), entry.get("projectile"))
            no_cache = bool(entry.get("no_ammo_cache", default_no_ammo_cache))
            built = WD.build_player_ammo(
                tree,
                out_name,
                src_decl=f"ammo/{entry['source']}",
                inherit=entry.get("inherit"),
                projectile_decl=proj_ref,
                shared_ammo_pool=entry.get("shared_ammo_pool"),
                no_ammo_cache=no_cache,
                extra_fields=entry.get("extra_fields"),
                resolve=resolve,
                key_corpus=corpus,
            )
            salted_ammo = self._decl("ammo", out_name, built.text, origin="weapon")
            raw_max = built.root.scalar("edit", "maxCount")
            if raw_max is not None:
                try:
                    max_val = int(round(float(raw_max)))
                    if max_val > 0:
                        ammo_clip_sizes[out_name.lower()] = max_val
                        ammo_clip_sizes[salted_ammo.lower()] = max_val
                except ValueError:
                    pass
            counts["ammo"] = counts.get("ammo", 0) + 1

        # Cook generic bottom-right HUD weapon icon (idDeclWeapon::icon / iconDetails / quickIcon)
        default_hud_icon = self._weapon_hud_icon_material(
            spec.get("hud_icon"),
            default_name=f"hud/weapon_icon/{self.owner.replace('-', '_')}",
        )
        if default_hud_icon:
            self.report["weapon_hud_icon"] = default_hud_icon

        # Pre-resolve secondary weapon animatedSpinnyThing blocks so primary variants inherit them
        # (DOOM 2016 idWeapon::FireWeapon reads animatedSpinnyThing exclusively from primary decl).
        secondary_plan_by_out: dict[str, dict[str, Any]] = {}
        secondary_spinny_map: dict[str, Node] = {}
        for entry in decl_plan.get("secondary_weapons") or ():
            sec_out = (entry.get("out") or entry["source"]).lower()
            secondary_plan_by_out[sec_out] = entry
            sec_src_tree = self._weapon_resolved_tree(read, "weapon", entry["source"])
            spinny_node: Node | None = None
            if sec_src_tree is not None:
                se = sec_src_tree.find("edit")
                if se is not None and se.find("animatedSpinnyThing") is not None:
                    import copy as _copy

                    spinny_node = _copy.deepcopy(se.find("animatedSpinnyThing"))
            extra_spinny = (entry.get("extra_fields") or {}).get("animatedSpinnyThing")
            if isinstance(extra_spinny, dict):
                if spinny_node is None:
                    spinny_node = Node("animatedSpinnyThing", children=[])
                WD._apply_extra_fields(spinny_node, extra_spinny)
            if spinny_node is not None and spinny_node.children:
                secondary_spinny_map[sec_out] = spinny_node

        # Resolve surface lists for 1P and 3P mesh visibility filtering
        mesh_1p_surfs = self.mesh_order.get(spec.get("mesh_1p") or "", None) if hasattr(self, "mesh_order") else None
        mesh_3p_surfs = self.mesh_order.get(spec.get("mesh_3p") or "", None) if hasattr(self, "mesh_order") else None
        salted_1p_md6 = self.names.add(spec["hands_model_md6"]) if spec.get("hands_model_md6") else None
        salted_3p_md6 = self.names.add(spec["third_person_md6"]) if spec.get("third_person_md6") else None

        # 5. Resolved primary weapon variants (also captures verified 1P/3P mesh visibility for linked secondaries)
        resolved_variants = WV.resolve_variants(
            read,
            base_weapon,
            include_base=bool(spec.get("include_base", True)),
            include_upgrades=bool(spec.get("include_upgrades", False)),
            include_mastery=bool(spec.get("include_mastery", False)),
            include_mastery_variants=bool(spec.get("include_mastery_variants", False)),
        )
        var_overrides = spec.get("variant_overrides") or {}
        sec_vis_map: dict[str, tuple[Node | None, Node | None]] = {}
        emitted: list[dict[str, Any]] = []
        for var in resolved_variants:
            ov = var_overrides.get(var.variant_id) or {}
            if ov.get("skip"):
                continue
            base_tree = self._weapon_resolved_tree(read, "weapon", var.base_weapon)
            if base_tree is None:
                continue
            out_name = ov.get("out") or (f"{base_weapon}_{var.variant_id}" if var.variant_id != "base" else base_weapon)
            if "secondary_weapon" in ov:
                sec_raw = ov["secondary_weapon"]
                sec_ref: str | None = decl_map.get(sec_raw.lower(), sec_raw) if sec_raw else ""
            elif var.secondary_weapon:
                sec_raw = var.secondary_weapon
                sec_ref = decl_map.get(sec_raw.lower(), sec_raw)
            else:
                sec_raw = None
                sec_ref = ""
            pri_ammo_raw = ov.get("primary_ammo", var.primary_ammo)
            pri_ammo_ref = decl_map.get(pri_ammo_raw.lower(), pri_ammo_raw) if pri_ammo_raw else None
            valid_ammos = None
            if ov.get("valid_ammos"):
                valid_ammos = [decl_map.get(a.lower(), a) for a in ov["valid_ammos"]]
            elif pri_ammo_ref:
                valid_ammos = [pri_ammo_ref]
                if var.secondary_ammo:
                    sec_ammo_ref = decl_map.get(var.secondary_ammo.lower(), var.secondary_ammo)
                    if sec_ammo_ref and sec_ammo_ref not in valid_ammos:
                        valid_ammos.append(sec_ammo_ref)

            # Resolve real 1P and 3P mesh visibility against converted surfaces
            sec_tree = self._weapon_resolved_tree(read, "weapon", var.secondary_weapon) if var.secondary_weapon else None
            sec_edit = sec_tree.find("edit") if sec_tree is not None else None
            base_edit = base_tree.find("edit")
            vis_1p = MV.resolve_mesh_visibility(
                base_block=base_edit.find("showHideMeshInfo") if base_edit else None,
                secondary_block=sec_edit.find("showHideMeshInfo") if sec_edit else None,
                upgrade_block=var.show_hide_1p,
                mesh_surfaces=mesh_1p_surfs,
            )
            vis_3p = MV.resolve_mesh_visibility(
                base_block=base_edit.find("showHideMeshInfo3rd") if base_edit else None,
                secondary_block=sec_edit.find("showHideMeshInfo3rd") if sec_edit else None,
                upgrade_block=var.show_hide_3p,
                mesh_surfaces=mesh_3p_surfs,
            )
            if third_kit := ov.get("third_person_kit"):
                model = self.recipe["md6defs"][spec["third_person_md6"]]["source"]
                asset = self.by_name[f"generated/decls/md6def/{model}.decl".lower()]
                vis_3p = MV.body_kit_to_show_hide(_read_object(asset["body"]).decode("utf-8"), third_kit,
                                                  mesh_surfaces=mesh_3p_surfs)
            sh1_node = MV.show_hide_to_node(vis_1p, "showHideMeshInfo") if (vis_1p.meshes_to_hide or vis_1p.meshes_to_show) else None
            sh3_node = MV.show_hide_to_node(vis_3p, "showHideMeshInfo3rd") if (vis_3p.meshes_to_hide or vis_3p.meshes_to_show) else None
            if sec_raw:
                sec_vis_map[sec_raw.lower()] = (sh1_node, sh3_node)
            sec_vis_map[out_name.lower()] = (sh1_node, sh3_node)

            var_hud_icon = (
                self._weapon_hud_icon_material(
                    ov.get("hud_icon"),
                    default_name=f"hud/weapon_icon/{self.owner.replace('-', '_')}_{var.variant_id}",
                )
                if ov.get("hud_icon")
                else default_hud_icon
            )
            linked_spinny = secondary_spinny_map.get(sec_raw.lower()) if sec_raw else None

            primary_overrides = [
                o for o in var.numeric_overrides
                if o.fire_mode == "WEAPONFIREMODE_PRIMARY"
                and not o.field_path.startswith(("edit.heatInfo.", "edit.chargeInfo."))
            ]
            built = WD.build_player_weapon(
                base_tree,
                out_name,
                src_decl=f"weapon/{var.base_weapon}",
                inherit=ov.get("inherit", spec.get("base_inherit")),
                secondary_fire_decl=sec_ref,
                initial_ammo_decl=pri_ammo_ref,
                valid_ammo_decls=valid_ammos,
                ammo_clip_sizes=ammo_clip_sizes,
                hands_model_md6=salted_1p_md6,
                subweb_normal=ov.get("subweb_normal", spec.get("subweb_name")),
                third_person_md6=salted_3p_md6,
                weapon_fx=ov.get("weapon_fx", spec.get("weapon_fx")),
                third_person_fx=ov.get("third_person_fx", spec.get("third_person_fx")),
                reticle_decl=decl_map.get((ov.get("reticle") or "").lower(), ov.get("reticle")),
                hud_icon=var_hud_icon,
                selection_group=ov.get("selection_group", spec.get("selection_group")),
                snap_weapon_family=family,
                show_hide_1p=sh1_node,
                show_hide_3p=sh3_node,
                secondary_spinny=linked_spinny,
                is_secondary=False,
                overrides=primary_overrides,
                extra_fields={**pickup_fields.get(out_name.lower(), {}), **(ov.get("extra_fields") or {})},
                resolve=resolve,
                key_corpus=corpus,
            )
            salted = self._decl("weapon", out_name, built.text, origin="weapon")
            self.weapon_decl_texts[out_name] = built.text
            decl_map[out_name.lower()] = salted
            emitted.append({
                "variant": var.variant_id,
                "decl": salted,
                "secondary_decl": sec_ref or None,
                "mod_select_index": var.mod_select_index,
                "show_hide_1p": vis_1p.as_dict(),
                "show_hide_3p": vis_3p.as_dict(),
                "dropped_fields": len(built.dropped),
                "unhandled_modifiers": len(var.unhandled_modifiers),
            })

        # 6. Secondary weapon decls (always filtered against real 1P/3P surfaces)
        for entry in decl_plan.get("secondary_weapons") or ():
            tree = self._weapon_resolved_tree(read, "weapon", entry["source"])
            if tree is None:
                tree = Node("", children=[Node("edit", children=[])])
            out_name = entry.get("out") or entry["source"]
            ammo_ref = decl_map.get((entry.get("initial_ammo") or "").lower(), entry.get("initial_ammo"))
            valid_ammos = [decl_map.get(a.lower(), a) for a in entry.get("valid_ammos") or ()] or None
            visibility_source = entry.get("visibility_from", out_name)
            inherited_vis = sec_vis_map.get(visibility_source.lower(), (None, None))
            sh1_node = inherited_vis[0]
            sh3_node = inherited_vis[1]
            if entry.get("show_hide_1p"):
                sh1_node = MV.show_hide_to_node(
                    MV.MeshVisResult(
                        meshes_to_hide=list(entry["show_hide_1p"].get("meshesToHide") or ()),
                        meshes_to_show=list(entry["show_hide_1p"].get("meshesToShow") or ()),
                    ),
                    "showHideMeshInfo",
                )
            elif sh1_node is None:
                sec_e = tree.find("edit")
                if sec_e is not None and sec_e.find("showHideMeshInfo") is not None:
                    v1 = MV.resolve_mesh_visibility(secondary_block=sec_e.find("showHideMeshInfo"), mesh_surfaces=mesh_1p_surfs)
                    sh1_node = MV.show_hide_to_node(v1, "showHideMeshInfo")
            if entry.get("show_hide_3p"):
                sh3_node = MV.show_hide_to_node(
                    MV.MeshVisResult(
                        meshes_to_hide=list(entry["show_hide_3p"].get("meshesToHide") or ()),
                        meshes_to_show=list(entry["show_hide_3p"].get("meshesToShow") or ()),
                    ),
                    "showHideMeshInfo3rd",
                )
            elif sh3_node is None:
                sec_e = tree.find("edit")
                if sec_e is not None and sec_e.find("showHideMeshInfo3rd") is not None:
                    v3 = MV.resolve_mesh_visibility(secondary_block=sec_e.find("showHideMeshInfo3rd"), mesh_surfaces=mesh_3p_surfs)
                    sh3_node = MV.show_hide_to_node(v3, "showHideMeshInfo3rd")
            sec_hud_icon = (
                self._weapon_hud_icon_material(
                    entry.get("hud_icon"),
                    default_name=f"hud/weapon_icon/{out_name.rsplit('/', 1)[-1]}",
                )
                if entry.get("hud_icon")
                else default_hud_icon
            )
            if table := entry.get("charge_damage_table"):
                decl_map[table.lower()] = self._decl("table", table, WD.shot_damage_table(tree), origin="weapon")
            built = WD.build_player_weapon(
                tree,
                out_name,
                src_decl=f"weapon/{entry['source']}",
                inherit=entry.get("inherit"),
                initial_ammo_decl=ammo_ref,
                valid_ammo_decls=valid_ammos,
                ammo_clip_sizes=ammo_clip_sizes,
                hands_model_md6=salted_1p_md6,
                subweb_normal=entry.get("subweb_normal"),
                third_person_md6=salted_3p_md6,
                weapon_fx=entry.get("weapon_fx"),
                third_person_fx=entry.get("third_person_fx"),
                reticle_decl=decl_map.get((entry.get("reticle") or "").lower(), entry.get("reticle")),
                hud_icon=sec_hud_icon,
                selection_group=entry.get("selection_group", spec.get("selection_group")),
                snap_weapon_family=family,
                show_hide_1p=sh1_node,
                show_hide_3p=sh3_node,
                is_secondary=True,
                extra_fields={**pickup_fields.get(entry.get("pickup_weapon", out_name).lower(), {}),
                              **(entry.get("extra_fields") or {})},
                resolve=resolve,
                key_corpus=corpus,
            )
            self._decl("weapon", out_name, built.text, origin="weapon")
            self.weapon_decl_texts[out_name] = built.text
            counts["secondary_weapon"] = counts.get("secondary_weapon", 0) + 1
        self.report["weapon_variants"] = emitted
        self.report["weapon_decl_counts"] = counts
        self.report["weapon_family"] = family
        if family:
            from mounts.sdk.doom2016.weapon import family as WF

            inspector_name = spec.get("family_inspector") or self.owner.replace("-", "_")
            salted_inspector = self._decl(
                WF.MOD_LIST_TYPE,
                inspector_name,
                WF.weapon_family_inspector_decl(family),
                origin="weapon",
            )
            self.weapon_family_inspector = salted_inspector
            self.report["weapon_family_inspector"] = salted_inspector
        if self.recipe.get("generators"):
            self._generators()

    # The image variant a UI picture of the source game is cooked from when its name has several (a reticle sprite's).
    UI_IMAGE_VARIANT = "mtlkind=ui"

    def _weapon_ui_material(self, name: str, source_image: str, reason: str, variant: str | None = None) -> str | None:
        """A GUI material of the mod drawing one of the source game's UI images (an icon, a reticle sprite), the image
        read from the inventory or, beyond it, from the source game's archives. Returns the material's name, or None
        when the image could not be cooked (the emit records the failure)."""
        from mounts.sdk.doom2016.weapon import hud as WHUD

        cooked_img = self._cook_image(source_image, reason, prefer=variant or self.UI_IMAGE_VARIANT)
        if not cooked_img:
            return None
        return self._decl("material", name, WHUD.icon_material_decl(cooked_img), origin="weapon")

    def _weapon_hud_icon_material(self, icon_spec: Any, *, default_name: str) -> str | None:
        """Cook a bottom-right HUD weapon icon (``idDeclWeapon::icon`` / ``iconDetails`` / ``quickIcon``).

        Accepts either a source image path string or a mapping ``{"source_image": ..., "name": ...,
        "variant": ..., "flip_x": ...}``. The source image is framed to match DOOM 2016's wide HUD
        weapon slot (~2.8:1, 1-mip BC3) and stored under its own image path so a square Toybox tile
        reusing the same source image keeps its uncropped square texture intact.
        """
        if not icon_spec:
            return None
        from mounts.sdk.doom2016.image import bimage as BIMG
        from mounts.sdk.doom2016.weapon import hud as WHUD
        from mounts.doom_eternal.eternal.rules import texture as T

        if isinstance(icon_spec, str):
            source_image = icon_spec
            mat_name = default_name
            variant = None
            flip_x = False
        elif isinstance(icon_spec, dict):
            source_image = icon_spec.get("source_image") or ""
            mat_name = icon_spec.get("name") or default_name
            variant = icon_spec.get("variant")
            flip_x = bool(icon_spec.get("flip_x", False))
        else:
            return None
        if not source_image:
            return None

        img_logical = f"{mat_name}.tga"
        target = self.names.image_path(img_logical)
        if target.lower() in self.files:
            return self.names.add(mat_name)

        asset = self.by_name.get(clean_image_name(source_image).lower())
        if not asset:
            asset = self._eternal_assets().image(source_image, variant or self.UI_IMAGE_VARIANT)
        if not asset or asset.get("status") != "extracted":
            self._fail(source_image, f"HUD weapon icon image unavailable ({mat_name})")
            return None

        try:
            chain = tuple(
                (mip["w"], mip["h"], _read_object(mip["decoded"]))
                for mip in asset.get("mips", [])
                if mip.get("status") == "extracted"
            )
            cooked_raw = T.cook_from_bytes(_read_object(asset["body"]), chain)
            bi = BIMG.parse(cooked_raw)
            m0 = bi.mips[0]
            try:
                pixels = BIMG.decode_mip(m0.data, m0.width, m0.height, bi.fmt)
                body, _w, _h = WHUD.encode_hud_weapon_icon_bimage(
                    pixels, m0.width, m0.height, flip_x=flip_x
                )
            except BIMG.BimageError:
                body = cooked_raw
            if BIMG.serialize(BIMG.parse(body)) != body:
                raise ValueError("framed HUD weapon icon bimage round-trip differs")
        except Exception as exc:
            cause = exc.__cause__ or exc
            self._fail(asset["name"], f"HUD weapon icon framing failed: {cause!r}")
            return None

        self.names.add(img_logical)
        self._put(Carried(target, body, "image", "converted", asset["name"]))
        return self._decl("material", mat_name, WHUD.icon_material_decl(self.names.raw_name(img_logical)), origin="weapon")

    def _weapon_toybox_icon(self, row: dict[str, Any]) -> str:
        """The material a weapon's Toybox tile shows. It is the mod's own: a tile that reuses a stock row's icon reads
        as that stock entry (a first port borrowed the icons of a stock weapon's mod rows and read as having replaced
        them). A recipe names either a source image to cook or a material of the mod."""
        spec = row["spec"]
        if spec.get("preview_source_image"):
            name = spec.get("preview_material") or f"icons/{row['toybox']}"
            material = self._weapon_ui_material(name, spec["preview_source_image"], f"toybox icon of {row['toybox']}",
                                                spec.get("preview_variant"))
            if material:
                return material
        named = spec.get("preview_image")
        if not named:
            raise EmitError(f"pickup {row['toybox']}: no Toybox icon. Name the source game's image to cook in "
                            "preview_source_image.")
        if self.stock.has_name(named, "material"):
            raise EmitError(f"pickup {row['toybox']}: preview_image {named} is a stock material, so the tile shows a "
                            "stock entry's icon. Name the source game's image to cook in preview_source_image.")
        return self.names.add(named)

    def _weapon_pickup_and_hud(self) -> None:
        """Emit pickup chain(s) (propitem, pickup entityDefs, spawner, Toybox row) and HUD icon/reticle
        decls when configured in the recipe.

        Global pickers (``weapon_inspector.decl`` and ``weapon_spawner_inspector.decl``) are composed
        dynamically by ``snapmap-plus``'s ``modregistry.c`` across all installed mods; no shadow override
        is emitted here.
        """
        from mounts.sdk.doom2016.weapon import hud as WHUD, pickup as WP

        spec = self.recipe.get("weapon") or {}
        pickups = self._weapon_pickups()
        family_inspector = getattr(self, "weapon_family_inspector", None)

        pickup_reports: list[dict[str, Any]] = []
        for row in pickups:
            pickup_spec = row["spec"]
            weapon_decl = self.names.add(row["weapon"])
            salted_prop = self._decl("propitem", row["propitem"], WP.propitem_decl(weapon_decl), origin="weapon")
            model_name = self.names.add(pickup_spec["model"])
            salted_static = self._decl(
                "entitydef",
                row["static"],
                WP.pickup_entitydef_decl(model_name, salted_prop, show_hide=pickup_spec.get("show_hide")),
                origin="weapon",
            )
            salted_drop = self._decl(
                "entitydef",
                row["drop"],
                WP.pickup_entitydef_decl(model_name, salted_prop, dropped=True, show_hide=pickup_spec.get("show_hide")),
                origin="weapon",
            )
            arcade_model_raw = pickup_spec.get("arcade_model")
            if arcade_model_raw:
                arcade_model = self.names.add(arcade_model_raw)
                arcade_static_name = pickup_spec.get("arcade_pickup_static") or f"{row['static']}_arcade"
                arcade_drop_name = pickup_spec.get("arcade_pickup_drop") or f"{row['drop']}_arcade"
                arcade_fx = pickup_spec.get("arcade_fx", "fx/coop/pickup/bfg_pickup")
                self._decl(
                    "entitydef",
                    arcade_static_name,
                    WP.pickup_entitydef_decl(
                        arcade_model,
                        salted_prop,
                        show_hide=pickup_spec.get("show_hide"),
                        fx_decl=arcade_fx,
                    ),
                    origin="weapon",
                )
                self._decl(
                    "entitydef",
                    arcade_drop_name,
                    WP.pickup_entitydef_decl(
                        arcade_model,
                        salted_prop,
                        dropped=True,
                        show_hide=pickup_spec.get("show_hide"),
                    ),
                    origin="weapon",
                )
            spawner_name, toybox_name = row["spawner"], row["toybox"]
            display_tag, desc_tag = row["display_tag"], row["desc_tag"]
            salted_spawner = self._decl(
                "entitydef",
                spawner_name,
                WP.spawner_entitydef_decl(display_tag, salted_static, salted_drop, salted_prop, model_name),
                origin="weapon",
            )
            preview_img = self._weapon_toybox_icon(row)
            salted_toybox = self._decl(
                "snapeditorentitydef",
                toybox_name,
                WP.toybox_weapon_decl(
                    salted_spawner,
                    display_tag,
                    desc_tag,
                    preview_img,
                    model_name,
                    placeable=bool(pickup_spec.get("placeable", True)),
                    meta_category_tag=pickup_spec.get("meta_category_tag", WP.TOYBOX_META_CATEGORY_TAG),
                    category_tag=pickup_spec.get("category_tag", WP.TOYBOX_WEAPONS_CATEGORY_TAG),
                    sort_priority=pickup_spec.get("sort_priority"),
                    weapon_mod_inspector=pickup_spec.get("weapon_mod_inspector", family_inspector),
                ),
                origin="weapon",
            )
            pickup_reports.append({
                "weapon_decl": weapon_decl,
                "propitem": salted_prop,
                "static_pickup": salted_static,
                "drop_pickup": salted_drop,
                "spawner": salted_spawner,
                "toybox": salted_toybox,
                "preview_image": preview_img,
            })

        if pickup_reports:
            self.report["weapon_pickup"] = pickup_reports[0] if len(pickup_reports) == 1 else pickup_reports

        hud_spec = spec.get("hud") or {}
        cooked_icons: list[dict[str, str]] = []
        for icon in hud_spec.get("icons", ()):
            if icon.get("source_image"):
                salted_mat = self._weapon_ui_material(icon["name"], icon["source_image"], f"hud icon {icon['name']}",
                                                      icon.get("variant"))
                if salted_mat is None:
                    continue
            else:
                salted_mat = self._decl("material", icon["name"], WHUD.icon_material_decl(icon["image"]), origin="weapon")
            cooked_icons.append({"material": salted_mat, "image": icon.get("source_image") or icon["image"]})
        if cooked_icons:
            self.report["weapon_hud_icons"] = cooked_icons
        for ret in hud_spec.get("reticles", ()):
            self._decl(
                "weaponreticle",
                ret["name"],
                WHUD.reticle_decl(
                    ret["style"],
                    show_while_zoomed=bool(ret.get("show_while_zoomed", True)),
                    show_heat=bool(ret.get("show_heat", False)),
                    show_charge=bool(ret.get("show_charge", False)),
                ),
                origin="weapon",
            )

    def _weapon_spin_turn(self, model: str, alias: str) -> float | None:
        """How far the clip a carried md6Def aliases as ``alias`` turns its joint (``doom2016.weapon.spin``), or None
        when the md6Def, the alias or the clip is not carried."""
        from mounts.sdk.doom2016.anim.decltree import parse_text, unq
        from mounts.sdk.doom2016.weapon import spin as WS

        md6 = self.files.get(self.names.decl_path("md6def", model).lower())
        if md6 is None:
            return None
        aliases = parse_text(bytes(md6.body).decode("utf-8", "replace")).find("aliases")
        for row in (aliases.all("alias") if aliases is not None else ()):
            if unq(row.value("name", "")) == alias:
                clip = self.files.get(self.names.anim_path(unq(row.value("anim", ""))).lower())
                return WS.turn_degrees(bytes(clip.body)) if clip is not None else None
        return None

    def _weapon_check(self) -> None:
        """The weapon's decls as DOOM 2016 reads them, before a game does (docs/PLATFORM.md, "Correct on the first
        port"). Each fault below leaves a weapon the game loads wrong (the first three reached it once: the weapon
        drew but did not animate or fire, and sat among a stock weapon's mods), so each is wrong, not scarce, and
        stops the emit with what to fix:

        - grammar (``doom2016.checks.grammar``): every md6Def and hands subweb fragment the emit carries. One token
          2016's lexer refuses withdraws the decl: a fragment's takes the composed hands web with it (every subweb a
          mod added), an md6Def's every decl that needs it.
        - states: each hands state a weapon decl names (its own value or the one it inherits from stock) is a node of
          the subweb the decl selects; idHands asks for it by name and finds no path to a state that is not there.
        - family: each weapon decl carries the family the emit derived (``doom2016.weapon.family``); the key corpus
          prune may not take it out, and unset it puts the weapon in every stock weapon's Weapon Mod list.
        - spin: the clip an ``animatedSpinnyThing.additiveAnim`` names is an alias of the weapon's model with a carried
          clip that is one whole turn (``doom2016.weapon.spin``).

        The composed hands web (the product's own composer run on the emitted folder) is checked apart, by
        ``python -m doomforge.doom2016.checks.hands_web``.
        """
        from mounts.sdk.core.decl import decltext
        from mounts.sdk.core.decl.inherit import overlay
        from mounts.sdk.doom2016.checks import grammar
        from mounts.sdk.doom2016.weapon import hands as WH, spin as WS

        spins: list[dict[str, Any]] = []
        findings: list[dict] = []
        counts: dict[str, int] = {}
        for carried in self.files.values():
            if carried.kind == "decl" and grammar._kind(carried.path) in ("md6def", "handsweb"):
                grammar.check_decl(carried.path, bytes(carried.body), findings, counts)
        faults = [f"{row['decl']} [{row['where']}] {row['detail']}" for row in findings]

        subwebs = getattr(self, "weapon_subweb_states", {})
        named: list[dict[str, str]] = []
        for out_name, text in sorted(getattr(self, "weapon_decl_texts", {}).items()):
            own = decltext.parse(text)
            parent = self._stock_weapon_tree(decltext.unquote(own.scalar("inherit")) or "")
            tree = overlay([t for t in (own, parent) if t is not None])
            edit = tree.find("edit") if tree is not None else None
            if edit is None:
                continue
            family = self.report.get("weapon_family")
            carried_family = decltext.unquote(edit.scalar("snapWeaponFamily"))
            if family and carried_family != family:
                faults.append(f"weapon {out_name}: snapWeaponFamily is {carried_family or 'unset'}, not {family} "
                              "(unset, the weapon is offered in every stock weapon's Weapon Mod list)")
            spin_alias = decltext.unquote(edit.scalar("animatedSpinnyThing", "additiveAnim"))
            model = decltext.unquote(edit.scalar("upgradeModel")) or decltext.unquote(edit.scalar("handsModelMD6"))
            if spin_alias and model:
                turn = self._weapon_spin_turn(model, spin_alias)
                spins.append({"decl": out_name, "alias": spin_alias, "model": model, "turn_degrees": turn})
                if turn is None:
                    faults.append(f"weapon {out_name}: animatedSpinnyThing.additiveAnim '{spin_alias}' is no alias "
                                  f"of {model} with a carried clip, so the spin shows nothing")
                elif abs(turn - WS.FULL_TURN) > 1.0:
                    faults.append(f"weapon {out_name}: the spin clip '{spin_alias}' turns {turn:.1f} degrees over "
                                  f"its length; DOOM 2016 shows the spin's angle as that fraction of a whole turn")
            subweb = decltext.unquote(edit.scalar("subweb_normal")) or ""
            states = subwebs.get(subweb)
            if states is None:
                continue            # a stock subweb: stock's own decls hold it
            for path, state in WH.weapon_hands_states(edit).items():
                named.append({"decl": out_name, "field": path, "state": state, "subweb": subweb})
                if state not in states:
                    faults.append(f"weapon {out_name}: {path} names the hands state '{state}', which subweb "
                                  f"'{subweb}' has no node for")
        self.report["weapon_checks"] = {
            "grammar": {"md6defs": counts.get("md6def", 0), "frame_rows": counts.get("rows", 0),
                        "hands_subweb_fragments": counts.get("handsweb", 0), "findings": len(findings)},
            "hands_states_named": named,
            "spin_clips": spins,
        }
        if faults:
            raise EmitError("the weapon's decls are not ones DOOM 2016 reads:\n  " + "\n  ".join(faults[:30])
                            + (f"\n  ... {len(faults) - 30} more" if len(faults) > 30 else ""))

    def _weapon_scripts(self) -> None:
        """Carry Lua scripts configured under ``scripts.folder`` into ``mods/<salt>/scripts/`` with
        LF line endings and optional ``{{salt}}`` token substitution."""
        spec = self.recipe.get("scripts")
        if not spec or not spec.get("folder"):
            return
        folder = P.resolve(spec["folder"], self.owner)
        if not folder.is_dir():
            raise EmitError(f"weapon scripts folder {folder} does not exist")
        rows: list[str] = []
        inputs = [(path, path.relative_to(folder).as_posix()) for path in sorted(folder.rglob("*.lua")) if path.is_file()]
        for source in spec.get("libraries", ()):
            path = P.resolve(source, self.owner)
            inputs.append((path, f"lib/{path.name}"))
        for path, rel in inputs:
            body = path.read_bytes().replace(b"\r\n", b"\n")
            if self.names.TOKEN.encode() in body:
                body = self.names.detoken(body.decode("utf-8")).encode("utf-8")
            if self.pack is not None and rel == "main.lua":
                rel = self.pack.script_entry(self.owner)
            if rel in rows:
                raise EmitError(f"{self.owner} supplies two scripts for {rel}")
            self._put(Carried(f"mods/{self.salt}/scripts/{rel}", body, "script", "scripts", rel))
            rows.append(rel)
        self.report["scripts"] = {"folder": str(folder), "files": rows}


__all__ = ["WeaponStage"]
