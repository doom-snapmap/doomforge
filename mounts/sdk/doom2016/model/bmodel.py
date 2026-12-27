"""DOOM 2016 BMODEL (cooked static model) codec for models with inline 48-byte vertices.

This is the maintained promotion of the proven codec from the
resource-registration ``eternal-blade-model`` workspace
(``scripts/bmodel_codec.py``): magic ``0x424d4c1b`` (LE bytes
``1b 4c 4d 42``), BE floats/counts, inline geometry, byte-identical
round-trip proven on the shipped ``tv_static`` and ``fogvolume`` samples and
on the generated demon ``blade.bmodel``.  The format evidence (engine
``WriteStaticBModel`` decompile plus the sample round-trips) is recorded in
that workspace's ``evidence/bmodel_format.md``; the permanent regression is
``tests/test_doomforge_bmodel_codec.py``.

File layout::

    [0:4]   magic     0x424d4c1b (LE bytes 1b 4c 4d 42)
    [4:8]   version   BE u32 (varies per shipped cook; not a validated constant)
    [8:12]  numSurf   BE u32 (one record per draw surface)
    -- for each surface --
            matLen LE u32 ; material bytes
            matHash 4 B (runtime material id; NOT a stable name hash)
            ff ff ff ff ; 00*8
            numVerts BE u32 ; numIndices BE u32
            descriptor 00 01 80 1f (constant)
            10 BE f32 [1,1,1,0,0,0,1,1,0,0] (identity vertex transform)
            verts[numVerts] (48 B each) ; indices[numIndices] BE u16
            bounds 6 BE f32 (min xyz, max xyz) ; 00*4 ; mark 1b 4c 4d 42
    -- material ranges --
            BE u32 material-range count
            per range: matLen LE u32 + material ; BE u32 surface, first and last vertex

Vertex (48 B): ``pos 3xBE-f32 | uv 2xBE-f32 | normal 4xu8 | tangent 4xu8 |
color RGBA | tail 16 B`` (second-uv/flags; :data:`DEFAULT_VERTEX_TAIL` is
the shipped FX-card default).

``matHash`` is ``material->+0x44`` at cook time; a stale value is a load-time
warning followed by a by-name material re-resolve, so :func:`emit` defaults
to a CRC32-of-material placeholder, which is non-fatal in-engine.
"""

from __future__ import annotations

import binascii
import struct
from dataclasses import dataclass


MAGIC4 = bytes.fromhex("1b4c4d42")
DESCRIPTOR = bytes.fromhex("0001801f")
HEADER_FLOATS = (1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 1.0, 0.0, 0.0)
FOOTER_MARK = MAGIC4
VERTEX_SIZE = 48
# AllocStaticTriSurfVerts accepts at most this many vertices in each independent draw.
MAX_SURFACE_VERTICES = 65535
# Header of the tv_static cook, also used by the verified blade conversion.
EDITOR_HEADER = bytes.fromhex("1b4c4d4250e5bc05")
# the per-vertex tail seen on the shipped tv_static FX card
# (second-texcoord default + flags)
DEFAULT_VERTEX_TAIL = bytes.fromhex("0000000000000000ffff000000000000")
DEFAULT_VERTEX_COLOR = b"\xc7\xc7\xc7\xff"


