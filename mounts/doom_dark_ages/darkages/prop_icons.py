"""Toybox icon studio planner, capture driver, and exporter for Dark Ages prop packs.

Reuses the black/white studio matte solver, framing loop, acceptance review, and live
daemon plumbing from `tools.mods.campaign_tile_icons` and
`tools.mods.campaign_tile_icons_capture`, adapted for format-2 prop packs whose models
range from small figurines to vista monuments in individually resized studios.

Offline commands (safe without live DOOM):
    python -m doomforge.darkages.prop_icons plan    --manifest ... --mod-dir ... --run-dir ...
    python -m doomforge.darkages.prop_icons matte   --run-dir ... [batch]
    python -m doomforge.darkages.prop_icons review  --run-dir ... [runs...]
    python -m doomforge.darkages.prop_icons boxes   --run-dir ... <slug,...>
    python -m doomforge.darkages.prop_icons retry   --manifest ... --mod-dir ... --run-dir ... [--into DIR]
    python -m doomforge.darkages.prop_icons export  --manifest ... --run-dir ... [--retry DIR ...]
    python -m doomforge.darkages.prop_icons apply   --manifest ... --mod-dir ... [--icons-dir DIR]

Live editor commands (require exclusive live DOOM surface through the daemon):
    carrier | profile set|restore | calibrate | plates black|white |
    load <batch> black|white | shoot <batch> black|white|both | shoot-all | tile <slug> | verify | restore
"""

from __future__ import annotations

import argparse
import copy
from dataclasses import asdict, replace
import hashlib
import json
import math
import mmap
from pathlib import Path
import re
import struct
import sys

from PIL import Image

from mounts.doom_dark_ages.darkages import props as prop_mod
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.model import md6_codec
from mounts.sdk.doom2016.rawmap.document import SnapMapDocument
from mounts.sdk.doom2016.rawmap.values import Mat2D
from tools.mods import campaign_tile_icons as t
from tools.mods import campaign_tile_icons_capture as cap
from tools.mods import studio_geometry as sg

# Verified interior of stock ind_totally_blank_room_4x (Modern Grid Room, 5120 x 5120 x 3392):
# walls x in [-2560, 2560] (centered at X=0), y in [-1280, 3840] (centered at Y=1280),
# visible shell ceiling z = 3344. SnapMap+ `sh_gridsize` resizes this room around the same
# Modern center (X=0, Y=1280, floor Z=0) up to 32768 x 32768 x 30720 (single-room safe cap).
STOCK_GRID_SIZE = (5120, 5120, 3392)
MAX_GRID_SIZE = (32768, 32768, 30720)
MODERN_Y_CENTER = 1280.0
PROP_ROOM = (-2400.0, 2400.0, -1160.0, 3720.0)
PROP_SHELL = (-2520.0, 2520.0, -1240.0, 3800.0)
PROP_CEILING = 3150.0
PROP_SHELL_CEILING = 3320.0
# Covers player start in both test_baseline_small_13k (-1397, 1409) and blank-4x saves (-768, 1280).
PROP_RESERVED = [(-1480.0, -700.0, 1200.0, 1500.0)]
# Near-square centred crop (998 x 778 on 1920x1080): cuts required backdrop width by ~28%
# compared to 16:9 while keeping full vertical resolution and generous horizontal breathing room.
PROP_CROP = (0.24, 0.14, 0.76, 0.86)
MEDIUM_GRID_SIZE = (16384, 16384, 12288)
LARGE_SIDE = 950.0
FX_ENTITY_CLASS = "idVolume_ToggleableDamageOverTime"
PROP_ROOM_BOX_LIMIT = 10000.0
DEFAULT_FREEZE_MS = 1000


def modern_grid_bounds(
    rx: int, ry: int, rz: int,
) -> tuple[tuple[float, float, float, float], tuple[float, float, float, float], float, float]:
    """Return `(room, shell, ceiling, shell_ceiling)` in module-local coordinates for a Modern Grid Room."""
    hx = float(rx) * 0.5
    hy = float(ry) * 0.5
    shell = (-hx + 40.0, hx - 40.0, MODERN_Y_CENTER - hy + 40.0, MODERN_Y_CENTER + hy - 40.0)
    room = (-hx + 160.0, hx - 160.0, MODERN_Y_CENTER - hy + 160.0, MODERN_Y_CENTER + hy - 160.0)
    shell_ceiling = float(rz) - 72.0
    ceiling = float(rz) - 240.0
    return room, shell, ceiling, shell_ceiling


def _round_grid_dim(needed: float, minimum: int, maximum: int, step: int = 512) -> int:
    if needed <= minimum:
        return minimum
    rounded = int(math.ceil(needed / step)) * step
    return max(minimum, min(rounded, maximum))


def _grid_start_zone(grid_size):
    room, _, _, _ = modern_grid_bounds(*grid_size)
    x, y = room[0] + 96.0, room[2] + 96.0
    return (x - 128.0, x + 128.0, y - 128.0, y + 128.0)


def grid_needs_unlocked_bounds(instance, grid_size):
    """Fit the Modern module's world box to the per-map bounds used by sh_gridsize."""
    rx, ry, rz = grid_size
    rotation = instance["orientation"]
    # Native SnapMap module transforms, including the four reflected orientations.
    c = MODERN_Y_CENTER
    dx, dy = ((0, c), (-c, 0), (0, -c), (c, 0), (0, c), (c, 0), (0, -c), (-c, 0))[rotation]
    if rotation % 2:
        rx, ry = ry, rx
    ox, oy, oz = (instance["origin"][axis] for axis in "xyz")
    reach = max(abs(ox + dx) + rx / 2, abs(oy + dy) + ry / 2, abs(oz), abs(oz + rz))
    if reach > 32671:
        raise ValueError(f"Grid Room {tuple(grid_size)} reaches {reach:g} world units, beyond the map limit of 32671")
    return reach > 16000


_SIZE_RE = re.compile(
    r"size\s*=\s*\{\s*x\s*=\s*([0-9eE.+\-]+);\s*y\s*=\s*([0-9eE.+\-]+);\s*z\s*=\s*([0-9eE.+\-]+);",
    re.S,
)
_KEEP_BASE_CLASSES = frozenset({"idSnapMapCapEntity", "idSnapMapGameEntity_ComboStart"})


# ---------------------------------------------------------------------- prop bounds & tile specs

def _bmodel_bounds(path: Path) -> tuple[tuple[float, float, float], tuple[float, float, float]] | None:
    bounds = bmodel.draw_bounds(path.read_bytes())
    if bounds is None:
        return None
    lo, hi = bounds
    size = tuple(max(round(hi[i] - lo[i], 2), 8.0) for i in range(3))
    offset = (round((lo[0] + hi[0]) * 0.5, 2), round((lo[1] + hi[1]) * 0.5, 2), round(lo[2], 2))
    return size, offset


def _template_size(path: Path) -> tuple[float, float, float] | None:
    m = _SIZE_RE.search(path.read_text(encoding="utf-8"))
    if not m:
        return None
    return tuple(max(float(v), 8.0) for v in m.groups())


def _bmd6_low_z(path: Path) -> float | None:
    try:
        parsed = md6_codec.parse_mesh(path.read_bytes())
        if len(parsed.bounds_a) == 24:
            lo_z = struct.unpack(">6f", parsed.bounds_a)[2]
            return float(lo_z)
    except Exception:
        return None
    return None


def prop_salt(spec: prop_mod.PropPackSpec, mod_dir: Path | None = None) -> str:
    if mod_dir is not None and (Path(mod_dir) / "mod.json").is_file():
        doc = json.loads((Path(mod_dir) / "mod.json").read_text(encoding="utf-8-sig"))
        salt = (doc.get("snapmap-plus") or {}).get("salt")
        if salt:
            return str(salt)
    if spec.salt:
        return spec.salt
    raise ValueError(f"Prop pack {spec.id!r} has no salt in manifest or mod.json")


