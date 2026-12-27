"""Streamed texture resolution across inventories of different ages."""
from types import SimpleNamespace

import pytest

from mounts.doom_eternal.eternal.read.assets import EternalAssets


def _partial(tmp_path):
    row = dict(asset_type="image", name="sample.tga$streamed", status="extracted-partial", body={"sha256": "old"})
    return EternalAssets(SimpleNamespace(assets=[row]), cache=tmp_path), row


def test_complete_image_supersedes_resident_mips_and_is_reused_offline(tmp_path, monkeypatch):
    assets, partial = _partial(tmp_path)
    key = ("image", partial["name"])
    assets._install = SimpleNamespace(by_name_folded={}, copies={key: None})
    full = dict(partial, status="extracted")
    monkeypatch.setattr(assets, "_extract_image", lambda k: full if k == key else None)
    assert assets.image("sample") is full
    assets._install = None
    assert assets.image("SAMPLE.tga") is full
    assert assets.fetched == ["mips|sample.tga$streamed|old"]


def test_mip_lookup_rejects_a_different_source_revision(tmp_path, monkeypatch):
    assets, partial = _partial(tmp_path)
    assets._install = object()
    full = dict(partial, status="extracted", body={"sha256": "new"})
    monkeypatch.setattr(assets, "_extract_image", lambda k: full)
    assert assets.image("sample") is partial
    assert not assets.fetched


def test_resident_mips_remain_available_without_a_game(tmp_path, monkeypatch):
    assets, partial = _partial(tmp_path)
    monkeypatch.setenv("ETERNAL_INSTALL", str(tmp_path))
    assert assets.image("sample") is partial
    assert not assets.fetched


def test_archive_read_failure_is_visible(tmp_path, monkeypatch):
    assets, partial = _partial(tmp_path)
    key = ("image", partial["name"])
    assets._install = SimpleNamespace(by_name_folded={}, copies={key: None})

    def fail(k):
        raise OSError("short stream read")

    monkeypatch.setattr(assets, "_extract_image", fail)
    with pytest.raises(OSError, match="short stream read"):
        assets.image("sample")