class BModelCodecError(ValueError):
    """A BMODEL body is malformed, or emit inputs are invalid."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def double_sided(indices):
    """Supply the missing reverse triangles of a two-sided surface on a culled pass."""
    idx = tuple(indices)
    faces = {idx[i:i+3] for i in range(0, len(idx), 3)}
    reverse = []
    for a, b, c in sorted(faces):
        if a == b or b == c or a == c:
            continue
        if not faces.intersection(((a, c, b), (c, b, a), (b, a, c))):
            reverse.extend((a, c, b))
    return idx + tuple(reverse)


def _fail(code: str, message: str) -> BModelCodecError:
    return BModelCodecError(code, message)


def _beu(data, offset):
    return struct.unpack_from(">I", data, offset)[0]


def _leu(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def parse(data):
    """Parse one cooked single-surface BMODEL body into its exact fields.

    Returns a dict whose fields round-trip byte-identically through
    :func:`emit` (pass ``mat_hash=parsed["matHash"]``): ``magic8``,
    ``numSurf``, ``material``, ``matHash``, ``minus1``, ``zeros8``, ``nv``,
    ``ni``, ``desc``, ``hfloats``, ``verts`` (list of 48-byte records),
    ``indices``, ``footer`` (raw bytes), ``bmin``, ``bmax``.
    """
    if type(data) is not bytes:
        raise _fail("bmodel_source_type", "bmodel source must be exact immutable bytes")
    if len(data) < 12:
        raise _fail("bmodel_truncated", "bmodel source is shorter than its header")
    if data[:4] != MAGIC4:
        raise _fail(
            "bmodel_magic_invalid",
            "bad magic %s (expected %s)" % (data[:4].hex(), MAGIC4.hex()),
        )
    magic8 = data[:8]
    num_surfaces = _beu(data, 8)
    if num_surfaces != 1:
        raise _fail(
            "bmodel_surface_count_unsupported",
            "numSurf == %d; use parse_surfaces for a multi-surface model"
            % num_surfaces,
        )
    result, offset = _read_surface(data, 12)
    if offset + 24 > len(data):
        raise _fail("bmodel_truncated", "model bounds are truncated")
    bmin = struct.unpack_from(">3f", data, offset)
    bmax = struct.unpack_from(">3f", data, offset + 12)
    return dict(result, magic8=magic8, numSurf=num_surfaces, footer=data[offset:], bmin=bmin, bmax=bmax)


def _read_surface(data, offset, *, geometry=True, version=0x1b):
    try:
        material_length = _leu(data, offset)
        offset += 4
        if offset + material_length + 16 + 8 + 4 + 40 > len(data):
            raise _fail(
                "bmodel_truncated",
                "surface header does not fit the source body",
            )
        material = data[offset:offset + material_length]
        offset += material_length
        hash_size = 4 if version == 0x1b else 0
        mat_hash = data[offset:offset + hash_size]
        offset += hash_size
        minus1 = data[offset:offset + 4]
        offset += 4
        zeros8 = data[offset:offset + 8]
        offset += 8
        # Stock virtual-texture draws can name a list of patches before the geometry header.
        patches = _beu(zeros8, 4)
        if geometry and patches:
            raise _fail("bmodel_layout_unsupported", "full geometry decoding does not support draw patches")
        for _ in range(patches):
            offset += 4 + _leu(data, offset)
        num_verts = _beu(data, offset)
        num_indices = _beu(data, offset + 4)
        offset += 8
        descriptor = data[offset:offset + 4]
        offset += 4
        header_floats = struct.unpack_from(">10f", data, offset)
        offset += 40
        vertex_start = offset
        vertex_end = vertex_start + num_verts * VERTEX_SIZE
        index_end = vertex_end + num_indices * 2
        if index_end > len(data):
            raise _fail(
                "bmodel_truncated",
                "declared vertex/index/footer regions do not fit the source body",
            )
        if not geometry:
            return dict(material=material, nv=num_verts, ni=num_indices, vertex_start=vertex_start), index_end
        verts = [
            data[vertex_start + i * VERTEX_SIZE:
                 vertex_start + (i + 1) * VERTEX_SIZE]
            for i in range(num_verts)
        ]
        indices = list(struct.unpack_from(">%dH" % num_indices, data, vertex_end))
    except struct.error as exc:
        raise _fail("bmodel_truncated", "surface ends mid-field") from exc
    return dict(material=material, matHash=mat_hash, minus1=minus1, zeros8=zeros8,
                nv=num_verts, ni=num_indices, desc=descriptor, hfloats=header_floats,
                verts=verts, indices=indices), index_end


def draw_geometry_spans(data):
    """Yield each native draw's material, vertex offset, vertex count and index count.

    Accept a read-only file mapping. Stock revisions 0x19/1a omit the material hash,
    and models without drawable geometry have an empty surface table.
    """
    if len(data) < 12 or data[1:4] != MAGIC4[1:] or data[0] not in (0x19, 0x1a, 0x1b):
        raise _fail("bmodel_magic_invalid", "expected a cooked static model")
    offset = 12
    for index in range(_beu(data, 8)):
        try:
            surface, end = _read_surface(data, offset, geometry=False, version=data[0])
        except BModelCodecError as exc:
            raise _fail(exc.code, f"draw {index}: {exc}") from exc
        offset = end + 32
        if offset > len(data):
            raise _fail("bmodel_truncated", f"draw {index}: missing surface bounds")
        yield surface["material"], surface["vertex_start"], surface["nv"], surface["ni"]


def draw_vertex_counts(data):
    """Yield each draw's material and vertex count without decoding its geometry."""
    for material, _, count, _ in draw_geometry_spans(data):
        yield material, count


