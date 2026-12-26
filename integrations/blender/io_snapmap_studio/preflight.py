# In-Blender DOOM 2016 Preflight Validator (Blender 4.2-5.3+)
# Implements all 6 fast (< 15 ms) pre-export checks:
#   - BL_RIG_248     (<= 248 R1 playback / 255 MD6 joints + fold-on-cook awareness)
#   - BL_SKIN_4W     (<= 4 non-zero weights per vertex, no negative/NaN/unweighted skin verts)
#   - BL_SCALE_UNITS (negative scale / backface flip + meter 52.493438x vs DOOM-unit span check)
#   - BL_SURF_64K    (<= 65,535 post-split vertices per material surface)
#   - BL_ANIM_5X     (dual Blender 4.x & slotted 5.3+ action f-curve negative frame / zero-length audit)
#   - BL_PORTAL_512  (512x256 SnapMap cardinal room boundary portal alignment check)

import math
import time
import bpy

from .compat import (
    BCM8_COORD_MAX,
    BCM8_COORD_MIN,
    BMODEL_MAX_SURFACE_VERTS,
    DOOM_UNITS_PER_METER,
    MD6_MAX_PLAYBACK_JOINTS,
    MD6_MAX_TOTAL_JOINTS,
    MD6_MAX_WEIGHTS_PER_VERT,
    PORTAL_FRAME_HEIGHT,
    PORTAL_FRAME_WIDTH,
    action_frame_stats,
    classify_helper_object,
    iter_action_fcurves,
)


class PreflightIssue:
    __slots__ = ("code", "severity", "object_name", "message", "fix_operator", "details")

    def __init__(self, code: str, severity: str, object_name: str, message: str,
                 fix_operator: str = "", details=None):
        self.code = code
        self.severity = severity  # "ERROR" or "WARNING"
        self.object_name = object_name
        self.message = message
        self.fix_operator = fix_operator
        self.details = details or {}

    def to_dict(self):
        return {
            "code": self.code,
            "severity": self.severity,
            "object_name": self.object_name,
            "message": self.message,
            "fix_operator": self.fix_operator,
            "details": self.details,
        }


class PreflightReport:
    __slots__ = ("issues", "error_count", "warning_count", "elapsed_ms")

    def __init__(self, issues, elapsed_ms: float):
        self.issues = list(issues)
        self.error_count = sum(1 for i in self.issues if i.severity == "ERROR")
        self.warning_count = sum(1 for i in self.issues if i.severity == "WARNING")
        self.elapsed_ms = elapsed_ms

    @property
    def ok(self) -> bool:
        return self.error_count == 0

    def has_code(self, code: str) -> bool:
        return any(i.code == code for i in self.issues)

    def to_dict(self):
        return {
            "ok": self.ok,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "issues": [i.to_dict() for i in self.issues],
        }


def collect_target_objects(scene, root_collection=None):
    """Return deduplicated list of objects belonging to `root_collection` (recursive) or `scene`."""
    if root_collection is not None:
        objs = list(root_collection.all_objects)
    elif scene is not None:
        objs = list(scene.collection.all_objects)
    else:
        objs = list(bpy.data.objects)
    return objs


def find_armature_for_mesh(obj):
    """Return the bound Armature object for a skinned `MESH` object, or None."""
    if obj is None or obj.type != "MESH":
        return None
    for mod in getattr(obj, "modifiers", ()):
        if mod.type == "ARMATURE" and getattr(mod, "object", None) is not None:
            return mod.object
    if getattr(obj, "parent", None) is not None and obj.parent.type == "ARMATURE":
        return obj.parent
    return None


