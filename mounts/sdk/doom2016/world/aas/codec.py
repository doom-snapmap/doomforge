"""ZIONAAS (DOOM 2016 ``.aas_*``) navmesh codec.

Reads and writes both serialisations the retail engine understands:

* **binary** -- magic ``2SAA``, version 3.29, big-endian throughout.
  ``idAAS2File::LoadBinary`` (RVA 0x17650F0) / ``WriteBinary`` (0x1773AB0).
* **text**   -- token ``ZIONAAS``, version 3.22, 22 named lumps.
  ``idAAS2File::Load`` (RVA 0x1765BA0) and the per-lump parsers.

``idAAS2File::Load`` calls ``LoadBinary`` first and only lexes the file as
text when binary loading fails, so the shipped retail engine will accept a
hand-authored text file under the same resource name.

Nothing here is obfuscated.  The runtime XOR cookie ``DAT_141FD59D0`` is
applied *on store into memory* (see ``planes`` below), never on disk;
``FUN_141760C30`` is the in-memory obfuscate/de-obfuscate toggle and is
called once after ``LoadBinary`` and twice (around the payload) inside
``WriteBinary``.

Pure standard library.  Structured for graduation into ``src/``.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field, fields as dc_fields
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

__all__ = [
    "AasFile",
    "AasSettings",
    "AasError",
    "read_binary",
    "write_binary",
    "read_text",
    "write_text",
    "BINARY_MAGIC",
    "BINARY_VERSION",
    "TEXT_VERSION",
]

BINARY_MAGIC = b"2SAA"
BINARY_VERSION = (3, 29)   # bytes 4 and 5 of the binary header
TEXT_VERSION = (3, 22)     # what idAAS2File::Load demands of a text file

SETTINGS_TAIL_WORDS = 39   # 6 bbox floats + 33 scalar settings


class AasError(Exception):
    pass


# --------------------------------------------------------------------------
# little helpers
# --------------------------------------------------------------------------

def _fmt_float(v: float) -> str:
    """Match the shipped text writer: %.10f with trailing zeros stripped."""
    s = "%.10f" % v
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def _u16(v: int) -> int:
    return v & 0xFFFF


def _u32(v: int) -> int:
    return v & 0xFFFFFFFF


def _s32(v: int) -> int:
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


# --------------------------------------------------------------------------
# record types
#
# Every dataclass covers *all* bytes of its on-disk record, so
# read_binary -> write_binary is byte-identical.  ``text_order`` names the
# attributes in the order the text parser consumes them; ``text_kinds``
# gives 'f' (float) or 'i' (integer) per token.
# --------------------------------------------------------------------------

class _Rec:
    _struct: struct.Struct
    _order: Tuple[str, ...]          # attribute order matching _struct
    text_order: Tuple[str, ...] = ()
    text_kinds: str = ""
    size: int = 0

    @classmethod
    def unpack(cls, buf: bytes, off: int):
        vals = cls._struct.unpack_from(buf, off)
        return cls(*vals)  # type: ignore[call-arg]

    def pack(self) -> bytes:
        return self._struct.pack(*(getattr(self, n) for n in self._order))

    def text_tokens(self) -> List[str]:
        out = []
        for name, kind in zip(self.text_order, self.text_kinds):
            v = getattr(self, name)
            out.append(_fmt_float(v) if kind == "f" else str(v))
        return out


def _mk(cls, fmt: str, order: Sequence[str]):
    cls._struct = struct.Struct(fmt)
    cls._order = tuple(order)
    cls.size = cls._struct.size
    return cls


@dataclass
class Plane(_Rec):
    """16 bytes.  Text: index then ``( a b c d )`` (Parse1DMatrix of 4).

    The engine XORs the *fourth* component with ``DAT_141FD59D0`` when it
    stores the record (0x176BEA0); the value on disk is plain.
    """
    a: float
    b: float
    c: float
    dist: float
    text_order = ("a", "b", "c", "dist")
    text_kinds = "ffff"
    text_matrix = 4


_mk(Plane, ">4f", ("a", "b", "c", "dist"))


@dataclass
class Vertex(_Rec):
    """12 bytes.  Text: index then ``( x y z )`` (Parse1DMatrix of 3)."""
    x: float
    y: float
    z: float
    text_order = ("x", "y", "z")
    text_kinds = "fff"
    text_matrix = 3


_mk(Vertex, ">3f", ("x", "y", "z"))


@dataclass
class Edge(_Rec):
    """12 bytes.  Text: index then ``( v0 v1 flags )``."""
    v0: int
    v1: int
    flags: int
    text_order = ("v0", "v1", "flags")
    text_kinds = "iii"


_mk(Edge, ">3i", ("v0", "v1", "flags"))


@dataclass
class IndexEntry(_Rec):
    """4 bytes.  Shared parser 0x176B810 -- edgeIndex, portalIndex,
    areaCoverIndex and touchingCoverIndex are all this lump."""
    value: int
    text_order = ("value",)
    text_kinds = "i"


_mk(IndexEntry, ">i", ("value",))


@dataclass
class Reachability(_Rec):
    """40 bytes (parser 0x176C120).

    Text: ``idx ( travel_flags travel_time from_area to_area
    (sx sy sz) (ex ey ez) )``.

    ``pad_a`` (+0x0A), ``runtime18`` (+0x18) and the two link fields are not
    in the text form: the parser zeroes +0x0A/+0x18 and sets both links to
    -1, then ``idAAS2File::Load`` rebuilds the links (see
    :meth:`AasFile.relink_reachabilities`).
    """
    travel_flags: int      # +0x00 u32
    travel_time: int       # +0x04 u16
    from_area: int         # +0x06 u16
    to_area: int           # +0x08 u16
    pad_a: int             # +0x0A u16, runtime, = 0
    sx: int
    sy: int
    sz: int                # +0x0C..0x11 int16[3]
    ex: int
    ey: int
    ez: int                # +0x12..0x17 int16[3]
    runtime18: bytes       # +0x18 8 bytes, runtime, = 0
    next_from: int         # +0x20 i32, link, back-filled
    next_to: int           # +0x24 i32, link, back-filled
    text_order = ("travel_flags", "travel_time", "from_area", "to_area",
                  "sx", "sy", "sz", "ex", "ey", "ez")
    text_kinds = "iiiiiiiiii"


_mk(Reachability, ">IHHHH3h3h8sii",
    ("travel_flags", "travel_time", "from_area", "to_area", "pad_a",
     "sx", "sy", "sz", "ex", "ey", "ez", "runtime18", "next_from", "next_to"))


@dataclass
class Area(_Rec):
    """44 bytes (0x2C), parser 0x176AD40.

    Text: ``idx (`` 13 integers ``)`` in the order given by ``text_order``
    -- note ``travel_flags`` (+0x04) is written *before* ``flags`` (+0x00).
    ``first_reach_from`` / ``first_reach_to`` / ``runtime1c`` are not in the
    text form (set to -1/-1/0 and rebuilt by ``Load``).
    """
    flags: int              # +0x00 u32   bitmask
    travel_flags: int       # +0x04 u16   bitmask
    num_edges: int          # +0x06 u16
    first_edge_index: int   # +0x08 u32   -> edgeIndex
    cluster: int            # +0x0C u16   -> clusters
    cluster_area_num: int   # +0x0E u16
    first_obstacle_pvs: int  # +0x10 u32  -> obstaclePVS byte offset
    first_reach_from: int   # +0x14 i32   runtime list head
    first_reach_to: int     # +0x18 i32   runtime list head
    runtime1c: int          # +0x1C u32   runtime, = 0
    first_area_cover: int   # +0x20 u16   -> areaCoverIndex
    num_area_cover: int     # +0x22 u16
    first_trav_point: int   # +0x24 u16   -> traversalPoints (hypothesis)
    num_trav_point: int     # +0x26 u16
    extra28: int            # +0x28 u16   always 0 in every sample
    extra2a: int            # +0x2A u16   always 0 in every sample
    text_order = ("travel_flags", "flags", "num_edges", "first_edge_index",
                  "cluster", "cluster_area_num", "first_obstacle_pvs",
                  "first_area_cover", "num_area_cover",
                  "first_trav_point", "num_trav_point", "extra28", "extra2a")
    text_kinds = "i" * 13


_mk(Area, ">IHHIHHIiiI6H",
    ("flags", "travel_flags", "num_edges", "first_edge_index", "cluster",
     "cluster_area_num", "first_obstacle_pvs", "first_reach_from",
     "first_reach_to", "runtime1c", "first_area_cover", "num_area_cover",
     "first_trav_point", "num_trav_point", "extra28", "extra2a"))


@dataclass
class Node(_Rec):
    """16 bytes (parser 0x176BC90).  Text: ``idx ( a b c d )``.

    ``plane_num`` indexes ``planes``; ``child0``/``child1`` are BSP links
    (positive = node index, negative = -areaNum, 0 = none).  ``field4``
    carries the sign bit set plus a small value in shipped data; meaning
    unknown.
    """
    plane_num: int
    field4: int
    child0: int
    child1: int
    text_order = ("plane_num", "field4", "child0", "child1")
    text_kinds = "iiii"

    def text_tokens(self) -> List[str]:
        # the shipped writer prints this one unsigned
        return [str(self.plane_num), str(_u32(self.field4)),
                str(self.child0), str(self.child1)]


_mk(Node, ">4i", ("plane_num", "field4", "child0", "child1"))


@dataclass
class Portal(_Rec):
    """12 bytes (parser 0x176BFE0).  Text: ``idx ( a b c d e )`` -- five
    u16.  The sixth u16 (+0x0A) is never initialised by the text parser
    (a genuine engine bug) and holds whatever the writer had in memory."""
    a: int
    b: int
    c: int
    d: int
    e: int
    pad: int
    text_order = ("a", "b", "c", "d", "e")
    text_kinds = "iiiii"


_mk(Portal, ">6H", ("a", "b", "c", "d", "e", "pad"))


@dataclass
class Cluster(_Rec):
    """16 bytes (parser 0x176AFC0).  Text order is ``( w0 w1 w3 w2 )`` --
    the parser stores the third token at +0x0C and the fourth at +0x08.
    In every sample w0 == w1 == number of areas in the cluster."""
    w0: int   # +0x00
    w1: int   # +0x04
    w2: int   # +0x08  (4th text token)
    w3: int   # +0x0C  (3rd text token)
    text_order = ("w0", "w1", "w3", "w2")
    text_kinds = "iiii"


_mk(Cluster, ">4i", ("w0", "w1", "w2", "w3"))


@dataclass
class ObstaclePvsByte(_Rec):
    """1 byte (parser 0x176BDB0).  Text: ``idx ( n )``."""
    value: int
    text_order = ("value",)
    text_kinds = "i"


_mk(ObstaclePvsByte, ">B", ("value",))


@dataclass
class Cover(_Rec):
    """56 bytes (0x38), parser 0x176B0E0.

    Text: 7 floats then 6 integers, in ``text_order``.  ``pad22`` and the
    two trailing dwords are runtime: ``WriteBinary`` resets +0x30 to 0x3FFF
    and +0x34 to 0 before every write.  ``area`` (+0x1E) is validated by the
    engine ("cover %d has an invalid area" when it is 0).
    """
    x: float
    y: float
    z: float
    nx: float
    ny: float
    nz: float
    f18: float
    w1c: int    # +0x1C u16, parser default 0xFFFF
    area: int   # +0x1E u16
    w20: int    # +0x20 u16
    pad22: int  # +0x22 u16, runtime = 0
    d24: int    # +0x24 u32  (5th integer token)
    d28: int    # +0x28 u32  (4th integer token)
    d2c: int    # +0x2C u32
    d30: int    # +0x30 u32, runtime, forced to 0x3FFF by WriteBinary
    d34: int    # +0x34 u32, runtime, forced to 0 by WriteBinary
    text_order = ("x", "y", "z", "nx", "ny", "nz", "f18",
                  "w1c", "area", "w20", "d28", "d24", "d2c")
    text_kinds = "fffffff" + "iiiiii"

    def text_tokens(self) -> List[str]:
        return ([_fmt_float(getattr(self, n)) for n in
                 ("x", "y", "z", "nx", "ny", "nz", "f18")] +
                [str(_s16(self.w1c)), str(_s16(self.area)), str(_s16(self.w20)),
                 str(self.d28), str(self.d24), str(self.d2c)])


_mk(Cover, ">7f4H5I",
    ("x", "y", "z", "nx", "ny", "nz", "f18",
     "w1c", "area", "w20", "pad22", "d24", "d28", "d2c", "d30", "d34"))


@dataclass
class TraversalPoint(_Rec):
    """60 bytes (0x3C), parser 0x176C390.

    Text: 6 floats then 15 integers.  The integer order is *not* the struct
    order -- see ``text_order``.  ``w34`` / ``w36`` are the start and end
    area ("traversal point %d has an invalid start/end area" when 0);
    ``w3a`` is never touched by the text parser.
    """
    f0: float
    f4: float
    f8: float
    fc: float
    f10: float
    f14: float
    w18: int
    w1a: int
    w1c: int
    w1e: int
    w20: int
    w22: int
    w24: int
    w26: int
    d28: int
    w2c: int
    w2e: int
    d30: int
    w34: int
    w36: int
    w38: int
    w3a: int
    text_order = ("f0", "f4", "f8", "fc", "f10", "f14",
                  "w18", "w1a", "w1c", "w1e", "w20", "w22", "w26",
                  "w34", "w36", "w38", "w24", "d28", "d30", "w2c", "w2e")
    text_kinds = "ffffff" + "i" * 15

    def text_tokens(self) -> List[str]:
        out = [_fmt_float(getattr(self, n))
               for n in ("f0", "f4", "f8", "fc", "f10", "f14")]
        for n in ("w18", "w1a", "w1c", "w1e", "w20", "w22", "w26",
                  "w34", "w36", "w38", "w24"):
            out.append(str(_s16(getattr(self, n))))
        out.append(str(self.d28))
        out.append(str(self.d30))
        out.append(str(_s16(self.w2c)))
        out.append(str(_s16(self.w2e)))
        return out


_mk(TraversalPoint, ">6f8HI2HI4H",
    ("f0", "f4", "f8", "fc", "f10", "f14",
     "w18", "w1a", "w1c", "w1e", "w20", "w22", "w24", "w26",
     "d28", "w2c", "w2e", "d30", "w34", "w36", "w38", "w3a"))


@dataclass
class HintNode(_Rec):
    """24 bytes (parser 0x176B650).  Text: 3 floats then 7 integers
    (two u16, four u8, one u32)."""
    x: float
    y: float
    z: float
    wc: int      # +0x0C u16
    we: int      # +0x0E u16
    b10: int
    b11: int
    b12: int
    b13: int
    d14: int     # +0x14 u32
    text_order = ("x", "y", "z", "wc", "we", "b10", "b11", "b12", "b13", "d14")
    text_kinds = "fff" + "i" * 7

    def text_tokens(self) -> List[str]:
        return [_fmt_float(self.x), _fmt_float(self.y), _fmt_float(self.z),
                str(_s16(self.wc)), str(_s16(self.we)),
                str(self.b10), str(self.b11), str(self.b12), str(self.b13),
                str(self.d14)]


_mk(HintNode, ">3f2H4BI",
    ("x", "y", "z", "wc", "we", "b10", "b11", "b12", "b13", "d14"))


@dataclass
class Tree(_Rec):
    """24 bytes (parser 0x176C610).  Text: ``idx ( dx dy dz ) a b c`` --
    the three integers sit *outside* the parentheses.  Shipped files carry
    ``( 0 0 1 ) 1 1 <numAreas>``.  When a text file declares no ``trees``
    lump at all, ``Load`` synthesises one from settings.gravity (XORed with
    the cookie) plus ``1 1 numAreas``.
    """
    dx: float
    dy: float
    dz: float
    a: int
    b: int
    c: int
    text_order = ("dx", "dy", "dz", "a", "b", "c")
    text_kinds = "fffiii"


_mk(Tree, ">3f3i", ("dx", "dy", "dz", "a", "b", "c"))


@dataclass
class AreaBounds(_Rec):
    """12 bytes, binary-only array at ``this+0x448``, one entry per area.

    Six int16: ``(mins.x mins.y mins.z maxs.x maxs.y maxs.z)``.  Entry 0 is
    the cleared bounds ``(1,1,1,-1,-1,-1)`` in every shipped file.  There is
    no text lump for it; the text path computes it before ``WriteBinary``.
    """
    minx: int
    miny: int
    minz: int
    maxx: int
    maxy: int
    maxz: int


_mk(AreaBounds, ">6h", ("minx", "miny", "minz", "maxx", "maxy", "maxz"))


@dataclass
class RawRecord(_Rec):
    """A lump whose record structure has not been recovered."""
    data: bytes

    @classmethod
    def maker(cls, n: int):
        sub = type("Raw%d" % n, (cls,), {})
        sub._struct = struct.Struct(">%ds" % n)
        sub._order = ("data",)
        sub.size = n
        return sub


ReachName = RawRecord.maker(132)     # reachNames, 0x84 each -- record
                                     # grammar not recovered (0 in every
                                     # sample; parser 0x176BAE0)


@dataclass
class Name128(_Rec):
    """128 bytes: a NUL-padded ASCII name, nothing else.

    Used by ``traversalAnimNames`` (alias ``animNames``, parser 0x176ABB0),
    ``dependencyNames`` (0x176B350) and ``interactionEntityNames``
    (0x176B950).  Verified on 299 shipped records across four files: the
    bytes after the terminator are always zero.

    .. warning::
       The *text* record grammar is **unverified** -- those three parsers
       were not decompiled.  ``write_text`` emits ``<index> "<name>"``,
       which round-trips through this module but has not been proven
       against the engine.
    """
    name_bytes: bytes

    @property
    def name(self) -> str:
        return self.name_bytes.split(b"\0", 1)[0].decode("latin-1")

    def text_tokens(self) -> List[str]:
        return ['"%s"' % self.name]


_mk(Name128, ">128s", ("name_bytes",))


# --------------------------------------------------------------------------
# settings
# --------------------------------------------------------------------------

# The binary settings block (idAAS2Settings::WriteBinary, FUN_141774490 --
# not decompiled) is: u32 type, three length-prefixed fixed-64-byte strings,
# then 39 big-endian 32-bit words.  Words 0..5 are the bbox, 6..38 are
# scalar settings.  The label for each word below is `confirmed` where a
# shipped text AAS (e2m8.aas_monster128, ZIONAAS 3.19) carries the same
# value in the same relative position, and `hypothesis` otherwise.
#
# The text settings block omits nothing; the *binary* block omits
# maxLedgeGrabHeight, the two reachability backoffs, the six booleans,
# tt_ledgeGrab and two unnamed dwords (struct +0x19C / +0x1A0).
SETTINGS_WORDS: Tuple[Tuple[str, str], ...] = (
    ("bbox_minx", "f"), ("bbox_miny", "f"), ("bbox_minz", "f"),
    ("bbox_maxx", "f"), ("bbox_maxy", "f"), ("bbox_maxz", "f"),
    ("primitiveModeBrush", "i"),            # confirmed
    ("primitiveModeModel", "i"),            # confirmed
    ("gravity_x", "f"), ("gravity_y", "f"), ("gravity_z", "f"),
    ("gravity_magnitude", "f"),             # gravity is stored normalised
    ("maxStepHeight", "f"),                 # confirmed
    ("maxBarrierHeight", "f"),              # confirmed
    ("maxWaterJumpHeight", "f"),            # confirmed
    ("maxFallHeight", "f"),                 # confirmed
    ("minFloorCos", "f"),                   # confirmed
    ("minHighCeiling", "f"),                # confirmed
    ("groundSpeed", "f"),                   # confirmed
    ("waterSpeed", "f"),                    # confirmed
    ("ladderSpeed", "f"),                   # confirmed
    ("wallCornerEdgeRadius", "f"),          # confirmed
    ("ledgeCornerEdgeRadius", "f"),         # confirmed
    ("obstaclePVSRadius", "f"),             # confirmed
    ("minCrouchingCoverHeight", "f"),       # confirmed
    ("minStandingCoverHeight", "f"),        # confirmed
    ("maxDistBetweenWalkReachabilities", "f"),   # hypothesis
    ("maxDistBetweenLedgeReachabilities", "f"),  # hypothesis
    ("minWallWidth", "f"),                  # confirmed
    ("maxWallWidth", "f"),                  # confirmed
    ("crouchingFireHeight", "f"),           # hypothesis
    ("standingFireHeight", "f"),            # hypothesis
    ("coverCornerDistance", "f"),           # confirmed
    ("coverWallDistance", "f"),             # confirmed
    ("chokePointWidth", "f"),               # confirmed
    ("tt_barrierJump", "i"),                # confirmed
    ("tt_waterJump", "i"),                  # confirmed
    ("tt_startWalkOffLedge", "i"),          # confirmed
    ("tt_startLadderClimb", "i"),           # confirmed (last slot == 200)
)
assert len(SETTINGS_WORDS) == SETTINGS_TAIL_WORDS

SETTINGS_TYPES = {0: "player", 1: "monster", 2: "botplayer"}
SETTINGS_TYPES_REV = {v: k for k, v in SETTINGS_TYPES.items()}

# keys the text grammar accepts that the binary block does not carry
TEXT_ONLY_SETTINGS = (
    "maxLedgeGrabHeight", "wallCornerReachabilityBackoff",
    "highQualityReachabilityBackoff", "useRageStyleCoverGeneration",
    "generateCover", "createBouncePadTraversals", "createTeleporterTraversals",
    "createDoorTraversals", "createLedgeGrabTraversals", "tt_ledgeGrab",
    "exclusionGroupName",
)


@dataclass
class AasSettings:
    type: int = 1
    fileExtensionAAS: str = ""
    groupName: str = ""
    explicitGroupName: str = ""
    words: List[Any] = field(default_factory=lambda: [0.0] * SETTINGS_TAIL_WORDS)
    #: keys accepted by the text parser but not present in the binary block
    extra: Dict[str, str] = field(default_factory=dict)
    #: length prefix the binary writer emits before each string (always 64)
    string_field_size: int = 64

    # -- named access -------------------------------------------------
    def __getitem__(self, key: str):
        for i, (name, _k) in enumerate(SETTINGS_WORDS):
            if name == key:
                return self.words[i]
        raise KeyError(key)

    def __setitem__(self, key: str, value):
        for i, (name, _k) in enumerate(SETTINGS_WORDS):
            if name == key:
                self.words[i] = value
                return
        raise KeyError(key)

    @property
    def type_name(self) -> str:
        return SETTINGS_TYPES.get(self.type, str(self.type))

    # -- binary -------------------------------------------------------
    @classmethod
    def read_binary(cls, buf: bytes, off: int) -> Tuple["AasSettings", int]:
        s = cls()
        s.type = struct.unpack_from(">I", buf, off)[0]
        off += 4
        names = []
        size = 64
        for _ in range(3):
            n = struct.unpack_from(">I", buf, off)[0]
            off += 4
            size = n
            raw = buf[off:off + n]
            off += n
            names.append(raw.split(b"\0", 1)[0].decode("latin-1"))
        s.string_field_size = size
        s.fileExtensionAAS, s.groupName, s.explicitGroupName = names
        words = []
        for _name, kind in SETTINGS_WORDS:
            words.append(struct.unpack_from(">f" if kind == "f" else ">i",
                                            buf, off)[0])
            off += 4
        s.words = words
        return s, off

    def write_binary(self) -> bytes:
        out = [struct.pack(">I", self.type)]
        n = self.string_field_size
        for name in (self.fileExtensionAAS, self.groupName,
                     self.explicitGroupName):
            raw = name.encode("latin-1")[:n - 1]
            out.append(struct.pack(">I", n))
            out.append(raw + b"\0" * (n - len(raw)))
        for value, (_name, kind) in zip(self.words, SETTINGS_WORDS):
            out.append(struct.pack(">f" if kind == "f" else ">i", value))
        return b"".join(out)

    # -- text ---------------------------------------------------------
    def write_text(self) -> str:
        L = ["settings {"]
        L.append("\ttype = %s" % self.type_name)
        L.append('\tfileExtensionAAS = "%s"' % self.fileExtensionAAS)
        L.append('\tgroupName = "%s"' % self.groupName)
        L.append('\texplicitGroupName = "%s"' % self.explicitGroupName)
        if "exclusionGroupName" in self.extra:
            L.append('\texclusionGroupName = "%s"'
                     % self.extra["exclusionGroupName"])
        L.append("\tbbox = (%s %s %s)-(%s %s %s)" % tuple(
            _fmt_float(self.words[i]) for i in range(6)))
        for i in range(6, SETTINGS_TAIL_WORDS):
            name, kind = SETTINGS_WORDS[i]
            if name.startswith("gravity_"):
                continue
            L.append("\t%s = %s" % (
                name, _fmt_float(self.words[i]) if kind == "f"
                else str(self.words[i])))
            if name == "primitiveModeModel":
                gx, gy, gz = self.words[8], self.words[9], self.words[10]
                m = self.words[11]
                L.append("\tgravity = (%s %s %s)" % (
                    _fmt_float(gx * m), _fmt_float(gy * m), _fmt_float(gz * m)))
        for k, v in self.extra.items():
            if k == "exclusionGroupName":
                continue
            L.append("\t%s = %s" % (k, v))
        L.append("}")
        return "\r\n".join(L)


# --------------------------------------------------------------------------
# lump table
#
# ``binary`` is the order LoadBinary reads / WriteBinary writes.
# ``text`` is the lump name idAAS2File::Load dispatches on.
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class LumpSpec:
    attr: str
    text: Optional[str]
    rec: type
    parser: str            # RVA of the text parser, for the record


LUMPS: Tuple[LumpSpec, ...] = (
    LumpSpec("planes", "planes", Plane, "0x176BEA0"),
    LumpSpec("vertices", "vertices", Vertex, "0x176C770"),
    LumpSpec("edges", "edges", Edge, "0x176B4E0"),
    LumpSpec("edgeIndex", "edgeIndex", IndexEntry, "0x176B810"),
    LumpSpec("reachabilities", "reachabilities", Reachability, "0x176C120"),
    LumpSpec("areas", "areas", Area, "0x176AD40"),
    LumpSpec("nodes", "nodes", Node, "0x176BC90"),
    LumpSpec("portals", "portals", Portal, "0x176BFE0"),
    LumpSpec("portalIndex", "portalIndex", IndexEntry, "0x176B810"),
    LumpSpec("clusters", "clusters", Cluster, "0x176AFC0"),
    LumpSpec("obstaclePVS", "obstaclePVS", ObstaclePvsByte, "0x176BDB0"),
    LumpSpec("reachNames", "reachNames", ReachName, "0x176BAE0"),
    LumpSpec("traversalAnimNames", "traversalAnimNames", Name128, "0x176ABB0"),
    LumpSpec("dependencyNames", "dependencyNames", Name128, "0x176B350"),
    LumpSpec("interactionEntityNames", "interactionEntityNames", Name128,
             "0x176B950"),
    LumpSpec("cover", "cover", Cover, "0x176B0E0"),
    LumpSpec("areaCoverIndex", "areaCoverIndex", IndexEntry, "0x176B810"),
    LumpSpec("touchingCoverIndex", "touchingCoverIndex", IndexEntry,
             "0x176B810"),
    LumpSpec("traversalPoints", "traversalPoints", TraversalPoint,
             "0x176C390"),
    LumpSpec("hintNodes", "hintNodes", HintNode, "0x176B650"),
    LumpSpec("trees", "trees", Tree, "0x176C610"),
    LumpSpec("areaBounds", None, AreaBounds, "-"),
)

LUMP_BY_TEXT = {L.text: L for L in LUMPS if L.text}
LUMP_BY_TEXT["animNames"] = LUMP_BY_TEXT["traversalAnimNames"]  # alias

#: the order write_text emits lumps in (matches shipped text files)
TEXT_LUMP_ORDER = (
    "planes", "vertices", "edges", "edgeIndex", "reachabilities", "areas",
    "nodes", "portals", "portalIndex", "clusters", "obstaclePVS",
    "reachNames", "animNames", "dependencyNames", "interactionEntityNames",
    "cover", "areaCoverIndex", "touchingCoverIndex", "traversalPoints",
    "hintNodes", "trees",
)


# --------------------------------------------------------------------------
# the file
# --------------------------------------------------------------------------

@dataclass
class AasFile:
    major: int = TEXT_VERSION[0]
    minor: int = TEXT_VERSION[1]
    #: header dword 1 -- checked against the caller's expected value unless
    #: that value is 0 or -1.  Written verbatim; the text form carries it as
    #: the bare integer after the version ("AAS file has no map file CRC"
    #: when it is missing).
    crc: int = 0
    #: header dword 2 -- mismatch produces "AAS file '%s' is out of date".
    map_version: int = 0
    firstFakeVertex: int = 0
    firstFakeEdge: int = 0
    firstFakeEdgeIndex: int = 0
    firstFakeArea: int = 0
    settings: AasSettings = field(default_factory=AasSettings)

    planes: List[Plane] = field(default_factory=list)
    vertices: List[Vertex] = field(default_factory=list)
    edges: List[Edge] = field(default_factory=list)
    edgeIndex: List[IndexEntry] = field(default_factory=list)
    reachabilities: List[Reachability] = field(default_factory=list)
    areas: List[Area] = field(default_factory=list)
    nodes: List[Node] = field(default_factory=list)
    portals: List[Portal] = field(default_factory=list)
    portalIndex: List[IndexEntry] = field(default_factory=list)
    clusters: List[Cluster] = field(default_factory=list)
    obstaclePVS: List[ObstaclePvsByte] = field(default_factory=list)
    reachNames: List[Any] = field(default_factory=list)
    traversalAnimNames: List[Any] = field(default_factory=list)
    dependencyNames: List[Any] = field(default_factory=list)
    interactionEntityNames: List[Any] = field(default_factory=list)
    cover: List[Cover] = field(default_factory=list)
    areaCoverIndex: List[IndexEntry] = field(default_factory=list)
    touchingCoverIndex: List[IndexEntry] = field(default_factory=list)
    traversalPoints: List[TraversalPoint] = field(default_factory=list)
    hintNodes: List[HintNode] = field(default_factory=list)
    trees: List[Tree] = field(default_factory=list)
    #: binary-only, one per area, no text lump
    areaBounds: List[AreaBounds] = field(default_factory=list)

    # -- derived ------------------------------------------------------
    def counts(self) -> Dict[str, int]:
        return {L.attr: len(getattr(self, L.attr)) for L in LUMPS}

    def relink_reachabilities(self) -> None:
        """Reproduce the fix-up idAAS2File::Load runs after the text lumps.

        For each reachability i in order: push i onto the front of
        ``areas[r.from_area].first_reach_from`` (chaining through
        ``r.next_from``) and onto ``areas[r.to_area].first_reach_to``
        (chaining through ``r.next_to``).
        """
        for a in self.areas:
            a.first_reach_from = -1
            a.first_reach_to = -1
        for i, r in enumerate(self.reachabilities):
            af = self.areas[r.from_area]
            r.next_from = af.first_reach_from
            af.first_reach_from = i
            at = self.areas[r.to_area]
            r.next_to = at.first_reach_to
            at.first_reach_to = i

    def text_projection(self) -> Any:
        """Everything the *text* serialisation carries, as plain data.

        Fields the text grammar cannot express (reachability ``pad_a`` /
        ``runtime18`` / links, area ``first_reach_*`` / ``runtime1c``, portal
        ``pad``, cover ``pad22`` / ``d30`` / ``d34``, traversal-point
        ``w3a``, and the whole ``areaBounds`` array) are excluded.
        """
        # the version stamp is deliberately excluded: write_text always
        # emits 3.22 because that is the only pair Load accepts, whatever
        # the source file said (binary files say 3.29).
        out: List[Any] = [
            self.crc,
            self.firstFakeVertex, self.firstFakeEdge,
            self.firstFakeEdgeIndex, self.firstFakeArea,
            self.settings.type, self.settings.fileExtensionAAS,
            self.settings.groupName, self.settings.explicitGroupName,
            [_fmt_float(w) if k == "f" else w
             for w, (_n, k) in zip(self.settings.words, SETTINGS_WORDS)],
        ]
        for L in LUMPS:
            if L.text is None:
                continue
            recs = getattr(self, L.attr)
            if issubclass(L.rec, RawRecord):
                out.append([r.data for r in recs])
            else:
                out.append([tuple(r.text_tokens()) for r in recs])
        return out


# --------------------------------------------------------------------------
# binary
# --------------------------------------------------------------------------

def read_binary(data: bytes) -> AasFile:
    """Decode a binary ``2SAA`` payload.  ``write_binary`` inverts it byte
    for byte."""
    if len(data) < 30:
        raise AasError("too short for an AAS header")
    if data[:4] != BINARY_MAGIC:
        raise AasError("not a binary AAS file (magic %r)" % data[:4])
    f = AasFile()
    f.major, f.minor = data[4], data[5]
    if (f.major, f.minor) != BINARY_VERSION:
        raise AasError("binary AAS version %d.%d, expected %d.%d"
                       % (f.major, f.minor, *BINARY_VERSION))
    (f.crc, f.map_version, f.firstFakeVertex, f.firstFakeEdge,
     f.firstFakeEdgeIndex, f.firstFakeArea) = struct.unpack_from(">II4i",
                                                                 data, 6)
    off = 30
    f.settings, off = AasSettings.read_binary(data, off)
    for L in LUMPS:
        if off + 4 > len(data):
            raise AasError("truncated before lump %s" % L.attr)
        n = struct.unpack_from(">I", data, off)[0]
        off += 4
        need = n * L.rec.size
        if n < 0 or off + need > len(data):
            raise AasError("lump %s claims %d records (%d bytes), %d left"
                           % (L.attr, n, need, len(data) - off))
        recs = [L.rec.unpack(data, off + i * L.rec.size) for i in range(n)]
        off += need
        setattr(f, L.attr, recs)
    if off != len(data):
        raise AasError("%d trailing bytes after the last lump"
                       % (len(data) - off))
    return f


def write_binary(f: AasFile) -> bytes:
    out = [BINARY_MAGIC,
           bytes((BINARY_VERSION[0], BINARY_VERSION[1])),
           struct.pack(">II4i", _u32(f.crc), _u32(f.map_version),
                       f.firstFakeVertex, f.firstFakeEdge,
                       f.firstFakeEdgeIndex, f.firstFakeArea),
           f.settings.write_binary()]
    for L in LUMPS:
        recs = getattr(f, L.attr)
        out.append(struct.pack(">I", len(recs)))
        for r in recs:
            out.append(r.pack())
    return b"".join(out)


# --------------------------------------------------------------------------
# text
# --------------------------------------------------------------------------

def _lump_text(name: str, recs: Sequence[Any]) -> List[str]:
    L = ["%s %d {" % (name, len(recs))]
    for i, r in enumerate(recs):
        toks = r.text_tokens()
        if isinstance(r, Tree):
            L.append("\t%d ( %s ) %s" % (i, " ".join(toks[:3]),
                                         " ".join(toks[3:])))
        elif isinstance(r, Reachability):
            L.append("\t%d ( %s (%s) (%s) )"
                     % (i, " ".join(toks[:4]), " ".join(toks[4:7]),
                        " ".join(toks[7:10])))
        elif isinstance(r, Name128):
            L.append("\t%d %s" % (i, toks[0]))
        else:
            L.append("\t%d ( %s )" % (i, " ".join(toks)))
    L.append("}")
    return L


def write_text(f: AasFile) -> str:
    """Serialise as a ZIONAAS text file the retail engine will parse.

    The version stamp is forced to 3.22 because ``idAAS2File::Load``
    rejects anything else.  ``areaBounds`` has no text lump and is dropped;
    so are the runtime-only fields listed in ``AasFile.text_projection``.
    """
    L = ["ZIONAAS %d.%d" % TEXT_VERSION, "",
         str(_u32(f.crc)), "",
         "firstFakeVertex %d" % f.firstFakeVertex,
         "firstFakeEdge %d" % f.firstFakeEdge,
         "firstFakeEdgeIndex %d" % f.firstFakeEdgeIndex,
         "firstFakeArea %d" % f.firstFakeArea, ""]
    body = "\r\n".join(L) + "\r\n" + f.settings.write_text() + "\r\n"
    parts = [body]
    for text_name in TEXT_LUMP_ORDER:
        spec = LUMP_BY_TEXT[text_name]
        recs = getattr(f, spec.attr)
        if issubclass(spec.rec, RawRecord) and recs:
            raise AasError(
                "lump %s has %d records but its text record grammar is "
                "not recovered (parser %s)" % (text_name, len(recs),
                                               spec.parser))
        parts.append("\r\n".join(_lump_text(text_name, recs)) + "\r\n")
    return "".join(parts)


_TOKEN_RE = re.compile(r'"[^"]*"|[(){}]|[^\s(){}]+')


class _Lexer:
    def __init__(self, text: str):
        self.toks = _TOKEN_RE.findall(text)
        self.i = 0

    def peek(self) -> Optional[str]:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self) -> str:
        if self.i >= len(self.toks):
            raise AasError("unexpected end of AAS text")
        t = self.toks[self.i]
        self.i += 1
        return t

    def expect(self, want: str) -> None:
        t = self.next()
        if t != want:
            raise AasError("expected %r, got %r (token %d)"
                           % (want, t, self.i - 1))

    def int_(self) -> int:
        return int(float(self.next()))

    def float_(self) -> float:
        return float(self.next())


def _read_settings(lx: _Lexer) -> AasSettings:
    s = AasSettings()
    by_name = {n: i for i, (n, _k) in enumerate(SETTINGS_WORDS)}
    lx.expect("{")
    while True:
        t = lx.next()
        if t == "}":
            break
        key = t
        if lx.peek() == "=":
            lx.next()
        if key == "type":
            v = lx.next().strip('"')
            s.type = SETTINGS_TYPES_REV.get(v, int(v) if v.isdigit() else 1)
        elif key in ("fileExtensionAAS", "groupName", "explicitGroupName",
                     "exclusionGroupName"):
            v = lx.next().strip('"')
            if key == "exclusionGroupName":
                s.extra[key] = '"%s"' % v
            else:
                setattr(s, key, v)
        elif key == "bbox":
            # ( x y z )-( x y z )
            vals = []
            for _ in range(2):
                lx.expect("(")
                vals += [lx.float_() for _ in range(3)]
                lx.expect(")")
                if lx.peek() == "-":
                    lx.next()
            for i in range(6):
                s.words[i] = vals[i]
        elif key == "gravity":
            lx.expect("(")
            g = [lx.float_() for _ in range(3)]
            lx.expect(")")
            m = (g[0] ** 2 + g[1] ** 2 + g[2] ** 2) ** 0.5
            if m:
                s.words[8], s.words[9], s.words[10] = (g[0] / m, g[1] / m,
                                                       g[2] / m)
            else:
                s.words[8] = s.words[9] = s.words[10] = 0.0
            s.words[11] = m
        elif key in by_name:
            i = by_name[key]
            kind = SETTINGS_WORDS[i][1]
            s.words[i] = lx.float_() if kind == "f" else lx.int_()
        else:
            s.extra[key] = lx.next()
    # gravity is stored normalised as float32; round-trip through float32
    for i in (8, 9, 10, 11):
        s.words[i] = struct.unpack(">f", struct.pack(">f", s.words[i]))[0]
    return s


def _read_record(lx: _Lexer, rec: type):
    """Parse one record body (after its index token) into ``rec``."""
    vals: Dict[str, Any] = {}
    if rec in (Plane, Vertex):
        lx.expect("(")
        got = [lx.float_() for _ in range(rec.text_matrix)]
        lx.expect(")")
        return rec(*got)
    if rec is Tree:
        lx.expect("(")
        f3 = [lx.float_() for _ in range(3)]
        lx.expect(")")
        i3 = [lx.int_() for _ in range(3)]
        return Tree(*f3, *i3)
    if rec is Name128:
        raw = lx.next().strip('"').encode("latin-1")[:127]
        return Name128(raw + b"\0" * (128 - len(raw)))
    if rec is Reachability:
        lx.expect("(")
        head = [lx.int_() for _ in range(4)]
        lx.expect("(")
        st = [lx.int_() for _ in range(3)]
        lx.expect(")")
        lx.expect("(")
        en = [lx.int_() for _ in range(3)]
        lx.expect(")")
        lx.expect(")")
        return Reachability(_u32(head[0]), _u16(head[1]), _u16(head[2]),
                            _u16(head[3]), 0, *(_s16(v) for v in st),
                            *(_s16(v) for v in en), b"\0" * 8, -1, -1)
    lx.expect("(")
    toks: List[Any] = []
    for kind in rec.text_kinds:
        toks.append(lx.float_() if kind == "f" else lx.int_())
    lx.expect(")")
    for name, v in zip(rec.text_order, toks):
        vals[name] = v
    return _build(rec, vals)


_DEFAULTS = {
    Reachability: dict(pad_a=0, runtime18=b"\0" * 8, next_from=-1, next_to=-1),
    Area: dict(first_reach_from=-1, first_reach_to=-1, runtime1c=0),
    Portal: dict(pad=0),
    Cover: dict(pad22=0, d30=0x3FFF, d34=0),
    TraversalPoint: dict(w3a=0),
}
_MASKS = {"H": _u16, "B": lambda v: v & 0xFF, "I": _u32, "i": _s32, "h": _s16}


def _build(rec: type, vals: Dict[str, Any]):
    """Instantiate ``rec`` from parsed text values plus parser defaults."""
    out = dict(_DEFAULTS.get(rec, {}))
    out.update(vals)
    # mask integers to their on-disk width so text round-trips exactly
    fmt = rec._struct.format
    if isinstance(fmt, bytes):
        fmt = fmt.decode()
    codes = _expand_fmt(fmt)
    args = []
    for name, code in zip(rec._order, codes):
        v = out.get(name, 0)
        if code in _MASKS and isinstance(v, int):
            v = _MASKS[code](v)
        args.append(v)
    return rec(*args)


def _expand_fmt(fmt: str) -> List[str]:
    codes: List[str] = []
    n = ""
    for ch in fmt:
        if ch in "<>=!@":
            continue
        if ch.isdigit():
            n += ch
            continue
        rep = int(n) if n else 1
        n = ""
        if ch == "s":
            codes.append("s")
        else:
            codes.extend([ch] * rep)
    return codes


def read_text(text: str) -> AasFile:
    """Parse a ZIONAAS text file.

    Accepts any major.minor (shipped classic-map files are 3.19); the
    retail engine itself only accepts 3.22.
    """
    if isinstance(text, bytes):
        text = text.decode("latin-1")
    lx = _Lexer(text)
    lx.expect("ZIONAAS")
    ver = lx.next()
    if "." not in ver:
        raise AasError("malformed version number %r" % ver)
    f = AasFile()
    f.major, f.minor = (int(x) for x in ver.split(".", 1))
    f.crc = _u32(lx.int_())
    for name in ("firstFakeVertex", "firstFakeEdge", "firstFakeEdgeIndex",
                 "firstFakeArea"):
        lx.expect(name)
        setattr(f, name, lx.int_())
    while True:
        t = lx.peek()
        if t is None:
            break
        lx.next()
        if t == "settings":
            f.settings = _read_settings(lx)
            continue
        spec = LUMP_BY_TEXT.get(t)
        if spec is None:
            raise AasError('idAAS2File::Load: bad token "%s"' % t)
        n = lx.int_()
        lx.expect("{")
        recs = []
        for _ in range(n):
            lx.int_()                       # the per-record index token
            recs.append(_read_record(lx, spec.rec))
        lx.expect("}")
        setattr(f, spec.attr, recs)
    return f


# --------------------------------------------------------------------------
# convenience
# --------------------------------------------------------------------------

def load(path: str) -> AasFile:
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] == BINARY_MAGIC:
        return read_binary(data)
    return read_text(data.decode("latin-1"))
