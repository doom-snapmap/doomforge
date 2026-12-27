"""Made-up skeletons and clips for the leg rig tests (no game data): a cooked 2016 skeleton written through the
editor's own serializer, and an empty 2016 clip written by the container's layout rules."""
from __future__ import annotations

import math
import struct

from mounts.sdk.doom2016.model import skeleton_edit as SE
from mounts.sdk.doom2016.anim.anim_r1 import MAGIC, serialize_2016
from mounts.sdk.doom2016.model import md6_codec as M


def quat(axis, degrees):
    n = math.sqrt(sum(c * c for c in axis))
    s = math.sin(math.radians(degrees) / 2) / n
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(math.radians(degrees) / 2))


def cooked_skeleton(joints, tables=2, last_child=False):
    """joints: (name, parent index, local quaternion, local translation) each."""
    nj = len(joints)
    pj = (nj + 7) & ~7
    ident = struct.pack(">4f", 0, 0, 0, 1)
    state = {
        "prefix": M.MD6SKL_MAGIC + b"\x52\x44\xb4\x20", "nj": nj, "nc": 0, "crc": 0x1234, "pc": 0,
        "header_tail": b"\x00" * 14,
        "quat": [struct.pack(">4f", *j[2]) for j in joints] + [ident] * (pj - nj),
        "scale": [struct.pack(">3f", 1, 1, 1)] * pj,
        "trans": [struct.pack(">3f", *j[3]) for j in joints] + [struct.pack(">3f", 0, 0, 0)] * (pj - nj),
        "user_defaults": b"",
        "parent": [struct.pack(">h", j[1]) for j in joints] + [b"\xff\xff"] * (pj - nj),
        "extra": [b"\x00\x00"] * pj if last_child else None,
        "handle": [b"\xff\xff"] * pj, "user_handles": b"",
        "weights": {100 + 100 * k: bytearray([255 if k == 0 else (i % 2) * 255 for i in range(nj)] + [0] * (pj - nj))
                    for k in range(tables)},
        "jw": [100 + 100 * k for k in range(tables)] + [9000] * (8 - tables), "uw": [9000] * 8, "user_weights": b"",
        "inverse": [struct.pack(">12f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)] * pj,
        "names": [j[0].encode() for j in joints] + [b""] * (pj - nj), "channel_names": [], "rest": M.MD6SKL_MAGIC,
    }
    return SE._serialize(state)


def biped(prefix=("leg_upper", "leg_lower", "leg_foot", "leg_ball"), last_child=True, waist="hips", knee=40.0):
    """origin > hips > two legs of thigh, shin, foot, ball (knees bent ``knee`` degrees in the base pose, the side the
    clips of :func:`posed_clip` bend them; a negative ``knee`` bends them backwards), plus a spine joint."""
    joints = [("origin", -1, (0, 0, 0, 1), (0, 0, 0)), (waist, 0, quat((0, 0, 1), 5), (0, 0, 60)),
              ("spine", 1, (0, 0, 0, 1), (0, 0, 10))]
    for side, y in (("lf", 9.0), ("rt", -9.0)):
        base = len(joints)
        joints += [("%s_%s" % (prefix[0], side), 1, quat((0, 1, 0), 160), (0, y, 0)),
                   ("%s_%s" % (prefix[1], side), base, quat((0, 1, 0), knee), (0, 0, 30)),
                   ("%s_%s" % (prefix[2], side), base + 1, quat((0, 1, 0), -20), (0, 0, 28)),
                   ("%s_%s" % (prefix[3], side), base + 2, (0, 0, 0, 1), (6, 0, 2))]
    return cooked_skeleton(joints, last_child=last_child)


RIG = """{
	edit = {
		skeleton = "md6/made/up.md6skl";
		components = {
			num = 1;
			item[0] = {
				className = "idRigIKComponent";
				object = {
					rootJoint = "hips";
					limbConfigs = {
						num = 2;
						item[0] = {
							joints = {
								num = 3;
								item[0] = "leg_upper_lf";
								item[1] = "leg_lower_lf";
								item[2] = "leg_foot_lf";
							}
							surfaceContactJoint = "leg_ball_lf";
						}
						item[1] = {
							joints = {
								num = 3;
								item[0] = "leg_upper_rt";
								item[1] = "leg_lower_rt";
								item[2] = "leg_foot_rt";
							}
							surfaceContactJoint = "leg_ball_rt";
						}
					}
				}
			}
		}
	}
}"""


def empty_clip(frames, splits=(), additive=False, skeleton=b"md6/made/up.md6skl", *, remap=None):
    """A 2016 clip of ``frames`` frames with no tracks; ``splits`` are the first frames of further frame sets."""
    starts = [0] + list(splits)
    spans = [b - a for a, b in zip(starts, starts[1:] + [frames])]
    if remap is None:
        remap = struct.pack(">2H", 1, 0x1234) + struct.pack(">8H", *range(20, 28)) + b"\x00" * 8
    remap += b"\x00" * (-(0x90 + len(remap)) % 16)
    const = 0x90 + len(remap)
    set_table = bytearray()
    for i, span in enumerate(spans):
        set_table += bytes([i]) * span
    set_table += b"\x00" * (-len(set_table) % 16)
    offset_table = const + len(set_table)
    table_end = offset_table + 2 * (len(spans) + 1)
    first_block = table_end + (-table_end % 16)
    entries = [first_block // 16 + 4 * i for i in range(len(spans) + 1)]
    header = [first_block, 3102 | (1 if additive else 0), frames, 30, len(spans), const, offset_table,
              const, const, const, const, 48, 0]
    blob = bytearray(8) + struct.pack(">I", 0) + struct.pack(">13H", *header) + b"\x00\x00"
    identity = struct.pack(">12f", 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0)
    blob += identity + identity + b"\x00" * 8 + remap + bytes(set_table) + struct.pack(">%dH" % len(entries), *entries)
    blob += b"\x00" * (first_block - len(blob))
    for i, (start, span) in enumerate(zip(starts, spans)):
        nxt = [48] * 4 if i == len(spans) - 1 else [64 + 48] * 4
        blob += struct.pack(">19H", *([48] * 12 + nxt + [64, start, span])) + b"_FRAMESET_" + b"\x00" * 16
    struct.pack_into(">I", blob, 8, len(blob))
    return serialize_2016(0xFFFFFFFF, 0xFFFFFFFF, skeleton, (0,) * 6, (0,) * 6, bytes(blob))


__all__ = ["MAGIC", "RIG", "biped", "cooked_skeleton", "empty_clip", "quat"]