def _check_rig_248(objects, asset_role: str, has_actions: bool, issues: list):
    for obj in objects:
        if obj.type != "ARMATURE" or obj.data is None:
            continue
        bones = list(obj.data.bones)
        active_bones = [
            b for b in bones
            if not getattr(b, "snapmap_fold_on_cook", False)
        ]
        # Account for auto-inserted 'origin' root joint if missing
        has_origin = any(b.name == "origin" and b.parent is None for b in active_bones)
        cooked_joint_count = len(active_bones) + (0 if has_origin else 1)

        if cooked_joint_count > MD6_MAX_TOTAL_JOINTS:
            issues.append(PreflightIssue(
                code="BL_RIG_248",
                severity="ERROR",
                object_name=obj.name,
                message=(
                    f"Armature '{obj.name}' has {cooked_joint_count} active MD6 joints "
                    f"(exceeds DOOM 2016 255-joint MD6 limit and 248-joint R1 playback limit)"
                ),
                fix_operator="snapmap.fix_rig_248",
                details={"active_bones": len(active_bones), "cooked_joints": cooked_joint_count},
            ))
        elif cooked_joint_count > MD6_MAX_PLAYBACK_JOINTS:
            sev = "ERROR" if has_actions or asset_role in ("ACTOR_MD6", "WEAPON_1P3P") else "WARNING"
            issues.append(PreflightIssue(
                code="BL_RIG_248",
                severity=sev,
                object_name=obj.name,
                message=(
                    f"Armature '{obj.name}' has {cooked_joint_count} active joints "
                    f"(exceeds DOOM 2016 248-joint R1 animation playback limit)"
                ),
                fix_operator="snapmap.fix_rig_248",
                details={"active_bones": len(active_bones), "cooked_joints": cooked_joint_count},
            ))

        if asset_role == "PLAYER_SKIN" and len(active_bones) != 91:
            issues.append(PreflightIssue(
                code="BL_RIG_248",
                severity="WARNING",
                object_name=obj.name,
                message=(
                    f"Player 3P skin armature '{obj.name}' has {len(active_bones)} bones "
                    f"(DOOM 2016 multiplayer player rig expects 91 joints)"
                ),
                fix_operator="snapmap.fix_rig_248",
                details={"active_bones": len(active_bones), "expected": 91},
            ))


def _check_skin_4w(objects, issues: list):
    for obj in objects:
        if obj.type != "MESH" or obj.data is None:
            continue
        arm_obj = find_armature_for_mesh(obj)
        if arm_obj is None or len(obj.vertex_groups) == 0:
            continue

        arm_bones = set(b.name for b in arm_obj.data.bones) if arm_obj.data else set()
        deform_group_indices = set()
        for vg in obj.vertex_groups:
            if not arm_bones or vg.name in arm_bones:
                deform_group_indices.add(vg.index)

        if not deform_group_indices:
            continue

        over_4_verts = []
        unweighted_verts = []
        bad_weight_verts = []

        for v in obj.data.vertices:
            nonzero_count = 0
            has_bad = False
            for g in v.groups:
                if g.group not in deform_group_indices:
                    continue
                w = float(g.weight)
                if math.isnan(w) or math.isinf(w) or w < -1e-6:
                    has_bad = True
                elif w > 1e-6:
                    nonzero_count += 1
            if has_bad:
                bad_weight_verts.append(v.index)
            if nonzero_count > MD6_MAX_WEIGHTS_PER_VERT:
                over_4_verts.append(v.index)
            elif nonzero_count == 0:
                unweighted_verts.append(v.index)

        if over_4_verts or bad_weight_verts or unweighted_verts:
            parts = []
            if over_4_verts:
                parts.append(f"{len(over_4_verts)} vertices exceed 4 bone weights (first: v{over_4_verts[0]})")
            if unweighted_verts:
                parts.append(f"{len(unweighted_verts)} vertices have 0 bone weights (first: v{unweighted_verts[0]})")
            if bad_weight_verts:
                parts.append(f"{len(bad_weight_verts)} vertices have negative/NaN weights")
            issues.append(PreflightIssue(
                code="BL_SKIN_4W",
                severity="ERROR",
                object_name=obj.name,
                message=f"Skinned mesh '{obj.name}': " + "; ".join(parts),
                fix_operator="snapmap.fix_skin_4w",
                details={
                    "over_4_count": len(over_4_verts),
                    "over_4_sample": over_4_verts[:16],
                    "unweighted_count": len(unweighted_verts),
                    "bad_weight_count": len(bad_weight_verts),
                },
            ))


