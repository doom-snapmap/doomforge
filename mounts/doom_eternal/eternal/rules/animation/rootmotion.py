"""Per-clip root displacement of converted clips (DOOM 2016 units), with an
independent Eternal-side decode for the cross-check.

Root motion in both engines is the ``origin`` joint (joint 0) channel; a node
whose ``delta`` is DELTA_DEFAULT / DELTA_FULL* moves the entity by that
channel.  For each clip this measures, from the decoded frames:

* start-to-end translation of the origin (x forward, y left, z up; units),
  planar distance, path length, mean planar speed (units/s) over the clip's
  duration at its own frame rate;
* origin yaw change (degrees, positive = left/counter-clockwise);
* the header end delta (translation and yaw), which 2016 stock clips keep
  equal to the origin's last frame (cyberdemon walkforward: 220 units, both);
* the same quantities decoded from the Eternal source bytes (metres x
  UNITS_PER_METRE, doomforge.doom2016.units) and the largest difference.
"""
from __future__ import annotations

import math
import struct

from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame, dequant3, engine_view_2016
from mounts.doom_eternal.eternal.rules.model.animation import _parse_eternal_normalized_bytes

from mounts.sdk.doom2016.units import UNITS_PER_METRE
READING, LAYOUT = "msb_stored", "contiguous"


def _yaw(q) -> float:
    x, y, z, w = q
    return math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))


def _origin_track(blob: AnimBlob, scale: float):
    n = blob.h["numFrames"]
    const_t = None
    if 0 in blob.maps["constT"]:
        i = blob.maps["constT"].index(0)
        const_t = [v * scale for v in blob.constT[3 * i:3 * i + 3]]
    const_r = None
    if 0 in blob.maps["constR"]:
        i = blob.maps["constR"].index(0)
        const_r = dequant3(*blob.constR[3 * i:3 * i + 3])[0]
    ts, rs = [], []
    for f in range(n):
        r, t = decode_frame(blob, f, READING, LAYOUT)
        ts.append([v * scale for v in t[0]] if 0 in t else (const_t or [0.0, 0.0, 0.0]))
        rs.append(r[0] if 0 in r else (const_r or [0.0, 0.0, 0.0, 1.0]))
    return ts, rs


def _measure(ts, rs, rate):
    n = len(ts)
    d = [ts[-1][k] - ts[0][k] for k in range(3)]
    path = sum(math.dist(ts[i][:2], ts[i - 1][:2]) for i in range(1, n))
    dur = (n - 1) / rate if rate else 0.0
    yaw = _yaw(rs[-1]) - _yaw(rs[0])
    yaw = (yaw + 180.0) % 360.0 - 180.0
    return {
        "dx": d[0], "dy": d[1], "dz": d[2],
        "planar": math.hypot(d[0], d[1]),
        "path": path,
        "duration_s": dur,
        "speed_in_s": (math.hypot(d[0], d[1]) / dur) if dur else 0.0,
        "yaw_deg": yaw,
        "max_height": max(t[2] for t in ts),
        "min_height": min(t[2] for t in ts),
    }


def measure_clip(converted_path: str, eternal_bytes: bytes | None = None) -> dict:
    out = engine_view_2016(converted_path)
    rate = out.h["frameRate"]
    ts, rs = _origin_track(out, 1.0)
    m = _measure(ts, rs, rate)
    m["frames"] = out.h["numFrames"]
    m["rate"] = rate
    ed = struct.unpack_from(">12f", out.b, 0x58)
    m["header_end"] = {"dx": ed[8], "dy": ed[9], "dz": ed[10], "yaw_deg": _yaw(ed[0:4])}
    m["header_vs_track"] = max(abs(ed[8] - ts[-1][0]), abs(ed[9] - ts[-1][1]), abs(ed[10] - ts[-1][2]))
    if eternal_bytes is not None:
        e = _parse_eternal_normalized_bytes(eternal_bytes)
        eb = AnimBlob(e["blob"], "<")
        ets, ers = _origin_track(eb, UNITS_PER_METRE)
        em = _measure(ets, ers, eb.h["frameRate"])
        m["eternal"] = {k: em[k] for k in ("dx", "dy", "dz", "yaw_deg", "speed_in_s")}
        m["eternal_vs_2016"] = max(abs(em[k] - m[k]) for k in ("dx", "dy", "dz", "path"))
        m["eternal_yaw_diff"] = abs(em["yaw_deg"] - m["yaw_deg"])
    return m
