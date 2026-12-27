from pathlib import Path
import struct
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.doom_dark_ages.darkages.read import image


def _block(rgb565):
    return struct.pack("<HHI", rgb565, 0, 0)


def _fixture(widths, streamed=0):
    header = bytearray(64)
    header[:4] = b"BIM\x1a"
    struct.pack_into("<I", header, 24, len(widths))
    struct.pack_into("<I", header, 41, 33)  # BC1
    struct.pack_into("<I", header, 60, streamed)
    offset = 64 + 32 * len(widths)
    records = bytearray()
    inline = bytearray()
    for index, (width, color) in enumerate(widths):
        blocks = ((width + 3) // 4) ** 2
        size = blocks * 8
        records.extend(struct.pack("<9I", index, 0, width, width, 1, size, 0, size,
                                   0 if index < streamed else offset))
        if index >= streamed:
            inline.extend(_block(color) * blocks)
            offset += size
    data = header + records + inline
    catalog = SimpleNamespace(body=lambda asset: data)
    asset = SimpleNamespace(entry=SimpleNamespace(name="texture", resource_version=26, stream_hash=123),
                            archive=SimpleNamespace(path=Path("base/common.resources")))
    return catalog, asset, data


@pytest.mark.parametrize(("sizes", "max_side"), [
    ([(1, 0xF800)], 512),
    ([(4, 0x07E0), (2, 0xF800), (1, 0x001F)], 2),
])
def test_inline_offsets_exclude_four_bytes_per_mip(sizes, max_side):
    catalog, asset, _ = _fixture(sizes)
    picture = image.read_mip(catalog, asset, max_side)
    assert picture.getpixel((0, 0)) == (255, 0, 0, 255)


def test_uncompressed_stream_uses_stream_count(monkeypatch):
    catalog, asset, _ = _fixture([(4, 0), (2, 0), (1, 0xF800)], streamed=2)
    calls = []

    def read_chunk(base, key, size):
        calls.append((base, key, size))
        return _block(0x07E0)

    monkeypatch.setattr(image, "read_chunk", read_chunk)
    assert image.read_mip(catalog, asset, 4).getpixel((0, 0)) == (0, 255, 0, 255)
    assert calls == [(asset.archive.path.parent, image.stream_id(123, 1), 8)]
    assert image.read_mip(catalog, asset, 1).getpixel((0, 0)) == (255, 0, 0, 255)


def test_raw_chain_stops_at_last_authored_level():
    catalog, asset, _ = _fixture([(16, 0x07E0), (8, 0xF800)])
    assert [size for _, size, _ in image.raw_mips(catalog, asset, 16)] == [(16, 16), (8, 8)]


@pytest.mark.parametrize("warp", [False, pytest.param(True, marks=pytest.mark.skipif(
    sys.platform != "win32", reason="Windows software Direct3D decoder"))])
@pytest.mark.parametrize("size", [(4, 4), (3, 2)])
def test_unsigned_bc6h_keeps_hdr_endpoints_in_three_linear_channels(monkeypatch, warp, size):
    # BC6H mode 11 has two independent RGB10 endpoints and no partitions.
    # Repeated endpoints make every selector return the same known half floats.
    block = 3
    for i, endpoint in enumerate((775, 630, 490) * 2):
        block |= endpoint << (5 + 10 * i)
    catalog, asset, data = _fixture([(4, 0)])
    struct.pack_into("<I", data, 41, 22)
    struct.pack_into("<II", data, 72, *size)
    struct.pack_into("<III", data, 84, 16, 0, 16)
    data[100:] = block.to_bytes(16, "little")
    if warp:
        monkeypatch.setitem(sys.modules, "imagecodecs", None)
    rgb = image.read_hdr_mip(catalog, asset)
    assert rgb.shape == (size[1], size[0], 3) and rgb.dtype == np.float16
    assert (rgb == [378., 17.390625, .92431640625]).all()
    assert image.read_mip(catalog, asset).getpixel((0, 0)) == (255, 255, 235)


def test_mounted_dimensions_follow_exact_stream_extents(monkeypatch):
    catalog, asset, _ = _fixture([(16, 0), (8, 0), (4, 0)], streamed=2)
    checks = []
    def available(base, key, length):
        checks.append((key, length))
        return key == image.stream_id(123, 0)
    monkeypatch.setattr(image, "chunk_location", available)
    assert image.image_info(catalog, asset) == ((16,16), (8,8), 33)
    assert checks == [(image.stream_id(123, 1),128), (image.stream_id(123, 0),32)]
    monkeypatch.setattr(image, "chunk_location", lambda *args: None)
    assert image.image_info(catalog, asset) == ((16,16), (4,4), 33)


@pytest.mark.parametrize("offset", [95, 97])
def test_rejects_inline_extent_crossing_table_or_end(offset):
    catalog, asset, data = _fixture([(1, 0xF800)])
    struct.pack_into("<I", data, 96, offset)
    with pytest.raises(ValueError, match="inline mip extent"):
        image.read_mip(catalog, asset)
