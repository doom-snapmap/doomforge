"""Where an image's streamed mips sit in the stream databases: at the image's stream id of its streamed mip count,
or one id lower for an image whose size is no power of two."""
from __future__ import annotations

from mounts.doom_eternal.eternal.read.archives import EternalInstall, calculate_stream_file_id

HASH = 0x0123456789ABCDEF
MIPS = [{"compressedSize": 400}, {"compressedSize": 100}, {"compressedSize": 25}]


def test_partial_inventory_uses_only_matching_recovered_streams(tmp_path):
    from types import SimpleNamespace
    from mounts.doom_eternal.eternal.read.assets import EternalAssets

    row = dict(name="image/test$streamed", asset_type="image", status="extracted-partial",
               body={"sha256": "same"})
    source = SimpleNamespace(assets=[row])
    assets = EternalAssets(source, tmp_path)
    full = dict(row, status="extracted")
    assets._extract_image = lambda key: dict(full, body={"sha256": "other"})
    assert assets.image("image/test") is row
    calls = []

    def read(key):
        calls.append(key)
        return full

    assets._extract_image = read
    assert assets.image("image/test") is full
    assert assets.image("image/test") is full
    assert calls == [("image", row["name"])]


class _Install:
    """The locator's one dependency: which (file id, stored size) pairs the install holds."""

    def __init__(self, held: dict[int, int]):
        self.held = held

    def locate_stream(self, file_id: int, compressed_size: int):
        return ("streams.streamdb", file_id) if self.held.get(file_id) == compressed_size else None


def _run(count: int, streamed: int = 3) -> dict[int, int]:
    base = calculate_stream_file_id(HASH, count)
    return {base - i: MIPS[i]["compressedSize"] for i in range(streamed)}


def test_a_power_of_two_image_sits_at_its_streamed_mip_count():
    found, base = EternalInstall.locate_mips(_Install(_run(3)), HASH, MIPS, 3)
    assert base == calculate_stream_file_id(HASH, 3)
    assert [f[1] for f in found] == [base, base - 1, base - 2]


def test_an_image_of_another_size_sits_one_id_lower():
    found, base = EternalInstall.locate_mips(_Install(_run(2)), HASH, MIPS, 3)
    assert base == calculate_stream_file_id(HASH, 2) != calculate_stream_file_id(HASH, 3)
    assert all(found) and [f[1] for f in found] == [base, base - 1, base - 2]


def test_a_mip_the_install_lacks_reads_as_missing_at_the_first_run():
    held = _run(3)
    del held[calculate_stream_file_id(HASH, 3) - 1]
    found, base = EternalInstall.locate_mips(_Install(held), HASH, MIPS, 3)
    assert base == calculate_stream_file_id(HASH, 3)
    assert [f is not None for f in found] == [True, False, True]
    # a size that differs is another stream: no run is taken on an id alone
    other = {k: v + 1 for k, v in _run(3).items()}
    found, _base = EternalInstall.locate_mips(_Install(other), HASH, MIPS, 3)
    assert found == [None, None, None]
