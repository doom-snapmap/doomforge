"""Record-walking parser for the DOOM Eternal havokragdoll (.hkt) container.

Not a Havok tagfile/packfile: no TAG0/0xCAB00D1E magic and no type registry.
It is an id-authored flat record stream.  Layout, derived from <demon>.hkt and
validated against every ragdoll in ``gameresources.resources``:

    header
        0x00  u32  rigid-body count
        0x04  u32  0x80000000
        0x08  ...  40 further bytes
        0x36  first body record string

    body record (repeat body_count times)
        str   contained-joint list, space separated, ``*``-prefixed
        +69   str   bound joint name
        +104  str   rigid-body name (``ragdoll_<joint>``; MAY be zero length)
        +123  next body record          (+119 to the constraint section)

    constraint record (repeat body_count - 1 times; the graph is a tree)
        str   child rigid-body name
        +0    str   parent rigid-body name
        +139  str   constraint name (``<parent>_to_<child>``)
        +90   next constraint record

    trailer
        48 bytes after the final string

Every "+N" is a run of fixed-width numeric fields whose interpretation is
NOT established here; this parser recovers the topology and the exact byte
spans, so a later pass can type those spans without re-deriving structure.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field


class HktFormatError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


HEADER_SIZE = 0x36
BODY_JOINT_GAP = 69
BODY_NAME_GAP = 104
BODY_RECORD_GAP = 123
BODY_TO_CONSTRAINT_GAP = 119
CONSTRAINT_PARENT_GAP = 0
CONSTRAINT_NAME_GAP = 139
CONSTRAINT_RECORD_GAP = 90
TRAILER_SIZE = 48
MAX_STRING = 512


@dataclass(frozen=True)
class HktBody:
    index: int
    contained_joints: str
    joint: str
    name: str
    # Byte spans of the fixed numeric runs, for a later typed pass.
    span_before_joint: tuple[int, int]
    span_before_name: tuple[int, int]
    span_after_name: tuple[int, int]


@dataclass(frozen=True)
class HktConstraint:
    index: int
    child: str
    parent: str
    name: str
    span_before_name: tuple[int, int]
    span_after_name: tuple[int, int]


@dataclass(frozen=True)
class HktRagdoll:
    body_count: int
    flag: int
    bodies: tuple[HktBody, ...]
    constraints: tuple[HktConstraint, ...]
    total_bytes: int
    header: bytes = field(repr=False, default=b"")
    trailer: bytes = field(repr=False, default=b"")


def _string(data: bytes, offset: int) -> tuple[str, int]:
    if offset + 4 > len(data):
        raise HktFormatError("hkt_truncated", f"string length at {offset:#x}")
    (length,) = struct.unpack_from("<I", data, offset)
    if length > MAX_STRING or offset + 4 + length > len(data):
        raise HktFormatError(
            "hkt_string_invalid",
            f"string at {offset:#x} declares {length} bytes",
        )
    raw = data[offset + 4: offset + 4 + length]
    if any(b < 32 or b >= 127 for b in raw):
        raise HktFormatError(
            "hkt_string_invalid",
            f"string at {offset:#x} is not printable ASCII",
        )
    return raw.decode("ascii"), offset + 4 + length


def parse(data: bytes) -> HktRagdoll:
    if len(data) < HEADER_SIZE:
        raise HktFormatError("hkt_truncated", "shorter than the header")
    body_count, flag = struct.unpack_from("<II", data, 0)
    if flag != 0x80000000:
        raise HktFormatError("hkt_flag_unexpected", f"u32[4]={flag:#x}")
    if not 1 <= body_count <= 256:
        raise HktFormatError("hkt_body_count_invalid", str(body_count))

    position = HEADER_SIZE
    bodies = []
    for index in range(body_count):
        contained, position = _string(data, position)
        start = position
        position += BODY_JOINT_GAP
        span_joint = (start, position)
        joint, position = _string(data, position)
        start = position
        position += BODY_NAME_GAP
        span_name = (start, position)
        name, position = _string(data, position)
        start = position
        position += (
            BODY_RECORD_GAP
            if index + 1 < body_count
            else BODY_TO_CONSTRAINT_GAP
        )
        bodies.append(
            HktBody(
                index=index,
                contained_joints=contained,
                joint=joint,
                name=name,
                span_before_joint=span_joint,
                span_before_name=span_name,
                span_after_name=(start, position),
            )
        )

    constraints = []
    for index in range(body_count - 1):
        child, position = _string(data, position)
        position += CONSTRAINT_PARENT_GAP
        parent, position = _string(data, position)
        start = position
        position += CONSTRAINT_NAME_GAP
        span_name = (start, position)
        name, position = _string(data, position)
        start = position
        if index + 2 < body_count:
            position += CONSTRAINT_RECORD_GAP
        constraints.append(
            HktConstraint(
                index=index,
                child=child,
                parent=parent,
                name=name,
                span_before_name=span_name,
                span_after_name=(start, position),
            )
        )

    if position + TRAILER_SIZE != len(data):
        raise HktFormatError(
            "hkt_length_mismatch",
            f"consumed {position + TRAILER_SIZE} of {len(data)} bytes",
        )
    return HktRagdoll(
        body_count=body_count,
        flag=flag,
        bodies=tuple(bodies),
        constraints=tuple(constraints),
        total_bytes=len(data),
        header=data[:HEADER_SIZE],
        trailer=data[position:],
    )