def load_prop_tiles(
    manifest: Path,
    mod_dir: Path | None = None,
    *,
    only: set[str] | None = None,
) -> tuple[prop_mod.PropPackSpec, str, list[t.TileSpec]]:
    """Build `TileSpec` rows for a prop pack using cooked mesh/template bounds when `mod_dir` is given."""
    spec = prop_mod.load_prop_pack(Path(manifest))
    salt = prop_salt(spec, mod_dir)
    mod_path = Path(mod_dir) if mod_dir is not None else None
    poses = {}
    if mod_path is not None:
        sidecar = mod_path.with_name(mod_path.name + ".emit.json")
        if sidecar.is_file():
            receipt = json.loads(sidecar.read_text(encoding="utf-8"))
            if (receipt.get("salt"), receipt.get("id")) == (salt, spec.id):
                poses = {row["id"]: row["poses"][0] for row in receipt["props"] if row.get("poses")}
    # For older builds collect unclamped template sizes by source_model so colossal variants whose
    # renderInfo.size hit the 1024-unit editor box cap inherit their true scaled posed bounds.
    unclamped_by_model: dict[str, tuple[float, tuple[float, float, float]]] = {}
    if mod_path is not None:
        for entry in spec.props:
            if entry.kind != "animated":
                continue
            tpl = mod_path / "editor" / "templates" / f"{entry.id}.decl"
            if tpl.is_file():
                sz = _template_size(tpl)
                if sz is not None and max(sz) < 1023.5:
                    unclamped_by_model.setdefault(entry.source_model, (entry.scale, sz))

    rows: list[t.TileSpec] = []
    for entry in spec.props:
        if only and entry.id not in only:
            continue
        cls = "idAnimated_AnimWeb_Coop" if entry.kind == "animated" else "idProp_Coop"
        if entry.kind == "fx":
            cls = FX_ENTITY_CLASS
        runtime = f"mods/{salt}/{entry.id}"
        tile = t.TileSpec(
            slug=entry.id,
            editor_name=runtime,
            runtime_name=runtime,
            class_name=cls,
            mod_id=spec.id,
            size=(128.0, 128.0, 128.0),
            offset=(0.0, 0.0, 0.0),
            size_source="manifest default",
            logic_node=False,
            label=entry.name,
        )
        if entry.kind == "fx":
            tile.size = entry.fx_size
            tile.offset = (0., 0., -entry.fx_size[2]/2)
            tile.size_source = "emitter envelope"
        elif entry.id in poses and entry.animations and poses[entry.id]["id"] == entry.animations[0].id:
            pose = poses[entry.id]
            lo, hi = pose["low"], pose["high"]
            tile.size = tuple(max(8., h-l) for l, h in zip(lo, hi, strict=True))
            tile.offset = ((lo[0]+hi[0])/2, (lo[1]+hi[1])/2, lo[2])
            tile.size_source = "frame zero visible bounds"
        elif mod_path is not None:
            bm = mod_path / "meshes" / f"{entry.id}.bmodel"
            tpl = mod_path / "editor" / "templates" / f"{entry.id}.decl"
            b6 = mod_path / "meshes" / f"{entry.id}.bmd6model"
            if bm.is_file():
                found = _bmodel_bounds(bm)
                if found is not None:
                    tile.size, tile.offset = found
                    tile.size_source = "cooked bmodel bounds"
            elif tpl.is_file():
                sz = _template_size(tpl)
                if sz is not None:
                    src_label = "template posed renderInfo"
                    if max(sz) >= 1023.5 and entry.source_model in unclamped_by_model:
                        ref_scale, ref_sz = unclamped_by_model[entry.source_model]
                        if ref_scale > 0:
                            ratio = entry.scale / ref_scale
                            sz = tuple(round(v * ratio, 2) for v in ref_sz)
                            src_label = "scaled sibling posed renderInfo"
                    lo_z = _bmd6_low_z(b6) if b6.is_file() else None
                    # Animated rigs can hang tentacles/skirts below origin; keep offset bounded to posed height.
                    oz = round(max(lo_z, -sz[2] * 0.85), 2) if (lo_z is not None and lo_z < -0.1) else 0.0
                    tile.size = sz
                    tile.offset = (0.0, 0.0, oz)
                    tile.size_source = src_label
        rows.append(tile)
    return spec, salt, rows


# ---------------------------------------------------------------------- studio geometry & packing

def auto_lift_for_spec(spec: t.TileSpec) -> float:
    """Vertical shift keeping any prop (bottom-, center-of-mass-, or ceiling-pivoted) clear of the floor slab."""
    return sg.auto_lift_for_bounds(spec)


def _clamp_box_rect(x0: float, x1: float, y0: float, y1: float, shell=PROP_SHELL) -> tuple[float, float, float, float]:
    return (max(x0, shell[0]), min(x1, shell[1]), max(y0, shell[2]), min(y1, shell[3]))


def _station_dict(
    spec: t.TileSpec,
    origin: tuple[float, float, float],
    yaw: float,
    pose: t.Pose,
    far: t.Pose,
    floor: dict,
    wall: dict,
    footprint: tuple[float, float, float, float],
    *,
    isolated: bool = False,
    extras: list[dict] | None = None,
    grid_size: tuple[int, int, int] | None = None,
) -> dict:
    row = asdict(
        t.Station(
            slug=spec.slug,
            origin=origin,
            yaw=yaw,
            pose={
                "eye": pose.eye,
                "angles": pose.angles,
                "target": pose.target,
                "distance": pose.distance,
                "radius": pose.radius,
                "max_distance": far.distance,
                "max_eye_z": max(pose.eye[2], far.eye[2]),
            },
            floor=floor,
            wall=wall,
            footprint=footprint,
            spec=asdict(spec),
        )
    )
    row["isolated"] = isolated
    if extras:
        row["extra_backdrops"] = extras
    if grid_size is not None:
        row["grid_size"] = [int(v) for v in grid_size]
    return row


