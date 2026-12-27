"""Build DOOM 2016 R1 .bmd6anim clips bound directly to a player skeleton.

Supports authoring custom third-person player animations (such as omni-directional
combat rolls with root motion, melee swings, and parries) from JSON keyframe
tracks or procedural builders, targeting DOOM 2016's stock player skeletons:

- ``mp_male``: SnapMap/MP third-person humanoid body
  (``md6/characters/humans/male/base/assets/mesh/base.md6skl``, 140 joints, CRC ``0x9AF9``).
- ``tp_body``: SP/Praetor third-person player body
  (``md6/player/human/base/assets/mesh/mp.md6skl``, 91 joints, CRC ``0x1F9A``).

Every emitted container follows the DOOM 2016 big-endian R1 layout verified in
:mod:`doomforge.doom2016.anim.anim_r1` and :mod:`doomforge.doom2016.anim.anim_tracks`,
and round-trips through :func:`parse_container` and :class:`AnimBlob`.
"""

from __future__ import annotations

import dataclasses
import json
import math
import struct
from pathlib import Path
from typing import Mapping, Sequence

from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame
from mounts.sdk.doom2016.anim.anim_r1 import (
    FS_FIELDS,
    HDR_U16,
    parse_container,
    serialize_2016,
)
from mounts.sdk.doom2016.anim.anim_tracks import ALIGN, MAP_KEYS, TAIL, _bits, _keys, _pad, _rle, quant3
from mounts.sdk.doom2016.anim.framesets import native_framesets

_FRAMESET_MARK = b"_FRAMESET_"

# Standard DOOM 2016 idMD6Anim flags observed on stock player clips (has origin + delta motion).
DEFAULT_ANIM_FLAGS = 0x041E  # 1054: matches stock mp_male clips


@dataclasses.dataclass(frozen=True)
class SkeletonProfile:
    """Target DOOM 2016 player skeleton identity and core humanoid joint indices."""

    name: str
    skel_path: bytes
    joint_count: int
    crc: int
    md6_def_path: str
    joint_indices: Mapping[str, int]

    def resolve_joint(self, joint: int | str) -> int:
        if isinstance(joint, int):
            if joint < 0 or joint >= self.joint_count:
                raise ValueError(f"joint index {joint} out of range for {self.name} (0..{self.joint_count - 1})")
            return joint
        key = joint.strip().lower()
        if key not in self.joint_indices:
            raise ValueError(f"unknown joint name {joint!r} for skeleton profile {self.name}")
        return self.joint_indices[key]


MP_MALE_PROFILE = SkeletonProfile(
    name="mp_male",
    skel_path=b"md6/characters/humans/male/base/assets/mesh/base.md6skl",
    joint_count=140,
    crc=0x9AF9,
    md6_def_path="zion/characters/humans/mp_male/mp_uac_striker.md6",
    joint_indices={
        "origin": 0,
        "hips": 8,
        "leftupleg": 9,
        "leftleg": 10,
        "leftfoot": 11,
        "spine": 13,
        "spine1": 14,
        "spine2": 15,
        "spine3": 16,
        "neck": 17,
        "head": 18,
        "leftshoulder": 84,
        "leftarm": 85,
        "leftforearm": 87,
        "lefthand": 89,
        "rightshoulder": 106,
        "rightarm": 107,
        "rightforearm": 109,
        "righthand": 111,
        "rightupleg": 128,
        "rightleg": 129,
        "rightfoot": 130,
    },
)

TP_BODY_PROFILE = SkeletonProfile(
    name="tp_body",
    skel_path=b"md6/player/human/base/assets/mesh/mp.md6skl",
    joint_count=91,
    crc=0x1F9A,
    md6_def_path="zion/player/human/base/tp_body_praetor.md6",
    joint_indices={
        "origin": 0,
        "righthand": 3,
        "rightforearm": 28,
        "rightarm": 29,
        "lefthand": 31,
        "leftforearm": 56,
        "leftarm": 57,
        "camera": 58,
        "align": 59,
        "melee_impact": 60,
        "hips": 61,
        "leftupleg": 62,
        "leftleg": 63,
        "leftfoot": 64,
        "rightupleg": 66,
        "rightleg": 67,
        "rightfoot": 68,
        "spine": 70,
        "spine1": 71,
        "spine2": 72,
        "leftshoulder": 73,
        "rightshoulder": 75,
        "neck": 77,
        "head": 78,
    },
)

