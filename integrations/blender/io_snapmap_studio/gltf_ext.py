# Structured SNAPMAP_studio_metadata glTF 2.0 extension & GLB chunk inspector/stamper.
# Supports both Blender's native glTF2ExportUserExtension hook and deterministic
# post-export GLB JSON chunk verification so headless scripts and File > Export > glTF 2.0
# both produce byte-valid GLB v2 binaries carrying SNAPMAP_studio_metadata.

import json
import struct
import bpy

from .compat import (
    BCM_PRESET_SPECS,
    DOOM_UNITS_PER_METER,
    PORTAL_APERTURE_WIDTH,
    PORTAL_FRAME_HEIGHT,
    PORTAL_FRAME_WIDTH,
    action_frame_stats,
    classify_helper_object,
)
from .preflight import collect_target_objects

EXTENSION_NAME = "SNAPMAP_studio_metadata"
GLB_MAGIC = 0x46546C67       # 'glTF'
GLB_CHUNK_JSON = 0x4E4F534A  # 'JSON'
GLB_CHUNK_BIN = 0x004E4942   # 'BIN\0'


def _iter_subcollections(col, out_list, seen):
    if col is None or id(col) in seen:
        return
    seen.add(id(col))
    out_list.append(col)
    for child in getattr(col, "children", ()):
        _iter_subcollections(child, out_list, seen)


def _vec_list(seq, count=3):
    return [round(float(seq[i]), 6) for i in range(count)]


def _mat4_flat(mat):
    out = []
    for r in range(4):
        for c in range(4):
            out.append(round(float(mat[r][c]), 6))
    return out


def build_node_helper_metadata(obj):
    """Build per-node `SNAPMAP_studio_metadata` dictionary for a Blender object, or None."""
    if obj is None:
        return None

    sm = getattr(obj, "snapmap", None)
    info = classify_helper_object(obj)
    if info is None:
        return None

    kind = info["kind"]
    parent_obj = getattr(obj, "parent", None)
    parent_bone = getattr(obj, "parent_bone", "") if getattr(obj, "parent_type", "") == "BONE" else ""

    base = {
        "name": obj.name,
        "helper_kind": kind,
        "parent_object": parent_obj.name if parent_obj is not None else "",
        "parent_bone": parent_bone or "",
        "local_translation": _vec_list(obj.location, 3),
        "local_rotation_quat": _vec_list(obj.matrix_local.to_quaternion(), 4),
        "world_translation": _vec_list(obj.matrix_world.translation, 3),
        "world_matrix": _mat4_flat(obj.matrix_world),
    }

    if kind == "SOCKET":
        base["tag_name"] = info["tag_name"]
        base["preview_fx"] = getattr(sm, "preview_fx", "") if sm else ""
    elif kind == "WOUND":
        scale_avg = (abs(float(obj.scale[0])) + abs(float(obj.scale[1])) + abs(float(obj.scale[2]))) / 3.0
        disp_size = float(getattr(obj, "empty_display_size", 1.0))
        blood_joint = (getattr(sm, "blood_joint", "") if sm else "") or parent_bone
        base.update({
            "wound_name": info["wound_name"],
            "wound_kind": getattr(sm, "wound_kind", "big") if sm else "big",
            "parts": getattr(sm, "parts", "chest") if sm else "chest",
            "shows_kit": getattr(sm, "shows_kit", "") if sm else "",
            "blood_joint": blood_joint,
            "opens_damage": int(getattr(sm, "opens_damage", 200)) if sm else 200,
            "throws_dmodel": getattr(sm, "throws_dmodel", "") if sm else "",
            "while_alive": bool(getattr(sm, "while_alive", True)) if sm else True,
            "radius": round(disp_size * scale_avg, 6),
        })
    elif kind == "HITBOX":
        base.update({
            "group": info["group"],
            "end_bone": getattr(sm, "end_bone", "") if sm else "",
            "radius": round(float(getattr(sm, "radius", 12.0)) if sm else 12.0, 6),
            "damage_multiplier": round(float(getattr(sm, "damage_multiplier", 1.0)) if sm else 1.0, 6),
            "is_aim_target": bool(getattr(sm, "is_aim_target", False)) if sm else False,
        })
    elif kind == "PORTAL":
        base.update({
            "facing": info["facing"],
            "aperture_width": round(float(getattr(sm, "aperture_width", PORTAL_APERTURE_WIDTH)) if sm else PORTAL_APERTURE_WIDTH, 4),
            "frame_width": round(float(getattr(sm, "frame_width", PORTAL_FRAME_WIDTH)) if sm else PORTAL_FRAME_WIDTH, 4),
            "height": round(float(getattr(sm, "height", PORTAL_FRAME_HEIGHT)) if sm else PORTAL_FRAME_HEIGHT, 4),
            "cut_wall_geometry": bool(getattr(sm, "cut_wall_geometry", True)) if sm else True,
        })
    elif kind == "TRAVERSAL":
        classes_raw = getattr(sm, "monster_classes", "48,96,128") if sm else "48,96,128"
        classes = [int(tok.strip()) for tok in classes_raw.split(",") if tok.strip().isdigit()]
        end_off = getattr(sm, "end_offset", (0.0, 128.0, 64.0)) if sm else (0.0, 128.0, 64.0)
        base.update({
            "traversal_kind": info["traversal_kind"],
            "end_offset": _vec_list(end_off, 3),
            "monster_classes": classes or [48, 96, 128],
        })
    elif kind == "ZONE":
        base.update({
            "zone_kind": info["zone_kind"],
            "scale": _vec_list(obj.scale, 3),
            "reverb_bus": getattr(sm, "reverb_bus", "medium_metal") if sm else "medium_metal",
            "gun_env": getattr(sm, "gun_env", "indoor_medium") if sm else "indoor_medium",
            "env_decl": getattr(sm, "env_decl", "") if sm else "",
        })

    return base


