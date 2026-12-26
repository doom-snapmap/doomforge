# Pure-Python Blender 4.2-5.3+ compatibility helpers, DOOM 2016 constants,
# slotted Action f-curve traversal, and typed helper classification.

DOOM_UNITS_PER_METER = 52.493438
MD6_MAX_PLAYBACK_JOINTS = 248
MD6_MAX_TOTAL_JOINTS = 255
MD6_MAX_WEIGHTS_PER_VERT = 4
BMODEL_MAX_SURFACE_VERTS = 65535
BCM8_COORD_MIN = -32768.0
BCM8_COORD_MAX = 32767.0
PORTAL_FRAME_WIDTH = 512.0
PORTAL_APERTURE_WIDTH = 384.0
PORTAL_FRAME_HEIGHT = 256.0

BCM_PRESET_SPECS = {
    "SOLID": {
        "label": "Solid (0x01)",
        "description": "Blocks bullets, projectiles, players, and AI (0x01 CONTENTS_SOLID)",
        "mask": 0x01,
        "mask_hex": "0x01",
        "emit_render": True,
        "floor_slot": False,
    },
    "SHOOT_THROUGH": {
        "label": "Shoot-Through Actor Clip (0x18)",
        "description": "Blocks players and AI while bullets and projectiles pass (0x18 PLAYERCLIP | MONSTERCLIP)",
        "mask": 0x18,
        "mask_hex": "0x18",
        "emit_render": True,
        "floor_slot": False,
    },
    "MONSTER_CLIP": {
        "label": "Monster Clip (0x10)",
        "description": "Blocks AI navigation and movement only (0x10 CONTENTS_MONSTERCLIP)",
        "mask": 0x10,
        "mask_hex": "0x10",
        "emit_render": True,
        "floor_slot": False,
    },
    "FLOOR_SUPPORT": {
        "label": "Floor Support (0x01 + Editor Floor)",
        "description": "Solid collision also included in SnapMap editor placement floor BCM",
        "mask": 0x01,
        "mask_hex": "0x01",
        "emit_render": True,
        "floor_slot": True,
    },
    "VISUAL_ONLY": {
        "label": "Visual Only (0x00)",
        "description": "Emitted into render .bmodel only with zero collision triangles",
        "mask": 0x00,
        "mask_hex": "0x00",
        "emit_render": True,
        "floor_slot": False,
    },
    "CLIP_ONLY": {
        "label": "Clip Only (Invisible 0x01)",
        "description": "Excluded from render .bmodel and compiled strictly into world.bcm collision",
        "mask": 0x01,
        "mask_hex": "0x01",
        "emit_render": False,
        "floor_slot": False,
    },
}

BCM_PRESET_ENUM_ITEMS = [
    (k, v["label"], v["description"])
    for k, v in BCM_PRESET_SPECS.items()
]

BCM_MATERIAL_ENUM_ITEMS = [
    ("INHERIT", "Inherit Collection Preset", "Inherit BCM8 collision preset from owning collection"),
] + BCM_PRESET_ENUM_ITEMS

ASSET_ROLE_ITEMS = [
    ("ACTOR_MD6", "Enemy / Actor MD6", "Skinned DOOM 2016 demon or animated MD6 actor"),
    ("WEAPON_1P3P", "Weapon 1P / 3P", "First-person and third-person custom weapon rig"),
    ("STATIC_PROP", "Static Prop (.bmodel)", "Static SnapMap Toybox prop or architectural kit piece"),
    ("BREAKABLE_PROP", "Breakable Prop (.dmodel)", "Multi-piece discrete breakable prop"),
    ("PLAYER_SKIN", "Player 3P Skin (91 Joints)", "Multiplayer and co-op 91-joint player skin"),
    ("ROOM_MODULE", "SnapMap Room Module", "Custom SnapMap Blueprint chamber with BCM8, AAS2, and SBSP"),
]


def is_slotted_action_5x(action) -> bool:
    """Return True when `action` exposes Blender 5.0-5.3+ layered/slotted Action storage."""
    return bool(action is not None and hasattr(action, "layers") and hasattr(action, "slots"))


def iter_action_fcurves(action):
    """Yield every unique FCurve from `action` across Blender 4.2-4.4 and Blender 5.0-5.3+.

    Blender 4.x stores FCurves directly on `action.fcurves`.
    Blender 5.0-5.3+ stores FCurves inside `action.layers -> strip.channelbag(slot).fcurves`
    (and `strip.channelbags` on keyframe strips).
    """
    if action is None:
        return

    seen_ids = set()

    def _fcurve_key(fc):
        if hasattr(fc, "as_pointer"):
            try:
                return ("ptr", int(fc.as_pointer()))
            except Exception:
                pass
        return ("py", id(fc))

    if hasattr(action, "layers") and hasattr(action, "slots"):
        slots = list(getattr(action, "slots", ()))
        for layer in getattr(action, "layers", ()):
            for strip in getattr(layer, "strips", ()):
                # 1. Resolve per-slot channelbag via official Blender 5.x strip.channelbag(slot)
                if hasattr(strip, "channelbag"):
                    for slot in slots:
                        try:
                            cbag = strip.channelbag(slot)
                        except Exception:
                            cbag = None
                        if cbag is not None:
                            for fc in getattr(cbag, "fcurves", ()):
                                fkey = _fcurve_key(fc)
                                if fkey not in seen_ids:
                                    seen_ids.add(fkey)
                                    yield fc
                # 2. Also scan strip.channelbags directly in case a channelbag exists before slot binding
                if hasattr(strip, "channelbags"):
                    for cbag in getattr(strip, "channelbags", ()):
                        for fc in getattr(cbag, "fcurves", ()):
                            fkey = _fcurve_key(fc)
                            if fkey not in seen_ids:
                                seen_ids.add(fkey)
                                yield fc

    # Fallback for Blender 4.2-4.4 (or transitional builds still exposing action.fcurves)
    if not seen_ids and hasattr(action, "fcurves"):
        try:
            legacy_fcurves = getattr(action, "fcurves", ())
            for fc in legacy_fcurves:
                fkey = _fcurve_key(fc)
                if fkey not in seen_ids:
                    seen_ids.add(fkey)
                    yield fc
        except Exception:
            pass


