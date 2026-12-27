import json
from types import SimpleNamespace

import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.modfolder import authoring, preview


def test_preview_salt_links_and_replacement(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    pkg = SimpleNamespace(name="Example")
    destination = paths.mods("example-preview")
    observations = []

    def body(folder, salt):
        observations.append(salt)
        return b"test model"

    salt = preview.emit(pkg, destination, body)
    tile = json.loads((destination / "editor/toybox.json").read_bytes())["tiles"]["body"]
    strings = json.loads((destination / "editor/strings/en.json").read_bytes())
    assert tile["tab"] == "snapmap-plus/custom"
    assert strings[tile["title"]] == pkg.name
    assert tile["entity"] == "entities/body"
    entity = parse((destination / "entities/body.decl").read_text()).scalar("edit", "renderModelInfo", "model")
    assert authoring.engine_text(salt, entity, set()) == f'"mods/{salt}/body.lwo"'
    assert authoring.engine_request(salt, "meshes/body.bmodel") == f"cooked/model/mods/{salt}/body.bmodel"
    mod = json.loads((destination / "mod.json").read_bytes())
    assert mod["snapmap-plus"]["salt"] == salt
    (destination / "meshes/stale.bmodel").write_bytes(b"old model")
    assert preview.emit(pkg, destination, body) == salt and observations == [salt, salt]
    assert not (destination / "meshes/stale.bmodel").exists()

    def failed(folder, salt):
        (folder / "materials").mkdir()
        raise ValueError("source geometry unavailable")

    with pytest.raises(ValueError, match="geometry unavailable"):
        preview.emit(pkg, destination, failed)
    assert (destination / "meshes/body.bmodel").read_bytes() == b"test model"
    assert not (destination / "materials").exists()
