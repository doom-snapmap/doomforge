"""An Eternal static model (``.lwo``, resource type ``model``) cooked as a 2016 ``.bmodel``.

Eternal's static model is a stub (this module's ``parse_stub``) plus one Oodle
stream per LOD.  LOD0 uses the layout the md6 mesh codec reads
(``codecs.mesh``): five sections in one block,

* positions, 8 bytes a vertex: three little-endian u16 and a pad word;
  ``position = voff + u16 / 65535 * vscale`` (metres, one scale for all axes);
* normal and tangent, 8 bytes a vertex (4 + 4, the same u8 packing 2016 uses);
* texture coordinates, 2 x u16: ``uv = uvoff + u16 / 65535 * uvscale``;
* vertex colour, 4 bytes;
* the u16 triangle indices.

The stub carries, per surface, the material name and per LOD a record
``-2, vertex count, ?, flags 0x0002003c``, then bounds min and max (3 floats
each), ``voff`` (3), ``vscale``, ``uvoff`` (2) and ``uvscale``.  The 2016
cooked form is ``codecs.bmodel`` (positions in units, big-endian floats, the
packed normal, tangent and colour bytes copied unchanged).  The decode was
checked against the blade the earlier resource-registration campaign cooked
(``tests/data/bmodel_samples/blade.bmodel``: 58 vertices, 216 indices, identical
positions to float precision).
"""

from __future__ import annotations

import struct
from collections.abc import Mapping, Sequence

from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.model.particle import PMODEL_MAGIC, StaticModelError, particle_model

from mounts.sdk.doom2016.units import UNITS_PER_METRE
# magic and version the shipped tv_static.bmodel carries; the earlier blade cook used it too
MAGIC8 = bytes.fromhex("1b4c4d4250e5bc05")
_LOD_MARK = b"\xfe\xff\xff\xff"
_BMLR = b"BMLr"
_LOD_STRIDE = 88


def _parse_surfaces_exact(body: bytes) -> list[dict] | None:
    """Parse Eternal's multi-surface static model stub header (surface count at 0x10).

    Each surface starts at 0x28 with a u32 tag, length-prefixed material name, 4-byte material id,
    12-byte gap, then 1..N 88-byte LOD records (``-2, nverts, nindices, flags, 13 floats, ...,
    'BMLr', done`` where ``done == 1`` marks the surface's final LOD). Returns None when the body
    is a minimal synthetic stub without the surface count / BMLr framing."""
    if len(body) < 0x38:
        return None
    nsurf = struct.unpack_from("<I", body, 0x10)[0]
    if not 1 <= nsurf <= 64:
        return None
    pos = 0x28
    surfaces: list[dict] = []
    for _ in range(nsurf):
        if pos + 8 > len(body):
            return None
        _tag, mlen = struct.unpack_from("<II", body, pos)
        if not 0 < mlen < 512 or pos + 8 + mlen + 16 > len(body):
            return None
        try:
            mat = body[pos + 8:pos + 8 + mlen].decode("utf-8")
        except UnicodeDecodeError:
            return None
        pos += 8 + mlen + 16
        lods: list[dict] = []
        while len(lods) < 8:
            if pos + _LOD_STRIDE > len(body) or body[pos:pos + 4] != _LOD_MARK:
                return None
            if body[pos + 80:pos + 84] != _BMLR:
                return None
            nverts, nindices, flags = struct.unpack_from("<3I", body, pos + 4)
            f = struct.unpack_from("<3f3f3ff2ff", body, pos + 16)
            done = struct.unpack_from("<I", body, pos + 84)[0]
            lods.append({
                "at": pos,
                "nverts": nverts,
                "nindices": nindices,
                "flags": flags,
                "bmin": f[0:3],
                "bmax": f[3:6],
                "voff": f[6:9],
                "vscale": f[9],
                "uvoff": f[10:12],
                "uvscale": f[12],
            })
            pos += _LOD_STRIDE
            if done == 1:
                break
        if not lods:
            return None
        surfaces.append({"material": mat, "lods": lods})
    return surfaces


def parse_stub(body: bytes) -> dict:
    """``{"materials": [str], "surfaces": [{"material", "lods"}], "lods": [...]}``.

    Supports both single-surface and multi-surface Eternal static model stubs (``.lwo``)."""

    if len(body) < 0x40:
        raise StaticModelError("static model stub is too short")
    exact = _parse_surfaces_exact(body)
    if exact is not None:
        return {
            "materials": [s["material"] for s in exact],
            "surfaces": exact,
            "lods": exact[0]["lods"],
        }
    count = struct.unpack_from("<I", body, 0x28)[0]
    pos = 0x2C
    materials = []
    for _ in range(count):
        (n,) = struct.unpack_from("<I", body, pos)
        if not 0 < n < 512:
            raise StaticModelError(f"material name length {n}")
        materials.append(body[pos + 4:pos + 4 + n].decode("utf-8"))
        pos += 4 + n + 4            # the name and the 4-byte material id that follows it
    lods = []
    at = body.find(_LOD_MARK, pos)
    while at != -1 and len(lods) < 3:
        nverts, nindices = struct.unpack_from("<II", body, at + 4)
        f = struct.unpack_from("<3f3f3ff2ff", body, at + 16)
        lods.append({"at": at, "nverts": nverts, "nindices": nindices, "bmin": f[0:3], "bmax": f[3:6],
                     "voff": f[6:9], "vscale": f[9], "uvoff": f[10:12], "uvscale": f[12]})
        at = body.find(_LOD_MARK, at + 16 + 52)
    if not lods:
        raise StaticModelError("static model stub has no LOD record")
    surfaces = [{"material": materials[0], "lods": lods}] if materials else []
    return {"materials": materials, "surfaces": surfaces, "lods": lods}