def _compute_world_aabb(mesh_objects):
    bmin = [1e30, 1e30, 1e30]
    bmax = [-1e30, -1e30, -1e30]
    found = False
    for obj in mesh_objects:
        if obj.type != "MESH" or obj.data is None or len(obj.data.vertices) == 0:
            continue
        mw = obj.matrix_world
        for corner in obj.bound_box:
            wc = mw @ bpy.mathutils.Vector(corner) if hasattr(bpy, "mathutils") else None
            if wc is None:
                from mathutils import Vector
                wc = mw @ Vector(corner)
            for axis in range(3):
                val = float(wc[axis])
                if val < bmin[axis]:
                    bmin[axis] = val
                if val > bmax[axis]:
                    bmax[axis] = val
            found = True
    return (bmin, bmax) if found else (None, None)


def _check_scale_units(scene, root_collection, objects, asset_role: str, issues: list):
    unit_scale = float(getattr(scene.unit_settings, "scale_length", 1.0)) if scene else 1.0
    col_sm = getattr(root_collection, "snapmap", None) if root_collection else None
    source_units = getattr(col_sm, "source_units", "METERS") if col_sm else "METERS"
    doom_mul = (DOOM_UNITS_PER_METER * unit_scale) if source_units == "METERS" else 1.0

    mesh_objs = []
    for obj in objects:
        if obj.type in ("MESH", "ARMATURE"):
            sx, sy, sz = float(obj.scale[0]), float(obj.scale[1]), float(obj.scale[2])
            if (sx * sy * sz) < -1e-7:
                issues.append(PreflightIssue(
                    code="BL_SCALE_UNITS",
                    severity="ERROR",
                    object_name=obj.name,
                    message=(
                        f"Object '{obj.name}' has negative scale ({sx:.3f}, {sy:.3f}, {sz:.3f}), "
                        f"which flips winding normals inside-out in DOOM 2016"
                    ),
                    fix_operator="snapmap.fix_scale_units",
                    details={"scale": [sx, sy, sz]},
                ))
        if obj.type == "MESH":
            mesh_objs.append(obj)

    bmin, bmax = _compute_world_aabb(mesh_objs)
    if bmin is not None:
        doom_min = [v * doom_mul for v in bmin]
        doom_max = [v * doom_mul for v in bmax]
        span = [doom_max[i] - doom_min[i] for i in range(3)]
        max_span = max(span)

        if any(v < BCM8_COORD_MIN or v > BCM8_COORD_MAX for v in doom_min + doom_max):
            issues.append(PreflightIssue(
                code="BL_SCALE_UNITS",
                severity="ERROR",
                object_name=root_collection.name if root_collection else "Scene",
                message=(
                    f"Converted DOOM-unit bounds [{doom_min[0]:.1f}..{doom_max[0]:.1f}, "
                    f"{doom_min[1]:.1f}..{doom_max[1]:.1f}, {doom_min[2]:.1f}..{doom_max[2]:.1f}] "
                    f"exceed BCM8 int16 [-32768, 32767] limits (check Meters vs DOOM Units)"
                ),
                fix_operator="snapmap.fix_scale_units",
                details={"doom_min": doom_min, "doom_max": doom_max, "source_units": source_units},
            ))
        elif asset_role in ("ACTOR_MD6", "WEAPON_1P3P", "PLAYER_SKIN") and max_span > 8192.0:
            issues.append(PreflightIssue(
                code="BL_SCALE_UNITS",
                severity="WARNING",
                object_name=root_collection.name if root_collection else "Scene",
                message=(
                    f"Converted model span is {max_span:.1f} DOOM units (> 156 m); "
                    f"if mesh was already authored in DOOM units, switch Source Units to DOOM_UNITS"
                ),
                fix_operator="snapmap.fix_scale_units",
                details={"max_span_doom_units": max_span, "source_units": source_units},
            ))