def _plan_isolated_station(
    spec: t.TileSpec,
    cam: t.CameraModel,
    *,
    turn: float = 30.0,
    lift: float = 0.0,
    room=PROP_ROOM,
    shell=PROP_SHELL,
    ceiling: float = PROP_CEILING,
    shell_ceiling: float = PROP_SHELL_CEILING,
    allow_grid_resize: bool = True,
    reaim_yaw_deg: float = sg.DEFAULT_REAIM_YAW_DEG,
    reaim_pitch_deg: float = sg.DEFAULT_REAIM_PITCH_DEG,
) -> dict | None:
    """Dedicated single-station cyclorama inside the Modern Grid Room for large/colossal props.

    Tries stock 5120 x 5120 x 3392 at hero 20 deg elevation first. When a colossal prop would
    require flattening the camera or clamping backdrop/distance inside the stock shell, expands
    the Modern Grid Room via `sh_gridsize` (`grid_size: [rx, ry, rz]`) and scales Blocking
    Volumes past editor UI limits so the prop shoots cleanly at hero elevation with zero clipping,
    guaranteed 3D clearance from every backdrop plane, and full re-aim coverage.
    """
    yaw = 270.0 + turn
    base_origin = (0.0, 0.0, t.SLAB_TOP + lift)
    corners0 = t.box_corners(spec, base_origin, yaw)
    cx = 0.5 * (min(p[0] for p in corners0) + max(p[0] for p in corners0))
    prop_w = max(p[0] for p in corners0) - min(p[0] for p in corners0)
    cy_max = max(p[1] for p in corners0)
    cy_min = min(p[1] for p in corners0)
    cz_max = max(p[2] for p in corners0)
    dx = -cx

    # Compute ideal hero-elevation pose + re-aim-safe backdrop extents and check if stock room fits.
    hero_elev, hero_mf, hero_fill = 20.0, 1.30, 0.80
    hero_gap = max(64.0, round(0.08 * max(spec.size), 1))
    hero_origin0 = (dx, 0.0, t.SLAB_TOP + lift)
    hero_pbox0 = sg.prop_aabb(spec, hero_origin0, yaw)
    hero_pose0 = t.frame(spec, hero_origin0, yaw, cam, elevation=hero_elev, fill=hero_fill)
    hero_far0 = t.pose_at(hero_pose0, hero_pose0.distance * hero_mf)
    hero_back_y0 = hero_pbox0[3] + hero_gap
    hero_min_eye_y0 = min(hero_pose0.eye[1], hero_far0.eye[1])
    (h_fx0, h_fx1, h_fy0, _h_fy1), (h_wx0, h_wx1, h_wz1) = sg.backdrop_extents_safe(
        [hero_pose0, hero_far0], cam, t.SLAB_TOP, hero_back_y0,
        prop_box=hero_pbox0, reaim_yaw_deg=reaim_yaw_deg, reaim_pitch_deg=reaim_pitch_deg,
    )
    hero_min_y0 = min(hero_min_eye_y0, h_fy0, hero_pbox0[2])
    hero_span_y = (hero_back_y0 + t.WALL_THICKNESS) - hero_min_y0
    hero_need_x = max(h_fx1 - h_fx0, h_wx1 - h_wx0, prop_w + 128.0)
    hero_need_y = hero_span_y
    hero_need_z = max(hero_pose0.eye[2], hero_far0.eye[2], cz_max + 64.0, h_wz1)

    grid_size: tuple[int, int, int] | None = None
    stock_d = room[3] - room[2]
    fits_stock_hero = (
        hero_need_x <= (shell[1] - shell[0]) - 64.0
        and hero_need_y <= stock_d
        and max(hero_pose0.eye[2], hero_far0.eye[2]) <= ceiling
        and cz_max + 32.0 <= shell_ceiling
        and h_wz1 <= shell_ceiling
    )

    if not fits_stock_hero and allow_grid_resize:
        # Expand the Modern Grid Room so the hero pose and full re-aim-safe backdrop fit cleanly.
        rx = _round_grid_dim(hero_need_x + 512.0, STOCK_GRID_SIZE[0], MAX_GRID_SIZE[0])
        ry = _round_grid_dim(hero_need_y + 512.0, STOCK_GRID_SIZE[1], MAX_GRID_SIZE[1])
        rz = _round_grid_dim(hero_need_z + 384.0, STOCK_GRID_SIZE[2], MAX_GRID_SIZE[2])
        if (rx, ry, rz) != STOCK_GRID_SIZE:
            grid_size = (rx, ry, rz)
            room, shell, ceiling, shell_ceiling = modern_grid_bounds(rx, ry, rz)

    room_w = room[1] - room[0]
    room_d = room[3] - room[2]

    candidates = (
        (20.0, 1.30, 0.80, hero_gap),
        (16.0, 1.25, 0.80, max(48.0, hero_gap * 0.75)),
        (10.0, 1.15, 0.80, 32.0),
        (4.0, 1.10, 0.82, 24.0),
        (0.0, 1.05, 0.84, 16.0),
        (-4.0, 1.00, 0.85, 16.0),
        (-8.0, 1.00, 0.88, 16.0),
    )

    for elev, mf, fill, back_gap in candidates:
        pose0 = t.frame(spec, (dx, 0.0, t.SLAB_TOP + lift), yaw, cam, elevation=elev, fill=fill)
        far0 = t.pose_at(pose0, pose0.distance * mf)
        back_y0 = cy_max + back_gap
        min_eye_y0 = min(pose0.eye[1], far0.eye[1])
        span_y = (back_y0 + t.WALL_THICKNESS) - min_eye_y0

        dy = (room[3] - t.WALL_THICKNESS - 16.0) - back_y0
        eye_y = min_eye_y0 + dy
        eye_z_min = min(pose0.eye[2], far0.eye[2])
        eye_z_max = max(pose0.eye[2], far0.eye[2])

        fits_y = eye_y >= room[2] and span_y <= room_d
        fits_z = 24.0 <= eye_z_min and eye_z_max <= ceiling

        origin = (dx, dy, t.SLAB_TOP + lift)
        pbox = sg.prop_aabb(spec, origin, yaw)
        pose = t.frame(spec, origin, yaw, cam, elevation=elev, fill=fill)
        far = t.pose_at(pose, pose.distance * mf)
        back_y = pbox[3] + back_gap

        if not fits_y and elev == candidates[-1][0]:
            f_vec, _, _ = t.camera_axes(pose.angles[0], pose.angles[1])
            if f_vec[1] > 1e-3:
                max_d = (pose.target[1] - (room[2] + 32.0)) / f_vec[1]
                if max_d > 64.0:
                    pose = t.pose_at(pose, min(pose.distance, max_d))
                    far = pose
                    fits_y = True

        if not fits_z and elev == candidates[-1][0]:
            clamped_z = min(max(pose.eye[2], 64.0), ceiling - 64.0)
            eye = (pose.eye[0], pose.eye[1], clamped_z)
            vec = tuple(pose.target[k] - eye[k] for k in range(3))
            dist = math.sqrt(sum(v * v for v in vec))
            pitch = math.degrees(math.asin(-vec[2] / max(dist, 1e-6)))
            yaw_cam = math.degrees(math.atan2(vec[1], vec[0]))
            pose = t.Pose(eye=eye, angles=(pitch, yaw_cam, 0.0), target=pose.target, distance=dist, radius=pose.radius)
            far = pose
            fits_z = True

        if not (fits_y and fits_z):
            continue
        if (pbox[0] < shell[0] or pbox[1] > shell[1] or pbox[2] < shell[2] or pbox[3] > shell[3]
                or pbox[4] < 0 or pbox[5] > shell_ceiling
                or t.crop_fill(t.box_corners(spec, origin, yaw), pose, cam) >= 1.0):
            continue

        # Never clamp the back wall into the prop's 3D clearance envelope.
        wall_front_y = min(back_y, shell[3] - t.WALL_THICKNESS)
        if wall_front_y < pbox[3] + sg.MIN_WALL_CLEARANCE:
            continue

        # Build an oversized Blocking Volume floor + back wall covering [pose, far] + re-aim.
        (fx0_raw, fx1_raw, fy0_raw, fy1_raw), (wx0_raw, wx1_raw, wz1_raw) = sg.backdrop_extents_safe(
            [pose, far], cam, t.SLAB_TOP, wall_front_y,
            prop_box=pbox, reaim_yaw_deg=reaim_yaw_deg, reaim_pitch_deg=reaim_pitch_deg,
        )
        fx0, fx1, fy0, fy1 = _clamp_box_rect(fx0_raw, fx1_raw, fy0_raw, fy1_raw, shell)
        wx0 = max(wx0_raw, shell[0])
        wx1 = min(wx1_raw, shell[1])
        wall_h = min(max(wz1_raw, pbox[5] + 64.0), shell_ceiling)
        floor = {
            "position": ((fx0 + fx1) * 0.5, (fy0 + fy1) * 0.5, 0.0),
            "size": (fx1 - fx0, fy1 - fy0, t.SLAB_TOP),
        }
        wall = {
            "position": ((wx0 + wx1) * 0.5, wall_front_y + t.WALL_THICKNESS * 0.5, 0.0),
            "size": (wx1 - wx0, t.WALL_THICKNESS, wall_h),
        }

        cy_span_y0 = max(shell[2], min(pose.eye[1], far.eye[1], fy0))
        cy_span_y1 = wall_front_y + t.WALL_THICKNESS
        cy_span_len = max(cy_span_y1 - cy_span_y0, 128.0)
        cy_span_mid = 0.5 * (cy_span_y0 + cy_span_y1)

        extras: list[dict] = []
        need_ceiling = wz1_raw >= shell_ceiling - 32.0
        if need_ceiling and shell_ceiling >= pbox[5] + sg.MIN_WALL_CLEARANCE:
            extras.append({
                "kind": "ceiling",
                "position": ((shell[0] + shell[1]) * 0.5, cy_span_mid, shell_ceiling),
                "size": (shell[1] - shell[0], cy_span_len, t.WALL_THICKNESS),
            })
        clipped_x = (
            fx0_raw < shell[0] or fx1_raw > shell[1]
            or wx0_raw < shell[0] or wx1_raw > shell[1]
            or (fx1 - fx0) >= room_w - 64.0 or (wx1 - wx0) >= room_w - 64.0
        )
        if clipped_x:
            if shell[0] + t.WALL_THICKNESS + sg.MIN_WALL_CLEARANCE <= pbox[0]:
                extras.append({
                    "kind": "left_wall",
                    "position": (shell[0] + t.WALL_THICKNESS * 0.5, cy_span_mid, 0.0),
                    "size": (t.WALL_THICKNESS, cy_span_len, wall_h),
                })
            if pbox[1] + sg.MIN_WALL_CLEARANCE <= shell[1] - t.WALL_THICKNESS:
                extras.append({
                    "kind": "right_wall",
                    "position": (shell[1] - t.WALL_THICKNESS * 0.5, cy_span_mid, 0.0),
                    "size": (t.WALL_THICKNESS, cy_span_len, wall_h),
                })

        fp = (
            min(fx0, wx0, pose.eye[0], far.eye[0], pbox[0]),
            max(fx1, wx1, pose.eye[0], far.eye[0], pbox[1]),
            min(fy0, pbox[2], pose.eye[1], far.eye[1]),
            max(wall_front_y + t.WALL_THICKNESS, pose.eye[1], far.eye[1], pbox[3]),
        )
        return _station_dict(
            spec, origin, yaw, pose, far, floor, wall, fp,
            isolated=True, extras=extras, grid_size=grid_size,
        )

    return None