def lod0_decompressed_size(stub_body: bytes, stored_size: int) -> int:
    """The decoded size of the LOD0 stream: the stub's stream ledger holds ``4, decompressed, compressed``
    and the compressed size is the stored stream's length."""

    tail = struct.pack("<I", stored_size)
    at = 0
    while True:
        at = stub_body.find(tail, at + 1)
        if at == -1:
            raise StaticModelError("the stub's stream ledger does not name the stored LOD0 size")
        if at >= 8 and struct.unpack_from("<I", stub_body, at - 8)[0] == 4:
            return struct.unpack_from("<I", stub_body, at - 4)[0]


def decode_lod0_surfaces(stub: dict, geometry: bytes) -> list[dict]:
    """Decode every surface of LOD0 from Eternal's concatenated attribute streams.

    Eternal stores all surfaces' positions, then all normal+tangent pairs, then all UVs, then all
    vertex colours, then all u16 triangle indices (with optional trailing alignment padding). Each
    surface's indices are 0-based into its own vertex slice."""
    surfaces = stub.get("surfaces")
    if not surfaces:
        mats = stub.get("materials") or [""]
        surfaces = [{"material": mats[0], "lods": stub["lods"]}]
    total_nv = sum(s["lods"][0]["nverts"] for s in surfaces)
    if total_nv <= 0 or len(geometry) < total_nv * 24:
        raise StaticModelError("LOD0 stream is shorter than its vertex sections")
    nrm_base = total_nv * 8
    uv_base = total_nv * 16
    col_base = total_nv * 20
    idx_base = total_nv * 24
    declared_ni = [s["lods"][0].get("nindices", 0) for s in surfaces]
    total_ni = sum(declared_ni)
    # Minimal synthetic single-surface stubs may carry a placeholder nindices while geometry holds
    # exact tight triangle indices; real Eternal streams always have total_nv*24 + total_ni*2 <= len(geometry).
    use_tail = (
        len(surfaces) == 1
        and (total_ni <= 0 or idx_base + total_ni * 2 > len(geometry))
    )
    if use_tail:
        if (len(geometry) - idx_base) % 6:
            raise StaticModelError("LOD0 index section is not whole triangles")
        declared_ni = [(len(geometry) - idx_base) // 2]
        total_ni = declared_ni[0]
    else:
        if any(ni < 0 or ni % 3 for ni in declared_ni):
            raise StaticModelError("LOD0 index section is not whole triangles")
        if idx_base + total_ni * 2 > len(geometry):
            raise StaticModelError("LOD0 stream is shorter than its index sections")

    decoded: list[dict] = []
    v_cursor = 0
    i_cursor = 0
    for surf, ni in zip(surfaces, declared_ni):
        lod = surf["lods"][0]
        nv = lod["nverts"]
        if nv <= 0:
            raise StaticModelError("LOD0 surface has zero vertices")
        verts = []
        for j in range(nv):
            vi = v_cursor + j
            x, y, z, _pad = struct.unpack_from("<4H", geometry, vi * 8)
            pos = tuple((lod["voff"][a] + (x, y, z)[a] / 65535.0 * lod["vscale"]) * UNITS_PER_METRE for a in range(3))
            u, v = struct.unpack_from("<2H", geometry, uv_base + vi * 4)
            uv = (lod["uvoff"][0] + u / 65535.0 * lod["uvscale"], lod["uvoff"][1] + v / 65535.0 * lod["uvscale"])
            packed = geometry[nrm_base + vi * 8:nrm_base + vi * 8 + 8]
            verts.append({"pos": pos, "uv": uv, "normal": packed[0:4], "tangent": packed[4:8],
                          "color": geometry[col_base + vi * 4:col_base + vi * 4 + 4]})
        indices = list(struct.unpack_from(f"<{ni}H", geometry, idx_base + i_cursor * 2)) if ni else []
        if indices and max(indices) >= nv:
            raise StaticModelError("a triangle index is outside the vertex list")
        decoded.append({"material": surf["material"], "vertices": verts, "indices": indices})
        v_cursor += nv
        i_cursor += ni
    return decoded


def decode_lod0(stub: dict, geometry: bytes) -> tuple[list[dict], list[int]]:
    """``(vertices, indices)`` across LOD0; multi-surface models offset each surface's indices."""
    decoded = decode_lod0_surfaces(stub, geometry)
    if len(decoded) == 1:
        return decoded[0]["vertices"], decoded[0]["indices"]
    verts: list[dict] = []
    indices: list[int] = []
    for surf in decoded:
        base = len(verts)
        verts.extend(surf["vertices"])
        indices.extend(base + i for i in surf["indices"])
    return verts, indices


def to_bmodel(verts: list[dict], indices: list[int], material: str) -> bytes:
    """The 2016 cooked single-surface static model naming ``material``."""

    cooked = [bmodel.make_vertex(v["pos"], v["uv"], v["normal"], v["tangent"], color=v["color"]) for v in verts]
    bmin = tuple(min(v["pos"][a] for v in verts) for a in range(3))
    bmax = tuple(max(v["pos"][a] for v in verts) for a in range(3))
    return bmodel.emit(MAGIC8, material.encode("utf-8"), cooked, indices, bmin, bmax)


def to_bmodel_surfaces(surfaces: Sequence[Mapping], materials: Sequence[str]) -> bytes:
    """The 2016 cooked single- or multi-surface static model."""
    if len(surfaces) != len(materials):
        raise StaticModelError(f"{len(surfaces)} surfaces do not match {len(materials)} materials")
    draw_surfaces = []
    for surf, mat in zip(surfaces, materials):
        verts = surf["vertices"]
        cooked = [bmodel.make_vertex(v["pos"], v["uv"], v["normal"], v["tangent"], color=v["color"]) for v in verts]
        bmin = tuple(min(v["pos"][a] for v in verts) for a in range(3))
        bmax = tuple(max(v["pos"][a] for v in verts) for a in range(3))
        draw_surfaces.append(bmodel.DrawSurface(mat.encode("utf-8"), cooked, list(surf["indices"]), bmin, bmax))
    return bmodel.emit_surfaces(MAGIC8, draw_surfaces)


def convert(
    stub_body: bytes,
    geometry: bytes,
    material: str | Sequence[str] | Mapping[str, str],
    *,
    omit: tuple[str, ...] = (),
    two_sided: tuple[str, ...] = (),
) -> tuple[bytes, dict]:
    """Eternal stub + decoded LOD0 -> (``.bmodel`` bytes, report row).

    ``material`` may be a single target material name (1-surface model), a sequence of target
    material names matching the stub's surfaces, or a mapping from Eternal material name to target
    material name."""

    stub = parse_stub(stub_body)
    decoded = [s for s in decode_lod0_surfaces(stub, geometry) if s["material"] not in omit]
    if not decoded:
        raise StaticModelError("no drawable surface")
    for surface in decoded:
        if surface["material"] in two_sided:
            from mounts.sdk.doom2016.model.bmodel import double_sided

            surface["indices"] = list(double_sided(surface["indices"]))
    if isinstance(material, str):
        if len(decoded) != 1:
            raise StaticModelError(f"{len(decoded)} surfaces; pass a material list or mapping")
        target_mats = [material]
    elif isinstance(material, Mapping):
        target_mats = [material.get(s["material"], s["material"]) for s in decoded]
    else:
        target_mats = list(material)
        if len(target_mats) != len(decoded):
            raise StaticModelError(f"{len(decoded)} surfaces; got {len(target_mats)} material names")

    if len(decoded) == 1:
        verts, indices = decoded[0]["vertices"], decoded[0]["indices"]
        out = to_bmodel(verts, indices, target_mats[0])
        parsed = bmodel.parse(out)
        if bmodel.emit(parsed["magic8"], parsed["material"], parsed["verts"], parsed["indices"], parsed["bmin"],
                       parsed["bmax"], mat_hash=parsed["matHash"]) != out:
            raise StaticModelError("the cooked model does not round-trip")
        return out, {"eternal_material": decoded[0]["material"], "vertices": len(verts), "indices": len(indices),
                     "bytes": len(out)}

    out = to_bmodel_surfaces(decoded, target_mats)
    parsed = bmodel.parse_surfaces(out)
    rebuilt = bmodel.emit_surfaces(
        parsed["magic8"],
        [bmodel.DrawSurface(s["material"], s["verts"], s["indices"], s["bmin"], s["bmax"], s["matHash"])
         for s in parsed["surfaces"]],
    )
    if rebuilt != out:
        raise StaticModelError("the multi-surface cooked model does not round-trip")
    return out, {
        "eternal_materials": [s["material"] for s in decoded],
        "surfaces": len(decoded),
        "vertices": sum(len(s["vertices"]) for s in decoded),
        "indices": sum(len(s["indices"]) for s in decoded),
        "bytes": len(out),
    }


__all__ = ["StaticModelError", "parse_stub", "lod0_decompressed_size", "decode_lod0", "decode_lod0_surfaces",
           "to_bmodel", "to_bmodel_surfaces", "convert", "MAGIC8", "particle_model", "PMODEL_MAGIC"]
