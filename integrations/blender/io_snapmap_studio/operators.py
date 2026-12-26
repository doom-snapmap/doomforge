# 1-Click DOOM 2016 Preflight Auto-Fix Operators, Helper Empty Spawners,
# Collection GLB Exporter, and < 500 ms Named-Pipe Live Sync Operator.
# All operators work cleanly in both interactive 3D View and headless --background runs.

import math
import bpy
from bpy.props import EnumProperty, StringProperty
from bpy_extras.io_utils import ExportHelper

from .compat import (
    BMODEL_MAX_SURFACE_VERTS,
    DOOM_UNITS_PER_METER,
    MD6_MAX_PLAYBACK_JOINTS,
    MD6_MAX_WEIGHTS_PER_VERT,
    PORTAL_APERTURE_WIDTH,
    PORTAL_FRAME_HEIGHT,
    PORTAL_FRAME_WIDTH,
    action_frame_stats,
    classify_helper_object,
    iter_action_fcurves,
)
from .live_sync import export_collection_glb, live_sync_to_doomforge
from .preflight import (
    _compute_world_aabb,
    collect_target_objects,
    find_armature_for_mesh,
    run_preflight_audit,
)


def fix_skin_4w_objects(objects) -> int:
    """Deterministically prune skinned mesh vertices to <= 4 deform weights and normalize to 1.0."""
    fixed_vertices = 0
    for obj in objects:
        if obj.type != "MESH" or obj.data is None:
            continue
        arm_obj = find_armature_for_mesh(obj)
        if arm_obj is None or len(obj.vertex_groups) == 0:
            continue

        arm_bones = [b.name for b in arm_obj.data.bones] if arm_obj.data else []
        arm_bone_set = set(arm_bones)
        deform_vgs = [vg for vg in obj.vertex_groups if not arm_bone_set or vg.name in arm_bone_set]
        if not deform_vgs:
            continue

        deform_idx_to_vg = {vg.index: vg for vg in deform_vgs}
        fallback_vg = deform_vgs[0]

        for v in obj.data.vertices:
            vid = int(v.index)
            valid_pairs = []
            all_deform_groups_on_vert = []
            needs_rewrite = False

            for g in v.groups:
                gidx = int(g.group)
                if gidx not in deform_idx_to_vg:
                    continue
                all_deform_groups_on_vert.append(gidx)
                w = float(g.weight)
                if math.isnan(w) or math.isinf(w) or w <= 1e-6:
                    needs_rewrite = True
                else:
                    valid_pairs.append((w, gidx))

            if len(valid_pairs) == 0:
                for gidx in all_deform_groups_on_vert:
                    deform_idx_to_vg[gidx].remove([vid])
                fallback_vg.add([vid], 1.0, "REPLACE")
                fixed_vertices += 1
                continue

            if len(valid_pairs) > MD6_MAX_WEIGHTS_PER_VERT:
                valid_pairs.sort(key=lambda item: (-item[0], item[1]))
                keep_pairs = valid_pairs[:MD6_MAX_WEIGHTS_PER_VERT]
                needs_rewrite = True
            else:
                keep_pairs = valid_pairs

            total_w = sum(w for w, _ in keep_pairs)
            if abs(total_w - 1.0) > 1e-4:
                needs_rewrite = True

            if needs_rewrite:
                keep_set = {gidx for _, gidx in keep_pairs}
                for gidx in all_deform_groups_on_vert:
                    if gidx not in keep_set:
                        deform_idx_to_vg[gidx].remove([vid])
                inv = (1.0 / total_w) if total_w > 1e-12 else 1.0
                for w, gidx in keep_pairs:
                    deform_idx_to_vg[gidx].add([vid], float(w * inv), "REPLACE")
                fixed_vertices += 1

        obj.data.update()
    return fixed_vertices