def gather_collection_metadata(scene=None, root_collection=None):
    """Gather root `SNAPMAP_studio_metadata` dictionary for `root_collection` (or `scene`)."""
    if scene is None:
        scene = getattr(bpy.context, "scene", None)
    if root_collection is None and scene is not None:
        root_collection = scene.collection

    col_sm = getattr(root_collection, "snapmap", None) if root_collection is not None else None
    asset_role = getattr(col_sm, "asset_role", "ACTOR_MD6") if col_sm is not None else "ACTOR_MD6"
    asset_slug = (getattr(col_sm, "asset_slug", "") if col_sm is not None else "").strip()
    if not asset_slug and root_collection is not None:
        asset_slug = root_collection.name.lower().replace(" ", "_")

    source_units = getattr(col_sm, "source_units", "METERS") if col_sm is not None else "METERS"
    unit_scale = float(getattr(scene.unit_settings, "scale_length", 1.0)) if scene is not None else 1.0
    doom_scale = round((DOOM_UNITS_PER_METER * unit_scale) if source_units == "METERS" else 1.0, 6)

    collections_list = []
    seen_cols = set()
    if root_collection is not None:
        _iter_subcollections(root_collection, collections_list, seen_cols)
    elif scene is not None:
        _iter_subcollections(scene.collection, collections_list, seen_cols)

    col_entries = []
    for col in collections_list:
        csm = getattr(col, "snapmap", None)
        preset = getattr(csm, "bcm_preset", "SOLID") if csm is not None else "SOLID"
        spec = BCM_PRESET_SPECS.get(preset, BCM_PRESET_SPECS["SOLID"])
        col_entries.append({
            "name": col.name,
            "bcm_preset": preset,
            "bcm_mask": spec["mask"],
            "bcm_mask_hex": spec["mask_hex"],
            "emit_render": spec["emit_render"],
            "floor_slot": spec["floor_slot"],
            "surface_type": int(getattr(csm, "surface_type", 0)) if csm is not None else 0,
            "objects": [o.name for o in col.objects],
        })

    objects = collect_target_objects(scene, root_collection)

    sockets = []
    wounds = []
    hitboxes = []
    portals = []
    traversals = []
    zones = []
    folded_bones = []
    mat_seen = set()
    mat_entries = []

    for obj in objects:
        hmeta = build_node_helper_metadata(obj)
        if hmeta is not None:
            hk = hmeta["helper_kind"]
            if hk == "SOCKET":
                sockets.append(hmeta)
            elif hk == "WOUND":
                wounds.append(hmeta)
            elif hk == "HITBOX":
                hitboxes.append(hmeta)
            elif hk == "PORTAL":
                portals.append(hmeta)
            elif hk == "TRAVERSAL":
                traversals.append(hmeta)
            elif hk == "ZONE":
                zones.append(hmeta)

        if obj.type == "ARMATURE" and obj.data is not None:
            for bone in obj.data.bones:
                if getattr(bone, "snapmap_fold_on_cook", False):
                    folded_bones.append({
                        "armature": obj.name,
                        "bone": bone.name,
                        "parent": bone.parent.name if bone.parent is not None else "",
                    })

        if obj.type == "MESH" and obj.data is not None:
            for mat in obj.data.materials:
                if mat is None or id(mat) in mat_seen:
                    continue
                mat_seen.add(id(mat))
                msm = getattr(mat, "snapmap", None)
                mpreset = getattr(msm, "bcm_preset", "INHERIT") if msm is not None else "INHERIT"
                eff_preset = (
                    (getattr(col_sm, "bcm_preset", "SOLID") if col_sm is not None else "SOLID")
                    if mpreset == "INHERIT"
                    else mpreset
                )
                spec = BCM_PRESET_SPECS.get(eff_preset, BCM_PRESET_SPECS["SOLID"])
                mat_entries.append({
                    "name": mat.name,
                    "bcm_preset": mpreset,
                    "effective_bcm_preset": eff_preset,
                    "bcm_mask": spec["mask"],
                    "bcm_mask_hex": spec["mask_hex"],
                    "surface_type": int(getattr(msm, "surface_type", 0)) if msm is not None else 0,
                    "decl_path": getattr(msm, "decl_path", "") if msm is not None else "",
                })

    action_entries = []
    for act in getattr(bpy.data, "actions", ()):
        st = action_frame_stats(act)
        action_entries.append({
            "name": act.name,
            "frame_start": st["min_frame"],
            "frame_end": st["max_frame"],
            "fcurve_count": st["fcurve_count"],
            "keyframe_count": st["keyframe_count"],
            "slotted_5x": st["slotted_5x"],
        })

    return {
        "schema_version": 1,
        "generator": "io_snapmap_studio/1.0.0",
        "blender_version": getattr(bpy.app, "version_string", "unknown"),
        "asset_role": asset_role,
        "asset_slug": asset_slug,
        "source_units": source_units,
        "unit_scale_length": unit_scale,
        "doom_units_scale": doom_scale,
        "collections": col_entries,
        "materials": mat_entries,
        "sockets": sockets,
        "wounds": wounds,
        "hitboxes": hitboxes,
        "portals": portals,
        "traversals": traversals,
        "zones": zones,
        "folded_bones": folded_bones,
        "actions": action_entries,
    }