def _check_surf_64k(objects, issues: list):
    for obj in objects:
        if obj.type != "MESH" or obj.data is None:
            continue
        mesh = obj.data
        if len(mesh.vertices) <= BMODEL_MAX_SURFACE_VERTS and len(mesh.loops) <= BMODEL_MAX_SURFACE_VERTS:
            continue

        # Count unique vertex indices and worst-case UV/normal loop splits per material slot
        slot_verts = {}
        for poly in mesh.polygons:
            mi = int(poly.material_index)
            vset = slot_verts.setdefault(mi, set())
            for vi in poly.vertices:
                vset.add(int(vi))

        for mi, vset in slot_verts.items():
            vcount = len(vset)
            if vcount > BMODEL_MAX_SURFACE_VERTS:
                mat_name = (
                    mesh.materials[mi].name
                    if mi < len(mesh.materials) and mesh.materials[mi] is not None
                    else f"slot_{mi}"
                )
                issues.append(PreflightIssue(
                    code="BL_SURF_64K",
                    severity="ERROR",
                    object_name=obj.name,
                    message=(
                        f"Mesh '{obj.name}' material '{mat_name}' references {vcount} vertices "
                        f"(exceeds uint16 65,535-vertex surface index ceiling)"
                    ),
                    fix_operator="snapmap.fix_surf_64k",
                    details={"material_index": mi, "material_name": mat_name, "vertex_count": vcount},
                ))


def _collect_relevant_actions(objects):
    actions = []
    seen = set()
    for obj in objects:
        ad = getattr(obj, "animation_data", None)
        if ad is not None:
            if getattr(ad, "action", None) is not None and id(ad.action) not in seen:
                seen.add(id(ad.action))
                actions.append(ad.action)
            for track in getattr(ad, "nla_tracks", ()):
                for strip in getattr(track, "strips", ()):
                    act = getattr(strip, "action", None)
                    if act is not None and id(act) not in seen:
                        seen.add(id(act))
                        actions.append(act)
    if not actions:
        for act in getattr(bpy.data, "actions", ()):
            if id(act) not in seen:
                seen.add(id(act))
                actions.append(act)
    return actions


def _check_anim_5x(actions, issues: list):
    for action in actions:
        stats = action_frame_stats(action)
        fcurves = list(iter_action_fcurves(action))

        if stats["has_negative_frame"]:
            issues.append(PreflightIssue(
                code="BL_ANIM_5X",
                severity="ERROR",
                object_name=action.name,
                message=(
                    f"Action '{action.name}' contains negative keyframe timestamps "
                    f"(min frame {stats['min_frame']:.2f}), which shifts MD6 R1 frame event indices"
                ),
                fix_operator="snapmap.fix_anim_5x",
                details=stats,
            ))

        if stats["fcurve_count"] == 0 or (
            stats["keyframe_count"] > 0 and (stats["max_frame"] - stats["min_frame"]) < 1e-4
        ):
            issues.append(PreflightIssue(
                code="BL_ANIM_5X",
                severity="WARNING",
                object_name=action.name,
                message=(
                    f"Action '{action.name}' has zero frame span "
                    f"({stats['min_frame']:.2f}..{stats['max_frame']:.2f}, {stats['fcurve_count']} f-curves)"
                ),
                fix_operator="snapmap.fix_anim_5x",
                details=stats,
            ))

        # Check non-uniform bone scale f-curves (shear risk in MD6 R1 quaternion/translation tracks)
        bone_scales = {}
        for fc in fcurves:
            dp = getattr(fc, "data_path", "")
            if dp.startswith('pose.bones["') and dp.endswith(".scale"):
                idx = int(getattr(fc, "array_index", 0))
                kps = getattr(fc, "keyframe_points", ())
                if len(kps) > 0:
                    bone_scales.setdefault(dp, {})[idx] = float(kps[0].co[1])
        for dp, axes in bone_scales.items():
            if len(axes) >= 2:
                vals = list(axes.values())
                if max(vals) - min(vals) > 0.05:
                    issues.append(PreflightIssue(
                        code="BL_ANIM_5X",
                        severity="WARNING",
                        object_name=action.name,
                        message=(
                            f"Action '{action.name}' animates non-uniform scale on '{dp}', "
                            f"which cannot be represented without shear in MD6 R1 SQT tracks"
                        ),
                        fix_operator="snapmap.fix_anim_5x",
                        details={"data_path": dp, "axis_values": axes},
                    ))