def fix_rig_248_objects(objects, max_joints: int = MD6_MAX_PLAYBACK_JOINTS) -> int:
    """Tag excess leaf, twist, helper, and non-deforming bones with `snapmap_fold_on_cook = True`."""
    folded_count = 0
    fold_keywords = ("twist", "helper", "ctrl", "ik_", "fk_", "pole", "end", "leaf", "nub")
    for obj in objects:
        if obj.type != "ARMATURE" or obj.data is None:
            continue
        bones = list(obj.data.bones)
        has_origin = any(b.name == "origin" and b.parent is None for b in bones)
        budget = max_joints if has_origin else (max_joints - 1)

        active = [b for b in bones if not getattr(b, "snapmap_fold_on_cook", False)]
        if len(active) <= budget:
            continue

        # Rank candidates: non-deform first, then twist/helper keywords, then childless leaf bones (deepest first)
        def candidate_rank(bone):
            if bone.parent is None:
                return (99, 0)
            depth = 0
            cur = bone.parent
            while cur is not None:
                depth += 1
                cur = cur.parent
            low = bone.name.lower()
            if not getattr(bone, "use_deform", True):
                return (0, -depth)
            if any(kw in low for kw in fold_keywords):
                return (1, -depth)
            if len(bone.children) == 0:
                return (2, -depth)
            return (3, -depth)

        candidates = [b for b in active if b.parent is not None]
        candidates.sort(key=candidate_rank)
        excess = len(active) - budget
        for b in candidates[:excess]:
            b.snapmap_fold_on_cook = True
            folded_count += 1
    return folded_count


def fix_scale_units_objects(objects) -> int:
    """Apply negative object scales directly into mesh coordinates and flip polygon winding outward."""
    fixed_objs = 0
    for obj in objects:
        if obj.type != "MESH" or obj.data is None:
            continue
        sx, sy, sz = float(obj.scale[0]), float(obj.scale[1]), float(obj.scale[2])
        if (sx * sy * sz) >= -1e-7:
            continue
        mesh = obj.data
        for v in mesh.vertices:
            v.co[0] *= sx
            v.co[1] *= sy
            v.co[2] *= sz
        if hasattr(mesh, "flip_normals"):
            mesh.flip_normals()
        obj.scale = (1.0, 1.0, 1.0)
        mesh.update()
        fixed_objs += 1
    return fixed_objs


def fix_surf_64k_objects(objects) -> int:
    """Partition > 65,535-vertex material slots across spatial material sub-slots."""
    split_slots = 0
    for obj in objects:
        if obj.type != "MESH" or obj.data is None:
            continue
        mesh = obj.data
        if len(mesh.vertices) <= BMODEL_MAX_SURFACE_VERTS:
            continue

        slot_polys = {}
        for poly in mesh.polygons:
            slot_polys.setdefault(int(poly.material_index), []).append(poly)

        for mi, polys in list(slot_polys.items()):
            vset = set()
            for p in polys:
                vset.update(int(vi) for vi in p.vertices)
            if len(vset) <= BMODEL_MAX_SURFACE_VERTS:
                continue

            base_mat = mesh.materials[mi] if mi < len(mesh.materials) else None
            base_name = base_mat.name if base_mat is not None else f"surface_{mi}"
            chunk_verts = set()
            cur_slot = mi
            chunk_idx = 1

            for p in polys:
                pverts = [int(vi) for vi in p.vertices]
                if len(chunk_verts.union(pverts)) > BMODEL_MAX_SURFACE_VERTS:
                    sub_mat = base_mat.copy() if base_mat is not None else bpy.data.materials.new(f"{base_name}_part{chunk_idx}")
                    sub_mat.name = f"{base_name}_part{chunk_idx}"
                    mesh.materials.append(sub_mat)
                    cur_slot = len(mesh.materials) - 1
                    chunk_verts = set()
                    chunk_idx += 1
                    split_slots += 1
                p.material_index = cur_slot
                chunk_verts.update(pverts)

        mesh.update()
    return split_slots


