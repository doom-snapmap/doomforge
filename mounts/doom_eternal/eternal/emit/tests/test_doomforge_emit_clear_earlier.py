"""A rebuild replaces one complete mod and the reports that describe it."""
import json
from pathlib import Path

import pytest

from mounts.sdk.core import cachefs, paths
from mounts.doom_eternal.eternal.emit.publication import publish


def test_real_folder_writer_replaces_a_mod_without_changing_its_salt(tmp_path, monkeypatch):
    from mounts.sdk.doom2016.modfolder.modjson import read_existing, read_sources
    from mounts.doom_eternal.eternal.emit.base import Carried
    from mounts.doom_eternal.eternal.emit.stages.folder import FolderStage

    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    folder = paths.mods("fixture")
    folder.mkdir(parents=True)
    inherited = {
        "tags": ["custom"],
        "requirements": {"cvars": {"test": 1}},
        "player_huds": [{"id": "visor", "name": "Visor", "script": "scripts/huds/visor.lua"}],
        "fonts": [{"id": "ammo", "file": "fonts/ammo.json"}],
    }
    legacy = {**inherited, "snapmap-plus": {"format": 2, "salt": "abcdefgh"}, "animation_events": ["old"]}
    (folder / "mod.json").write_text(json.dumps(legacy))
    request = ["test/first.bin"]

    def convert(work):
        stage = FolderStage()
        stage.out = work
        stage.existing = read_existing(work)
        stage.salt = "abcdefgh"
        stage.recipe = {"name": "Fixture", "description": ""}
        stage.strings = {}
        stage._clip_events = stage._attachment_tags = lambda: []
        stage.files = {request[0]: Carried(request[0], b"content", "binary", "test", "test")}
        stage._write()
        return {}

    publish(folder, convert)
    before = read_sources(folder)
    assert {key: before[key] for key in inherited} == inherited
    assert "animation_events" not in before
    request[0] = "test/second.bin"
    publish(folder, convert)
    assert read_sources(folder) == before
    assert set(read_existing(folder)) == {"name", "description", "tags", "snapmap-plus"}
    assert not (folder / "native/test/first.bin").exists()
    assert (folder / "native/test/second.bin").read_bytes() == b"content"
    assert read_existing(folder)["snapmap-plus"]["salt"] == "abcdefgh"


