"""Eternal streamed md6 geometry to DOOM 2016 md6mesh conversion.

This is the maintained form of the live-verified mesh conversion.  It keeps
the Eternal per-mesh joint-window mapping, packed blend weights, tangent
handedness, position/UV dequantization, and exact DOOM 2016 authoring calls.
"""

from __future__ import annotations

import struct
from types import MappingProxyType

from mounts.sdk.doom2016.model import md6_codec as M
from mounts.doom_eternal.eternal.read import eternal_md6 as E


from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model.mesh import (  # noqa: F401 - moved to the writer (DFC); re-exported for this module's users
    MeshDecodeError,
    _fail,
    build_2016,
)


def _parse_mesh_stub_body(mesh_stub_body: bytes):
    if type(mesh_stub_body) is not bytes:
        raise _fail(
            "mesh_stub_type",
            "mesh stub body must be exact immutable bytes",
        )
    # The resource-side header ends with five 64-byte stream records and one
    # u32 stream count.  Reject obviously truncated bodies before the legacy
    # format reader can interpret footer bytes as variable-length fields.
    if len(mesh_stub_body) < 324:
        raise _fail(
            "mesh_stub_truncated",
            "mesh stub body is shorter than its fixed stream footer",
        )
    try:
        stub = E.parse_mesh_stub(mesh_stub_body)
    except (IndexError, KeyError, UnicodeError, ValueError, struct.error) as exc:
        raise _fail(
            "mesh_stub_malformed",
            "mesh stub fields or variable-length records are malformed",
        ) from exc
    if not isinstance(stub, dict):
        raise _fail("mesh_stub_malformed", "mesh stub parser returned no object")
    return stub