def _plan_fx_crop(spec, crop, cam):
    """Frame a measured part of a distant FX at its authored scale in an isolated room."""
    grid = tuple(crop["grid_size"])
    if any(not isinstance(v, int) or not 0 < v <= limit for v, limit in zip(grid, MAX_GRID_SIZE, strict=True)):
        raise ValueError(f"{spec.slug}: invalid capture room")
    _, shell, ceiling, shell_ceiling = modern_grid_bounds(*grid)
    origin, yaw = tuple(crop["origin"]), float(crop["yaw"])
    phase = crop["phase_ms"]
    if spec.class_name != FX_ENTITY_CLASS or not isinstance(phase, int) or phase < 0:
        raise ValueError(f"{spec.slug}: expected an FX emitter and a non-negative capture phase")
    actor = sg.prop_aabb(spec, origin, yaw)
    subjects = crop["subjects"]
    if not subjects or any(len(p) != 4 or p[3] <= 0 for p in subjects):
        raise ValueError(f"{spec.slug}: expected a centre and positive radius for each visible mesh")
    box = sg.aabb_union([tuple(k for value in point[:3] for k in (value-point[3], value+point[3]))
                         for point in subjects])
    # The optical bounds follow the visible mesh. Place the real authored emitter separately.
    centre = ((box[0]+box[1])/2, (box[2]+box[3])/2, box[4])
    visible = replace(spec, size=tuple(box[k+1]-box[k] for k in (0, 2, 4)), offset=(0., 0., 0.),
                      size_source="measured mesh bounds at FX capture phase")
    target = tuple(crop["target"])
    distance = float(crop["distance"])
    if distance <= 0:
        raise ValueError(f"{spec.slug}: expected a positive camera distance")
    eye = (target[0], target[1]-distance, target[2])
    pose = t.Pose(eye, (0., 90., 0.), target, distance, max(visible.size)/2)
    back_y = float(crop["back_y"])
    tx, ty = cam.crop_tan()
    for x, y, z, radius in subjects:
        near = y-eye[1]-radius
        if (near <= 0 or abs(x-eye[0])+radius >= near*tx or abs(z-eye[2])+radius >= near*ty
                or y+radius >= back_y):
            raise ValueError(f"{spec.slug}: visible FX mesh crosses the crop or rear plate")
    # Size the rear plate against the same nominal, yaw and pitch rays the geometry gate checks.
    hits = []
    for camera, angles in sg.reaim_envelope([pose]):
        for ray in sg._crop_rays_for_pose(camera, angles, cam):
            t_hit = (back_y - camera[1]) / ray[1]
            hits.append((camera[0]+t_hit*ray[0], camera[2]+t_hit*ray[2]))
    x0, x1 = min(p[0] for p in hits)-16, max(p[0] for p in hits)+16
    z0, z1 = min(p[1] for p in hits)-16, max(p[1] for p in hits)+16
    wall = {"position": ((x0+x1)/2, back_y+16, z0), "size": (x1-x0, 32., z1-z0)}
    floor = {"position": (target[0], target[1], 0.), "size": (128., 128., 16.)}
    for label, extent in (("emitter", actor), ("subjects", box), ("wall", sg.backdrop_aabb(wall))):
        if not (shell[0] <= extent[0] <= extent[1] <= shell[1] and shell[2] <= extent[2] <= extent[3] <= shell[3]
                and 0 <= extent[4] <= extent[5] <= shell_ceiling):
            raise ValueError(f"{spec.slug}: {label} exceeds the capture room")
    if not (shell[0] < eye[0] < shell[1] and shell[2] < eye[1] < shell[3] and 0 < eye[2] < ceiling):
        raise ValueError(f"{spec.slug}: camera exceeds the capture room")
    station = _station_dict(visible, centre, 0., pose, pose, floor, wall, (x0, x1, eye[1], back_y+32),
                            isolated=True, grid_size=grid)
    station.update(emitter_placement={"origin": origin, "yaw": yaw}, fx_phase_ms=phase)
    return station


def _raise_long_shot_floor(batch, ceiling):
    """Separate distant matte slabs from the native Grid Room floor without moving the shot."""
    if batch[0]["spec"]["class_name"] == FX_ENTITY_CLASS or max(s["pose"]["max_distance"] for s in batch) < 4096:
        return 0.0
    # Far views of a one-unit slab on the native Z=0 floor show intermittent room panels.
    # A 512-unit rise removed those panels in both native black and white captures.
    shell_ceiling = PROP_SHELL_CEILING
    if batch[0].get("grid_size"):
        _, _, ceiling, shell_ceiling = modern_grid_bounds(*batch[0]["grid_size"])
    rise = 512.0
    for station in batch:
        prop_top = sg.prop_aabb(station["spec"], station["origin"], station["yaw"])[5]
        rise = min(rise, ceiling-station["pose"]["max_eye_z"], shell_ceiling-prop_top-sg.MIN_WALL_CLEARANCE)
        for kind, bounds in sg.station_backdrop_boxes(station):
            if kind != "ceiling":
                rise = min(rise, shell_ceiling-bounds[5])
    if rise <= 0:
        return 0.0

    def raised(point):
        return (point[0], point[1], point[2]+rise)

    for station in batch:
        station["origin"] = raised(station["origin"])
        pose = station["pose"]
        pose["eye"], pose["target"] = raised(pose["eye"]), raised(pose["target"])
        pose["max_eye_z"] += rise
        for plate in [station["floor"], station["wall"], *station.get("extra_backdrops", ())]:
            if plate.get("kind") != "ceiling":
                plate["position"] = raised(plate["position"])
    return rise


