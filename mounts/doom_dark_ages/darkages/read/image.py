"""Read one color or surface-map mip from a mounted Dark Ages BIM v26 image."""

from struct import Struct, unpack_from

from PIL import Image

from .streams import chunk_location, read_chunk, stream_id


_MIP = Struct("<9I")
_FORMATS = {10: ("RGBA", 1), 33: ("RGBA", 1), 54: ("RGBA", 1), 11: ("RGBA", 3), 34: ("RGBA", 3), 22: ("RGB", 6),
            24: ("L", 4), 25: ("RGB", 5), 23: ("RGBA", 7), 35: ("RGBA", 7)}


def _header(catalog, asset):
    data = catalog.body(asset)
    if len(data) < 64 or data[:4] != b"BIM\x1a" or asset.entry.resource_version != 26:
        raise ValueError(f"Expected a BIM v26 image for {asset.entry.name}")
    count = unpack_from("<I", data, 24)[0]
    streamed = unpack_from("<I", data, 60)[0]
    table_end = 64 + count * _MIP.size
    if not 0 < count <= 32 or streamed > count or table_end > len(data):
        raise ValueError(f"Invalid mip table for {asset.entry.name}")
    fmt = unpack_from("<I", data, 41)[0]
    if fmt not in _FORMATS:
        raise ValueError(f"Unsupported BIM format {fmt} for {asset.entry.name}")
    return data, count, streamed, table_end, fmt


def image_info(catalog, asset):
    data, _, streamed, end, fmt = _header(catalog, asset)
    width, height = unpack_from("<2I", data, 72)
    if not width or not height:
        raise ValueError(f"Invalid level-zero dimensions for {asset.entry.name}")
    for i, row in enumerate(_MIP.iter_unpack(data[64:end])):
        if i >= streamed or chunk_location(asset.archive.path.parent, stream_id(asset.entry.stream_hash, streamed-i-1), row[7]):
            return (width, height), (row[2], row[3]), fmt
    raise ValueError(f"No mounted mip for {asset.entry.name}")


def raw_mips(catalog, asset, max_side):
    data, count, streamed, table_end, fmt = _header(catalog, asset)
    _, bc = _FORMATS[fmt]
    for index, mip in enumerate(_MIP.iter_unpack(data[64:table_end])):
        level, layer, width, height, depth, size, compressed, stored_size, offset = mip
        expected = ((width + 3) // 4) * ((height + 3) // 4) * (8 if bc in (1, 4) else 16)
        if (level != index or layer or depth != 1 or not width or not height or size != expected
                or compressed not in (0, 1) or not stored_size or (not compressed and stored_size != size)):
            raise ValueError(f"Invalid 2D mip {level} for {asset.entry.name}")
        if max(width, height) > max_side:
            continue
        if index < streamed:
            key = stream_id(asset.entry.stream_hash, streamed - index - 1)
            payload = read_chunk(asset.archive.path.parent, key, stored_size)
        else:
            # The saved offset excludes the four-byte compression field in every mip record.
            offset += 4 * count
            if offset < table_end or offset + stored_size > len(data):
                raise ValueError(f"Invalid inline mip extent for {asset.entry.name}")
            payload = data[offset:offset + stored_size]
        if compressed:
            payload = catalog.decoder(payload, size, 2)
        yield fmt, (width, height), payload


def raw_mip(catalog, asset, max_side):
    mip = next(raw_mips(catalog, asset, max_side), None)
    if mip is None:
        raise ValueError(f"No mip within {max_side} pixels for {asset.entry.name}")
    return mip


def _decode(fmt, size, payload):
    mode, bc = _FORMATS[fmt]
    return Image.frombytes(mode, size, payload, "bcn", (bc, "u" if bc == 6 else ""))


def read_hdr_mip(catalog, asset):
    """Read the highest mounted unsigned BC6H mip as linear RGB half floats."""
    _, mounted, fmt = image_info(catalog, asset)
    if fmt != 22:
        raise ValueError(f"Expected unsigned BC6H radiance for {asset.entry.name}, got BIM format {fmt}")
    _, (width, height), blocks = raw_mip(catalog, asset, max(mounted))
    try:
        from imagecodecs import BCN, bcn_decode
    except ImportError:
        from .bc6h import decode
        return decode(blocks, width, height)
    # The final block may extend past the logical rectangle on a small mip.
    shape = ((height + 3) // 4 * 4, (width + 3) // 4 * 4, 3)
    return bcn_decode(blocks, BCN.FORMAT.BC6HU, shape=shape)[:height, :width]


def read_mip(catalog, asset, max_side=512):
    return _decode(*raw_mip(catalog, asset, max_side))


def read_mips(catalog, asset, max_side):
    for mip in raw_mips(catalog, asset, max_side):
        yield _decode(*mip)
