"""Turn-in-place clips the 2016 engine can select: the demon's own Eternal turn
clips with the origin joint's planar travel removed.

Why (shared Ghidra, Vulkan 13954591; work/TY15/REPORT.md): a step-transition
turn is chosen by the obstacle-avoidance anim query (FUN_141ad9e90).  Each
candidate clip enters it as its origin joint's end yaw and planar end
translation (node data cache, FUN_140487b40; obstacleAnim_t built in
FUN_1404f59b0).  Two tests reject a clip that travels:

* a turn ordered as a move (``ssaction_MoveToPoint`` to the demon's own
  origin, the product's ``face(position)``; move FSM FUN_140518720 ->
  FUN_1404fc0b0 with transition type 3) sets query flag 0x20, and the clip is
  rejected as ``AnimationOvershoot`` when its planar travel exceeds 1.3 x
  max(1, distance to the goal + arrival radius) -- with the product's 0.1 unit
  tolerance, 1.3 units;
* every turn (also the idle turn of FUN_140516850 -> FUN_1404fbd20) sweeps
  the clip's root path from the demon's position against the avoidance
  obstacles (FUN_141adabe0 / FUN_141a145c0, 12 tries at 5 degree steps); a
  zero-length path never fails, a 56 unit step near any obstacle does, and the
  failure is silent unless ``ai_debugAnimQueries`` names the entity.

Every stock step-transition turn clip of the Baron, Mancubus and Revenant
ends with 0 to 9 units of travel; the demon's six travel 13 to 56 units.  The
faithful construction keeps the demon's own clips (rotation, every other
joint, frame events, timing) and removes only the origin joint's planar x/y
translation (track keys and the header start/end deltas), so the engine turns
the entity in place by the clip's own end yaw.  The body keeps its Eternal
stepping motion relative to the origin; the feet may slide by the removed
travel.  The vertical (z) channel is kept.
"""
from __future__ import annotations

import struct

from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, channel_keys
from mounts.sdk.doom2016.anim.anim_r1 import MAGIC

READING, LAYOUT = "msb_stored", "contiguous"
HEADER_START_DELTA, HEADER_END_DELTA = 0x28, 0x58   # 12 floats each: quat, scale+pad, translation+pad
ORIGIN_JOINT = 0


def _blob_offset(body: bytes) -> int:
    if body[:4] != MAGIC:
        raise ValueError("not a 2016 md6anim container")
    name_len = int.from_bytes(body[0x0C:0x10], "little")
    return 0x10 + name_len + 24 + 4          # name, two 6 x int16 bound sets, blob size


def origin_planar_travel(body: bytes) -> float:
    """The header end delta's planar translation (units) of a 2016 clip."""
    off = _blob_offset(body)
    ed = struct.unpack_from(">12f", body, off + HEADER_END_DELTA)
    return (ed[8] ** 2 + ed[9] ** 2) ** 0.5


def remove_origin_travel(body: bytes) -> tuple[bytes, dict]:
    """Return ``body`` (a 2016 md6anim container) with the origin joint's x/y
    translation zeroed in every key and in the header deltas, and a report."""
    off = _blob_offset(body)
    size = struct.unpack_from(">I", body, off - 4)[0]
    blob = bytes(body[off:off + size])
    anim = AnimBlob(blob, ">")
    out = bytearray(body)
    report = {"keys_zeroed": 0, "const": False, "end_before": None}

    ed = struct.unpack_from(">12f", out, off + HEADER_END_DELTA)
    report["end_before"] = [round(ed[8], 3), round(ed[9], 3), round(ed[10], 3)]
    for hdr in (HEADER_START_DELTA, HEADER_END_DELTA):
        struct.pack_into(">2f", out, off + hdr + 8 * 4, 0.0, 0.0)

    if ORIGIN_JOINT in anim.maps["constT"]:
        i = anim.maps["constT"].index(ORIGIN_JOINT)
        struct.pack_into(">2f", out, off + anim.h["constTOffset"] + 12 * i, 0.0, 0.0)
        report["const"] = True
    if ORIGIN_JOINT in anim.maps["animT"]:
        ordinal = anim.maps["animT"].index(ORIGIN_JOINT)
        count = len(anim.maps["animT"])
        for fs in anim.fs:
            struct.pack_into(">2f", out, off + fs["base"] + fs["firstT"] + 12 * ordinal, 0.0, 0.0)
            report["keys_zeroed"] += 1
            _positions, entries, _total = channel_keys(fs, "T", READING, LAYOUT, count)
            for tag in entries[ordinal]:
                struct.pack_into(">2f", out, off + fs["base"] + fs["rangeT"] + 12 * tag, 0.0, 0.0)
                report["keys_zeroed"] += 1
    return bytes(out), report


def step_turn_clips(index: dict) -> set[str]:
    """Eternal clip paths played by a ``stepTransition`` node (``node_index``)."""
    return {a for n in index["nodes"].values() if n.get("stepTransition") for a in n["aliases"]}