def test_rebuild_replaces_old_files_and_pack_sidecars(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    folder = paths.mods("fixture")
    folder.mkdir(parents=True)
    old = '{"snapmap-plus":{"format":2,"salt":"abcdefgh"}}'
    (folder / "mod.json").write_text(old)
    (folder / "obsolete.asset").touch()
    (folder.parent / "fixture.emit.json").write_text('{"packages":["old-member"]}')
    (folder.parent / "fixture.old-member.gate.txt").touch()
    other = folder.parent / "fixture.extra.notes.json"
    other.touch()

    def build(work):
        assert (work / "mod.json").read_text() == old
        assert not (work / "obsolete.asset").exists()
        (work / "fresh.asset").touch()
        work.with_name("fixture.member.ledger.txt").touch()
        return {"members": {"member": {"ledger": {"gate": "pass"}}}, "packages": ["member"]}

    for _ in range(2):
        publish(folder, build)
        assert sorted(p.name for p in folder.iterdir()) == ["fresh.asset", "mod.json"]
        assert not (folder.parent / "fixture.old-member.gate.txt").exists()
        assert other.is_file()
        assert json.loads((folder.parent / "fixture.emit.json").read_text())["folder"] == str(folder)
    assert sorted(p.name for p in folder.parent.iterdir()) == [
        "fixture", "fixture.emit.json", "fixture.extra.notes.json", "fixture.member.ledger.txt"]


def test_refused_or_interrupted_build_preserves_output(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    folder = paths.mods("fixture")
    folder.mkdir(parents=True)
    (folder / "mod.json").write_text("{}")
    (folder / "last-good").touch()

    def rejected(work):
        (work / "incomplete").touch()
        return {"ledger": {"gate": "fail", "unhandled": 1}}

    for _ in range(2):
        result = publish(folder, rejected)
        diag = Path(result["diagnostics"]).parent
        assert [p.name for p in diag.iterdir()] == ["emit.json"]
        assert (folder / "last-good").exists()
        assert not folder.with_name("fixture.emit.json").exists()

    move = cachefs._move_dir
    def interrupt(src, dst):
        if dst.name == "fixture.emit.json":
            raise PermissionError("fixture: output in use")
        move(src, dst)

    monkeypatch.setattr(cachefs, "_move_dir", interrupt)
    with pytest.raises(PermissionError):
        publish(folder, lambda work: {"files": 0})
    assert sorted(p.name for p in folder.iterdir()) == ["last-good", "mod.json"]
    monkeypatch.setattr(cachefs, "_move_dir", move)
    publish(folder, lambda work: {})
    assert not diag.exists()


def test_output_file_cannot_replace_a_directory_or_a_parent(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    folder = paths.mods("fixture")
    folder.mkdir(parents=True)
    (folder / "mod.json").write_text("{}")
    for report in [folder.parent, folder, folder / "mod.json"]:
        with pytest.raises(ValueError, match="own file"):
            publish(folder, lambda work: pytest.fail("started invalid build"), report)
    new = tmp_path / "new"
    new.touch()
    for dests in [{folder.parent: new}, {folder: new, folder / "mod.json": new}]:
        with pytest.raises(ValueError):
            cachefs.replace_outputs(dests, set(), tmp_path / "backup")
    assert (folder / "mod.json").read_text() == "{}"
    assert not (tmp_path / "backup").exists()


def test_an_old_gate_finishes_before_a_new_build_replaces_its_reports(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from mounts.doom_eternal.eternal import gate

    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    folder = paths.mods("fixture")
    folder.mkdir(parents=True)
    (folder / "mod.json").write_text("{}")
    checking, release, converting = Event(), Event(), Event()
    sidecar = folder.with_name("fixture.gate.txt")

    def check(demon, mod):
        checking.set()
        assert release.wait(5)
        sidecar.write_text("old build")
        return {}

    def build(work):
        converting.set()
        return {"files": 0}

    monkeypatch.setattr(gate, "_run", check)
    with ThreadPoolExecutor(max_workers=2) as pool:
        reader = pool.submit(gate.run, "fixture", folder)
        assert checking.wait(5)
        writer = pool.submit(publish, folder, build)
        try:
            assert not converting.wait(0.25)
        finally:
            release.set()
        reader.result()
        writer.result()
    assert converting.is_set() and not sidecar.exists()


def test_extract_replaces_owned_files_and_records_permanent_paths(tmp_path, monkeypatch):
    from mounts.doom_eternal.eternal import extract
    from mounts.doom_eternal.eternal.rules.model import convert

    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    owner = "fixture"
    final = paths.sources(owner)
    final.mkdir(parents=True)
    (final / "sound_events.template.json").touch()
    generation = ["one"]

    def raw(demon, inventory, *, audio):
        (paths.objects(demon)).mkdir(parents=True)
        obj = paths.objects(demon) / generation[0]
        obj.write_text(generation[0])
        document = {"object": paths.object_name(obj), "counts": {}, "md6def_animation_census": {},
                    "elapsed_seconds": 0, "object_store_written": {}}
        inventory.write_text(json.dumps(document))
        return document

    def converted(inventory, output, destination):
        key = json.loads(inventory.read_text())["object"]
        assert paths.object_file(key).read_text() == generation[0]
        if generation[0] == "fail":
            raise ValueError("fixture failure")
        output.mkdir()
        (output / generation[0]).write_text("converted")
        destination.write_text(json.dumps({"path": paths.object_name(output / generation[0])}))
        return {"anims_attempted": 0, "anims_converted_verified": 0, "owner_clips_verified": 0,
                "max_rotation_error_deg": 0, "max_position_error_in": 0, "anims_failed": [], "elapsed_seconds": 0}

    monkeypatch.setattr(extract, "extract", raw)
    monkeypatch.setattr(convert, "run", converted)
    with pytest.raises(SystemExit):
        extract.main([owner, "--inventory", str(final.parent)])
    custom = tmp_path / "proof/extracted.json"
    for number in ("one", "two"):
        generation[0] = number
        assert extract.main([owner, "--inventory", str(custom)]) == 0
        assert paths.object_file(json.loads(custom.read_text())["object"]).read_text() == number
        assert list((final / "objects").iterdir()) == [final / "objects" / number]
        assert list((final / "converted").iterdir()) == [final / "converted" / number]
        assert paths.object_file(json.loads(paths.inventory(owner).read_text())["path"]).exists()
    generation[0] = "fail"
    with pytest.raises(ValueError):
        extract.main([owner])
    assert (final / "objects/two").is_file() and (final / "converted/two").is_file()
    assert (final / "sound_events.template.json").is_file()


def test_standalone_model_conversion_replaces_stale_clips(tmp_path, monkeypatch):
    from mounts.doom_eternal.eternal.rules.model import convert

    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    raw = tmp_path / "raw.json"
    raw.write_text('{"assets": []}')
    converted = tmp_path / "proof/converted"
    inventory = converted.parent / "inventory.json"
    args = [str(raw), "--out", str(converted), "--inventory", str(inventory)]
    assert convert.main(args) == 0
    (converted / "stale.clip").touch()
    assert convert.main(args) == 0
    assert list(converted.iterdir()) == []
    assert json.loads(inventory.read_text())["conversion"]["out_root"] == "home:proof/converted"
