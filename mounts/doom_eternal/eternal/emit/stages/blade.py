"""The part of Eternal's player body a kill animates that DOOM 2016's player lacks (the arm blade), as an animated
attachment of the mod on the host player's body (doomforge.eternal.rules.sync.blade).

A stage of the Eternal emit: a method of :class:`doomforge.eternal.emit.emitter.Emitter`, run after the binaries
(its mesh's material joins the material stage) and before the animation layer (its rows join the clip-events
carrier). Every missing input is a degrade of one sentence; the stage never refuses the demon."""

from __future__ import annotations

import re

from ..base import Carried, EmitError, _read_object  # noqa: F401 - the names the stage methods use

_MESH = re.compile(r'\binit\s*\{[^{}]*?\bmesh\s+"([^"]+)"', re.S)


class BladeStage:
    def _blade(self) -> None:
        """The attachment's skeleton, mesh, clips and md6Def, its material's name for the material stage, and its
        rows and tag info for the carrier (``self.blade_layer``, read by _sync_inputs); the report row
        ``sync_blade``."""
        self.blade_layer = None
        self.archive_materials = getattr(self, "archive_materials", set())
        rep: dict = {}
        self.report["sync_blade"] = rep
        try:
            self._blade_build(rep)
        except (ValueError, KeyError) as exc:      # a source the rule cannot read: no blade, one sentence
            rep["result"] = "not carried: %s" % exc
            self._degrade("the arm blade", "not carried: %s" % exc)
            self.blade_layer = None

    def _blade_decl(self):
        """A decl reader: the closure first, then the installed game's archives (doomforge.eternal.read.assets)."""
        assets = self._eternal_assets()

        def text(type_folder: str, name: str):
            asset = self.by_name.get(f"generated/decls/{type_folder}/{name}.decl".lower())
            if asset:
                return _read_object(asset["body"]).decode("utf-8", "replace")
            try:
                return assets.decl_text(type_folder, name)
            except Exception:           # no install: the closure only
                return None
        return text

    def _blade_build(self, rep: dict) -> None:
        import math

        from mounts.sdk.doom2016.anim import anim_tracks as AT
        from mounts.sdk.doom2016.anim import naming
        from mounts.sdk.doom2016.anim.rates import PLAYER_SYNC_CLIP_RATE
        from mounts.sdk.doom2016.model import skeleton_edit as SE
        from mounts.doom_eternal.eternal.rules.animation.legrig import model_pose
        from mounts.doom_eternal.eternal.rules.model import mesh as CM
        from mounts.doom_eternal.eternal.rules.model import retarget as RT
        from mounts.doom_eternal.eternal.rules.model.animation import convert_clip_bytes
        from mounts.doom_eternal.eternal.rules.model.convert import convert_skeleton
        from mounts.doom_eternal.eternal.rules.sync import blade as BL
        from mounts.doom_eternal.eternal.rules.sync import body as PB
        from mounts.doom_eternal.eternal.rules.sync import plan as SP
        from mounts.sdk.doom2016.model import md6_codec as M

        plan = self._sync_plan()
        if plan is None:
            rep["result"] = "none: the demon has no sync entity"
            return
        carried = self.report.get("game_skeleton_clips", {})
        clips = sorted(c for c in SP.game_model_clips(plan) if c in carried)
        if not clips:
            rep["result"] = "none: no player kill clip is carried"
            return
        web_model = next(iter(SP.GAME_MODELS))
        decl = self._blade_decl()
        # the body mesh: the md6Def chain of the body the host wears (doomforge.eternal.rules.sync.body), first mesh
        host = SP.player_participant(plan)
        tree = SP.resolved(decl, "entitydef", (host or {}).get("entityDef") or SP.PLAYER)
        model, _notes = PB.body_model(tree, lambda n: SP.resolved(decl, "entitydef", n))
        chain = PB.md6_chain(lambda n: decl("md6def", n), model or web_model)
        mesh = next((m.group(1) for _n, t in chain for m in [_MESH.search(t)] if m), None)
        if mesh is None:
            raise ValueError("the body the player wears names no mesh (%s)" % (model or web_model))
        assets = self._eternal_assets()
        row = assets.model(mesh)
        if row is None:
            raise ValueError(f"the installed game gives no mesh {mesh}")
        skeleton = row["mesh"]["skeleton"]
        if not self.stock.has_name(skeleton, "skeleton"):
            raise ValueError(f"DOOM 2016 has no player skeleton named {skeleton}")
        src_row = self.by_name.get(skeleton.lower()) or assets.skeleton(skeleton)
        if src_row is None:
            raise ValueError(f"Eternal's skeleton {skeleton} is neither in the closure nor in the archives")
        e_skl = convert_skeleton(_read_object(src_row["body"]))[0]
        h_skl = self.stock.read(skeleton)
        e_table = SE.joint_table(e_skl)
        e_names = [n for n, _p in e_table]
        h_names = [n for n, _p in SE.joint_table(h_skl)]
        meshes, bindings = CM.decode_lod0_with_materials(assets.read(row["streams"][0]["decoded"]),
                                                         assets.read(row["body"]))
        used = BL.surface_joints(meshes, e_names)
        surfaces = BL.helper_surfaces(used, h_names)
        rep.update(mesh=mesh, skeleton=skeleton, body=model)
        if not surfaces:
            rep["result"] = "none: every surface of the body is skinned to joints the host has"
            return
        parent_of = {n: (e_names[p] if p >= 0 else None) for n, p in e_table}
        joints = sorted({j for s in surfaces for j in used[s]})
        attach, chain_joints = BL.helper_chain(joints, parent_of, h_names)
        if attach is None:
            raise ValueError("the surfaces %s hang from no joint the host has" % ", ".join(surfaces))
        host_anchor = next(n for n in h_names if n.lower() == attach.lower())
        travel = BL.travel_joints(chain_joints, parent_of, attach)
        bind = SE.bind_pose(e_skl)
        e_idx = {n: i for i, n in enumerate(e_names)}
        travel_bind = {e_idx[j]: bind[e_idx[j]][1] for j in travel}
        source = {}
        series = {}
        for clip in clips:
            asset = self.by_name.get(clip.lower())
            body = convert_clip_bytes(_read_object(asset["body"]), skeleton.encode("utf-8"))
            source[clip] = body
            series[clip] = BL.displacement([tt for _r, tt in AT.sample(body)], travel_bind)
        spans = BL.windows(series)
        full = max((max(s, default=0.0) for s in series.values()), default=0.0)
        rep.update(surfaces=surfaces, anchor=host_anchor, joints=chain_joints,
                   windows={naming.resource(c): w for c, w in spans.items()})
        clips = [c for c in clips if spans[c]]
        if not clips:
            rep["result"] = "none: no kill clip moves the joints out"
            return
        # the attachment's skeleton and mesh, in the anchor's frame
        keep = [e_idx[attach]] + [e_idx[j] for j in chain_joints]
        sub = BL.subset_skeleton(e_skl, keep)
        crc = SE._parse(e_skl)["crc"]
        parents = [p for _n, p in e_table]
        mt, mq = model_pose(parents, [q for q, _t in bind], [t for _q, t in bind])
        a = e_idx[attach]
        part = BL.anchor_space_meshes(meshes, surfaces, mt[a], mq[a], {j: i for i, j in enumerate(keep)})
        stem = mesh[:-len(".md6mesh")] + "_" + re.sub(r"[^a-z0-9_]", "_", surfaces[0].lower())
        mesh_name, skl_name = stem + ".md6mesh", stem + ".md6skl"
        md6_name = (model or web_model).rsplit("/", 1)[0].split("md6def/", 1)[-1] + "/" + stem.rsplit("/", 1)[-1] + ".md6"
        self.names.add(skl_name)
        self.names.add(mesh_name)
        materials = {s: bindings[s] for s in surfaces}
        salted = {s: self.names.add(m.decode("utf-8")).encode("utf-8") for s, m in materials.items()}
        built, _bounds = CM.build_2016(part, self.names.salted(skl_name).encode("utf-8"), next(iter(salted.values())),
                                       real_bindings=True, num_skl_joints=len(keep), material_of=salted)
        mesh_body = M.serialize_mesh(built)
        parsed = M.parse_mesh(mesh_body)
        if M.serialize_mesh(parsed) != mesh_body or parsed.skeleton_name.decode() != self.names.salted(skl_name):
            raise ValueError(f"the attachment mesh {mesh_name} does not round-trip")
        self._put(Carried(self.names.skeleton_path(skl_name), sub, "skeleton", "converted", skl_name))
        self._put(Carried(self.names.mesh_path(mesh_name), mesh_body, "mesh", "converted", mesh_name))
        names = sorted({m.decode("utf-8") for m in materials.values()})
        self.mesh_materials[mesh_name] = names
        self.archive_materials |= {m for m in names
                                   if f"generated/decls/material2/{m}.decl".lower() not in self.by_name}
        # one clip per kill: the blade joints' own tracks, the anchor's the correction to the host's anchor
        token_md6 = naming.PREFIX + md6_name
        web_text = decl("md6def", web_model) or ""
        aliases, rows, clip_rep = {}, {}, {}
        for clip in clips:
            car, _r = RT.carry(source[clip], e_skl, h_skl, skeleton)
            host, how = BL.host_anchor_poses(car, h_skl, host_anchor)
            src = BL.source_anchor_poses(source[clip], e_skl, a)
            corr = [BL.relative(h[0], h[1], s[0], s[1]) for h, s in zip(host, src)]
            out = clip[:-len(".md6anim")] + "_" + stem.rsplit("/", 1)[-1].split("_", 1)[-1] + ".md6anim"
            # on the attachment's own clock (rate 1.0 from game time, VK 0x14076a650) against the player clip's
            body = BL.attachment_clip(source[clip], e_skl, keep, corr, self.names.salted(skl_name).encode("utf-8"),
                                      crc, rate=PLAYER_SYNC_CLIP_RATE)
            self.names.add(out)
            self._put(Carried(self.names.anim_path(out), body, "anim", "converted", out))
            alias = clip.split("/motion/", 1)[-1].removeprefix("md6/")[:-len(".md6anim")]
            aliases[alias] = self.names.salted(out)
            release = next((int(r["frame"] + 0.5) for r in PB.clip_events(web_text, clip)
                            if r["command"] == "ae_releasePlayerFromSync"), None)
            # at rest under a fiftieth of the full travel (the retracted pose drifts by hundredths of a unit)
            rows[clip] = BL.kill_rows(series[clip], spans[clip], token_md6, host_anchor, alias, release,
                                      floor=0.02 * full)
            clip_rep[naming.resource(clip)] = {
                "clip": self.names.salted(out), "frames": len(series[clip]), "windows": spans[clip],
                "release": release, "anchor_rule": how["rule"], "rate": PLAYER_SYNC_CLIP_RATE,
                "correction_deg_max": round(max(math.degrees(2 * math.acos(min(1.0, abs(q[3])))) for _t, q in corr), 2),
                "correction_units_max": round(max(math.sqrt(sum(c * c for c in t)) for t, _q in corr), 4),
                "rows": [(r["command"][len("ae_animatedAttachment_"):], int(r["frame_eternal"])) for r in rows[clip]]}
        self._decl("md6def", md6_name, BL.md6def_text(self.names.salted(mesh_name), aliases), "converted")
        self.blade_layer = {"rows": rows, "props": BL.props_block(token_md6, host_anchor, host_anchor),
                            "report": {"md6def": token_md6, "tag": host_anchor, "parent": host_anchor}}
        rep.update(result="carried", md6def=self.names.salted(md6_name), mesh_2016=self.names.salted(mesh_name),
                   skeleton_2016=self.names.salted(skl_name), materials=names, clips=clip_rep,
                   needs=("the host model's tag info for the attachment: the carrier md6Def's props block, which the "
                          "engine reads from the player's own model (VK 0x14077f620 'has no tag info'); the product "
                          "must answer that lookup from the carrier as it answers the clip events, or Attach fails"))
        if assets.fetched:
            assets.save()


__all__ = ["BladeStage"]