class glTF2ExportUserExtension:
    """Blender `io_scene_gltf2` User Extension embedding `SNAPMAP_studio_metadata`."""

    def __init__(self):
        from io_scene_gltf2.io.com.gltf2_io_extensions import Extension
        self.Extension = Extension

    def gather_node_hook(self, gltf2_object, blender_object, export_settings):
        if gltf2_object is None or blender_object is None:
            return
        hmeta = build_node_helper_metadata(blender_object)
        if hmeta is None:
            return
        if gltf2_object.extensions is None:
            gltf2_object.extensions = {}
        gltf2_object.extensions[EXTENSION_NAME] = self.Extension(
            name=EXTENSION_NAME,
            extension=hmeta,
            required=False,
        )

    def gather_material_hook(self, gltf2_material, blender_material, export_settings):
        if gltf2_material is None or blender_material is None:
            return
        msm = getattr(blender_material, "snapmap", None)
        if msm is None:
            return
        mpreset = getattr(msm, "bcm_preset", "INHERIT")
        st = int(getattr(msm, "surface_type", 0))
        decl_path = getattr(msm, "decl_path", "")
        if mpreset == "INHERIT" and st == 0 and not decl_path:
            return
        spec = BCM_PRESET_SPECS.get(mpreset, BCM_PRESET_SPECS["SOLID"])
        payload = {
            "bcm_preset": mpreset,
            "bcm_mask": spec["mask"] if mpreset != "INHERIT" else -1,
            "bcm_mask_hex": spec["mask_hex"] if mpreset != "INHERIT" else "INHERIT",
            "surface_type": st,
            "decl_path": decl_path,
        }
        if gltf2_material.extensions is None:
            gltf2_material.extensions = {}
        gltf2_material.extensions[EXTENSION_NAME] = self.Extension(
            name=EXTENSION_NAME,
            extension=payload,
            required=False,
        )

    def gather_gltf_extensions_hook(self, gltf2_plan, export_settings):
        if gltf2_plan is None:
            return
        scene = getattr(bpy.context, "scene", None)
        use_active_col = bool(export_settings.get("gltf_use_active_collection", False)) if isinstance(export_settings, dict) else False
        root_col = getattr(bpy.context, "collection", None) if use_active_col else (scene.collection if scene is not None else None)
        meta = gather_collection_metadata(
            scene=scene,
            root_collection=root_col,
        )
        if gltf2_plan.extensions is None:
            gltf2_plan.extensions = {}
        gltf2_plan.extensions[EXTENSION_NAME] = self.Extension(
            name=EXTENSION_NAME,
            extension=meta,
            required=False,
        )


