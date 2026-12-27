"""DOOM 2016 md6 cooked-binary codec (snaphak-re / md6-encoder campaign).

Reverse-engineered from the engine readers/writer; see
docs/truth/codec/md6-cooked-format.md and its maintained verification recipes:
  - md6mesh: magic+version 0x2b024d4d ("MM" v0x22b)  -- idMD6Model cooked reader
  - md6skl : magic+version 0x0e02534d ("SM" v0x20e)  -- idMD6Skel cooked reader (FUN_14149e900 area)
  - writer : idMD6Skel WriteBinaryFile (FUN_1414ae630) confirms the skel write order

Key facts (DIRECT):
  * All multibyte scalars are stored BIG-ENDIAN on disk (the engine byte-reverses after read).
  * The mesh<->skel "link value" is a build TIMESTAMP for cook-cache staleness, NOT a checksum;
    the retail engine short-circuits the staleness check, so any value loads. No checksum/signature gate.
  * Strings (idStr) are written as [u32 LE length][length bytes] (no trailing NUL in the count;
    NB the length is LITTLE-endian, unlike the BE header scalars).

Scope: this module proves a byte-identical ROUND-TRIP (decode -> encode == original) of shipped
cooked files, which is the "we understand the format" proof. Semantic field interpretation
(which float is position vs packed normal) is layered on top and is not required for round-trip.

This is the seed of the open-source md6 encoder for custom-asset import.
"""
from __future__ import annotations
import struct
from dataclasses import dataclass, field
from typing import List

MD6MESH_MAGIC = b"\x2b\x02\x4d\x4d"   # on-disk bytes; "MM" v0x022b
MD6SKL_MAGIC = b"\x0e\x02\x53\x4d"    # on-disk bytes; "SM" v0x020e


class Md6Error(Exception):
    pass


# --------------------------------------------------------------------------- skl
@dataclass
class Md6Skl:
    """Cooked md6 skeleton. Round-trippable structural model.

    Layout (DIRECT, from idMD6Skel cooked reader + writer FUN_1414ae630):
      [4]  magic+version  = MD6SKL_MAGIC
      [4]  timestamp      (BE; cache-staleness only, arbitrary in retail)
      [4]  dataSize       (BE; size of the idMD6SkelData block that follows)
      [dataSize] data     (the idMD6SkelData block: header of u16 offsets + joint tables +
                           base/inverse-base pose matrices; kept opaque for round-trip)
      tail: per-joint + per-userchannel NAME table (see _split_names)
    """
    timestamp: bytes
    data: bytes
    names: List[bytes]
    name_terminator: bytes = b""   # any trailing bytes after the last parsed name (should be empty)

    @property
    def num_joints(self) -> int:
        # idMD6SkelData.numJoints @ +2 (BE u16), numUserChannels @ +4
        return struct.unpack_from(">H", self.data, 2)[0]

    @property
    def num_user_channels(self) -> int:
        return struct.unpack_from(">H", self.data, 4)[0]


def parse_skl(buf: bytes) -> Md6Skl:
    if buf[:4] != MD6SKL_MAGIC:
        raise Md6Error("bad md6skl magic %r (want %r)" % (buf[:4], MD6SKL_MAGIC))
    timestamp = buf[4:8]
    data_size = struct.unpack_from(">I", buf, 8)[0]
    off = 12
    data = buf[off:off + data_size]
    if len(data) != data_size:
        raise Md6Error("truncated skel data block: have %d want %d" % (len(data), data_size))
    off += data_size
    # tail = joint-name table then user-channel-name table.
    # Each entry is [u32 LE length][length bytes]  (NB: name lengths are little-endian on disk,
    # unlike the big-endian header scalars). Count = numJoints + numUserChannels.
    num_joints = struct.unpack_from(">H", data, 2)[0]
    num_user_channels = struct.unpack_from(">H", data, 4)[0]
    names: List[bytes] = []
    p = off
    for _ in range(num_joints + num_user_channels):
        ln = struct.unpack_from("<I", buf, p)[0]
        names.append(buf[p + 4:p + 4 + ln])
        p += 4 + ln
    terminator = buf[p:]   # trailing padding (zero-filled in observed samples)
    return Md6Skl(timestamp=timestamp, data=data, names=names, name_terminator=terminator)


def serialize_skl(s: Md6Skl) -> bytes:
    out = bytearray()
    out += MD6SKL_MAGIC
    out += s.timestamp
    out += struct.pack(">I", len(s.data))
    out += s.data
    for n in s.names:
        out += struct.pack("<I", len(n))   # name lengths are little-endian on disk
        out += n
    out += s.name_terminator
    return bytes(out)


