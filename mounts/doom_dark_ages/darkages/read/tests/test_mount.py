import json
import struct
from types import SimpleNamespace

import pytest

from mounts.doom_dark_ages.darkages.read.mount import ResourceMount
from mounts.doom_dark_ages.darkages.read.resources import ResourceArchive, ResourceArchiveError


def mount_fixture(base, monkeypatch, mask):
    spec = {
        "files": [{"name": n} for n in ("common_patch3.resources", "common.resources",
                                        "absent.resources", "other.resources")],
        "maps": [{"name": "common"}, {"name": "other"}],
        "mapFileRefs": [{"map": 0, "file": 1}, {"map": 1, "file": 3},
                        {"map": 0, "file": 2}, {"map": 0, "file": 0}],
    }
    (base / "packagemapspec.json").write_text(json.dumps(spec))
    for name in ("common.resources", "common_patch3.resources", "other.resources"):
        (base / name).touch()
    entry = SimpleNamespace(asset_type="file", name="generated/buildgame/container.mask")
    meta = SimpleNamespace(entries=[entry], read=lambda *_: mask)
    monkeypatch.setattr(ResourceArchive, "from_file", lambda _: meta)
    return ResourceMount.from_base(base, None)


def test_manifest_order_membership_and_masked_rows(tmp_path, monkeypatch):
    # Row eight is disabled in the first archive and enabled in the second.
    data = struct.pack("<I QIQ QIQ", 2, 21, 1, 1 << 7, 87, 1, 1 << 8)
    mount = mount_fixture(tmp_path, monkeypatch, data)
    first, second = mount.family("common")
    assert (first.name, second.name) == ("common_patch3.resources", "common.resources")
    assert mount.family("other") == (tmp_path / "other.resources",)
    assert mount.for_level("other") == [first, second, tmp_path / "other.resources"]
    a = SimpleNamespace(path=first, mask_hash=21, entries=range(10))
    b = SimpleNamespace(path=second, mask_hash=87, entries=range(10))
    assert mount.mask_for(a).enabled(7)
    assert not mount.mask_for(a).enabled(8)
    assert mount.mask_for(b).enabled(8)
    assert not any(mount.mask_for(archive).enabled(9) for archive in (a, b))
    with pytest.raises(ResourceArchiveError, match="outside the container mask"):
        mount.mask_for(a).enabled(10)
    with pytest.raises(ResourceArchiveError, match="unknown archive group"):
        mount.family("missing")
    a.mask_hash = 17
    with pytest.raises(ResourceArchiveError, match="no container mask"):
        mount.mask_for(a)
    b.entries = range(65)
    with pytest.raises(ResourceArchiveError, match="mask size"):
        mount.mask_for(b)


@pytest.mark.parametrize("mask", [
    b"\0",
    struct.pack("<I", 1),
    struct.pack("<IQI", 1, 123, 2),
    struct.pack("<I QIQ QIQ", 2, 123, 1, 0, 123, 1, 0),
    struct.pack("<I", 0) + b"extra",
])
def test_malformed_container_mask_is_rejected(tmp_path, monkeypatch, mask):
    with pytest.raises(ResourceArchiveError, match="container mask"):
        mount_fixture(tmp_path, monkeypatch, mask)
