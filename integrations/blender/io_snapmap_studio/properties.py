# Typed Blender Scene, Collection, Material, Object, and Bone PropertyGroups
# plus IO_FH_snapmap_studio Collection Exporter FileHandler registration.

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)

from .compat import (
    ASSET_ROLE_ITEMS,
    BCM_MATERIAL_ENUM_ITEMS,
    BCM_PRESET_ENUM_ITEMS,
    PORTAL_APERTURE_WIDTH,
    PORTAL_FRAME_HEIGHT,
    PORTAL_FRAME_WIDTH,
)


class SNAPMAP_PG_scene_settings(bpy.types.PropertyGroup):
    mod_dir: StringProperty(
        name="Mod Folder",
        description="Active Rule-46 Doomforge / Snapmap+ mod folder on disk",
        default="",
        subtype="DIR_PATH",
    )
    doomforge_exe: StringProperty(
        name="Doomforge Executable",
        description="Optional path to doomforge.exe used for headless cook fallback when IDE is closed",
        default="",
        subtype="FILE_PATH",
    )
    push_to_running_doom: BoolProperty(
        name="Push to Running DOOM",
        description="Request live reload in running DOOM 2016 after cooking",
        default=False,
    )
    sync_as_proposal: BoolProperty(
        name="Stage as Split-Viewport Proposal",
        description="Stage recipe updates via Split-Viewport Before/After Proposal Review instead of direct write",
        default=False,
    )
    last_sync_status: StringProperty(
        name="Last Sync Status",
        default="Idle",
    )
    last_sync_transport: StringProperty(
        name="Last Sync Transport",
        default="",
    )
    last_sync_ms: FloatProperty(
        name="Last Sync Latency (ms)",
        default=0.0,
        min=0.0,
    )
    last_preflight_summary: StringProperty(
        name="Last Preflight Summary",
        default="Not audited",
    )


class SNAPMAP_PG_collection_settings(bpy.types.PropertyGroup):
    asset_role: EnumProperty(
        name="Asset Role",
        description="Target DOOM 2016 asset compiler pipeline for this collection",
        items=ASSET_ROLE_ITEMS,
        default="ACTOR_MD6",
    )
    asset_slug: StringProperty(
        name="Asset Slug",
        description="Mod-relative logical asset slug (for example weapons/plasma_axe or foundry_hall)",
        default="",
    )
    source_units: EnumProperty(
        name="Source Units",
        description="Authoring coordinate units for DOOM 2016 scale conversion (1 m = 52.493438 DOOM units)",
        items=[
            ("METERS", "Meters (52.4934x -> DOOM)", "Standard metric Blender authoring scaled by 52.493438"),
            ("DOOM_UNITS", "DOOM Units (1:1)", "Direct 1:1 DOOM 2016 / TrenchBroom integer grid units"),
        ],
        default="METERS",
    )
    bcm_preset: EnumProperty(
        name="Collision Preset (BCM8)",
        description="DOOM 2016 BCM8 collision content mask and render visibility rule for this collection",
        items=BCM_PRESET_ENUM_ITEMS,
        default="SOLID",
    )
    surface_type: IntProperty(
        name="Surface Type (0..41)",
        description="DOOM 2016 footstep and bullet-impact physical surface index (0 = Concrete/Default, 2 = Metal, 3 = Grate)",
        default=0,
        min=0,
        max=41,
    )


class SNAPMAP_PG_material_settings(bpy.types.PropertyGroup):
    bcm_preset: EnumProperty(
        name="Collision Preset (BCM8)",
        description="Material-level override for BCM8 collision mask (or INHERIT from collection)",
        items=BCM_MATERIAL_ENUM_ITEMS,
        default="INHERIT",
    )
    surface_type: IntProperty(
        name="Surface Type (0..41)",
        description="DOOM 2016 physical impact and footstep surface index",
        default=0,
        min=0,
        max=41,
    )
    decl_path: StringProperty(
        name="DOOM Material Decl",
        description="Optional explicit DOOM 2016 logical material decl path",
        default="",
    )