def plan_prop_studio(
    specs: list[t.TileSpec],
    cam: t.CameraModel | None = None,
    *,
    elevation: float = 22.0,
    turn: float = 30.0,
    fill: float = 0.8,
    max_factor: float = 1.3,
    lifts: dict[str, float] | None = None,
    fx_crops: dict | None = None,
    per_studio: int = 0,
    room=PROP_ROOM,
    reserved=PROP_RESERVED,
    ceiling: float = PROP_CEILING,
    large_side: float = LARGE_SIDE,
) -> dict:
    """Pack props and continuous emitters separately, using larger rooms for wider stations.

    Every prop automatically receives an origin lift when its mesh hangs below or floats far above
    origin (unless overridden in `lifts`), so its geometry sits cleanly on the floor slab.
    """
    cam = cam or t.CameraModel(crop=PROP_CROP)
    lifts = dict(lifts or {})
    effective_lifts: dict[str, float] = {}
    isolated_specs: list[t.TileSpec] = []
    groups: dict[tuple[bool, tuple], list[t.Station]] = {}
    crops = []

    for spec in specs:
        if fx_crops and spec.slug in fx_crops:
            crops.append([_plan_fx_crop(spec, fx_crops[spec.slug], cam)])
            continue
        lift = float(lifts.get(spec.slug, auto_lift_for_spec(spec)))
        if abs(lift) > 1e-6:
            effective_lifts[spec.slug] = lift
        if per_studio == 1:
            isolated_specs.append(spec)
            continue
        side = max(spec.size)
        grid = MAX_GRID_SIZE if side > large_side else MEDIUM_GRID_SIZE
        if len(specs) <= 2 and side <= large_side:
            grid = STOCK_GRID_SIZE
        station = t.plan_station(
            spec, cam, elevation=20.0 if side > large_side else elevation, turn=turn, fill=fill,
            max_factor=max_factor, lift=lift, back_gap=max(64.0, 0.08 * side),
        )
        groups.setdefault((spec.class_name == FX_ENTITY_CLASS, grid), []).append(station)

    by_slug = {s.slug: s for s in specs}
    batches = []
    for (_, grid), stations in sorted(groups.items()):
        if grid == STOCK_GRID_SIZE:
            bounds, eye_limit, wall_limit = room, ceiling, PROP_SHELL_CEILING
        else:
            bounds, _, eye_limit, wall_limit = modern_grid_bounds(*grid)
        packed, oversize = t.pack(
            stations, room=bounds, reserved=reserved if grid == STOCK_GRID_SIZE else [_grid_start_zone(grid)],
            ceiling=eye_limit, shell_ceiling=wall_limit, cam=cam, max_stations=per_studio or 32,
        )
        for batch in packed:
            rows = [dict(asdict(st), isolated=False) for st in batch]
            if grid != STOCK_GRID_SIZE:
                for row in rows:
                    row["grid_size"] = list(grid)
            batches.append(rows)
        isolated_specs.extend(by_slug[st.slug] for st, _ in oversize)

    unplaced: list[dict] = []
    for spec in isolated_specs:
        st_dict = _plan_isolated_station(
            spec, cam, turn=turn, lift=effective_lifts.get(spec.slug, 0.0),
            room=room, ceiling=ceiling,
        )
        if st_dict is None:
            unplaced.append({"slug": spec.slug, "reason": "does not fit resized Grid Room even in isolated cyclorama"})
        else:
            batches.append([st_dict])

    batches.extend(crops)
    floor_rises = {str(i): amount for i, batch in enumerate(batches)
                   if (amount := _raise_long_shot_floor(batch, ceiling)) > 0}
    batch_grid_sizes = {
        str(i): batch[0]["grid_size"]
        for i, batch in enumerate(batches)
        if batch[0].get("grid_size")
    }

    plan_doc = {
        "format": 1,
        "camera": asdict(cam),
        "module_origin": t.MODULE_ORIGIN,
        "backdrops": t.BACKDROPS,
        "slab_top": t.SLAB_TOP,
        "batch_floor_rises": floor_rises,
        "max_factor": max_factor,
        "room": list(room),
        "ceiling": ceiling,
        "lifts": effective_lifts,
        "batch_grid_sizes": batch_grid_sizes,
        "batch_reserved": {key: [_grid_start_zone(size)] for key, size in batch_grid_sizes.items()},
        "fx_batches": [i for i, batch in enumerate(batches) if batch[0]["spec"]["class_name"] == FX_ENTITY_CLASS],
        "unplaced": unplaced,
        "batches": batches,
    }
    plan_doc["geometry_audit"] = sg.audit_plan(
        plan_doc, cam,
        default_shell=PROP_SHELL,
        default_ceiling=ceiling,
        default_shell_ceiling=PROP_SHELL_CEILING,
        reserved=reserved,
        grid_bounds_fn=modern_grid_bounds,
    )
    return plan_doc


# ---------------------------------------------------------------------- studio rawmap

def build_prop_studio_rawmap(
    batch: list[dict],
    backdrop: str,
    base: dict,
    *,
    salt: str | None = None,
    pack_name: str = "Dark Ages Cosmic Props",
    mod_size: int = 1,
    key_lights: dict[str, float] | None = None,
    camera: t.CameraModel | None = None,
) -> tuple[bytes, list[dict]]:
    """Build a studio rawmap for a prop batch starting from any `ind_totally_blank_room_4x` base map.

    Strips all non-cap, non-player-start entities from `base` so both `tests/fixtures/maps/test_baseline_small_13k.json`
    and existing blank-4x showcase/placement maps work cleanly. Places each prop plus its floor, back wall,
    and any extra cyclorama Blocking Boxes (`ceiling`, `left_wall`, `right_wall`).
    """
    material = t.BACKDROPS[backdrop]
    refs = {t.BLOCKING_INHERIT: t.BLOCKING_REFS}
    for st in batch:
        spec = st["spec"]
        refs[spec["runtime_name"]] = (int(spec["class_name"] == FX_ENTITY_CLASS), 0)

    data = copy.deepcopy(base)
    doc = SnapMapDocument(data, refs)
    first = doc.next_safe_uid()

    remove_ids = [
        e["uniqueId"]
        for e in list(doc.data.get("entities", []))
        if (e.get("entityDef") or {}).get("className") not in _KEEP_BASE_CLASSES
    ]
    if remove_ids:
        doc.remove_entities(remove_ids)
    # Clear any leftover wire connections from removed entities.
    if "targets" in doc.data and isinstance(doc.data["targets"], dict):
        doc.data["targets"]["connections"] = []

    # For isolated colossal studios, park the player start in the far -X/-Y corner behind the camera.
    gs = batch[0].get("grid_size") if batch else None
    if gs or any(st.get("isolated") for st in batch):
        if gs and len(gs) == 3:
            x0, x1, y0, y1 = _grid_start_zone(gs)
            ps_x, ps_y = (x0 + x1) / 2, (y0 + y1) / 2
        else:
            ps_x, ps_y = -2350.0, -1100.0
        for e in doc.data.get("entities", []):
            ed = e.get("entityDef") or {}
            if ed.get("className") == "idSnapMapGameEntity_ComboStart":
                edit = ed.setdefault("state", {}).setdefault("edit", {})
                edit["spawnPosition"] = {"x": float(ps_x), "y": float(ps_y), "z": 1.0}

    uid = max(first, doc.next_safe_uid())
    manifest: list[dict] = []
    placed_names: set[str] = set()

    for st in batch:
        spec = st["spec"]
        placement = st.get("emitter_placement", st)
        x, y, z = placement["origin"]
        edit = {
            "spawnPosition": {"x": float(x), "y": float(y), "z": float(z)},
            "spawnOrientation": Mat2D(angle_radians=math.radians(placement["yaw"])),
        }
        row: dict = {"slug": st["slug"]}
        placed_names.add(spec["runtime_name"])

        entries = [
            ("tile", spec["class_name"], spec["runtime_name"], edit, st["slug"][:40]),
            ("floor", t.BLOCKING_CLASS, t.BLOCKING_INHERIT,
             t.blocking_edit(st["floor"]["position"], st["floor"]["size"], material), ""),
            ("wall", t.BLOCKING_CLASS, t.BLOCKING_INHERIT,
             t.blocking_edit(st["wall"]["position"], st["wall"]["size"], material), ""),
        ]
        for extra in st.get("extra_backdrops") or []:
            entries.append((
                extra["kind"], t.BLOCKING_CLASS, t.BLOCKING_INHERIT,
                t.blocking_edit(extra["position"], extra["size"], material), "",
            ))

        for kind, cls, inherit, e_edit, label in entries:
            doc.data["entities"].append(doc.build_simple_entity(cls, uid, inherit, e_edit, label))
            doc.extend_instance_entities(uid, 0)
            doc.add_entity_refs(uid, inherit, refs)
            row[kind] = uid
            uid += 1
        manifest.append(row)

    if key_lights:
        from mounts.doom_dark_ages.darkages.prop_studio_lighting import add_keys
        light_ids=add_keys(doc,batch,key_lights,gs or STOCK_GRID_SIZE,camera or t.CameraModel(crop=PROP_CROP))
        for row in manifest:
            if row["slug"] in light_ids:
                row["key_light"]=light_ids[row["slug"]]

    # Strip any foreign mod manifest (e.g. from another pack's placement base) and declare only this pack if known.
    doc.data.pop("snapmap-plus", None)
    if salt and placed_names:
        doc.data["snapmap-plus"] = {
            "format": 3,
            "mods": [{
                "mod": salt,
                "name": pack_name,
                "size": max(int(mod_size), 1),
                "local": True,
                "roots": sorted(placed_names),
            }],
        }

    if gs and grid_needs_unlocked_bounds(doc.data["instances"][0], gs):
        carrier = doc.data.setdefault("snapmap-plus", {"format": 3})
        carrier["settings"] = {"bounds": "1;32671"}
    return doc.serialize(), manifest