def fix_anim_5x_actions(actions=None) -> int:
    """Shift negative keyframe timestamps forward to frame 1.0 across Blender 4.x and 5.3+ slotted Actions."""
    if actions is None:
        actions = list(getattr(bpy.data, "actions", ()))
    fixed_actions = 0
    for act in actions:
        st = action_frame_stats(act)
        if not st["has_negative_frame"]:
            continue
        shift = 1.0 - st["min_frame"]
        for fc in iter_action_fcurves(act):
            kps = list(getattr(fc, "keyframe_points", ()))
            ordered = reversed(kps) if shift >= 0.0 else kps
            for kp in ordered:
                hl_x, hl_y = float(kp.handle_left[0]) + shift, float(kp.handle_left[1])
                hr_x, hr_y = float(kp.handle_right[0]) + shift, float(kp.handle_right[1])
                kp.co = (float(kp.co[0]) + shift, float(kp.co[1]))
                kp.handle_left = (hl_x, hl_y)
                kp.handle_right = (hr_x, hr_y)
            if hasattr(fc, "update"):
                fc.update()
        fixed_actions += 1
    return fixed_actions


def fix_portal_512_objects(scene, root_collection, objects) -> int:
    """Snap `portal_*` helper empties to exact 512x256 frame dimensions and nearest room AABB wall."""
    unit_scale = float(getattr(scene.unit_settings, "scale_length", 1.0)) if scene else 1.0
    col_sm = getattr(root_collection, "snapmap", None) if root_collection else None
    source_units = getattr(col_sm, "source_units", "METERS") if col_sm else "METERS"
    doom_mul = (DOOM_UNITS_PER_METER * unit_scale) if source_units == "METERS" else 1.0

    mesh_objs = [o for o in objects if o.type == "MESH" and classify_helper_object(o) is None]
    bmin, bmax = _compute_world_aabb(mesh_objs)
    snapped = 0

    for obj in objects:
        info = classify_helper_object(obj)
        if info is None or info["kind"] != "PORTAL":
            continue
        sm = getattr(obj, "snapmap", None)
        if sm is not None:
            sm.frame_width = PORTAL_FRAME_WIDTH
            sm.aperture_width = PORTAL_APERTURE_WIDTH
            sm.height = PORTAL_FRAME_HEIGHT

        if bmin is not None:
            facing = info["facing"]
            loc = list(obj.location)
            if facing == "east":
                loc[0] = bmax[0]
            elif facing == "west":
                loc[0] = bmin[0]
            elif facing == "north":
                loc[1] = bmax[1]
            elif facing == "south":
                loc[1] = bmin[1]
            obj.location = tuple(loc)
        else:
            _ = doom_mul
        snapped += 1
    return snapped


class SNAPMAP_OT_preflight_audit(bpy.types.Operator):
    bl_idname = "snapmap.preflight_audit"
    bl_label = "Run DOOM 2016 Preflight Check"
    bl_description = "Audit MD6 joint budget, 4-weight skinning, scale/units, 64K surfaces, 5.x slotted actions, and 512x256 portals"

    def execute(self, context):
        rep = run_preflight_audit(context=context)
        if rep.ok:
            self.report({"INFO"}, f"Preflight passed ({rep.warning_count} warnings, {rep.elapsed_ms:.1f} ms)")
        else:
            self.report({"WARNING"}, f"Preflight found {rep.error_count} errors and {rep.warning_count} warnings")
        return {"FINISHED"}


class SNAPMAP_OT_fix_skin_4w(bpy.types.Operator):
    bl_idname = "snapmap.fix_skin_4w"
    bl_label = "Limit Vertex Weights to 4 & Normalize"
    bl_description = "Prune deform weights to top 4 per vertex, repair unweighted vertices, and normalize weights to 1.0 (BL_SKIN_4W)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = collect_target_objects(getattr(context, "scene", None), getattr(context, "collection", None))
        n = fix_skin_4w_objects(objs)
        run_preflight_audit(context=context)
        self.report({"INFO"}, f"Normalized skin weights on {n} vertices")
        return {"FINISHED"}