def _decode_lod0_from_parsed(geometry_body: bytes, stub, *, scale: float = 1.0):
    if type(geometry_body) is not bytes:
        raise _fail(
            "mesh_geometry_type",
            "LOD0 geometry body must be exact immutable bytes",
        )
    if not geometry_body:
        raise _fail("mesh_geometry_empty", "LOD0 geometry body is empty")
    if not isinstance(stub, dict):
        raise _fail("mesh_stub_malformed", "parsed mesh stub is not an object")

    blob = geometry_body
    try:
        bone_numbers = stub["bone_numbers"]
        streams = stub["stream_data"]
        source_meshes = stub["meshes"]
    except (KeyError, TypeError) as exc:
        raise _fail(
            "mesh_stub_malformed",
            "mesh stub omits required geometry metadata",
        ) from exc
    if (
        not isinstance(bone_numbers, list)
        or not bone_numbers
        or len(bone_numbers) > 256
        or any(
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            or value > 255
            for value in bone_numbers
        )
        or sorted(bone_numbers) != list(range(len(bone_numbers)))
    ):
        raise _fail(
            "mesh_joint_remap_invalid",
            "bone-number table is not a nonempty byte permutation",
        )
    if (
        not isinstance(streams, list)
        or not streams
        or not isinstance(streams[0], dict)
        or not isinstance(source_meshes, list)
        or not source_meshes
    ):
        raise _fail(
            "mesh_stub_malformed",
            "mesh stub has no LOD0 stream or mesh inventory",
        )

    # bone_numbers maps skeleton-joint -> global slot.  Stream blend bytes are
    # local to the per-mesh joint window, so invert the permutation first.
    inv_bone_numbers = [0] * len(bone_numbers)
    for joint_index, slot in enumerate(bone_numbers):
        inv_bone_numbers[slot] = joint_index

    stream = streams[0]
    try:
        normal_offset = stream["normal_off"]
        uv_offset = stream["uv_off"]
        color_offset = stream["color_off"]
        faces_offset = stream["faces_off"]
    except KeyError as exc:
        raise _fail(
            "mesh_stream_layout_missing",
            "LOD0 stream omits a required section offset",
        ) from exc
    offsets = (normal_offset, uv_offset, color_offset, faces_offset)
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in offsets
    ):
        raise _fail(
            "mesh_stream_layout_invalid",
            "LOD0 section offsets must be nonnegative integers",
        )
    if normal_offset % 8:
        raise _fail(
            "mesh_stream_layout_invalid",
            "position section is not an exact 8-byte vertex array",
        )
    total_vertices = normal_offset // 8
    if (
        total_vertices <= 0
        or uv_offset != normal_offset + total_vertices * 8
        or color_offset != uv_offset + total_vertices * 4
        or faces_offset != color_offset + total_vertices * 4
        or faces_offset > len(geometry_body)
        or (len(geometry_body) - faces_offset) % 6
    ):
        raise _fail(
            "mesh_stream_layout_invalid",
            "LOD0 position/normal/UV/blend/face sections are inconsistent",
        )
    layout = stub.get("layout")
    if (
        isinstance(layout, list)
        and layout
        and isinstance(layout[0], dict)
        and isinstance(layout[0].get("decomp"), int)
        and layout[0]["decomp"] != len(geometry_body)
    ):
        raise _fail(
            "mesh_geometry_size_mismatch",
            "LOD0 body length differs from the stub stream ledger",
        )
    total_faces = (len(blob) - faces_offset) // 6

    meshes = []
    vertex_base = 0
    face_base = 0
    for mesh_index, source_mesh in enumerate(source_meshes):
        try:
            lods = source_mesh["lods"]
            lod = lods[0]
            num_vertices = lod["nverts"]
            num_faces = lod["nfaces"]
            position_offset = lod["voff"]
            position_scale = lod["vscale"]
            source_uv_offset = lod["uvoff"]
            source_uv_scale = lod["uvscale"]
            joint_offset = source_mesh["joint_offset"]
            mesh_name = source_mesh["name"]
        except (IndexError, KeyError, TypeError) as exc:
            raise _fail(
                "mesh_surface_metadata_invalid",
                f"surface {mesh_index} omits required LOD0 metadata",
            ) from exc
        joint_count = source_mesh.get("num_joints")
        if joint_count is None:
            # Compatibility for legacy in-memory metadata assembled before the
            # parser exposed num_joints.  Serialized stubs always carry it.
            joint_count = len(bone_numbers) - joint_offset
        if (
            isinstance(num_vertices, bool)
            or not isinstance(num_vertices, int)
            or num_vertices < 0
            or isinstance(num_faces, bool)
            or not isinstance(num_faces, int)
            or num_faces < 0
            or vertex_base + num_vertices > total_vertices
            or face_base + num_faces > total_faces
        ):
            raise _fail(
                "mesh_surface_partition_invalid",
                f"surface {mesh_index} exceeds the LOD0 vertex or face partition",
            )
        if (
            isinstance(joint_offset, bool)
            or not isinstance(joint_offset, int)
            or joint_offset < 0
            or isinstance(joint_count, bool)
            or not isinstance(joint_count, int)
            or joint_count <= 0
            or joint_offset + joint_count > len(bone_numbers)
        ):
            raise _fail(
                "mesh_joint_window_invalid",
                f"surface {mesh_index} has an invalid joint window",
            )
        vertices = []

        for vertex_index in range(
            vertex_base, vertex_base + num_vertices
        ):
            x, y, z, _unused = struct.unpack_from(
                "<4H", blob, vertex_index * 8
            )
            position_meters = (
                position_offset[0] + x / 65535.0 * position_scale,
                position_offset[1] + y / 65535.0 * position_scale,
                position_offset[2] + z / 65535.0 * position_scale,
            )
            unit_scale = UNITS_PER_METRE * scale
            position = tuple(
                value * unit_scale for value in position_meters
            )

            packed_vectors = blob[
                normal_offset + vertex_index * 8:
                normal_offset + vertex_index * 8 + 8
            ]
            normal = tuple(
                value / 127.5 - 1.0 for value in packed_vectors[0:3]
            )
            tangent = tuple(
                value / 127.5 - 1.0 for value in packed_vectors[4:7]
            )
            tangent_weights = packed_vectors[7]
            normal_weights = packed_vectors[3]

            u16, v16 = struct.unpack_from(
                "<2H", blob, uv_offset + vertex_index * 4
            )
            uv = (
                source_uv_offset[0]
                + u16 / 65535.0 * source_uv_scale,
                source_uv_offset[1]
                + v16 / 65535.0 * source_uv_scale,
            )

            blend_indices = blob[
                color_offset + vertex_index * 4:
                color_offset + vertex_index * 4 + 4
            ]
            if any(value >= joint_count for value in blend_indices):
                raise _fail(
                    "mesh_blend_index_invalid",
                    f"surface {mesh_index} has a blend index outside its joint window",
                )
            skeleton_indices = bytes(
                inv_bone_numbers[joint_offset + value] for value in blend_indices
            )
            vertices.append(
                (
                    position,
                    uv,
                    normal,
                    tangent,
                    tangent_weights,
                    skeleton_indices,
                    normal_weights,
                )
            )

        indices = struct.unpack_from(
            "<%dH" % (num_faces * 3),
            blob,
            faces_offset + face_base * 6,
        )
        if indices:
            if max(indices) >= num_vertices:
                raise _fail(
                    "mesh_face_index_invalid",
                    "surface %d has a non-local face index (%d >= %d)"
                    % (mesh_index, max(indices), num_vertices),
                )
        meshes.append(
            {
                "name": mesh_name,
                "verts": vertices,
                "idx": indices,
                "nf": num_faces,
            }
        )
        vertex_base += num_vertices
        face_base += num_faces

    if vertex_base != total_vertices:
        raise _fail(
            "mesh_vertex_partition_mismatch",
            "surface vertex ledger covers %d of %d vertices"
            % (vertex_base, total_vertices),
        )

    # The decoded stub can under-count one to three footer-adjacent triangles.
    # Preserve the established behavior: attach valid mesh-local residuals to
    # the last mesh and otherwise leave them out.
    if face_base < total_faces:
        extra = total_faces - face_base
        indices = struct.unpack_from(
            "<%dH" % (extra * 3),
            blob,
            faces_offset + face_base * 6,
        )
        last_vertex_count = len(meshes[-1]["verts"])
        if indices and max(indices) < last_vertex_count:
            meshes[-1]["idx"] = tuple(meshes[-1]["idx"]) + indices
            meshes[-1]["nf"] += extra
    return meshes