# ---------------------------------------------------------------------- offline commands (plan, retry, export, apply)

def encode_icon_bimage(image: Image.Image) -> bytes:
    """Encode a 256x256 RGBA PIL image to a DOOM 2016 full-mip BC3 `.bimage` (same codec as `preview.py`)."""
    rgba = image.convert("RGBA")
    if rgba.size != (256, 256):
        raise ValueError(f"Expected 256x256 icon image, got {rgba.size}")
    pixels = list(rgba.get_flattened_data())
    return bimage.serialize(bimage.cook(pixels, 256, 256))


def emissive_material_tiles(mod_dir: Path | None, salt: str, specs) -> dict[str, str]:
    """Select the visible extent for native emissive materials that render without an opaque body."""
    if mod_dir is None:
        return {}
    root = Path(mod_dir)
    folder = root / "materials"
    stage = re.compile(r'^\s*stageprogram[ \t]+"?(distortedclouds|basicemissive)"?[ \t]*$', re.IGNORECASE | re.MULTILINE)
    transmap = re.compile(r'^\s*transmap[ \t]+\S+', re.IGNORECASE | re.MULTILINE)
    clouds, basic = set(), set()
    for path in folder.rglob("*.decl"):
        source = path.read_text(encoding="utf-8")
        program = stage.search(source)
        if program:
            material = f"mods/{salt}/{path.relative_to(folder).with_suffix('').as_posix()}".encode()
            if program.group(1).lower() == "distortedclouds":
                clouds.add(material)
            elif transmap.search(source):
                basic.add(material)
    luminous = clouds | basic
    found = {}
    if not luminous:
        return found
    for spec in specs:
        static = root / "meshes" / f"{spec.slug}.bmodel"
        rigged = static.with_suffix(".bmd6model")
        if static.is_file():
            with static.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                materials = {m for m, _, nv, ni in bmodel.draw_geometry_spans(data) if nv and ni}
        elif rigged.is_file():
            meshes = md6_codec.parse_mesh(rigged.read_bytes()).meshes
            materials = {m.material for m in meshes if m.num_verts and m.num_tris}
        else:
            continue
        if materials and materials <= luminous:
            found[spec.slug] = "all"
        elif materials & clouds:
            found[spec.slug] = "mixed"
    return found


def plan_pack(
    cfg: cap.CaptureConfig,
    manifest: Path,
    mod_dir: Path | None = None,
) -> dict:
    """Offline: plan studios for all props in `manifest` and write black/white rawmaps into `cfg.run_dir`."""
    run = cfg.run_dir
    run.mkdir(parents=True, exist_ok=True)
    only = set(cfg.only) if cfg.only else None
    spec, salt, specs = load_prop_tiles(manifest, mod_dir, only=only)

    for s in specs:
        if s.slug in cfg.box_overrides:
            v = [float(x) for x in cfg.box_overrides[s.slug]]
            s.size = tuple(v[:3])
            s.offset = tuple(v[3:6])
            s.size_source = f"override {cfg.box_overrides[s.slug]}"

    lifts = {k: float(v) for k, v in cfg.lifts.items()}
    cam = t.CameraModel(tan_half_v=cfg.tan_half_v, crop=PROP_CROP)
    plan_doc = plan_prop_studio(
        specs, cam, max_factor=cfg.max_factor, lifts=lifts, per_studio=cfg.per_studio, fx_crops=cfg.fx_crops,
    )
    plan_doc.update({
        "default_bounds": [s.slug for s in specs if s.size_source == "manifest default"],
        "emissive_material_tiles": emissive_material_tiles(mod_dir, salt, specs),
        "attached_fx_tiles": sorted(entry.id for entry in spec.props
                                    if entry.kind != "fx" and entry.particles
                                    and (only is None or entry.id in only)),
        "manifest": str(manifest),
        "mod_dir": str(mod_dir) if mod_dir else None,
        "pack_id": spec.id,
        "requested_tiles": sorted(only) if only else [entry.id for entry in spec.props],
        "salt": salt,
        "box_overrides": cfg.box_overrides,
        "per_studio": cfg.per_studio,
        "freeze_ms": cfg.freeze_ms,
    })
    (run / "plan.json").write_text(json.dumps(plan_doc, indent=1) + "\n", encoding="utf-8")

    base = json.loads(Path(cfg.base_rawmap).read_text(encoding="utf-8"))
    mod_size = (
        sum(p.stat().st_size for p in Path(mod_dir).rglob("*") if p.is_file())
        if mod_dir and Path(mod_dir).is_dir()
        else 1
    )
    key_lights = {tile.slug: cfg.studio_key_lights.get(tile.slug, .25)
                  for tile in specs if tile.class_name != FX_ENTITY_CLASS}
    for i, batch in enumerate(plan_doc["batches"]):
        for backdrop in t.BACKDROPS:
            raw, man = build_prop_studio_rawmap(
                batch, backdrop, base, salt=salt, pack_name=spec.name, mod_size=mod_size,
                key_lights=key_lights, camera=cam,
            )
            (run / f"studio-{i:02d}-{backdrop}.rawmap.json").write_bytes(raw)
            (run / f"studio-{i:02d}-{backdrop}.manifest.json").write_text(
                json.dumps(man, indent=1) + "\n", encoding="utf-8",
            )

    audit = plan_doc.get("geometry_audit") or {}
    summary = {
        "pack_id": spec.id,
        "salt": salt,
        "tiles": len(specs),
        "default_bounds_count": len(plan_doc["default_bounds"]),
        "batches": [len(b) for b in plan_doc["batches"]],
        "isolated_batches": sum(1 for b in plan_doc["batches"] if len(b) == 1 and b[0].get("isolated")),
        "resized_batches": plan_doc.get("batch_grid_sizes", {}),
        "freeze_ms": cfg.freeze_ms,
        "unplaced": plan_doc["unplaced"],
        "geometry_ok": audit.get("ok"),
        "geometry_violations": audit.get("violation_count", 0),
    }
    print(json.dumps(summary))
    return summary