class SNAPMAP_OT_fix_rig_248(bpy.types.Operator):
    bl_idname = "snapmap.fix_rig_248"
    bl_label = "Auto-Fold Excess Leaf & Twist Bones (<= 248)"
    bl_description = "Tag non-deforming, twist, and leaf bones as fold-on-cook to fit DOOM 2016 248-joint R1 playback budget (BL_RIG_248)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = collect_target_objects(getattr(context, "scene", None), getattr(context, "collection", None))
        n = fix_rig_248_objects(objs)
        run_preflight_audit(context=context)
        self.report({"INFO"}, f"Tagged {n} excess bones for fold-on-cook")
        return {"FINISHED"}


class SNAPMAP_OT_fix_scale_units(bpy.types.Operator):
    bl_idname = "snapmap.fix_scale_units"
    bl_label = "Apply Negative Scale & Fix Normals"
    bl_description = "Apply negative object scales and flip inverted polygon winding outward (BL_SCALE_UNITS)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = collect_target_objects(getattr(context, "scene", None), getattr(context, "collection", None))
        n = fix_scale_units_objects(objs)
        run_preflight_audit(context=context)
        self.report({"INFO"}, f"Applied negative scale and fixed normals on {n} meshes")
        return {"FINISHED"}


class SNAPMAP_OT_fix_surf_64k(bpy.types.Operator):
    bl_idname = "snapmap.fix_surf_64k"
    bl_label = "Auto-Split > 64K-Vertex Surfaces"
    bl_description = "Partition high-poly material surfaces into <= 65,535-vertex sub-slots (BL_SURF_64K)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = collect_target_objects(getattr(context, "scene", None), getattr(context, "collection", None))
        n = fix_surf_64k_objects(objs)
        run_preflight_audit(context=context)
        self.report({"INFO"}, f"Created {n} partitioned material sub-slots")
        return {"FINISHED"}


class SNAPMAP_OT_fix_anim_5x(bpy.types.Operator):
    bl_idname = "snapmap.fix_anim_5x"
    bl_label = "Normalize Action Frame Range to 1..N"
    bl_description = "Shift negative keyframes to start at frame 1 across Blender 4.x and 5.3+ slotted Actions (BL_ANIM_5X)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        n = fix_anim_5x_actions()
        run_preflight_audit(context=context)
        self.report({"INFO"}, f"Shifted {n} actions to positive frame range")
        return {"FINISHED"}


class SNAPMAP_OT_fix_portal_512(bpy.types.Operator):
    bl_idname = "snapmap.fix_portal_512"
    bl_label = "Snap Portals to 512x256 Room Boundary"
    bl_description = "Snap portal_* helpers to exact 512x256 dimensions on nearest cardinal room AABB wall (BL_PORTAL_512)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scn = getattr(context, "scene", None)
        col = getattr(context, "collection", None)
        objs = collect_target_objects(scn, col)
        n = fix_portal_512_objects(scn, col, objs)
        run_preflight_audit(context=context)
        self.report({"INFO"}, f"Snapped {n} room doorway portals")
        return {"FINISHED"}


