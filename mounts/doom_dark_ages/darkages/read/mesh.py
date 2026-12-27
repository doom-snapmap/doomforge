"""Read the LOD0 draw surfaces of a version 62 Dark Ages skinned baseModel."""

from dataclasses import dataclass
import json
from struct import Struct

import numpy as np

from mounts.sdk.core.decl.decltext import parse
from .skeleton import parse_skeleton
from .streams import read_chunk, stream_id

_U16 = Struct("<H")
_U32 = Struct("<I")
_LOD = Struct("<IIB13f4B8xI2x")
_STREAM = Struct("<4I")


@dataclass(frozen=True, slots=True)
class MeshSurface:
    name: str
    material: str
    positions: np.ndarray
    normals: np.ndarray
    uvs: np.ndarray
    indices: np.ndarray
    joints: np.ndarray
    weights: np.ndarray
    tangents: np.ndarray
    tangent_sign: np.ndarray
    uvs1: np.ndarray | None = None


def _unpack(layout, body, offset):
    if offset < 0 or offset + layout.size > len(body):
        raise ValueError("truncated Dark Ages mesh header")
    return layout.unpack_from(body, offset)


def _string(body, offset):
    size, = _unpack(_U32, body, offset)
    start = offset + 4
    end = start + size
    if end > len(body) or not size:
        raise ValueError("invalid Dark Ages mesh string length")
    return body[start:end].decode("utf-8"), end