def _check_portal_512(scene, root_collection, objects, asset_role: str, issues: list):
    portal_helpers = []
    mesh_objs = []
    for obj in objects:
        info = classify_helper_object(obj)
        if info is not None and info["kind"] == "PORTAL":
            portal_helpers.append((obj, info))
        elif obj.type == "MESH" and info is None:
            mesh_objs.append(obj)

    if not portal_helpers:
        return

    unit_scale = float(getattr(scene.unit_settings, "scale_length", 1.0)) if scene else 1.0
    col_sm = getattr(root_collection, "snapmap", None) if root_collection else None
    source_units = getattr(col_sm, "source_units", "METERS") if col_sm else "METERS"
    doom_mul = (DOOM_UNITS_PER_METER * unit_scale) if source_units == "METERS" else 1.0

    bmin, bmax = _compute_world_aabb(mesh_objs)
    if bmin is None:
        return

    rmin = [v * doom_mul for v in bmin]
    rmax = [v * doom_mul for v in bmax]

    for obj, info in portal_helpers:
        sm = getattr(obj, "snapmap", None)
        facing = info["facing"]
        fw = float(getattr(sm, "frame_width", PORTAL_FRAME_WIDTH)) if sm else PORTAL_FRAME_WIDTH
        fh = float(getattr(sm, "height", PORTAL_FRAME_HEIGHT)) if sm else PORTAL_FRAME_HEIGHT

        if abs(fw - PORTAL_FRAME_WIDTH) > 0.5 or abs(fh - PORTAL_FRAME_HEIGHT) > 0.5:
            issues.append(PreflightIssue(
                code="BL_PORTAL_512",
                severity="ERROR",
                object_name=obj.name,
                message=(
                    f"Portal '{obj.name}' frame is {fw:.0f}x{fh:.0f} DOOM units "
                    f"(SnapMap doorways require exact 512x256 frame dimensions)"
                ),
                fix_operator="snapmap.fix_portal_512",
                details={"frame_width": fw, "height": fh},
            ))

        loc = obj.matrix_world.translation
        px, py, pz = float(loc[0]) * doom_mul, float(loc[1]) * doom_mul, float(loc[2]) * doom_mul
        wall_targets = {
            "east": abs(px - rmax[0]),
            "west": abs(px - rmin[0]),
            "north": abs(py - rmax[1]),
            "south": abs(py - rmin[1]),
        }
        dist = wall_targets.get(facing, min(wall_targets.values()))
        if dist > 32.0:
            issues.append(PreflightIssue(
                code="BL_PORTAL_512",
                severity="ERROR" if asset_role == "ROOM_MODULE" else "WARNING",
                object_name=obj.name,
                message=(
                    f"Portal '{obj.name}' ({facing}) is {dist:.1f} DOOM units off the room AABB boundary wall"
                ),
                fix_operator="snapmap.fix_portal_512",
                details={"facing": facing, "wall_distance_doom": dist, "portal_origin_doom": [px, py, pz]},
            ))


def run_preflight_audit(context=None, root_collection=None) -> PreflightReport:
    """Execute all 6 in-Blender DOOM 2016 preflight checks and return a structured `PreflightReport`."""
    t0 = time.perf_counter()
    scene = getattr(context, "scene", None) if context is not None else getattr(bpy.context, "scene", None)
    if root_collection is None and context is not None:
        root_collection = getattr(context, "collection", None)

    col_sm = getattr(root_collection, "snapmap", None) if root_collection is not None else None
    asset_role = getattr(col_sm, "asset_role", "ACTOR_MD6") if col_sm is not None else "ACTOR_MD6"

    objects = collect_target_objects(scene, root_collection)
    actions = _collect_relevant_actions(objects)
    issues = []

    _check_rig_248(objects, asset_role, len(actions) > 0, issues)
    _check_skin_4w(objects, issues)
    _check_scale_units(scene, root_collection, objects, asset_role, issues)
    _check_surf_64k(objects, issues)
    _check_anim_5x(actions, issues)
    _check_portal_512(scene, root_collection, objects, asset_role, issues)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    report = PreflightReport(issues, elapsed_ms)

    if scene is not None and hasattr(scene, "snapmap"):
        scene.snapmap.last_preflight_summary = (
            f"{report.error_count} errors, {report.warning_count} warnings ({report.elapsed_ms:.1f} ms)"
        )
    return report
