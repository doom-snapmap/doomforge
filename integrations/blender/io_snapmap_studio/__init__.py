# Doomforge & Snapmap+ Bridge for DOOM 2016 (Pure-Python Blender 4.2-5.3+ Extension)
# Zero compiled .pyd/.dll binaries; compatible across CPython 3.11 (Blender 4.x)
# and CPython 3.13 (Blender 5.3+) slotted Action architectures.

bl_info = {
    "name": "Doomforge & Snapmap+ Bridge for DOOM 2016",
    "author": "Doomforge Contributors",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Snapmap+",
    "description": "1-click live sync, MD6 rig and scale validator, and room, socket, and wound helpers",
    "category": "Import-Export",
}

from .compat import (
    BCM_PRESET_SPECS,
    DOOM_UNITS_PER_METER,
    action_frame_stats,
    classify_helper_object,
    is_slotted_action_5x,
    iter_action_fcurves,
)
from .gltf_ext import (
    EXTENSION_NAME,
    ensure_glb_snapmap_metadata,
    gather_collection_metadata,
    glTF2ExportUserExtension,
    read_glb_snapmap_metadata,
)
from .live_sync import (
    canonicalize_mod_dir,
    compute_coedit_pipe_name,
    export_collection_glb,
    live_sync_to_doomforge,
    pipe_send_request,
)
from .operators import register_operators, unregister_operators
from .preflight import PreflightIssue, PreflightReport, run_preflight_audit
from .properties import IO_FH_snapmap_studio, register_properties, unregister_properties
from .ui import register_ui, unregister_ui

_REGISTERED = False


def register():
    global _REGISTERED
    if _REGISTERED:
        return
    register_properties()
    register_operators()
    register_ui()
    _REGISTERED = True


def unregister():
    global _REGISTERED
    if not _REGISTERED:
        return
    unregister_ui()
    unregister_operators()
    unregister_properties()
    _REGISTERED = False


__all__ = [
    "BCM_PRESET_SPECS",
    "DOOM_UNITS_PER_METER",
    "EXTENSION_NAME",
    "IO_FH_snapmap_studio",
    "PreflightIssue",
    "PreflightReport",
    "action_frame_stats",
    "bl_info",
    "canonicalize_mod_dir",
    "classify_helper_object",
    "compute_coedit_pipe_name",
    "ensure_glb_snapmap_metadata",
    "export_collection_glb",
    "gather_collection_metadata",
    "glTF2ExportUserExtension",
    "is_slotted_action_5x",
    "iter_action_fcurves",
    "live_sync_to_doomforge",
    "pipe_send_request",
    "read_glb_snapmap_metadata",
    "register",
    "run_preflight_audit",
    "unregister",
]