def draw_bounds(data):
    """Union of all cooked draw bounds, in the coordinates the game renders."""
    surfaces = parse_surfaces(data)["surfaces"]
    if not surfaces:
        return None
    return (tuple(min(s["bmin"][i] for s in surfaces) for i in range(3)),
            tuple(max(s["bmax"][i] for s in surfaces) for i in range(3)))


def parse_surfaces(data):
    """Read the inline draw surfaces, model bounds and material ranges of a static model."""
    if not isinstance(data, bytes) or len(data) < 12 or data[:4] != MAGIC4:
        raise _fail("bmodel_magic_invalid", "expected a cooked static model")
    count = _beu(data, 8)
    surfaces = []
    offset = 12
    for _ in range(count):
        surface, offset = _read_surface(data, offset)
        if surface["desc"] != DESCRIPTOR or surface["zeros8"][4:] != bytes(4):
            raise _fail("bmodel_layout_unsupported", "expected inline 48-byte vertices without draw patches")
        if offset + 32 > len(data) or data[offset + 28:offset + 32] != FOOTER_MARK:
            raise _fail("bmodel_footer_invalid", "expected inline surface bounds")
        surface["bmin"] = struct.unpack_from(">3f", data, offset)
        surface["bmax"] = struct.unpack_from(">3f", data, offset + 12)
        surfaces.append(surface)
        offset += 32
    if not surfaces or offset + 4 > len(data):
        raise _fail("bmodel_footer_invalid", "expected material range table")
    range_count = _beu(data, offset)
    offset += 4
    ranges = []
    for _ in range(range_count):
        if offset + 4 > len(data):
            raise _fail("bmodel_truncated", "missing material range")
        length = _leu(data, offset)
        start = offset + 4
        end = start + length
        if end + 12 > len(data):
            raise _fail("bmodel_truncated", "incomplete material range")
        surface, first, last = struct.unpack_from(">3I", data, end)
        if surface >= count or not first <= last < surfaces[surface]["nv"]:
            raise _fail("bmodel_range_invalid", "material range lies outside its surface")
        ranges.append((data[start:end], surface, first, last))
        offset = end + 12
    if offset != len(data):
        raise _fail("bmodel_footer_invalid", "unexpected bytes after material ranges")
    return dict(magic8=data[:8], surfaces=surfaces, ranges=ranges)


@dataclass
class DrawSurface:
    material: bytes
    vertices: list[bytes]
    indices: list[int]
    bmin: tuple
    bmax: tuple
    material_hash: bytes | None = None
    patches: tuple[bytes, ...] = ()


def emit(magic8, material, verts, indices, bmin, bmax, mat_hash=None):
    """Emit one cooked single-surface BMODEL body.

    ``magic8``: 8 magic+version bytes (copy a shipped model's bytes 0-7 --
    version varies per cook and is not a validated constant).  ``material``:
    exact material-name bytes.  ``verts``: list of 48-byte vertex records
    (see :func:`make_vertex`).  ``indices``: triangle indices (u16 range).
    ``bmin``/``bmax``: 3-tuples of bound floats.  ``mat_hash`` defaults to
    BE CRC32 of ``material`` (a non-fatal placeholder; the engine re-resolves
    the material by name on a matHash mismatch).
    """
    return emit_surfaces(magic8, [DrawSurface(material, verts, indices, bmin, bmax, mat_hash)])