def action_frame_stats(action):
    """Compute (min_frame, max_frame, fcurve_count, keyframe_count, has_negative_frame) for `action`."""
    fcurves = list(iter_action_fcurves(action))
    fcurve_count = len(fcurves)
    keyframe_count = 0
    min_frame = None
    max_frame = None
    has_negative = False

    for fc in fcurves:
        kps = getattr(fc, "keyframe_points", ())
        for kp in kps:
            frame_x = float(kp.co[0])
            keyframe_count += 1
            if frame_x < -1e-5:
                has_negative = True
            if min_frame is None or frame_x < min_frame:
                min_frame = frame_x
            if max_frame is None or frame_x > max_frame:
                max_frame = frame_x

        if len(kps) == 0 and hasattr(fc, "range"):
            try:
                r0, r1 = fc.range()
                r0 = float(r0)
                r1 = float(r1)
                if r1 >= r0:
                    if min_frame is None or r0 < min_frame:
                        min_frame = r0
                    if max_frame is None or r1 > max_frame:
                        max_frame = r1
            except Exception:
                pass

    if min_frame is None or max_frame is None:
        fr = getattr(action, "frame_range", (0.0, 0.0))
        min_frame = float(fr[0])
        max_frame = float(fr[1])
        if min_frame < -1e-5:
            has_negative = True

    return {
        "min_frame": min_frame,
        "max_frame": max_frame,
        "fcurve_count": fcurve_count,
        "keyframe_count": keyframe_count,
        "has_negative_frame": has_negative,
        "slotted_5x": is_slotted_action_5x(action),
    }


def strip_blender_numeric_suffix(name: str) -> str:
    """Strip trailing Blender duplicate suffix like `.001` when parsing helper conventions."""
    if "." in name:
        head, tail = name.rsplit(".", 1)
        if len(tail) == 3 and tail.isdigit():
            return head
    return name


def classify_helper_object(obj):
    """Classify a typed helper Empty or Volume object by custom property or naming convention.

    Supported helper families:
      - socket_<name>
      - wound_<name>
      - hitbox_<group>
      - portal_<dir>_<n>
      - traversal_<kind>_<n>
      - zone_<kind>_<n>
    Returns a dict `{"kind": ..., ...}` or None if `obj` is not a Snapmap+ helper.
    """
    if obj is None:
        return None

    sm = getattr(obj, "snapmap", None)
    explicit = getattr(sm, "helper_kind", "AUTO") if sm is not None else "AUTO"
    if explicit == "NONE":
        return None

    clean_name = strip_blender_numeric_suffix(obj.name)
    low = clean_name.lower()

    if explicit == "SOCKET" or (explicit == "AUTO" and low.startswith("socket_")):
        suffix = clean_name[7:] if low.startswith("socket_") else clean_name
        tag_name = (getattr(sm, "tag_name", "") or "").strip() if sm else ""
        if not tag_name:
            tag_name = suffix or "muzzle"
        return {"kind": "SOCKET", "tag_name": tag_name}

    if explicit == "WOUND" or (explicit == "AUTO" and low.startswith("wound_")):
        suffix = clean_name[6:] if low.startswith("wound_") else clean_name
        return {"kind": "WOUND", "wound_name": suffix or "body"}

    if explicit == "HITBOX" or (explicit == "AUTO" and low.startswith("hitbox_")):
        suffix = clean_name[7:] if low.startswith("hitbox_") else clean_name
        return {"kind": "HITBOX", "group": suffix or "torso"}

    if explicit == "PORTAL" or (explicit == "AUTO" and low.startswith("portal_")):
        rest = low[7:] if low.startswith("portal_") else ""
        parts = [p for p in rest.split("_") if p]
        inferred_dir = parts[0] if parts and parts[0] in ("north", "south", "east", "west") else ""
        prop_dir = getattr(sm, "facing", "east") if sm else "east"
        facing = inferred_dir or prop_dir or "east"
        return {"kind": "PORTAL", "facing": facing}

    if explicit == "TRAVERSAL" or (explicit == "AUTO" and low.startswith("traversal_")):
        rest = low[10:] if low.startswith("traversal_") else ""
        parts = [p for p in rest.split("_") if p]
        inferred_kind = parts[0] if parts and parts[0] in ("climb", "jump", "drop", "flight") else ""
        prop_kind = getattr(sm, "traversal_kind", "jump") if sm else "jump"
        tkind = inferred_kind or prop_kind or "jump"
        return {"kind": "TRAVERSAL", "traversal_kind": tkind}

    if explicit == "ZONE" or (explicit == "AUTO" and low.startswith("zone_")):
        rest = low[5:] if low.startswith("zone_") else ""
        inferred_zone = ""
        for cand, mapped in (
            ("flight", "flight_volume"),
            ("acoustic", "acoustic_room"),
            ("sound", "acoustic_room"),
            ("env", "environment_area"),
            ("fog", "environment_area"),
        ):
            if rest.startswith(cand):
                inferred_zone = mapped
                break
        prop_zone = getattr(sm, "zone_kind", "flight_volume") if sm else "flight_volume"
        zkind = inferred_zone or prop_zone or "flight_volume"
        return {"kind": "ZONE", "zone_kind": zkind}

    return None