# --------------------------------------------------------------------------- mesh (full geometry)
# Layout DIRECT from the cooked mesh reader decompile (md6_model_reader @0x149C950, re-derived
# 2026-07-19 via tools/re/run.ps1 decompile_rva.py 0x149CA5B -> .local/logs/decompile_rva.log) +
# byte-verified against all 5 shipped samples (tyrant-mesh-converter campaign):
#
#   [4]  magic 0x2b024d4d ("MM" v0x22b)
#   [4]  timestamp(model)   BE; retail-bypassed staleness, arbitrary
#   [4]  timestamp(skel)    BE; "Old skeleton" check, retail-bypassed
#   idStr skeletonName      [u32 LE len][bytes]; the reader LOADS this skeleton by name
#                           (FUN_141801380 on the skeleton mgr) -> "NULL skeleton" error if absent
#   [12] bounds min (3 BE f32) + [12] bounds max        (obj +0x140/+0x14c)
#   [1]  remapForSkinning (u8)
#   idStr auxName           empty in every shipped sample
#   [2]  jointRemapCount (BE u16) + [count] remap bytes
#   [24] bounds2 (6 BE f32)                             (FUN_140dfb7d0 -> obj+0x40)
#   mid block, VARIABLE length: u32 countA (BE) + countA x idStr + a fixed 36-byte
#        trailer. countA is a named-shape ("morph/open shape") table; the 36-byte
#        trailer is 9 BE f32 that are all-zero when countA==0 and carry real values
#        when it does not. countA==0 therefore yields exactly 40 bytes, which is what
#        the 5 tests/data/md6_samples files this layout was first derived from happen
#        to contain -- but that is NOT true of the shipped corpus. 7 of the 427 shipped
#        md6mesh entries carry countA>0, e.g.
#          characters/monsters/cacodemon/base/.../cacodemon.md6mesh  countA=1 "openShape"    -> 53 B
#          characters/monsters/mp_cacodemon/base/.../cacodemon.md6mesh countA=1 "openShape"  -> 53 B
#          characters/humans/male/base/.../scientist.md6mesh          countA=11 (viseme set) -> 158 B
#        Reading a fixed 40 bytes mis-parses every one of them (DIRECT: with the fixed
#        rule the following u32 on cacodemon is 4114572839; with the variable rule it is
#        12 and the next bytes are a well-formed [idStr meshName][idStr materialName]
#        pair -- verified over all 427 shipped meshes, see roundtrip_mesh).
#   [4]  numMeshes (BE u32) -> per-mesh (FUN_14149b240):
#        idStr meshName; idStr materialName; u8 flag; u32 numTexCoordSets; u32 numVerts;
#        u32 numTris; 6 BE f32 bounds; numVerts*0x30 verts; numTris*3 BE u16 indices;
#        u32 jointOffset; u32 numJoints; u32 checksum (dev-mode-only compare vs a
#        material-derived value FUN_1404f4410 -- retail never validates);
#        u8 hasMorphNormals [+ u8 wide + (8|4)*numVerts morph bytes];
#        u32 numBlendShapes [+ numBlendShapes*numVerts*8 bytes]
#   [4]  numMaterialRecords (BE u32) -> per record: idStr materialName + 3x BE u32
#        (observed: sequential index, 0, numVerts-1; one record per mesh in every sample)
#   [4]  trailing magic 0x2b024d4d -- REQUIRED ("Corrupt file" without it)
#
# The 0x30 vertex is idDrawVert (reference/snaphak_info/idlib.h L1225 -- source-defined):
#   xyz 3xf32 @0 | st 2xf32 @0xc | normal u8[4] @0x14 | tangent u8[4] @0x18 (w=handedness)
#   | color u8[4] @0x1c (doubles as joint indices in skinned samples) | vmtrTC 2xf32 @0x20
#   | vmtrSB 4xu16 @0x28 (VT fields; all-zero in rocket.md6mesh, garbage in others)
#   All scalars BE on disk; the byte[4] fields unswapped. Unit vectors pack as b=(v+1)*127.5.

VERT_SIZE = 0x30


class _Reader:
    def __init__(self, buf: bytes):
        self.b = buf
        self.p = 0

    def raw(self, n: int) -> bytes:
        v = self.b[self.p:self.p + n]
        if len(v) != n:
            raise Md6Error("truncated read: want %d at 0x%x, have %d" % (n, self.p, len(v)))
        self.p += n
        return v

    def u8(self) -> int:
        return self.raw(1)[0]

    def u16be(self) -> int:
        return struct.unpack(">H", self.raw(2))[0]

    def u32be(self) -> int:
        return struct.unpack(">I", self.raw(4))[0]

    def idstr(self) -> bytes:
        ln = struct.unpack(">I", self.raw(4)[::-1])[0]   # u32 LE length
        if ln > 0x10000:
            raise Md6Error("implausible idStr length %d at 0x%x" % (ln, self.p - 4))
        return self.raw(ln)