def _layout(header, joints):
    skeleton, pos = _string(header, 0)
    used, = _unpack(_U16, header, pos + 29)
    palette_start = pos + 31
    extra_at = palette_start + used * 2
    extra, = _unpack(_U16, header, extra_at)
    pos = extra_at + 2 + extra * 2 + 24
    lods, = _unpack(_U32, header, pos)
    if not 1 <= lods <= 5 or not 1 <= joints <= 65535:
        raise ValueError("unsupported Dark Ages skinned mesh layout")
    # The joint radii have one float per padded skeleton slot.
    count_pos = pos + 64 + ((joints + 7) // 8 * 8) * 4
    count, = _unpack(_U32, header, count_pos)
    footer = len(header) - lods * (12 + _STREAM.size) - 4
    streams, = _unpack(_U32, header, footer)
    if streams != lods or not count or count > (footer - count_pos) // _LOD.size:
        raise ValueError("invalid Dark Ages mesh surface or stream count")
    palette = np.frombuffer(header, "<u2", used, palette_start)
    if not used or palette.max() >= joints or len(np.unique(palette)) != used:
        raise ValueError("invalid Dark Ages mesh joint palette")
    if extra:
        aliases = np.frombuffer(header, "<u2", extra, extra_at + 2)
        if aliases.max() >= used:
            raise ValueError("invalid Dark Ages mesh joint palette alias")
        # Duplicate entries start at the next eight-joint boundary and refer to primary palette slots.
        palette = np.concatenate((palette, np.full(-used % 8, 65535, dtype=np.uint16), palette[aliases]))
    return skeleton, lods, count, count_pos + 4, footer, palette


def _vertex_stride(format_bits, uv_sets, skin):
    # Bit 3 adds packed vertex color after the primary UV pair.
    skin_format = skin & 15
    if (format_bits | 8, uv_sets) == (0xBC, 2) and skin_format == 0:
        skin_size = 12
    elif (format_bits | 8, uv_sets) == (0x3C, 2) and skin_format in (1, 2, 4):
        skin_size = {1: 0, 2: 4, 4: 8}[skin_format]
    else:
        raise ValueError(f"unsupported Dark Ages vertex format {format_bits:#x}/{uv_sets}/{skin:#x}")
    if (skin & 0xF0) not in (0, 0x20, 0x60):
        raise ValueError(f"unsupported Dark Ages secondary vertex format {skin:#x}")
    return _attribute_stride(format_bits, skin) + skin_size


def _attribute_stride(flags, skin):
    return 20 + (4 if flags & 8 else 0) + 4 * (skin & 0x60).bit_count()


def _influences(count, packet, normal_w, tangent_w):
    """Decode the eight branches of the source csskinning compute shader."""
    vertices, size = packet.shape
    if count not in range(1, 9) or size != (0, 4, 4, 4, 8, 8, 12, 12)[count - 1]:
        raise ValueError("joint count disagrees with the Dark Ages skin packet")
    weights = np.zeros((vertices, count))
    ids = normal_w[:, None] if count == 1 else packet[:, :count]
    tail = packet[:, count:]
    if count == 2:
        tail = tail[:, :1]
    weights[:, 1:1 + tail.shape[1]] = tail / 255.0
    if count in (3, 5, 7):
        weights[:, -1] = normal_w
    elif count in (4, 6, 8):
        hi, lo = {4: (45, 60), 6: (75, 89), 8: (104, 120)}[count]
        weights[:, -3] = (tangent_w & 127) / 254.0
        weights[:, -2] = (normal_w >> 4) / hi
        weights[:, -1] = (normal_w & 15) / lo
    weights[:, 0] = 1.0 - weights[:, 1:].sum(axis=1)
    return ids, weights


def read_mesh(header: bytes, lod: bytes, joint_count: int) -> tuple[MeshSurface, ...]:
    """Decode source-space metres, outward normals, primary UVs and original local triangle indices."""
    _, levels, count, pos, footer, palette = _layout(header, joint_count)
    _, decoded, _, _ = _unpack(_STREAM, header, len(header) - levels * _STREAM.size)
    draws_end, = _unpack(_U32, header, footer + 4)
    if len(lod) != decoded or draws_end > len(lod):
        raise ValueError("Dark Ages mesh stream size disagrees with header")
    draws = []
    offset = 0
    for _ in range(count):
        name, pos = _string(header, pos)
        material, pos = _string(header, pos)
        first = pos + 14
        fields = _unpack(_LOD, header, first)
        pos = first + levels * _LOD.size + 1
        if pos > footer:
            raise ValueError("surface table overlaps the Dark Ages stream footer")
        vertices, triangles = fields[:2]
        values = np.asarray(fields[3:16])
        bounds = values[:6]
        flags, reserved, uv_sets, skin, joint_offset = fields[16:]
        if reserved or not np.isfinite(values).all():
            raise ValueError(f"invalid vertex metadata for {name}")
        if not vertices and not triangles:
            continue
        stride = _vertex_stride(flags, uv_sets, skin)
        attributes_size = _attribute_stride(flags, skin)
        packet_size = stride - attributes_size
        packet_start = offset + vertices * attributes_size
        if packet_size:
            packet_start += -(vertices * attributes_size) % packet_size
        faces_at = packet_start + vertices * packet_size
        end = faces_at + triangles * 6
        if not vertices or not triangles or end > draws_end:
            raise ValueError(f"invalid vertex or triangle extent for {name}")
        pos_raw = np.frombuffer(lod, "<u2", vertices * 4, offset).reshape(-1, 4)
        positions = values[6:9] + pos_raw[:, :3] * (values[9] / 65535.0)
        observed = np.r_[positions.min(axis=0), positions.max(axis=0)]
        if not np.allclose(observed, bounds, atol=max(abs(values[9]) / 65535 * 2, 1e-5), rtol=0):
            raise ValueError(f"decoded positions disagree with the source bounds of {name}")
        normal_raw = np.frombuffer(lod, "u1", vertices * 8, offset + vertices * 8).reshape(-1, 8)
        normals = normal_raw[:, :3].astype(float) / 127.5 - 1.0
        normals /= np.linalg.norm(normals, axis=1)[:, None]
        uv_raw = np.frombuffer(lod, "<u2", vertices * 2, offset + vertices * 16).reshape(-1, 2)
        uvs = values[10:12] + uv_raw * (values[12] / 65535.0)
        uvs1 = None
        if skin & 0x60:
            uv1_raw = np.frombuffer(lod, "<u2", vertices * 2, offset + vertices * 20).reshape(-1, 2)
            uvs1 = uv1_raw.astype(np.float32) * (1.0 / 65535.0)
        indices = np.frombuffer(lod, "<u2", triangles * 3, faces_at)
        if indices.max() >= vertices:
            raise ValueError(f"triangle index outside {name}")
        window, = _unpack(_U32, header, first - 6)
        packet = np.frombuffer(lod, "u1", vertices * packet_size, packet_start).reshape(vertices, packet_size)
        local, weights = _influences(fields[2], packet, normal_raw[:, 3], normal_raw[:, 7])
        if local.max() >= window or joint_offset + window > len(palette):
            raise ValueError(f"skin index outside the joint palette for {name}")
        joint_ids = palette[joint_offset + local.astype(np.intp)]
        if np.any(joint_ids == 65535):
            raise ValueError(f"skin index addresses palette padding for {name}")
        tangents = normal_raw[:, 4:7].astype(float) / 127.5 - 1.0
        draws.append(MeshSurface(name, material, positions, normals, uvs, indices, joint_ids, weights,
                                 tangents, normal_raw[:, 7] & 128, uvs1))
        offset = (end + 7) & ~7
    if offset != draws_end:
        raise ValueError("Dark Ages draw surfaces do not fill the declared geometry section")
    return tuple(draws)


def load_lod0(catalog, mesh_asset) -> tuple[MeshSurface, ...]:
    return load_rigged_lod0(catalog, mesh_asset)[1]


def skeleton_name(header):
    return _string(header, 0)[0]


def load_rigged_lod0(catalog, mesh_asset):
    """Read the mounted skeleton and its LOD0 draws together."""
    entry = mesh_asset.entry
    if entry.asset_type != "baseModel" or entry.resource_version != 62:
        raise ValueError("expected a version 62 skinned baseModel")
    header = catalog.body(mesh_asset)
    skeleton = skeleton_name(header)
    rig = catalog.find("skeleton", skeleton)
    if rig is None or rig.entry.resource_version != 29:
        raise ValueError(f"missing or unsupported skeleton {skeleton}")
    skeleton = parse_skeleton(catalog.body(rig))
    joints = len(skeleton.joint_names)
    _, levels, _, _, _, _ = _layout(header, joints)
    mode, decoded, stored, start = _unpack(_STREAM, header, len(header) - levels * _STREAM.size)
    if mode != 4 or start != 0:
        raise ValueError("unsupported Dark Ages mesh stream encoding")
    # Mesh LOD0 always occupies slot four, including models with fewer than five LODs.
    key = stream_id(entry.stream_hash, 4)
    body = read_chunk(mesh_asset.archive.path.parent, key, stored)
    return skeleton, read_mesh(header, catalog.decoder(body, decoded, 2), joints)


def _names(node):
    if node is None:
        return set()
    return {json.loads(field.value) for field in node.children
            if field.key.startswith("item[") and field.value}


def default_surfaces(surfaces, model_decl: str):
    """Apply the modelSkinned's default mesh kits to the original draw surfaces."""
    edit = parse(model_decl).find("edit")
    if edit is None:
        raise ValueError("modelSkinned declaration has no edit block")
    groups = edit.find("meshKitGroups")
    if groups is None:
        return tuple(surfaces)
    grouped, enabled = set(), set()
    for group in groups.children:
        selection = edit.scalar("defaultMeshKit", group.key.replace("meshKitGroups", "defaultMeshKit"))
        selected = json.loads(selection) if selection else None
        for kit in group.children:
            kit_name = json.loads(kit.scalar("name") or kit.key)
            names = _names(kit.find("meshNames"))
            grouped.update(names)
            if kit_name == selected:
                enabled.update(names)
    result = []
    for surface in surfaces:
        names = {surface.name, surface.name.split("$", 1)[0]}
        if names & enabled or names.isdisjoint(grouped):
            result.append(surface)
    return tuple(result)