class SNAPMAP_PG_object_settings(bpy.types.PropertyGroup):
    helper_kind: EnumProperty(
        name="Helper Type",
        description="Explicit Snapmap+ spatial helper role (AUTO infers from object prefix)",
        items=[
            ("AUTO", "Auto (By Prefix)", "Infer helper role from socket_, wound_, hitbox_, portal_, traversal_, or zone_ prefix"),
            ("NONE", "None (Regular Object)", "Treat as standard mesh, armature, or scene object"),
            ("SOCKET", "Bone Socket / Tag (socket_*)", "Bone-parented attachment / FX / muzzle tag"),
            ("WOUND", "Living Gore Wound Sphere (wound_*)", "Bone-parented living wound cut sphere"),
            ("HITBOX", "Damage Hitbox Group (hitbox_*)", "Bone capsule hitbox / jointGroup multiplier"),
            ("PORTAL", "Room Doorway Portal (portal_*)", "SnapMap 512x256 cardinal room boundary portal"),
            ("TRAVERSAL", "AI Traversal Arc (traversal_*)", "AAS2 off-mesh demon climb / jump / drop link"),
            ("ZONE", "Room Volume Zone (zone_*)", "Flight volume (0x4000), SBSP acoustic zone, or fog volume"),
        ],
        default="AUTO",
    )

    # Socket properties (socket_<name>)
    tag_name: StringProperty(
        name="Tag Name",
        description="Exported MD6 attachment tag name (defaults to name stripped of socket_)",
        default="",
    )
    preview_fx: StringProperty(
        name="Preview FX Decl",
        description="Optional FX decl previewed on this socket in Doomforge",
        default="",
    )

    # Living wound properties (wound_<name>)
    wound_kind: EnumProperty(
        name="Wound Class",
        items=[
            ("small", "Small Surface Wound", "Localized flesh/armor wound"),
            ("big", "Heavy Gore Wound", "Large torso or heavy weapon wound"),
            ("headshot", "Headshot Wound", "Critical headshot gore wound"),
            ("limb", "Limb Sever / Dismember", "Limb dismemberment gore wound"),
        ],
        default="big",
    )
    parts: StringProperty(
        name="Body Part",
        description="Target body part group (for example chest, head, left_arm)",
        default="chest",
    )
    shows_kit: StringProperty(
        name="Revealed Gore Kit",
        description="Submesh kit revealed when this wound opens",
        default="",
    )
    blood_joint: StringProperty(
        name="Blood FX Joint",
        description="Joint driving blood spray FX (defaults to parent bone)",
        default="",
    )
    opens_damage: IntProperty(
        name="Open Damage Threshold",
        description="Cumulative localized damage required to open wound",
        default=200,
        min=1,
    )
    throws_dmodel: StringProperty(
        name="Ejected Gib (.dmodel)",
        description="Optional discrete breakable gib model thrown when wound opens",
        default="",
    )
    while_alive: BoolProperty(
        name="Open While Alive",
        description="Allow living-wound projection while demon is still alive",
        default=True,
    )

    # Hitbox properties (hitbox_<group>)
    end_bone: StringProperty(
        name="End Bone",
        description="Distal bone completing capsule segment from parent_bone",
        default="",
    )
    radius: FloatProperty(
        name="Capsule Radius",
        default=12.0,
        min=0.01,
    )
    damage_multiplier: FloatProperty(
        name="Damage Multiplier",
        default=1.0,
        min=0.0,
    )
    is_aim_target: BoolProperty(
        name="Aim Assist Target",
        default=False,
    )

    # Portal properties (portal_<dir>_<n>)
    facing: EnumProperty(
        name="Outward Wall Facing",
        items=[
            ("east", "East (+X)", "Outward normal +X"),
            ("north", "North (+Y)", "Outward normal +Y"),
            ("west", "West (-X)", "Outward normal -X"),
            ("south", "South (-Y)", "Outward normal -Y"),
        ],
        default="east",
    )
    aperture_width: FloatProperty(
        name="Clear Aperture Width",
        default=PORTAL_APERTURE_WIDTH,
        min=64.0,
    )
    frame_width: FloatProperty(
        name="Portal Frame Width",
        default=PORTAL_FRAME_WIDTH,
        min=64.0,
    )
    height: FloatProperty(
        name="Portal Height",
        default=PORTAL_FRAME_HEIGHT,
        min=64.0,
    )
    cut_wall_geometry: BoolProperty(
        name="Auto-Cut Intersecting Wall",
        default=True,
    )

    # Traversal properties (traversal_<kind>_<n>)
    traversal_kind: EnumProperty(
        name="Traversal Type",
        items=[
            ("jump", "Gap / Elevation Jump", "AAS2 jump traversal arc"),
            ("climb", "Ledge Climb", "AAS2 vertical ledge climb"),
            ("drop", "Ledge Drop", "AAS2 directed drop-off"),
            ("flight", "Flight Corridor", "3D flying demon corridor"),
        ],
        default="jump",
    )
    end_offset: FloatVectorProperty(
        name="Landing Offset",
        description="Relative landing pad offset from helper origin",
        size=3,
        default=(0.0, 128.0, 64.0),
    )
    monster_classes: StringProperty(
        name="Allowed Monster Sizes",
        description="Comma-separated AAS hull widths allowed on this link (48,96,128)",
        default="48,96,128",
    )

    # Zone properties (zone_<kind>_<n>)
    zone_kind: EnumProperty(
        name="Zone Kind",
        items=[
            ("flight_volume", "Flight Volume (0x4000)", "Compiled into volume_flight_N.bcm"),
            ("acoustic_room", "Acoustic Room (.sbsp)", "Compiled into SND v11 .sbsp zone"),
            ("environment_area", "Environment / Fog Area", "Atmosphere and volumetric fog zone"),
        ],
        default="flight_volume",
    )
    reverb_bus: StringProperty(
        name="Reverb Preset",
        default="medium_metal",
    )
    gun_env: StringProperty(
        name="Weapon Tail Environment",
        default="indoor_medium",
    )
    env_decl: StringProperty(
        name="Environment Decl",
        default="",
    )