def _w_idstr(out: bytearray, s: bytes) -> None:
    out += struct.pack("<I", len(s))
    out += s


@dataclass
class Md6MeshGeom:
    """One mesh entry of a cooked md6mesh (geometry + its per-mesh header fields)."""
    name: bytes
    material: bytes
    flag: int = 1
    num_texcoord_sets: int = 1
    bounds: bytes = b"\x00" * 24          # 6 BE f32 (min,max)
    verts: bytes = b""                    # numVerts * 0x30 idDrawVert
    indices: bytes = b""                  # numTris * 3 BE u16
    joint_offset: int = 0
    num_joints: int = 0
    checksum: int = 0                     # stored-not-validated in retail
    has_morph_normals: int = 0
    morph_wide: int = 0
    morph_data: bytes = b""
    num_blend_shapes: int = 0
    blend_shape_data: bytes = b""

    @property
    def num_verts(self) -> int:
        return len(self.verts) // VERT_SIZE

    @property
    def num_tris(self) -> int:
        return len(self.indices) // 6


@dataclass
class Md6MeshFile:
    """Whole cooked md6mesh file. serialize_mesh(parse_mesh(buf)) == buf on shipped samples."""
    timestamp_model: bytes = b"\x00\x00\x00\x00"
    timestamp_skel: bytes = b"\x00\x00\x00\x00"
    skeleton_name: bytes = b""
    bounds_a: bytes = b"\x00" * 24        # min/max @+0x140/+0x14c (6 BE f32)
    remap_flag: int = 1
    aux_name: bytes = b""
    joint_remap: bytes = b""
    bounds_b: bytes = b"\x00" * 24        # 6 BE f32 (content bounds)
    # Authoritative on-disk bytes of the variable-length mid block; serialize_mesh
    # writes this verbatim, so a parsed file round-trips regardless of countA.
    # The default is the countA==0 encoding (u32 0 + 36 zero bytes = 40), which is
    # what this codec emits for meshes we author.
    mid_block: bytes = b"\x00" * 40
    # Decoded read-only VIEW of the block's named-shape table. Populated by
    # parse_mesh; mutating it does NOT change what serialize_mesh writes -- rebuild
    # mid_block via build_mid_block() for that.
    mid_shape_names: List[bytes] = field(default_factory=list)
    meshes: List[Md6MeshGeom] = field(default_factory=list)
    material_records: List[tuple] = field(default_factory=list)   # (name, u32, u32, u32)


MID_TRAILER_SIZE = 36


def _read_mid_block(r: "_Reader") -> tuple:
    """Read the variable-length mid block; return (raw_bytes, [name, ...]).

    Layout: u32 countA (BE) + countA x idStr + a fixed 36-byte trailer.
    """
    start = r.p
    count = r.u32be()
    if count > 256:
        raise Md6Error("implausible mid-block shape count %d at 0x%x" % (count, start))
    names = [r.idstr() for _ in range(count)]
    r.raw(MID_TRAILER_SIZE)
    return r.b[start:r.p], names


def build_mid_block(names=(), trailer: bytes = b"\x00" * MID_TRAILER_SIZE) -> bytes:
    """Encode a mid block from a named-shape list; inverse of _read_mid_block."""
    if len(trailer) != MID_TRAILER_SIZE:
        raise Md6Error("mid-block trailer must be %d bytes" % MID_TRAILER_SIZE)
    out = bytearray(struct.pack(">I", len(names)))
    for n in names:
        _w_idstr(out, n)
    out += trailer
    return bytes(out)