def retry_pack(
    cfg: cap.CaptureConfig,
    manifest: Path,
    mod_dir: Path | None = None,
    run: Path | None = None,
    into: Path | None = None,
) -> cap.CaptureConfig:
    """Offline: build a retry config and re-plan isolated/small retry studios for every unaccepted prop."""
    run = Path(run or cfg.run_dir)
    into = Path(into or (run / "retry"))
    rev = json.loads((run / "review.json").read_text(encoding="utf-8"))
    failed = sorted(s for s, v in rev.items() if not v.get("accepted"))
    measured: dict[str, list[float]] = {}
    for slug in failed:
        try:
            measured.update(cap.boxes(run, [slug]))
        except (ValueError, KeyError) as exc:
            print(f"no measured box for {slug} ({exc}): keeping current framing")

    clamped = {
        slug: [min(float(v), PROP_ROOM_BOX_LIMIT) for v in box[:3]] + [float(v) for v in box[3:6]]
        for slug, box in measured.items()
    }
    lifts = {slug: cap.lift_for_box(box) for slug, box in clamped.items() if cap.lift_for_box(box)}
    one = replace(
        cfg,
        run_dir=into,
        only=failed,
        per_studio=1,
        max_factor=1.4,
        attempts=max(cfg.attempts, 7),
        box_overrides=dict(cfg.box_overrides, **clamped),
        lifts=dict(cfg.lifts, **lifts),
    )
    into.mkdir(parents=True, exist_ok=True)
    (into / "config.json").write_text(json.dumps(cap.config_dict(one), indent=2) + "\n", encoding="utf-8")
    if failed:
        plan_pack(one, manifest, mod_dir)
    print(json.dumps({"retry": failed, "config": str(into / "config.json")}))
    return one


def export_pack_icons(
    cfg: cap.CaptureConfig,
    manifest: Path,
    *,
    icons_dir: Path | None = None,
    retries: list[Path] = (),
    primary: Path | None = None,
) -> dict:
    """Offline: encode accepted prop icons to `<icons_dir>/<id>.bimage` + `png/<id>.png` + `INDEX.json`."""
    spec = prop_mod.load_prop_pack(Path(manifest))
    out_dir = Path(icons_dir) if icons_dir is not None else prop_mod.pack_icons_dir(spec.id)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "png").mkdir(parents=True, exist_ok=True)

    primary_dir = Path(primary or cfg.run_dir)
    runs = [Path(r) for r in retries] + [primary_dir]
    reviews = {
        r: json.loads((r / "review.json").read_text(encoding="utf-8"))
        for r in runs
        if (r / "review.json").is_file()
    }
    if primary_dir not in reviews:
        raise SystemExit("run `review` on the primary run first")

    index_path = out_dir / "INDEX.json"
    doc = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {
        "format": 1,
        "pack_id": spec.id,
        "icons": {},
    }
    plans = {r: json.loads((r / "plan.json").read_text(encoding="utf-8")) for r in runs}
    primary_plan = plans[primary_dir]
    if primary_plan.get("unplaced"):
        raise ValueError("Studio plan contains unplaced tiles")
    planned = {st["slug"] for batch in primary_plan["batches"] for st in batch}
    requested = set(cfg.only or primary_plan.get("requested_tiles", planned))
    manifest_ids = {p.id for p in spec.props}
    unknown = (requested | planned) - manifest_ids
    if unknown:
        raise ValueError("Capture plan contains unknown tiles: " + ", ".join(sorted(unknown)))
    if requested - planned:
        raise ValueError("Capture plan is missing tiles: " + ", ".join(sorted(requested - planned)))
    shots = {}
    for run in runs:
        matte_path = run / "matte.json"
        if run not in reviews or not matte_path.is_file():
            continue
        mattes = {r["slug"]: r for r in json.loads(matte_path.read_text(encoding="utf-8"))}
        rejected = cap.visual_rejections(run)
        for slug, (batch, rb, rw, pose) in cap.shot_rows(run).items():
            if slug not in requested or slug in shots or slug in rejected or not reviews[run].get(slug, {}).get("accepted"):
                continue
            mrow = mattes.get(slug, {})
            tile_png = t.long_path(run / "tiles" / f"{slug}.png")
            if mrow.get("tile") and tile_png.is_file():
                shots[slug] = run, batch, rb, rw, pose, tile_png, mrow
    missing = requested - shots.keys()
    if missing:
        raise ValueError("Missing accepted captures: " + ", ".join(sorted(missing)))
    plates_rel = {r: cap.index_reticle_plates(cfg, r) for r in runs}

    written: dict[str, dict] = {}
    kept: list[str] = []
    for entry in spec.props:
        slug = entry.id
        found = shots.get(slug)
        if found is None:
            if slug in doc.get("icons", {}):
                kept.append(slug)
            continue
        run, batch, rb, rw, pose, tile_png, mrow = found
        if rb.get("editor_clock_ms") != rw.get("editor_clock_ms"):
            raise ValueError(f"{slug}: black and white plates have different FX capture clocks")
        verdict = cap.export_verdict(
            slug, run == primary_dir, reviews[primary_dir], reviews.get(run, {}),
            cfg.manual_notes, cap._rel(run, cfg.work_root),
        )
        run_plan = plans[run]
        registration = run_plan.get("native_registrations", {}).get(slug)
        stage = cap.capture_stage(rb, rw, registration)
        png_bytes = Path(tile_png).read_bytes()
        blob = encode_icon_bimage(Image.open(tile_png).convert("RGBA"))
        prop_mod.validate_icon_bimage(blob, slug)
        (out_dir / f"{slug}.bimage").write_bytes(blob)
        (out_dir / "png" / f"{slug}.png").write_bytes(png_bytes)

        blink = mrow.get("blink") or {}
        solved = cap.solved_frame_sources(rb["paths"], rw["paths"], mrow, cfg.work_root,
                                          "blinking frame: single most consistent pair")
        written[slug] = cap.index_entry(
            spec.id, cap._rel(run, cfg.work_root), batch, cfg.profile, pose, cap.photographic_camera(run_plan),
            {
                "black": [cap._rel(q, cfg.work_root) for q in rb["paths"]],
                "white": [cap._rel(q, cfg.work_root) for q in rw["paths"]],
            },
            solved, blink, rb["client_box"], plates_rel[run], blob, png_bytes, verdict,
            lift=run_plan.get("lifts", {}).get(slug),
            framing=run_plan.get("box_overrides", {}).get(slug), matte_domain=mrow.get("matte_domain"),
            native_registration=registration, native_stage=stage,
        )
        if rb.get("editor_clock_ms") is not None:
            written[slug]["editor_clock_ms"] = rb["editor_clock_ms"]

    merged = dict(doc.get("icons", {}))
    # A complete shoot replaces exports belonging to tiles retired from this
    # pack. Partial shoots retain earlier entries. Only touch indexed assets.
    retired = sorted(merged.keys() - manifest_ids) if requested == manifest_ids else []
    for slug in retired:
        if Path(slug).name != slug or slug in (".", ".."):
            raise ValueError(f"Invalid retired icon name {slug!r}")
        row = merged[slug]
        for path, key in ((out_dir / f"{slug}.bimage", "bimage_sha256"),
                          (out_dir / "png" / f"{slug}.png", "png_sha256")):
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() != row.get(key):
                raise ValueError(f"Retired icon differs from its index: {path}")
    for slug in retired:
        (out_dir / f"{slug}.bimage").unlink(missing_ok=True)
        (out_dir / "png" / f"{slug}.png").unlink(missing_ok=True)
        del merged[slug]
    merged.update(written)
    doc["icons"] = dict(sorted(merged.items()))

    # Verify every written .bimage and PNG matches INDEX digests.
    problems: list[str] = []
    for slug, row in doc["icons"].items():
        bp = out_dir / f"{slug}.bimage"
        pp = out_dir / "png" / f"{slug}.png"
        if not bp.is_file():
            problems.append(f"missing .bimage: {slug}")
        elif hashlib.sha256(bp.read_bytes()).hexdigest() != row.get("bimage_sha256"):
            problems.append(f"bimage sha256 mismatch: {slug}")
        if not pp.is_file():
            problems.append(f"missing png: {slug}")
        elif hashlib.sha256(pp.read_bytes()).hexdigest() != row.get("png_sha256"):
            problems.append(f"png sha256 mismatch: {slug}")

    doc["problems"] = problems
    index_path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    result = {"icons_dir": str(out_dir), "written": sorted(written), "kept": kept,
              "retired": retired, "problems": problems}
    print(json.dumps(result, indent=1))
    return result