class IO_FH_snapmap_studio(bpy.types.FileHandler):
    bl_idname = "IO_FH_snapmap_studio"
    bl_label = "Doomforge & Snapmap+ (.glb)"
    bl_export_operator = "snapmap.export_collection_glb"
    bl_file_extensions = ".glb"


PROPERTY_CLASSES = (
    SNAPMAP_PG_scene_settings,
    SNAPMAP_PG_collection_settings,
    SNAPMAP_PG_material_settings,
    SNAPMAP_PG_object_settings,
    IO_FH_snapmap_studio,
)


def register_properties():
    for cls in PROPERTY_CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.Scene.snapmap = PointerProperty(type=SNAPMAP_PG_scene_settings)
    bpy.types.Collection.snapmap = PointerProperty(type=SNAPMAP_PG_collection_settings)
    bpy.types.Material.snapmap = PointerProperty(type=SNAPMAP_PG_material_settings)
    bpy.types.Object.snapmap = PointerProperty(type=SNAPMAP_PG_object_settings)
    bpy.types.Bone.snapmap_fold_on_cook = BoolProperty(
        name="Fold Into Parent on MD6 Cook",
        description="Collapse leaf, twist, or helper bone weights into its parent bone to stay within DOOM 2016 248/255-joint MD6 budget",
        default=False,
    )


def unregister_properties():
    if hasattr(bpy.types.Bone, "snapmap_fold_on_cook"):
        del bpy.types.Bone.snapmap_fold_on_cook
    if hasattr(bpy.types.Object, "snapmap"):
        del bpy.types.Object.snapmap
    if hasattr(bpy.types.Material, "snapmap"):
        del bpy.types.Material.snapmap
    if hasattr(bpy.types.Collection, "snapmap"):
        del bpy.types.Collection.snapmap
    if hasattr(bpy.types.Scene, "snapmap"):
        del bpy.types.Scene.snapmap

    for cls in reversed(PROPERTY_CLASSES):
        bpy.utils.unregister_class(cls)