def parse_mesh(buf: bytes) -> Md6MeshFile:
    if buf[:4] != MD6MESH_MAGIC:
        raise Md6Error("bad md6mesh magic %r (want %r)" % (buf[:4], MD6MESH_MAGIC))
    r = _Reader(buf)
    r.raw(4)
    f = Md6MeshFile()
    f.timestamp_model = r.raw(4)
    f.timestamp_skel = r.raw(4)
    f.skeleton_name = r.idstr()
    f.bounds_a = r.raw(24)
    f.remap_flag = r.u8()
    f.aux_name = r.idstr()
    n_remap = r.u16be()
    f.joint_remap = r.raw(n_remap)
    f.bounds_b = r.raw(24)
    f.mid_block, f.mid_shape_names = _read_mid_block(r)
    n_meshes = r.u32be()
    for _ in range(n_meshes):
        m = Md6MeshGeom(name=r.idstr(), material=r.idstr())
        m.flag = r.u8()
        m.num_texcoord_sets = r.u32be()
        nv = r.u32be()
        nt = r.u32be()
        m.bounds = r.raw(24)
        m.verts = r.raw(nv * VERT_SIZE)
        m.indices = r.raw(nt * 6)
        m.joint_offset = r.u32be()
        m.num_joints = r.u32be()
        m.checksum = r.u32be()
        m.has_morph_normals = r.u8()
        if m.has_morph_normals:
            m.morph_wide = r.u8()
            m.morph_data = r.raw((8 if m.morph_wide else 4) * nv)
        m.num_blend_shapes = r.u32be()
        if m.num_blend_shapes and not m.has_morph_normals:
            m.blend_shape_data = r.raw(m.num_blend_shapes * nv * 8)
        f.meshes.append(m)
    n_mat = r.u32be()
    for _ in range(n_mat):
        name = r.idstr()
        a, b, c = r.u32be(), r.u32be(), r.u32be()
        f.material_records.append((name, a, b, c))
    footer = r.raw(4)
    if footer != MD6MESH_MAGIC:
        raise Md6Error("missing trailing magic footer (got %r)" % footer)
    if r.p != len(buf):
        raise Md6Error("%d unparsed trailing bytes at 0x%x" % (len(buf) - r.p, r.p))
    return f


def serialize_mesh(f: Md6MeshFile) -> bytes:
    out = bytearray()
    out += MD6MESH_MAGIC
    out += f.timestamp_model
    out += f.timestamp_skel
    _w_idstr(out, f.skeleton_name)
    out += f.bounds_a
    out.append(f.remap_flag)
    _w_idstr(out, f.aux_name)
    out += struct.pack(">H", len(f.joint_remap))
    out += f.joint_remap
    out += f.bounds_b
    out += f.mid_block
    out += struct.pack(">I", len(f.meshes))
    for m in f.meshes:
        _w_idstr(out, m.name)
        _w_idstr(out, m.material)
        out.append(m.flag)
        out += struct.pack(">III", m.num_texcoord_sets, m.num_verts, m.num_tris)
        out += m.bounds
        out += m.verts
        out += m.indices
        out += struct.pack(">III", m.joint_offset, m.num_joints, m.checksum)
        out.append(m.has_morph_normals)
        if m.has_morph_normals:
            out.append(m.morph_wide)
            out += m.morph_data
        out += struct.pack(">I", m.num_blend_shapes)
        if m.num_blend_shapes and not m.has_morph_normals:
            out += m.blend_shape_data
    out += struct.pack(">I", len(f.material_records))
    for name, a, b, c in f.material_records:
        _w_idstr(out, name)
        out += struct.pack(">III", a, b, c)
    out += MD6MESH_MAGIC
    return bytes(out)


# --------------------------------------------------------------------------- vertex pack helpers
def pack_vertex(pos, uv, normal, tangent, tangent_w: int = 0,
                color: bytes = b"\x00\x00\x00\x00", normal_w: int = 0) -> bytes:
    """Pack one idDrawVert (0x30 bytes, on-disk BE form).

    pos/uv: float tuples. normal/tangent: unit float3, packed as b=(v+1)*127.5.
    SKINNING semantics (DIRECT from the shipped skinning vertex shader,
    tyrant-model-distortion 2026-07-21):
      color    : 4 joint indices, ALL live (indices = uvec4(in_Color*255)).
      tangent_w: bit7 = bitangent-handedness sign (floor(t/128)*2-1);
                 bits 0-6 = blend weight1 for color[1], w1 = (t & 0x7f)/254.
      normal_w : nibble-packed weights -- high nibble/45 = w2 for color[2],
                 low nibble/60 = w3 for color[3]; w0 = 1 - w1 - w2 - w3 on
                 color[0]. Rigid vert = weights 0 + all four color bytes equal.
    vmtr fields zeroed (rocket.md6mesh ships all-zero vmtr and renders).
    """
    def pb(v):
        return bytes(max(0, min(255, int(round((c + 1.0) * 127.5)))) for c in v)
    return (struct.pack(">3f", *pos) + struct.pack(">2f", *uv)
            + pb(normal) + bytes([normal_w]) + pb(tangent) + bytes([tangent_w])
            + color + b"\x00" * 16)


def pack_bounds(bmin, bmax) -> bytes:
    return struct.pack(">6f", *bmin, *bmax)


# --------------------------------------------------------------------------- roundtrip helpers


# --------------------------------------------------------------------------- roundtrip helpers
def roundtrip_skl(buf: bytes) -> bool:
    return serialize_skl(parse_skl(buf)) == buf


def roundtrip_mesh(buf: bytes) -> bool:
    return serialize_mesh(parse_mesh(buf)) == buf
