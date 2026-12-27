"""Rename and append joints in a cooked DOOM 2016 md6skl.

The cooked file: magic, timestamp, data size, the data block, then one name per
PADDED joint slot and per padded user channel slot (u32 little-endian length
and the bytes; the engine reads the padded counts, MD6Skel load FUN_1416d0770),
the padded user channel values and the closing magic.

The data block: a 64-byte header (nine u16 fields, eight joint weight table
offsets, eight user weight table offsets), the base pose (quaternions, scales
and translations per padded joint, then the user channel defaults), the parent
table, in a converted skeleton Eternal's last-child table (2016 has none and
never reads it), the joint handle table, the user handle table, the weight
tables (one byte per padded joint; an unused group shares the next table's
offset), the user weight tables, and after a 16-byte boundary the inverse base
pose (3x4 per padded joint).

The parent table check word of the header is kept as it is: every clip carries
the same word, and the engine compares the two.
"""

from __future__ import annotations

import struct

from mounts.sdk.doom2016.model import md6_codec as M

_IDENTITY_Q = struct.pack(">4f", 0.0, 0.0, 0.0, 1.0)
_ONE_S = struct.pack(">3f", 1.0, 1.0, 1.0)
_ZERO_T = struct.pack(">3f", 0.0, 0.0, 0.0)
_IDENTITY_M = struct.pack(">12f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)


class SkeletonEditError(ValueError):
    """A cooked skeleton is not in the layout this module edits."""


def _parse(cooked: bytes) -> dict:
    if cooked[:4] != M.MD6SKL_MAGIC:
        raise SkeletonEditError("not a cooked md6skl")
    (size,) = struct.unpack_from(">I", cooked, 8)
    data = cooked[12:12 + size]
    _size, nj, nc, crc, base, inv, ptbl, htbl, utbl = struct.unpack_from(">9H", data, 0)
    pj, pc = (nj + 7) & ~7, (nc + 7) & ~7
    jw = list(struct.unpack_from(">8H", data, 18))
    uw = list(struct.unpack_from(">8H", data, 34))
    if base != 64 or ptbl != base + pj * 0x28 + pc * 4 or utbl != htbl + pj * 2 or len(data) != inv + pj * 48:
        raise SkeletonEditError("the skeleton's tables are not laid out as expected")
    extra = htbl - ptbl - pj * 2
    if extra not in (0, pj * 2):
        raise SkeletonEditError("an unknown table lies between the parent and the joint handle tables")
    user_start = utbl + pc * 2
    joint_tables = sorted({o for o in jw if o < uw[0]})
    ends = joint_tables[1:] + [uw[0]]
    if joint_tables and (joint_tables[0] != user_start or any(b - a != pj for a, b in zip(joint_tables, ends))):
        raise SkeletonEditError("the joint weight tables are not one byte per joint slot")
    if not joint_tables and uw[0] != user_start:
        raise SkeletonEditError("the user weight tables do not follow the handle tables")
    user_tables = sorted(set(uw))
    if pc and any(b - a != pc for a, b in zip(user_tables, user_tables[1:])):
        raise SkeletonEditError("the user weight tables are not one byte per channel slot")
    user_end = (user_tables[-1] + pc) if pc else uw[0]
    if user_end + (-user_end % 16) != inv:
        raise SkeletonEditError("the inverse base pose does not follow the weight tables")

    def rows(offset: int, width: int) -> list[bytes]:
        return [data[offset + i * width: offset + (i + 1) * width] for i in range(pj)]

    tail = cooked[12 + size:]
    names, at = [], 0
    for _ in range(pj + pc):
        (length,) = struct.unpack_from("<I", tail, at)
        names.append(tail[at + 4: at + 4 + length])
        at += 4 + length
    rest = tail[at:]
    if len(rest) != pc * 4 + 4 or rest[-4:] != M.MD6SKL_MAGIC:
        raise SkeletonEditError("the name table does not end with the channel values and the magic")
    return {
        "prefix": cooked[:8], "nj": nj, "nc": nc, "crc": crc, "pc": pc, "header_tail": data[50:64],
        "quat": rows(base, 16), "scale": rows(base + pj * 16, 12), "trans": rows(base + pj * 28, 12),
        "user_defaults": data[base + pj * 0x28: ptbl],
        "parent": rows(ptbl, 2), "extra": rows(ptbl + pj * 2, 2) if extra else None,
        "handle": rows(htbl, 2), "user_handles": data[utbl: user_start],
        "weights": {o: bytearray(data[o: o + pj]) for o in joint_tables}, "jw": jw,
        "user_weights": data[uw[0]: user_end], "uw": uw,
        "inverse": rows(inv, 48), "names": names[:pj], "channel_names": names[pj:], "rest": rest,
    }


def add_torso_group(cooked: bytes, joints) -> bytes:
    """Give a skeleton with only the all-joints table an AI torso table."""
    s = _parse(cooked)
    if s["jw"][2] in s["weights"] and any(s["weights"][s["jw"][2]][:s["nj"]]):
        return cooked
    if len(s["weights"]) != 1 or s["jw"][1:] != [s["uw"][0]] * 7:
        raise SkeletonEditError("cannot insert a torso group into this weight layout")
    wanted = {name.lower() for name in joints}
    names = [name.decode().lower() for name in s["names"][:s["nj"]]]
    if not wanted or not wanted.issubset(names):
        raise SkeletonEditError("torso group requires existing skeleton joints")
    # The serializer assigns fresh offsets in key order. Empty slots point at
    # the next start, with the first user table as the final sentinel.
    key = s["uw"][0] - 1
    s["weights"][key] = bytearray(255 if name in wanted else 0 for name in names)
    s["jw"][1:3] = [key, key]
    return _serialize(s)


def _serialize(s: dict) -> bytes:
    nj, nc, pc = s["nj"], s["nc"], s["pc"]
    pj = (nj + 7) & ~7

    def fit(rows_: list, fill: bytes) -> bytes:
        return b"".join((list(rows_) + [fill] * pj)[:pj])

    base = 64
    ptbl = base + pj * 0x28 + pc * 4
    htbl = ptbl + pj * 2 + (pj * 2 if s["extra"] is not None else 0)
    utbl = htbl + pj * 2
    user_start = utbl + pc * 2
    old_tables = sorted(s["weights"])
    new_at = {o: user_start + i * pj for i, o in enumerate(old_tables)}
    users_at = user_start + len(old_tables) * pj
    jw = [new_at[o] if o in new_at else users_at + (o - s["uw"][0]) for o in s["jw"]]
    uw = [users_at + (o - s["uw"][0]) for o in s["uw"]]
    user_end = users_at + len(s["user_weights"])
    inv = user_end + (-user_end % 16)
    size = inv + pj * 48
    if size > 0xFFFF:
        raise SkeletonEditError("the skeleton grows past 65535 bytes")
    data = struct.pack(">9H", size, nj, nc, s["crc"], base, inv, ptbl, htbl, utbl) + struct.pack(">8H", *jw)
    data += struct.pack(">8H", *uw) + s["header_tail"]
    data += fit(s["quat"], _IDENTITY_Q) + fit(s["scale"], _ONE_S) + fit(s["trans"], _ZERO_T) + s["user_defaults"]
    data += fit(s["parent"], b"\xff\xff")
    if s["extra"] is not None:
        data += fit(s["extra"], b"\x00\x00")
    data += fit(s["handle"], b"\xff\xff") + s["user_handles"]
    for o in old_tables:
        data += (bytes(s["weights"][o]) + b"\x00" * pj)[:pj]
    data += s["user_weights"]
    data += b"\x00" * (inv - len(data))
    data += fit(s["inverse"], _IDENTITY_M)
    if len(data) != size:
        raise SkeletonEditError("internal: the rebuilt data block has the wrong size")
    out = bytearray(s["prefix"]) + struct.pack(">I", size) + data
    for name in (list(s["names"]) + [b""] * pj)[:pj] + list(s["channel_names"]):
        out += struct.pack("<I", len(name)) + name
    return bytes(out + s["rest"])


def joint_table(cooked: bytes) -> list[tuple[str, int]]:
    """(name, parent index) of every joint of a cooked 2016 skeleton."""
    s = _parse(cooked)
    return [(s["names"][i].decode("utf-8"), struct.unpack(">h", s["parent"][i])[0]) for i in range(s["nj"])]


def bind_pose(cooked: bytes) -> list[tuple[tuple[float, ...], tuple[float, ...]]]:
    """(local quaternion, local translation) of every joint's base pose."""
    s = _parse(cooked)
    return [(struct.unpack(">4f", s["quat"][i]), struct.unpack(">3f", s["trans"][i])) for i in range(s["nj"])]


def build(joint_names, parents, rotations, scales, translations, inverse_bind, compatibility_word, *,
          joint_groups=None, channel_names=(), channel_defaults=(), channel_values=()) -> bytes:
    """Write a 2016 skeleton from ordered local poses and model-space inverse bind matrices."""
    nj, nc = len(joint_names), len(channel_names)
    if not nj or any(len(rows) != nj for rows in (parents, rotations, scales, translations, inverse_bind)):
        raise SkeletonEditError("each joint needs its parent, local pose and inverse bind")
    if parents[0] != -1 or any(not 0 <= parent < i for i, parent in enumerate(parents[1:], 1)):
        raise SkeletonEditError("joint parents must precede their children")
    if nc != len(channel_defaults) or nc != len(channel_values):
        raise SkeletonEditError("each user channel needs a default and a value")
    pj, pc = (nj + 7) & ~7, (nc + 7) & ~7
    weights = {0: bytes([255]) * nj, **(joint_groups or {})}
    if any(i not in range(8) or len(row) != nj for i, row in weights.items()):
        raise SkeletonEditError("each 2016 weight group needs one byte per joint")
    # An unused group has the same offset as the next group in the table.
    jw = [next((k for k in sorted(weights) if k >= i), 8) for i in range(8)]
    return _serialize({
        "nj": nj, "nc": nc, "pc": pc, "crc": compatibility_word,
        "prefix": M.MD6SKL_MAGIC + struct.pack(">I", 0x5244B420), "header_tail": bytes(14),
        "quat": [struct.pack(">4f", *r) for r in rotations],
        "scale": [struct.pack(">3f", *s) for s in scales],
        "trans": [struct.pack(">3f", *t) for t in translations],
        "inverse": [struct.pack(">12f", *m) for m in inverse_bind],
        "parent": [struct.pack(">h", p) for p in parents], "extra": None, "handle": [b"\xff\xff"] * pj,
        "user_handles": b"\xff\xff" * pc,
        "user_defaults": struct.pack(f">{nc}f", *channel_defaults) + bytes(4 * (pc - nc)),
        "weights": weights, "jw": jw, "uw": [8 + i * pc for i in range(8)],
        "user_weights": bytes([255]) * nc + bytes(8 * pc - nc),
        "names": [n.encode("utf-8") for n in joint_names],
        "channel_names": [n.encode("utf-8") for n in channel_names] + [b""] * (pc - nc),
        "rest": struct.pack(f">{nc}I", *channel_values) + bytes(4 * (pc - nc)) + M.MD6SKL_MAGIC,
    })


def edit(cooked: bytes, rename=None, add=(), base_rotation=None) -> bytes:
    """A cooked 2016 skeleton with joints renamed (``rename``: {old name: new name}; names are compared
    without case, as the engine compares them), joints appended (``add``: (name, parent index, like index)
    each: a joint at its parent's place -- identity local pose, the parent's inverse base pose -- that takes
    the joint ``like``'s byte in every weight table, or 255 in the first table alone when ``like`` is
    None) and base-pose rotations replaced (``base_rotation``: {joint index: local quaternion x, y, z, w}; the
    inverse base pose, which the skin is bound with, is kept).  With none, the file is rebuilt unchanged."""
    s = _parse(cooked)
    for index, q in (base_rotation or {}).items():
        if not 0 <= index < s["nj"]:
            raise SkeletonEditError(f"base rotation of joint {index}: not a joint")
        s["quat"][index] = struct.pack(">4f", *q)

    def taken() -> set[str]:
        return {n.decode("utf-8").lower() for n in s["names"][: s["nj"]]}

    lower = {k.lower(): v for k, v in (rename or {}).items()}
    for i in range(s["nj"]):
        new = lower.get(s["names"][i].decode("utf-8").lower())
        if new is not None:
            if new.lower() in taken():
                raise SkeletonEditError(f"the skeleton already has a joint named {new}")
            s["names"][i] = new.encode("utf-8")
    for name, parent, like in add:
        if not 0 <= parent < s["nj"]:
            raise SkeletonEditError(f"joint {name}: parent {parent} is not a joint")
        if name.lower() in taken():
            raise SkeletonEditError(f"the skeleton already has a joint named {name}")
        i = s["nj"]

        def put(rows_: list, value) -> None:
            if i < len(rows_):
                rows_[i] = value
            else:
                rows_.append(value)

        put(s["quat"], _IDENTITY_Q)
        put(s["scale"], _ONE_S)
        put(s["trans"], _ZERO_T)
        put(s["parent"], struct.pack(">h", parent))
        put(s["handle"], b"\xff\xff")
        put(s["inverse"], s["inverse"][parent])
        put(s["names"], name.encode("utf-8"))
        if s["extra"] is not None:
            put(s["extra"], b"\x00\x00")
        for index, o in enumerate(sorted(s["weights"])):
            put(s["weights"][o], s["weights"][o][like] if like is not None else (255 if index == 0 else 0))
        s["nj"] += 1
        if s["nj"] > 255:
            raise SkeletonEditError("a clip's joint maps address at most 256 joints")
    return _serialize(s)


__all__ = ["SkeletonEditError", "bind_pose", "build", "edit", "joint_table"]
