"""Check the shipped bundle builder against the script layout that a live refresh refused."""
import json
from pathlib import Path

import pytest

from mounts.sdk.audit import audit_mod, store
from mounts.sdk.doom2016.checks.hands_web import served_cli
from mounts.sdk.local_paths import resolve_local_path


def _mod(root, name, salt):
    root.mkdir()
    (root / "mod.json").write_text(json.dumps({
        "name": name, "description": "Bundle test", "snapmap-plus": {"format": 2, "salt": salt}
    }))
    (root / "scripts").mkdir()
    (root / "scripts/main.lua").write_text("api = 1\n", encoding="ascii")
    return root


def test_canonical_vt_gate_checks_every_member_without_publishing(tmp_path, monkeypatch):
    from mounts.sdk.doom2016.vt import mega2

    root = _mod(tmp_path / "sample", "Sample", "test0001")
    vt = root / "virtual-textures" / "tiles"
    vt.mkdir(parents=True)
    (vt / "a.mega2").write_bytes(b"damaged")
    (vt / "b.mega2").write_bytes(b"ok")

    def verify(path):
        if path.read_bytes() != b"ok":
            raise ValueError("wrong upper level")
        return {"pages": 12}

    monkeypatch.setattr(mega2, "verify_canonical", verify)
    assert "pyramids" not in audit_mod(root, run_sim=False).sections
    report = audit_mod(root, run_sim=False, canonical_vt=True)
    assert not report.ok
    assert report.sections["pyramids"]["verified"] == {"virtual-textures/tiles/b.mega2": {"pages": 12}}
    assert report.sections["pyramids"]["findings"][0]["file"] == "virtual-textures/tiles/a.mega2"
    assert (vt / "a.mega2").read_bytes() == b"damaged"


def test_native_store_unavailable_is_an_explicit_finding(tmp_path, monkeypatch):
    root = _mod(tmp_path / "source", "Source", "test0001")
    monkeypatch.setattr(store, "resolve_local_path", lambda key: str(tmp_path / "missing"))
    audit = audit_mod(root, run_sim=False)
    assert audit.ok and "store" not in audit.sections
    audit = audit_mod(root, run_sim=False, run_store=True)
    assert not audit.ok
    assert "no served_cli.exe" in audit.sections["store"]["findings"][0]["message"]


def test_native_builder_classifies_entries_and_libraries_and_keeps_sources_clean(tmp_path):
    try:
        tool, _ = served_cli(Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT")))
        stock = Path(resolve_local_path("DOOM_INSTALL")) / "base/snap_gameresources.pindex"
    except RuntimeError as exc:
        pytest.skip(str(exc))
    if not tool or not stock.is_file():
        pytest.skip("Requires the product's served_cli and installed DOOM")

    root = _mod(tmp_path / "source", "Source", "test0001")
    other = _mod(tmp_path / "other", "Other", "test0002")
    main = root / "scripts/main.lua"
    main.write_text('api = 1\nlocal lib = require("capacity")\n', encoding="ascii")
    module = root / "scripts/capacity.lua"
    module.write_text("return { rounds = 3 }\n", encoding="ascii")
    failed = audit_mod(root, run_sim=False, run_store=True).sections["store"]
    assert not failed["ok"]
    assert failed["findings"][0]["kind"] == "store.build"
    assert "capacity.lua line 1" in failed["findings"][0]["message"]
    assert 'api = 1' in failed["findings"][0]["message"]

    libs = root / "scripts/lib"
    libs.mkdir()
    module.rename(libs / module.name)
    desc = (root / "mod.json").read_bytes()
    accepted = audit_mod(root, run_sim=False, companions=[other]).sections["store"]
    assert accepted["ok"], accepted["findings"]
    assert accepted["bundles_checked"] == 2 and accepted["served_requests"] == 3
    assert (root / "mod.json").read_bytes() == desc
    assert not (root / ".build").exists() and not (other / ".build").exists()

    main.write_text("-- comment\napi = 999\n", encoding="ascii")
    failed = store.audit_store(root)
    assert not failed["ok"] and "scripting version 999" in failed["findings"][0]["message"]