def emit_surfaces(magic8, surfaces):
    """Write a model with one material range per independently indexed surface."""
    if type(magic8) is not bytes or len(magic8) != 8 or magic8[:4] != MAGIC4:
        raise _fail(
            "bmodel_magic_invalid",
            "magic8 must be 8 bytes beginning with %s" % MAGIC4.hex(),
        )
    if not surfaces:
        raise _fail("bmodel_geometry_empty", "at least one draw surface is required")
    out = bytearray(magic8)
    out += struct.pack(">I", len(surfaces))
    for surface in surfaces:
        _write_surface(out, surface)
        out += struct.pack(">6f", *surface.bmin, *surface.bmax) + bytes(4) + FOOTER_MARK
    out += struct.pack(">I", len(surfaces))
    for index, surface in enumerate(surfaces):
        out += struct.pack("<I", len(surface.material)) + surface.material
        out += struct.pack(">3I", index, 0, len(surface.vertices) - 1)
    return bytes(out)


def _write_surface(out, surface):
    material, verts, indices, mat_hash = surface.material, surface.vertices, surface.indices, surface.material_hash
    if type(material) is not bytes or not material:
        raise _fail(
            "bmodel_material_invalid",
            "material must be nonempty exact bytes",
        )
    if not verts:
        raise _fail("bmodel_geometry_empty", "at least one vertex is required")
    if mat_hash is None:
        mat_hash = struct.pack(">I", binascii.crc32(material) & 0xffffffff)
    if type(mat_hash) is not bytes or len(mat_hash) != 4:
        raise _fail("bmodel_mat_hash_invalid", "mat_hash must be exactly 4 bytes")
    num_verts, num_indices = len(verts), len(indices)
    if num_verts > MAX_SURFACE_VERTICES:
        raise _fail("bmodel_vertex_count_invalid", f"each draw supports at most {MAX_SURFACE_VERTICES} vertices")
    out += struct.pack("<I", len(material)) + material
    out += mat_hash
    out += b"\xff\xff\xff\xff"
    out += struct.pack(">II", 0, len(surface.patches))
    for patch in surface.patches:
        out += struct.pack("<I", len(patch)) + patch
    out += struct.pack(">I", num_verts) + struct.pack(">I", num_indices)
    out += DESCRIPTOR
    out += struct.pack(">10f", *HEADER_FLOATS)
    for vertex in verts:
        if type(vertex) is not bytes or len(vertex) != VERTEX_SIZE:
            raise _fail(
                "bmodel_vertex_invalid",
                "every vertex must be exactly %d bytes" % VERTEX_SIZE,
            )
        out += vertex
    for index in indices:
        if type(index) is not int or not 0 <= index < num_verts:
            raise _fail(
                "bmodel_index_invalid",
                "an index must address a vertex in this surface",
            )
    out += struct.pack(">%dH" % num_indices, *indices)


def make_vertex(pos, uv, normal_u8, tangent_u8,
                color=DEFAULT_VERTEX_COLOR, tail=DEFAULT_VERTEX_TAIL):
    """Pack one 48-byte vertex record.

    ``pos``: 3-tuple (DOOM 2016 units); ``uv``: 2-tuple;
    ``normal_u8``/``tangent_u8``: 4 bytes each (u8-encoded, identical
    encoding in both engines); ``color``: 4 RGBA bytes; ``tail``: the
    16-byte second-uv/flags block.
    """
    vertex = bytearray()
    vertex += struct.pack(">3f", *pos)
    vertex += struct.pack(">2f", *uv)
    vertex += bytes(normal_u8[:4])
    vertex += bytes(tangent_u8[:4])
    vertex += color
    vertex += tail
    if len(vertex) != VERTEX_SIZE:
        raise _fail(
            "bmodel_vertex_invalid",
            "vertex fields did not pack to %d bytes" % VERTEX_SIZE,
        )
    return bytes(vertex)