# ---------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, help="Optional JSON with CaptureConfig keys")
    ap.add_argument("--manifest", type=Path, default=Path("mounts/doom_dark_ages/packs/dark-ages-cosmic-props.props.json"))
    ap.add_argument("--mod-dir", type=Path, help="Cooked format-2 prop-pack mod folder")
    ap.add_argument("--icons-dir", type=Path, help="Pre-rendered icons directory (default .local/icons/<pack>)")
    ap.add_argument("--run-dir", type=Path)
    ap.add_argument("--base-rawmap", type=Path, default=Path("tests/fixtures/maps/test_baseline_small_13k.json"))
    ap.add_argument("--originals-manifest", type=Path)
    ap.add_argument("--profile", choices=sorted(cap.PROFILES))
    ap.add_argument("--only", help="Comma-separated prop IDs")
    ap.add_argument("--attempts", type=int)
    ap.add_argument("--max-factor", type=float)
    ap.add_argument("--per-studio", type=int)
    ap.add_argument("--fixed", help="Comma-separated prop IDs framed once, no closed loop")
    ap.add_argument("--frames", type=int, help="Frames per shot (default: 1 under freeze, else 3)")
    ap.add_argument("--settle", type=float, help="Seconds to settle after camera_set (default: 0.25)")
    ap.add_argument(
        "--no-in-place-swap",
        action="store_true",
        help="Reload the white studio instead of swapping Blocking Volume materials in place",
    )
    ap.add_argument(
        "--freeze-ms",
        type=int,
        help=f"Pin editor clock at this ms before load (default {DEFAULT_FREEZE_MS} unless --no-freeze or config)",
    )
    ap.add_argument("--no-freeze", action="store_true", help="Disable editor_anim_freeze clock pinning")

    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    sub.add_parser("carrier")
    sub.add_parser("profile").add_argument("action", choices=("set", "restore"))
    sub.add_parser("calibrate")
    sub.add_parser("plates").add_argument("backdrop", choices=("black", "white"))
    ld = sub.add_parser("load")
    ld.add_argument("batch", type=int)
    ld.add_argument("backdrop", choices=("black", "white"))
    sh = sub.add_parser("shoot")
    sh.add_argument("batch", type=int)
    sh.add_argument("backdrop", choices=("black", "white", "both"))
    sa = sub.add_parser("shoot-all")
    sa.add_argument("--batches", help="Comma-separated batch indices (default: all batches in plan.json)")
    sub.add_parser("matte").add_argument("batch", type=int, nargs="?")
    sub.add_parser("review").add_argument("runs", type=Path, nargs="*")
    bx = sub.add_parser("boxes")
    bx.add_argument("run", type=Path)
    bx.add_argument("slugs")
    rt = sub.add_parser("retry")
    rt.add_argument("run", type=Path, nargs="?")
    rt.add_argument("--into", type=Path)
    ex = sub.add_parser("export")
    ex.add_argument("--retry", type=Path, action="append", default=[])
    ap_cmd = sub.add_parser("apply")
    ap_cmd.add_argument("--no-descriptions", action="store_true")
    ap_cmd.add_argument("--no-icons", action="store_true")
    sub.add_parser("verify")
    sub.add_parser("restore")

    a = ap.parse_args(argv)
    if a.cmd == "apply":
        if not a.mod_dir:
            raise SystemExit("--mod-dir is required for apply")
        spec = prop_mod.load_prop_pack(a.manifest)
        res = prop_mod.apply_pack_updates(
            a.mod_dir, spec,
            icons_dir=a.icons_dir,
            update_descriptions=not a.no_descriptions,
            update_icons=not a.no_icons,
        )
        print(json.dumps(res, indent=2))
        return 0

    split = lambda v: v.split(",") if v else None  # noqa: E731
    cfg = cap.load_config(
        a.config,
        run_dir=a.run_dir,
        base_rawmap=a.base_rawmap,
        originals_manifest=a.originals_manifest,
        profile=a.profile,
        only=split(a.only),
        attempts=a.attempts,
        max_factor=a.max_factor,
        per_studio=a.per_studio,
        fixed=split(a.fixed),
        frames=a.frames,
        settle=a.settle,
        in_place_swap=False if a.no_in_place_swap else None,
        freeze_ms=None if a.no_freeze else a.freeze_ms,
        no_freeze=True if a.no_freeze else None,
    )
    if a.no_freeze:
        cfg = replace(cfg, freeze_ms=None, no_freeze=True)
    elif cfg.freeze_ms is None and not cfg.no_freeze:
        cfg = replace(cfg, freeze_ms=DEFAULT_FREEZE_MS)

    if a.cmd == "plan":
        plan_pack(cfg, a.manifest, a.mod_dir)
    elif a.cmd == "carrier":
        cap.carrier(cfg)
    elif a.cmd == "profile":
        cap.profile(cfg, a.action)
    elif a.cmd == "calibrate":
        cap.calibrate(cfg)
    elif a.cmd == "plates":
        cap.plates(cfg, a.backdrop)
    elif a.cmd == "load":
        cap.load_studio(cfg, cap.client(cfg, "load-transport.jsonl"), a.batch, a.backdrop)
    elif a.cmd == "shoot":
        if a.backdrop == "both":
            cap.shoot_pair(cfg, a.batch)
        else:
            cap.shoot(cfg, a.batch, a.backdrop)
    elif a.cmd == "shoot-all":
        batches = [int(x) for x in a.batches.split(",")] if a.batches else None
        cap.shoot_all(cfg, batches=batches)
    elif a.cmd == "matte":
        cap.matte(cfg, a.batch)
    elif a.cmd == "review":
        cap.review(cfg, a.runs)
    elif a.cmd == "boxes":
        cap.boxes(a.run, a.slugs.split(","))
    elif a.cmd == "retry":
        retry_pack(cfg, a.manifest, a.mod_dir, a.run, a.into)
    elif a.cmd == "export":
        result = export_pack_icons(cfg, a.manifest, icons_dir=a.icons_dir, retries=a.retry)
        return int(bool(result["problems"]))
    elif a.cmd == "verify":
        cap.verify(cfg)
    elif a.cmd == "restore":
        cap.restore(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
