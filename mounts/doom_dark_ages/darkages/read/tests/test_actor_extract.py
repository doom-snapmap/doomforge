import hashlib
import json

import pytest

from mounts.__main__ import main
from mounts.sdk.core import package, paths
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.source import SOURCE, _decoder_path


@pytest.mark.parametrize(("args", "message"), [
    (["gate", "cosmic-baron"], "No conversion report"),
    (["audit", "cosmic-baron", "--mod", "."], "doom-the-dark-ages"),
])
def test_checks_without_a_supported_input_do_not_create_outputs(tmp_path, monkeypatch, capsys, args, message):
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    assert main(args) != 0
    assert message in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_extracts_independent_actors_and_replaces_the_same_package(tmp_path, monkeypatch):
    try:
        SOURCE.locate()
        decoder = _decoder_path()
    except SourceError as exc:
        pytest.skip(str(exc))
    if not decoder.is_file():
        pytest.skip("A local Oodle decoder is required.")
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    actor = json.loads(package.find("cosmic-baron").read_text(encoding="utf-8"))
    spec = tmp_path / "package.json"
    inventory = paths.sources(actor["id"]) / "inventory.extract.json"
    snapshots = []
    for name, entity, codex in (("baron", "ai/superheavy/baron", "cosmic_baron"),
                                ("hellknight", "ai/heavy/hellknight", "hell_knight")):
        actor["source"]["entity"] = entity
        spec.write_text(json.dumps(actor), encoding="utf-8")
        assert main(["extract", str(spec)]) == 0
        report = json.loads(inventory.read_bytes())
        assert report["model_binding"]["model"] == f"characters/{name}/base/{name}"
        assert report["model_binding"]["skeletons"][0].endswith(f"/{name}.md6skl")
        skeleton, = [r["rig"] for r in report["assets"] if "rig" in r]
        assert skeleton["roots"] == 1 and skeleton["joints"] > 1
        assert skeleton["max_inverse_bind_error"] < 0.0001
        assert report["death_codex"]["name"].endswith(codex)
        assert report["inheritance"][-1] == "ai/default"
        if name == "hellknight":
            assert report["model_binding"]["declared_by"] != actor["source"]["entity"]
        digests = {r["sha256"] for r in report["assets"] if r["status"] == "extracted"}
        assert {p.name for p in paths.objects(actor["id"]).iterdir()} == digests
        for digest in digests:
            assert hashlib.sha256((paths.objects(actor["id"]) / digest).read_bytes()).hexdigest() == digest
        snapshots.append(digests)
    assert snapshots[0] - snapshots[1]
    previous = inventory.read_bytes()
    actor["source"]["entity"] = "missing/actor"
    spec.write_text(json.dumps(actor), encoding="utf-8")
    assert main(["extract", str(spec)]) != 0
    assert inventory.read_bytes() == previous