def read_glb_snapmap_metadata(glb_path: str):
    """Parse binary GLB v2 `JSON` chunk and return `SNAPMAP_studio_metadata` dict (or None)."""
    with open(glb_path, "rb") as fh:
        data = fh.read()
    if len(data) < 20:
        return None
    magic, version, total_len, chunk0_len, chunk0_type = struct.unpack_from("<5I", data, 0)
    if magic != GLB_MAGIC or version != 2 or chunk0_type != GLB_CHUNK_JSON:
        return None
    if 20 + chunk0_len > len(data) or total_len > len(data):
        return None
    json_bytes = data[20:20 + chunk0_len].rstrip(b" \t\r\n\x00")
    doc = json.loads(json_bytes.decode("utf-8"))
    exts = doc.get("extensions") or {}
    if EXTENSION_NAME in exts:
        return exts[EXTENSION_NAME]
    extras = doc.get("extras") or {}
    if EXTENSION_NAME in extras:
        return extras[EXTENSION_NAME]
    return None


def ensure_glb_snapmap_metadata(glb_path: str, metadata: dict) -> None:
    """Ensure `extensions.SNAPMAP_studio_metadata` (and `extensionsUsed`) exist in `glb_path`.

    When `io_snapmap_studio` is enabled in `preferences.addons`, `glTF2ExportUserExtension`
    already embeds `SNAPMAP_studio_metadata` during `bpy.ops.export_scene.gltf`. When a
    headless Python driver imports and calls `io_snapmap_studio.register()` directly via
    `sys.path` without adding an entry to `preferences.addons`, this function deterministically
    stamps the exact `SNAPMAP_studio_metadata` payload into the GLB JSON chunk while preserving
    all binary buffer chunks byte-for-byte.
    """
    with open(glb_path, "rb") as fh:
        data = fh.read()
    if len(data) < 20:
        raise ValueError(f"Invalid GLB header in {glb_path}")

    magic, version, _total_len, chunk0_len, chunk0_type = struct.unpack_from("<5I", data, 0)
    if magic != GLB_MAGIC or version != 2 or chunk0_type != GLB_CHUNK_JSON:
        raise ValueError(f"Unsupported GLB container in {glb_path}")

    tail_chunks = data[20 + chunk0_len:]
    json_raw = data[20:20 + chunk0_len].rstrip(b" \t\r\n\x00")
    doc = json.loads(json_raw.decode("utf-8"))

    ext_used = doc.setdefault("extensionsUsed", [])
    if EXTENSION_NAME not in ext_used:
        ext_used.append(EXTENSION_NAME)

    exts = doc.setdefault("extensions", {})
    exts[EXTENSION_NAME] = metadata

    extras = doc.get("extras")
    if not isinstance(extras, dict):
        extras = {}
    extras[EXTENSION_NAME] = metadata
    doc["extras"] = extras

    new_json_bytes = json.dumps(doc, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    pad = (4 - (len(new_json_bytes) % 4)) % 4
    if pad:
        new_json_bytes += b" " * pad

    new_total = 12 + 8 + len(new_json_bytes) + len(tail_chunks)
    header = struct.pack("<5I", GLB_MAGIC, 2, new_total, len(new_json_bytes), GLB_CHUNK_JSON)
    with open(glb_path, "wb") as fh:
        fh.write(header)
        fh.write(new_json_bytes)
        fh.write(tail_chunks)