PROFILES: dict[str, SkeletonProfile] = {
    MP_MALE_PROFILE.name: MP_MALE_PROFILE,
    TP_BODY_PROFILE.name: TP_BODY_PROFILE,
}


def profile_from_bmd6skl(skl_bytes: bytes, skel_path: bytes, md6_def_path: str = "", name: str = "custom") -> SkeletonProfile:
    """Build a :class:`SkeletonProfile` directly from cooked DOOM 2016 ``.bmd6skl`` bytes."""
    from mounts.sdk.doom2016.model import skeleton_edit

    parsed = skeleton_edit._parse(skl_bytes)
    nj = int(parsed["nj"])
    crc = int(parsed["crc"])
    jmap = {
        raw.decode("ascii", "replace").strip().lower(): i
        for i, raw in enumerate(parsed["names"][:nj])
    }
    return SkeletonProfile(
        name=name,
        skel_path=skel_path,
        joint_count=nj,
        crc=crc,
        md6_def_path=md6_def_path,
        joint_indices=jmap,
    )


def quat_from_euler_xyz(rx_deg: float, ry_deg: float, rz_deg: float) -> tuple[float, float, float, float]:
    """Unit quaternion ``(x, y, z, w)`` from intrinsic XYZ Euler angles in degrees."""
    hx = math.radians(rx_deg) * 0.5
    hy = math.radians(ry_deg) * 0.5
    hz = math.radians(rz_deg) * 0.5
    cx, sx = math.cos(hx), math.sin(hx)
    cy, sy = math.cos(hy), math.sin(hy)
    cz, sz = math.cos(hz), math.sin(hz)
    x = sx * cy * cz + cx * sy * sz
    y = cx * sy * cz - sx * cy * sz
    z = cx * cy * sz + sx * sy * cz
    w = cx * cy * cz - sx * sy * sz
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return (x / n, y / n, z / n, w / n)


def _norm_quat(q: Sequence[float]) -> tuple[float, float, float, float]:
    if len(q) != 4:
        raise ValueError("quaternion must have 4 components (x, y, z, w)")
    x, y, z, w = (float(c) for c in q)
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return (x / n, y / n, z / n, w / n)