def decode_lod0_from_bytes(
    geometry_body: bytes,
    mesh_stub_body: bytes,
):
    """Decode exact SourceBundle geometry and mesh-stub bodies.

    This function is pure: it performs no path discovery, filesystem access,
    archive lookup, decompression, or publication.
    """

    stub = _parse_mesh_stub_body(mesh_stub_body)
    return _decode_lod0_from_parsed(geometry_body, stub)


def decode_lod0_with_materials(
    geometry_body: bytes,
    mesh_stub_body: bytes,
    *,
    scale: float = 1.0,
):
    """Decode LOD0 and return its exact per-surface material bindings.

    The returned mapping is keyed by the complete source surface name.  It is
    immutable and byte-oriented so callers can pass it directly to
    :func:`build_2016` without consulting the live Eternal resource index.
    """

    stub = _parse_mesh_stub_body(mesh_stub_body)
    meshes = _decode_lod0_from_parsed(geometry_body, stub, scale=scale)
    source_meshes = stub.get("meshes")
    if not isinstance(source_meshes, list) or not source_meshes:
        raise _fail(
            "mesh_material_inventory_invalid",
            "mesh stub has no source surface inventory",
        )
    bindings: dict[str, bytes] = {}
    for surface_index, source_mesh in enumerate(source_meshes):
        if not isinstance(source_mesh, dict):
            raise _fail(
                "mesh_material_inventory_invalid",
                f"surface {surface_index} metadata is not an object",
            )
        name = source_mesh.get("name")
        material = source_mesh.get("material")
        if (
            not isinstance(name, str)
            or not name
            or "\x00" in name
            or not isinstance(material, str)
            or not material
            or "\x00" in material
        ):
            raise _fail(
                "mesh_material_inventory_invalid",
                f"surface {surface_index} has an invalid name or material",
            )
        if name in bindings:
            raise _fail(
                "mesh_surface_name_duplicate",
                f"surface name {name!r} is duplicated",
            )
        bindings[name] = material.encode("utf-8")
    decoded_names = [surface["name"] for surface in meshes]
    if decoded_names != list(bindings):
        raise _fail(
            "mesh_material_inventory_mismatch",
            "decoded surface order differs from the material inventory",
        )
    return meshes, MappingProxyType(bindings)


def decode_lod0(mesh_name: str):
    """Legacy live-source wrapper over the same offline decode semantics."""

    geometry_body, metadata = E.extract_lod0(mesh_name)
    return _decode_lod0_from_parsed(geometry_body, metadata["stub"])


# --------------------------------------------------------------------------- #
# Surface covering spheres (DOOM 2016 gorewound clippingSpheres derivation)
# --------------------------------------------------------------------------- #
#
# DOOM 2016 removes intact geometry at wound time through per-wound clipping
# spheres: `idDeclGoreWound.visuals.clippingSpheres` is a list of model-space
# vec4s (x, y, z = center, w = radius) that the wound applier writes into the
# render entity's `wound<N>PosA` shader parameters (DIRECT: the applier at
# 0x141218360 walks the wound's sphere list into FUN_14121ce20, which allocates
# one of 16 `wound<N>PosA` renderparm slots per sphere; 235 of 268 shipped
# gorewound decls author such spheres).  Eternal instead derives its clip
# volume at runtime (`clippingSphereTime` only), so an imported wound has no
# authored spheres -- this helper derives them from the surfaces the Eternal
# wound hides.
#
# The decoded vertex positions above are already in DOOM 2016 model space
# (bind pose, units -- the same space `build_2016` packs into the md6 mesh
# bounds), so sphere centers/radii computed from them live in the space the
# shipped sphere authoring uses (baron `wound_chest_left` spheres sit inside
# the baron bind-pose bounds the same way).