class SNAPMAP_OT_add_helper(bpy.types.Operator):
    bl_idname = "snapmap.add_helper"
    bl_label = "Add Snapmap+ Helper"
    bl_description = "Create a typed DOOM 2016 socket, living wound sphere, hitbox, 512x256 portal, AI traversal, or room zone helper"
    bl_options = {"REGISTER", "UNDO"}

    helper_type: EnumProperty(
        name="Helper Kind",
        items=[
            ("SOCKET", "Bone Socket (socket_muzzle)", "Attachment / muzzle / FX tag empty"),
            ("WOUND", "Living Gore Wound (wound_chest)", "Bone-parented living gore cut sphere"),
            ("HITBOX", "Hitbox Group (hitbox_head)", "Bone damage multiplier capsule"),
            ("PORTAL", "Doorway Portal (portal_east_0)", "SnapMap 512x256 room boundary portal"),
            ("TRAVERSAL", "AI Traversal (traversal_jump_0)", "AAS2 demon climb / jump / drop link"),
            ("ZONE", "Flight / Acoustic Zone (zone_flight_0)", "0x4000 flight or .sbsp acoustic box"),
        ],
        default="SOCKET",
    )
    custom_name: StringProperty(name="Name Suffix", default="")

    def execute(self, context):
        defaults = {
            "SOCKET": ("socket_muzzle", "ARROWS", 0.15),
            "WOUND": ("wound_chest", "SPHERE", 0.20),
            "HITBOX": ("hitbox_head", "SINGLE_ARROW", 0.18),
            "PORTAL": ("portal_east_0", "CUBE", 1.0),
            "TRAVERSAL": ("traversal_jump_0", "PLAIN_AXES", 0.5),
            "ZONE": ("zone_flight_0", "CUBE", 1.0),
        }
        default_name, disp_type, disp_size = defaults[self.helper_type]
        name = self.custom_name.strip() or default_name

        empty = bpy.data.objects.new(name, None)
        empty.empty_display_type = disp_type
        empty.empty_display_size = disp_size
        empty.snapmap.helper_kind = self.helper_type

        target_col = getattr(context, "collection", None) or context.scene.collection
        target_col.objects.link(empty)

        active = getattr(context, "active_object", None)
        if active is not None and active.type == "ARMATURE" and self.helper_type in ("SOCKET", "WOUND", "HITBOX"):
            empty.parent = active
            if active.data and len(active.data.bones) > 0:
                pbone = getattr(context, "active_pose_bone", None)
                bname = pbone.name if pbone is not None else active.data.bones[0].name
                empty.parent_type = "BONE"
                empty.parent_bone = bname

        return {"FINISHED"}


class SNAPMAP_OT_export_collection_glb(bpy.types.Operator, ExportHelper):
    bl_idname = "snapmap.export_collection_glb"
    bl_label = "Export Doomforge & Snapmap+ GLB"
    bl_description = "Export collection to binary .glb with embedded SNAPMAP_studio_metadata"

    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb", options={"HIDDEN"})

    def execute(self, context):
        exported = export_collection_glb(self.filepath, context=context)
        import os
        os.replace(exported["tmp_path"], exported["target_path"])
        self.report({"INFO"}, f"Exported {exported['target_path']} ({exported['bytes']} bytes)")
        return {"FINISHED"}


class SNAPMAP_OT_live_sync(bpy.types.Operator):
    bl_idname = "snapmap.live_sync"
    bl_label = "Send to Doomforge / Snapmap+ Studio"
    bl_description = "Run preflight validation, export atomic .glb, and sync over \\\\.\\pipe\\doomforge-<hash16>"

    def execute(self, context):
        try:
            res = live_sync_to_doomforge(context=context)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        if not res.get("ok"):
            pf = res.get("preflight") or {}
            self.report(
                {"ERROR"},
                f"Live sync blocked: {pf.get('error_count', 1)} preflight errors",
            )
            return {"CANCELLED"}

        self.report(
            {"INFO"},
            f"Synced via {res['transport']} in {res['total_elapsed_ms']:.1f} ms ({res['rel_glb_path']})",
        )
        return {"FINISHED"}


OPERATOR_CLASSES = (
    SNAPMAP_OT_preflight_audit,
    SNAPMAP_OT_fix_skin_4w,
    SNAPMAP_OT_fix_rig_248,
    SNAPMAP_OT_fix_scale_units,
    SNAPMAP_OT_fix_surf_64k,
    SNAPMAP_OT_fix_anim_5x,
    SNAPMAP_OT_fix_portal_512,
    SNAPMAP_OT_add_helper,
    SNAPMAP_OT_export_collection_glb,
    SNAPMAP_OT_live_sync,
)


def register_operators():
    for cls in OPERATOR_CLASSES:
        bpy.utils.register_class(cls)


def unregister_operators():
    for cls in reversed(OPERATOR_CLASSES):
        bpy.utils.unregister_class(cls)