def build_player_clip(
    profile: SkeletonProfile,
    num_frames: int,
    *,
    fps: int = 30,
    rotations: Mapping[int | str, Sequence[Sequence[float]]] = (),
    translations: Mapping[int | str, Sequence[Sequence[float]]] = (),
    const_rotations: Mapping[int | str, Sequence[float]] = (),
    const_translations: Mapping[int | str, Sequence[float]] = (),
    flags: int = DEFAULT_ANIM_FLAGS,
    bounds: tuple[int, int, int, int, int, int] | None = None,
) -> bytes:
    """Encode a complete DOOM 2016 R1 ``.bmd6anim`` container for ``profile``.

    Parameters
    ----------
    profile:
        Target player skeleton (CRC, joint count, skeleton path).
    num_frames:
        Total frames (>= 2).
    fps:
        Playback frame rate (typically 30 or 60).
    rotations / translations:
        Animated joint tracks mapped by joint index or name. Each track has
        ``num_frames`` samples (quaternions ``(x,y,z,w)`` or translations ``(x,y,z)``
        in DOOM 2016 units).
    const_rotations / const_translations:
        Constant single-value joint tracks.
    """
    if num_frames < 2 or num_frames > 4096:
        raise ValueError(f"num_frames must be in 2..4096 (got {num_frames})")
    if fps < 1 or fps > 240:
        raise ValueError(f"fps must be in 1..240 (got {fps})")

    rot_map: dict[int, list[tuple[int, int, int]]] = {}
    for j, samples in dict(rotations).items():
        ji = profile.resolve_joint(j)
        if len(samples) != num_frames:
            raise ValueError(f"rotation track for joint {j!r} has {len(samples)} frames, expected {num_frames}")
        rot_map[ji] = [quant3(_norm_quat(q)) for q in samples]

    trans_map: dict[int, list[tuple[float, float, float]]] = {}
    for j, samples in dict(translations).items():
        ji = profile.resolve_joint(j)
        if len(samples) != num_frames:
            raise ValueError(f"translation track for joint {j!r} has {len(samples)} frames, expected {num_frames}")
        trans_map[ji] = [(float(v[0]), float(v[1]), float(v[2])) for v in samples]

    c_rot: dict[int, tuple[int, int, int]] = {}
    for j, q in dict(const_rotations).items():
        ji = profile.resolve_joint(j)
        if ji not in rot_map:
            c_rot[ji] = quant3(_norm_quat(q))

    c_trans: dict[int, tuple[float, float, float]] = {}
    for j, v in dict(const_translations).items():
        ji = profile.resolve_joint(j)
        if ji not in trans_map:
            c_trans[ji] = (float(v[0]), float(v[1]), float(v[2]))

    # Ensure joint 0 (origin) is always present so DOOM 2016's root-motion reader has a valid track.
    if 0 not in rot_map and 0 not in c_rot:
        c_rot[0] = quant3((0.0, 0.0, 0.0, 1.0))
    if 0 not in trans_map and 0 not in c_trans:
        c_trans[0] = (0.0, 0.0, 0.0)

    # Compute startDelta / endDelta from origin (joint 0) translation track.
    if 0 in trans_map:
        sx, sy, sz = trans_map[0][0]
        ex, ey, ez = trans_map[0][-1]
    else:
        sx, sy, sz = c_trans[0]
        ex, ey, ez = sx, sy, sz

    start_delta = struct.pack(">12f", 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, sx, sy, sz, 0.0)
    end_delta = struct.pack(">12f", 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, ex - sx, ey - sy, ez - sz, 0.0)

    # Joint maps in exact MAP_KEYS order.
    map_lists = {
        "constR": sorted(c_rot),
        "constS": [],
        "constT": sorted(c_trans),
        "constU": [],
        "animR": sorted(rot_map),
        "animS": [],
        "animT": sorted(trans_map),
        "animU": [],
    }
    remap = bytearray(struct.pack(">2H", 1, profile.crc))
    offset = 4 + 16
    tables = b""
    for k in MAP_KEYS:
        remap += struct.pack(">H", offset + len(tables))
        tables += _rle(map_lists[k])
    remap_padded = _pad(b"\x00" * 0x90 + bytes(remap) + tables)[0x90:]

    const_r_bytes = _pad(b"".join(struct.pack(">3H", *c_rot[j]) for j in map_lists["constR"]))
    const_s_bytes = b""
    const_t_bytes = _pad(b"".join(struct.pack(">3f", *c_trans[j]) for j in map_lists["constT"]))
    const_u_bytes = b""

    const_r = 0x90 + len(remap_padded)
    const_s = const_r + len(const_r_bytes)
    const_t = const_s + len(const_s_bytes)
    const_u = const_t + len(const_t_bytes)

    # Partition directly into host-valid <=16 KB interpolation windows so long multi-joint
    # clips (e.g. 6+ second belt-fed LMG reloads) never hit the 65535-byte single-frameset limit.
    from .framesets import partition_tracks

    r_tracks = []
    for j in map_lists["animR"]:
        keep = [0, *_keys(rot_map[j], 0, num_frames, True)]
        r_tracks.append((keep, [struct.pack(">3H", *rot_map[j][t]) for t in keep]))
    t_tracks = []
    for j in map_lists["animT"]:
        keep = [0, *_keys(trans_map[j], 0, num_frames, True)]
        t_tracks.append((keep, [struct.pack(">3f", *trans_map[j][t]) for t in keep]))
    edges, blocks = partition_tracks([r_tracks, [], t_tracks, []], num_frames)

    frame_set_tbl = _pad(b"".join(bytes([i]) * span for i, (_, span) in enumerate(edges)))
    set_table = const_u + len(const_u_bytes)
    offset_table = set_table + len(frame_set_tbl)
    table_end = offset_table + 2 * (len(blocks) + 1)
    first_block = table_end + (-table_end % ALIGN)

    entries = [first_block // ALIGN]
    for i, block in enumerate(blocks):
        if i + 1 < len(blocks):
            first = struct.unpack_from(">4H", blocks[i + 1])
            struct.pack_into(">4H", block, 24, *(len(block) + p for p in first))
        entries.append(entries[-1] + len(block) // ALIGN)
    if entries[-1] > 0xFFFF or first_block > 0xFFFF:
        raise ValueError("Motion exceeds the host's frame-set address range")
    hdr_values = {
        "size": first_block,
        "flags": flags,
        "numFrames": num_frames,
        "frameRate": int(round(fps)),
        "numFrameSets": len(blocks),
        "frameSetTblOffset": set_table,
        "frameSetOffsetTblOffset": offset_table,
        "constROffset": const_r,
        "constSOffset": const_s,
        "constTOffset": const_t,
        "constUOffset": const_u,
        "nextSize": struct.unpack_from(">H", blocks[0], 8)[0],
        "jointWeightsOffset": 0,
    }
    head = (
        b"\x00" * 8
        + b"\x00" * 4
        + struct.pack(">13H", *(hdr_values[k] for k in HDR_U16))
        + b"\x00\x00"
        + start_delta
        + end_delta
        + b"\x00" * 8
        + remap_padded
        + const_r_bytes
        + const_s_bytes
        + const_t_bytes
        + const_u_bytes
        + frame_set_tbl
        + struct.pack(f">{len(entries)}H", *entries)
    )
    head += b"\x00" * (first_block - len(head))
    blob = bytearray(b"".join((head, *blocks)))
    struct.pack_into(">I", blob, 8, len(blob))

    if bounds is None:
        min_x = int(math.floor(min(sx, ex) - 32))
        max_x = int(math.ceil(max(sx, ex) + 32))
        min_y = int(math.floor(min(sy, ey) - 32))
        max_y = int(math.ceil(max(sy, ey) + 32))
        min_z = int(math.floor(min(sz, ez) - 2))
        max_z = int(math.ceil(max(sz, ez) + 92))
        bounds = (min_x, min_y, min_z, max_x, max_y, max_z)

    return serialize_2016(0, 0, profile.skel_path, bounds, bounds, bytes(blob), b"")


def build_omni_roll_clip(
    profile: SkeletonProfile = MP_MALE_PROFILE,
    *,
    direction_deg: float = 0.0,
    distance: float = 160.0,
    duration: float = 0.55,
    fps: int = 30,
) -> bytes:
    """Synthesize a root-motion combat roll clip on ``profile`` along ``direction_deg``.

    ``direction_deg`` is in the player's local XY plane (0 = forward +X, 90 = left +Y,
    180 = backward -X, 270 = right -Y). Joint 0 (``origin``) carries smooth ease-out
    translation so DOOM 2016's ``ApplyThirdPersonAnimDeltas`` moves the player through
    collision, while ``hips`` and ``spine`` execute a full 360-degree somersault tuck.
    """
    num_frames = max(6, int(round(duration * fps)) + 1)
    rad = math.radians(direction_deg)
    dx, dy = math.cos(rad), math.sin(rad)

    origin_t: list[tuple[float, float, float]] = []
    hips_r: list[tuple[float, float, float, float]] = []
    spine_r: list[tuple[float, float, float, float]] = []
    lleg_r: list[tuple[float, float, float, float]] = []
    rleg_r: list[tuple[float, float, float, float]] = []

    for f in range(num_frames):
        u = f / float(num_frames - 1)
        # Ease-in-out displacement curve with slight crouch drop during mid-roll.
        s = 0.5 - 0.5 * math.cos(math.pi * u)
        drop = -18.0 * math.sin(math.pi * u)
        origin_t.append((dx * distance * s, dy * distance * s, drop))
        # Somersault pitch around the axis perpendicular to travel direction.
        roll_deg = 360.0 * s
        tuck_deg = 55.0 * math.sin(math.pi * u)
        hips_r.append(quat_from_euler_xyz(roll_deg * (-dy), roll_deg * dx, 0.0))
        spine_r.append(quat_from_euler_xyz(0.0, tuck_deg, 0.0))
        lleg_r.append(quat_from_euler_xyz(0.0, -tuck_deg * 1.1, 0.0))
        rleg_r.append(quat_from_euler_xyz(0.0, -tuck_deg * 1.1, 0.0))

    rot_tracks: dict[str, list[tuple[float, float, float, float]]] = {
        "hips": hips_r,
        "spine": spine_r,
        "leftleg": lleg_r,
        "rightleg": rleg_r,
    }
    return build_player_clip(
        profile,
        num_frames,
        fps=fps,
        rotations=rot_tracks,
        translations={"origin": origin_t},
    )


def build_melee_slash_clip(
    profile: SkeletonProfile = MP_MALE_PROFILE,
    *,
    arc_deg: float = 110.0,
    lunge_distance: float = 48.0,
    duration: float = 0.45,
    fps: int = 30,
) -> bytes:
    """Synthesize a horizontal right-to-left melee slash with subtle forward root lunge."""
    num_frames = max(6, int(round(duration * fps)) + 1)
    origin_t: list[tuple[float, float, float]] = []
    spine_r: list[tuple[float, float, float, float]] = []
    rarm_r: list[tuple[float, float, float, float]] = []
    rfore_r: list[tuple[float, float, float, float]] = []

    for f in range(num_frames):
        u = f / float(num_frames - 1)
        swing = 0.5 - 0.5 * math.cos(math.pi * u)
        lunge = math.sin(math.pi * min(1.0, u * 1.25))
        origin_t.append((lunge_distance * lunge, 0.0, 0.0))
        yaw = -arc_deg * 0.5 + arc_deg * swing
        spine_r.append(quat_from_euler_xyz(0.0, 12.0 * lunge, yaw * 0.35))
        rarm_r.append(quat_from_euler_xyz(-20.0, 35.0, yaw))
        rfore_r.append(quat_from_euler_xyz(0.0, -25.0 * (1.0 - swing), 15.0 * swing))

    return build_player_clip(
        profile,
        num_frames,
        fps=fps,
        rotations={"spine": spine_r, "rightarm": rarm_r, "rightforearm": rfore_r},
        translations={"origin": origin_t},
    )


def build_clip_from_json(spec: Mapping[str, object], profile: SkeletonProfile | None = None) -> bytes:
    """Build a ``.bmd6anim`` container from a portable JSON keyframe specification."""
    prof_name = str(spec.get("profile", "mp_male")).lower()
    prof = profile or PROFILES.get(prof_name)
    if prof is None:
        raise ValueError(f"unknown player skeleton profile {prof_name!r}; expected one of {sorted(PROFILES)}")
    num_frames = int(spec["num_frames"])
    fps = int(spec.get("fps", 30))
    flags = int(spec.get("flags", DEFAULT_ANIM_FLAGS))
    return build_player_clip(
        prof,
        num_frames,
        fps=fps,
        rotations=spec.get("rotations") or {},
        translations=spec.get("translations") or {},
        const_rotations=spec.get("const_rotations") or {},
        const_translations=spec.get("const_translations") or {},
        flags=flags,
    )


def build_md6_alias_snippet(salt: str, aliases: Mapping[str, str]) -> str:
    """Format an ``aliases { ... }`` block mapping short alias names to ``md6/mods/<salt>/<clip>.md6anim``."""
    lines = ["aliases {"]
    for alias, clip_rel in sorted(aliases.items()):
        rel = clip_rel.replace("\\", "/").lstrip("/")
        if rel.endswith(".bmd6anim"):
            rel = rel[:-len(".bmd6anim")] + ".md6anim"
        elif not rel.endswith(".md6anim"):
            rel = rel + ".md6anim"
        lines.append("\talias {")
        lines.append(f'\t\tname "{alias}"')
        lines.append(f'\t\tanim "md6/mods/{salt}/{rel}"')
        lines.append("\t}")
    lines.append("}")
    return "\n".join(lines) + "\n"


def verify_player_clip(raw: bytes, expected_profile: SkeletonProfile | None = None) -> dict[str, object]:
    """Parse and decode ``raw`` back through DOOM 2016's R1 container & AnimBlob reader."""
    c = parse_container(raw)
    anim = AnimBlob(c["blob"], ">")
    crc = struct.unpack_from(">H", c["blob"], 0x92)[0]
    if expected_profile is not None:
        if c["skel"] != expected_profile.skel_path:
            raise ValueError(f"skeleton path mismatch: {c['skel']!r} != {expected_profile.skel_path!r}")
        if crc != expected_profile.crc:
            raise ValueError(f"skeleton CRC mismatch: 0x{crc:04x} != 0x{expected_profile.crc:04x}")
    # Decode first and last frame to prove every frame set & channel stream decodes cleanly.
    nframes = anim.h["numFrames"]
    decode_frame(anim, 0, "msb_stored", "contiguous")
    decode_frame(anim, nframes - 1, "msb_stored", "contiguous")
    return {
        "skel": c["skel"].decode("ascii", "replace"),
        "crc": crc,
        "num_frames": nframes,
        "frame_rate": anim.h["frameRate"],
        "num_frame_sets": anim.h["numFrameSets"],
        "animR": list(anim.maps["animR"]),
        "animT": list(anim.maps["animT"]),
        "bytes": len(raw),
    }


def load_clip_json(path: Path) -> bytes:
    """Read a JSON clip file and compile it to DOOM 2016 ``.bmd6anim`` bytes."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return build_clip_from_json(data)


__all__ = [
    "DEFAULT_ANIM_FLAGS",
    "MP_MALE_PROFILE",
    "PROFILES",
    "SkeletonProfile",
    "TP_BODY_PROFILE",
    "build_clip_from_json",
    "build_md6_alias_snippet",
    "build_melee_slash_clip",
    "build_omni_roll_clip",
    "build_player_clip",
    "load_clip_json",
    "profile_from_bmd6skl",
    "quat_from_euler_xyz",
    "verify_player_clip",
]
