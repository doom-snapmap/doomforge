import json
from contextlib import nullcontext
from dataclasses import replace
import pytest

from mounts.__main__ import main
from mounts.sdk.core import package, paths
from mounts.doom_dark_ages.darkages import pack
from mounts.doom_dark_ages.darkages.member import Member, MemberView
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.doom_eternal.roster import cases


def test_official_pack_cooks_and_gates_under_the_original_encounter_identity(tmp_path, monkeypatch, capsys):
    full_spec = package.load_mod("dark-ages-demons")
    primary = next(p for p in full_spec.packages if p.id == full_spec.root_package)
    spec = replace(full_spec, packages=[primary])
    monkeypatch.setattr(package, "build_target", lambda _: spec)
    assert primary.id == "cosmic-baron" and spec.salt == "exo5mlm7"
    assert spec.id in cases.packs()
    assert any(c["kind"] == "isolation" for c in cases.plan(spec.id)) == (len(full_spec.packages) > 1)
    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    monkeypatch.setattr(SOURCE, "open_package", lambda _: nullcontext())
    monkeypatch.setattr(pack, "resolve_local_path", lambda _: tmp_path)
    monkeypatch.setattr(pack, "StockIndex", lambda _: None)
    built = []

    def write_actor(catalog, stock, pkg, folder, salt, *, member, **_):
        built.append((pkg.id, salt))
        assert folder.is_dir()
        target = folder / "entities" / "encounter.decl"
        target.parent.mkdir()
        target.write_text(pkg.name)
        folder.with_name(folder.name + ".gore-expected.json").write_text("{}")
        verified = {"frame_events": {}, "effects": {}, "issues": {}, "visual_comparison": "unverified"}
        return {"name": pkg.name, "animation_events": ["meshes/sync/player_events.md6"]}, {
            "actor": pkg.source["entity"], "verification": verified}

    monkeypatch.setattr(pack, "write_actor", write_actor)
    out = paths.mods(spec.id)
    assert main(["emit", spec.id]) == 0
    descriptor = json.loads((out / "mod.json").read_bytes())
    assert descriptor["name"] == spec.name and descriptor["snapmap-plus"]["salt"] == spec.salt
    assert primary.name in descriptor["description"]
    assert "animation_events" not in descriptor
    assert json.loads((out / "gameplay/carriers.json").read_bytes()) == {
        "animation_events": ["meshes/sync/player_events.md6"]}
    assert (out / "entities/encounter.decl").read_text() == primary.name
    assert out.with_name(out.name + "." + primary.id + ".gore-expected.json").is_file()
    receipt = json.loads(out.with_suffix(".emit.json").read_bytes())
    assert receipt["members"][primary.id]["actor"] == primary.source["entity"]
    checks = []
    monkeypatch.setattr(SOURCE, "verify_mod", lambda pkg, folder: checks.append((pkg.id, folder)) or 1)
    from mounts.sdk.doom2016.checks import native_gate
    monkeypatch.setattr(native_gate, "run", lambda folder: {
        "ok": True, "salt": spec.salt,
        "counts": {"death": 0, "decl_refs": 0, "grammar": 0, "product_api": 0, "targets": 0},
        "failures": [],
    })
    assert main(["gate", spec.id]) == 1 and checks == [(primary.id, out)]
    assert main(["emit", spec.id]) == 0 and built == [(primary.id, spec.salt)] * 2

    receipt_file = out.with_suffix(".emit.json")
    stale_member = out.with_name(out.name + ".former.gore-expected.json")
    stale_gate = out.with_name(out.name + "." + primary.id + ".verification.json")
    stale_member.touch()
    stale_gate.touch()
    receipt_file.write_text(json.dumps(dict(receipt, packages=[primary.id, "former", "../outside", None])))
    assert main(["emit", spec.id]) == 0
    assert not stale_member.exists() and not stale_gate.exists()
    receipt_file.write_text('{"members": []}')
    assert main(["gate", spec.id]) == 2
    receipt_file.write_text(json.dumps(receipt))

    other = replace(primary, id="second", name="Second")
    monkeypatch.setattr(package, "build_target", lambda _: replace(spec, packages=[primary, other]))
    assert main(["emit", spec.id]) == 0
    assert (out / "entities/encounter.decl").read_text() == primary.name
    assert (out / "entities/second/encounter.decl").read_text() == other.name
    output = capsys.readouterr().out
    assert all(f"{pkg.name}: Actor frame events:" in output for pkg in (primary, other))
    assert main(["gate", spec.id]) == 1
    assert checks[-2:] == [(primary.id, out), (other.id, out)]


def test_scoped_actor_and_nested_models_use_the_final_pack_namespace(tmp_path):
    folder = tmp_path / "pack"
    parent = tmp_path / "member"
    scope = Member("test-flyer", 1)
    source = pack.child_staging(parent, "soul")
    child = scope.child("soul")
    manifest = {"tiles": {"encounter": {"entity": "entities/actor", "template": "editor/templates/encounter.decl"}}}
    files = {
        "entities/actor.decl": 'model = "meshes/soul/body.md6"; name = "#str_actor_name";',
        "editor/templates/encounter.decl": '"entities/actor" "#str_actor_name" "#str_stock"',
        "editor/strings/en.json": json.dumps({"actor_name": "Test Flyer"}),
        "editor/toybox.json": json.dumps(manifest),
        "scripts/lib/combat_data.lua": "return {}",
        "scripts/lib/fsm.lua": "return {}",
    }
    for path, body in files.items():
        dest = parent / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(body)
    (source / "meshes").mkdir()
    (source / "materials").mkdir()
    (source / "sounds").mkdir()
    engine = child.engine_prefix("12345678")
    binary = f"md6/mods/{engine}/body.md6skl".encode()
    (source / "meshes/body.bmd6model").write_bytes(binary)
    (source / "materials/body.decl").write_text('sound = "sounds/ping";')
    (source / "sounds/actor.bnk").write_bytes(b"bank")
    pack.join_member_assets(parent, folder, scope, None)
    pack.join_children(parent, folder, scope, None)

    assert scope.path != Member("test_hflyer").path and "-" not in child.engine_prefix("12345678")
    assert Member("material").child("model").asset("actor") == "_rmaterial/model/actor"
    assert Member("entities").asset("actor") == "_rentities/actor"
    assert (folder / "meshes/test_hflyer/soul/body.bmd6model").read_bytes() == binary
    assert (folder / "entities/test_hflyer/actor.decl").read_text() == (
        'model = "meshes/test_hflyer/soul/body.md6"; name = "#str_test_hflyer_actor_name";')
    assert (folder / "materials/test_hflyer/soul/body.decl").read_text() == 'sound = "sounds/test_hflyer_ssoul_ping";'
    assert (folder / "sounds/test_hflyer_ssoul_actor.bnk").is_file()
    assert (folder / "scripts/lib/test_hflyer_combat_data.lua").is_file()
    assert (folder / "scripts/lib/fsm.lua").is_file()
    assert json.loads((folder / "editor/toybox.json").read_bytes())["tiles"]["test_hflyer/encounter"]["entity"] == (
        "entities/test_hflyer/actor")
    assert (MemberView(folder, scope) / "editor/templates/encounter.decl").read_text() == files["editor/templates/encounter.decl"]
    assert (MemberView(folder, child) / "materials/body.decl").read_text() == 'sound = "sounds/ping";'
    file = folder / "materials/test_hflyer/soul/body.decl"
    file.write_text('sound = "sounds/ping";')
    with pytest.raises(ValueError, match="outside its own assets"):
        (MemberView(folder, child) / "materials/body.decl").read_text()
