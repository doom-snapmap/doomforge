# 3D Viewport Sidebar (N > Snapmap+), Collection Properties Panel, Object Helper Panel,
# and Add > Snapmap+ Helper Menu for Blender 4.2-5.3+.

import bpy


class SNAPMAP_MT_add_helper_menu(bpy.types.Menu):
    bl_idname = "SNAPMAP_MT_add_helper_menu"
    bl_label = "Snapmap+ Helper"

    def draw(self, context):
        layout = self.layout
        for kind, label in (
            ("SOCKET", "Bone Socket (socket_muzzle)"),
            ("WOUND", "Living Gore Wound Sphere (wound_chest)"),
            ("HITBOX", "Damage Hitbox Capsule (hitbox_head)"),
            ("PORTAL", "Room 512x256 Doorway Portal (portal_east_0)"),
            ("TRAVERSAL", "AAS2 Demon Traversal Link (traversal_jump_0)"),
            ("ZONE", "Room Flight / Acoustic Zone (zone_flight_0)"),
        ):
            op = layout.operator("snapmap.add_helper", text=label)
            op.helper_type = kind


def _draw_add_menu(self, context):
    self.layout.menu(SNAPMAP_MT_add_helper_menu.bl_idname)


def _draw_file_export(self, context):
    self.layout.operator("snapmap.export_collection_glb", text="Doomforge & Snapmap+ (.glb)")


class SNAPMAP_PT_viewport_panel(bpy.types.Panel):
    bl_idname = "SNAPMAP_PT_viewport_panel"
    bl_label = "Doomforge & Snapmap+"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Snapmap+"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        scn_sm = scene.snapmap
        col = context.collection
        col_sm = col.snapmap if col is not None else None

        box = layout.box()
        box.label(text="Project & Live-Link")
        box.prop(scn_sm, "mod_dir")
        box.prop(scn_sm, "doomforge_exe")
        box.prop(scn_sm, "sync_as_proposal")
        box.prop(scn_sm, "push_to_running_doom")

        if col_sm is not None:
            cbox = layout.box()
            cbox.label(text=f"Collection: {col.name}")
            cbox.prop(col_sm, "asset_role")
            cbox.prop(col_sm, "asset_slug")
            cbox.prop(col_sm, "source_units")
            cbox.prop(col_sm, "bcm_preset")
            cbox.prop(col_sm, "surface_type")

        row = layout.row(align=True)
        row.scale_y = 1.35
        row.operator("snapmap.live_sync", text="Send to Doomforge")

        pbox = layout.box()
        pbox.label(text=f"Preflight: {scn_sm.last_preflight_summary}")
        pbox.operator("snapmap.preflight_audit", text="Run Preflight Audit")
        col_fixes = pbox.column(align=True)
        col_fixes.operator("snapmap.fix_skin_4w")
        col_fixes.operator("snapmap.fix_rig_248")
        col_fixes.operator("snapmap.fix_scale_units")
        col_fixes.operator("snapmap.fix_surf_64k")
        col_fixes.operator("snapmap.fix_anim_5x")
        col_fixes.operator("snapmap.fix_portal_512")

        layout.label(text=f"Sync: {scn_sm.last_sync_status}")


class SNAPMAP_PT_collection_panel(bpy.types.Panel):
    bl_idname = "SNAPMAP_PT_collection_panel"
    bl_label = "Doomforge & Snapmap+ Collection"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "collection"

    @classmethod
    def poll(cls, context):
        return getattr(context, "collection", None) is not None

    def draw(self, context):
        layout = self.layout
        col_sm = context.collection.snapmap
        layout.use_property_split = True
        layout.prop(col_sm, "asset_role")
        layout.prop(col_sm, "asset_slug")
        layout.prop(col_sm, "source_units")
        layout.prop(col_sm, "bcm_preset")
        layout.prop(col_sm, "surface_type")


class SNAPMAP_PT_object_helper_panel(bpy.types.Panel):
    bl_idname = "SNAPMAP_PT_object_helper_panel"
    bl_label = "Doomforge & Snapmap+ Helper"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "object"

    @classmethod
    def poll(cls, context):
        return getattr(context, "object", None) is not None

    def draw(self, context):
        layout = self.layout
        obj = context.object
        sm = obj.snapmap
        layout.use_property_split = True
        layout.prop(sm, "helper_kind")

        hk = sm.helper_kind
        if hk == "SOCKET" or obj.name.lower().startswith("socket_"):
            layout.prop(sm, "tag_name")
            layout.prop(sm, "preview_fx")
        elif hk == "WOUND" or obj.name.lower().startswith("wound_"):
            layout.prop(sm, "wound_kind")
            layout.prop(sm, "parts")
            layout.prop(sm, "shows_kit")
            layout.prop(sm, "blood_joint")
            layout.prop(sm, "opens_damage")
            layout.prop(sm, "throws_dmodel")
            layout.prop(sm, "while_alive")
        elif hk == "HITBOX" or obj.name.lower().startswith("hitbox_"):
            layout.prop(sm, "end_bone")
            layout.prop(sm, "radius")
            layout.prop(sm, "damage_multiplier")
            layout.prop(sm, "is_aim_target")
        elif hk == "PORTAL" or obj.name.lower().startswith("portal_"):
            layout.prop(sm, "facing")
            layout.prop(sm, "frame_width")
            layout.prop(sm, "aperture_width")
            layout.prop(sm, "height")
            layout.prop(sm, "cut_wall_geometry")
        elif hk == "TRAVERSAL" or obj.name.lower().startswith("traversal_"):
            layout.prop(sm, "traversal_kind")
            layout.prop(sm, "end_offset")
            layout.prop(sm, "monster_classes")
        elif hk == "ZONE" or obj.name.lower().startswith("zone_"):
            layout.prop(sm, "zone_kind")
            layout.prop(sm, "reverb_bus")
            layout.prop(sm, "gun_env")
            layout.prop(sm, "env_decl")


UI_CLASSES = (
    SNAPMAP_MT_add_helper_menu,
    SNAPMAP_PT_viewport_panel,
    SNAPMAP_PT_collection_panel,
    SNAPMAP_PT_object_helper_panel,
)


def register_ui():
    for cls in UI_CLASSES:
        bpy.utils.register_class(cls)
    if hasattr(bpy.types, "VIEW3D_MT_add"):
        bpy.types.VIEW3D_MT_add.append(_draw_add_menu)
    if hasattr(bpy.types, "TOPBAR_MT_file_export"):
        bpy.types.TOPBAR_MT_file_export.append(_draw_file_export)


def unregister_ui():
    if hasattr(bpy.types, "TOPBAR_MT_file_export"):
        try:
            bpy.types.TOPBAR_MT_file_export.remove(_draw_file_export)
        except ValueError:
            pass
    if hasattr(bpy.types, "VIEW3D_MT_add"):
        try:
            bpy.types.VIEW3D_MT_add.remove(_draw_add_menu)
        except ValueError:
            pass
    for cls in reversed(UI_CLASSES):
        bpy.utils.unregister_class(cls)