#: Per-wound sphere budget: the engine has 16 `wound<N>PosA` slots per entity,
#: shared by every wound on it, and shipped wounds author 1-3 spheres.
MAX_CLIP_SPHERES_PER_SURFACE = 3


def surface_clip_spheres(
    geometry_body: bytes,
    mesh_stub_body: bytes,
    surface_names,
    *,
    max_spheres: int = MAX_CLIP_SPHERES_PER_SURFACE,
    margin: float = 1.05,
):
    """Covering spheres for named surfaces, in DOOM 2016 model space.

    Returns an immutable ``{surface_name: ((x, y, z, radius), ...)}`` mapping
    with one to ``max_spheres`` spheres per requested surface.  Fails closed on
    a name the mesh does not contain: a silently missing hide-surface is
    exactly the invisible-no-op defect the gore conversion exists to prevent.

    The cover is deterministic: the surface's axis-aligned bounds pick the
    longest axis, the vertex set is split into equal slabs along it (one slab
    per sphere), and each sphere is the slab's bounding sphere scaled by
    ``margin``.
    """

    wanted = [str(name) for name in surface_names]
    if not wanted:
        return MappingProxyType({})
    if max_spheres < 1:
        raise _fail(
            "mesh_clip_sphere_budget_invalid",
            f"max_spheres must be >= 1, got {max_spheres}",
        )
    meshes = decode_lod0_from_bytes(geometry_body, mesh_stub_body)
    by_name = {mesh["name"]: mesh for mesh in meshes}
    missing = [name for name in wanted if name not in by_name]
    if missing:
        raise _fail(
            "mesh_clip_surface_missing",
            "clip-sphere derivation names absent surfaces %r; present are %r"
            % (missing, sorted(by_name)),
        )

    out = {}
    for name in wanted:
        positions = [vert[0] for vert in by_name[name]["verts"]]
        if not positions:
            raise _fail(
                "mesh_clip_surface_empty",
                f"surface {name!r} has no vertices to derive spheres from",
            )
        minimum = [min(p[axis] for p in positions) for axis in range(3)]
        maximum = [max(p[axis] for p in positions) for axis in range(3)]
        extents = [maximum[axis] - minimum[axis] for axis in range(3)]
        longest_axis = max(range(3), key=lambda axis: extents[axis])
        others = sorted(
            (extents[axis] for axis in range(3) if axis != longest_axis),
            reverse=True,
        )
        cross = others[0] if others and others[0] > 0.0 else 0.0
        if cross <= 0.0 or extents[longest_axis] <= 1.5 * cross:
            count = 1
        elif extents[longest_axis] <= 3.0 * cross:
            count = 2
        else:
            count = 3
        count = min(count, max_spheres)

        low = minimum[longest_axis]
        span = extents[longest_axis]
        slabs = [[] for _ in range(count)]
        for position in positions:
            if span > 0.0:
                index = int(
                    (position[longest_axis] - low) / span * count
                )
                index = min(max(index, 0), count - 1)
            else:
                index = 0
            slabs[index].append(position)

        spheres = []
        for slab in slabs:
            if not slab:
                continue
            slab_min = [min(p[axis] for p in slab) for axis in range(3)]
            slab_max = [max(p[axis] for p in slab) for axis in range(3)]
            center = [(slab_min[axis] + slab_max[axis]) * 0.5 for axis in range(3)]
            radius_sq = 0.0
            for position in slab:
                distance_sq = sum(
                    (position[axis] - center[axis]) ** 2 for axis in range(3)
                )
                if distance_sq > radius_sq:
                    radius_sq = distance_sq
            spheres.append(
                (
                    center[0],
                    center[1],
                    center[2],
                    (radius_sq ** 0.5) * margin,
                )
            )
        if not spheres:
            raise _fail(
                "mesh_clip_surface_degenerate",
                f"surface {name!r} produced no covering spheres",
            )
        out[name] = tuple(spheres)
    return MappingProxyType(out)
