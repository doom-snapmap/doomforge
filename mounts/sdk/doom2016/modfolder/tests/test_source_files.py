"""The unified author layout round-trips to the product's input shape."""

import json

import pytest

from mounts.sdk.audit import audit_mod
from mounts.sdk.doom2016.modfolder import modjson
from mounts.sdk.doom2016.modfolder.authoring import EngineView
from mounts.sdk.doom2016.modfolder.weapon import weapon_contract
from mounts.sdk.sim import run_mod_sim


SALT = "original"
LISTING = {"name": "Test pack", "description": "Mixed source files", "author": "Example", "tags": ["test"]}


def test_author_domains_preserve_identity_catalogs_and_manual_carriers(tmp_path):
    groups = {"cvars": {"g_useResourceBlackList": "0"}, "commands": {"activate": ["example 1"]}}
    carriers = {
        "attachment_tags": ["meshes/kit/hands.md6", "meshes/kit/body.md6"],
        "hands_subwebs": ["decls/hands_subweb/kit.decl"],
        "animation_events": ["meshes/kit/hands.md6"],
        "fonts": [{"id": "ammo", "name": "Ammo", "file": "fonts/ammo.json"}],
        "companions": {"entities/panel": [{"entityDef": "entities/light"}]},
        "scenes": {"entry": {"name": "Spawn"}},
    }
    catalogs = {
        "player_skins": [
            {"id": "variant", "name": "Marine, green", "third_person": "entities/body",
             "first_person": "meshes/arms.md6", "fallback": "default"},
            {"id": "base", "name": "Marine", "third_person": "entities/body"},
        ],
        "player_huds": [{"id": "visor", "name": "Visor", "description": "Ring // test",
                         "script": "scripts/huds/visor.lua"}],
        "crosshairs": [{"id": "ring", "name": "Ring", "size": 48, "material": "materials/ring"}],
    }
    author = {**LISTING, **carriers, **catalogs, "requirements": groups, "campaign_plan": True,
              "snapmap-plus": {"format": 2, "salt": SALT, "campaign_cvars": {}}}
    modjson.write_sources(tmp_path, author, SALT)
    listing = {**LISTING, "snapmap-plus": {"salt": SALT}}
    assert modjson.read_existing(tmp_path) == listing
    assert json.loads((tmp_path / "gameplay/carriers.json").read_bytes()) == carriers
    assert json.loads((tmp_path / "gameplay/requirements.json").read_bytes()) == groups
    assert (tmp_path / "player/huds/visor.decl").read_text().startswith("{\n    type hud\n")
    expected = {**listing, **carriers, **catalogs, "requirements": groups}
    expected["player_skins"] = list(reversed(catalogs["player_skins"]))
    assert modjson.read_sources(tmp_path) == expected
    assert EngineView(tmp_path).requests() == set()


def test_descriptor_is_stable_and_duplicates_are_rejected(tmp_path):
    modjson.write_sources(tmp_path, {"name": "Test", "requirements": {}}, SALT)
    empty = {"cvars": {}, "commands": {"activate": [], "deactivate": []}}
    modjson.write_sources(tmp_path, {"name": "Test", "requirements": empty}, SALT)
    assert not (tmp_path / "gameplay").exists()
    meta = modjson.read_existing(tmp_path)
    assert modjson.folder_salt(meta) == SALT
    with pytest.raises(ValueError, match="different salt"):
        modjson.write_sources(tmp_path, meta, "other123")
    with pytest.raises(ValueError, match="Unrecognized"):
        modjson.write_sources(tmp_path, {"unknown": "data"}, SALT)
    meta.update(requirements={"cvars": {"s": "1"}}, animation_events=["meshes/a.md6"])
    (tmp_path / "mod.json").write_text(json.dumps(meta))
    directory = tmp_path / "gameplay"
    directory.mkdir()
    req = directory / "requirements.json"
    req.write_text('{"cvars":{"t":"2"}}')
    assert modjson.read_sources(tmp_path)["requirements"] == {"cvars": {"s": "1", "t": "2"}}
    req.write_text('{"cvars":{"S":"2"}}')
    with pytest.raises(ValueError, match="Duplicate requirements"):
        modjson.read_sources(tmp_path)
    req.write_text("{}")
    (directory / "carriers.json").write_text('{"animation_events":[]}')
    with pytest.raises(ValueError, match="Duplicate carrier"):
        modjson.read_sources(tmp_path)
    assert not audit_mod(tmp_path).ok


@pytest.mark.parametrize("author", [
    {"animation_events": [None]},
    {"hands_subwebs": [""]},
    {"attachment_tags": ["some\0path"]},
    {"requirements": {"commands": {"start": ["example 1"]}}},
    {"requirements": {"commands": {"activate": ["example 1;example 2"]}}},
    {"requirements": {"cvars": {"g_lod": 0.25}}},
    {"requirements": {"unknown": {}}},
    {"player_skins": {}},
    {"player_huds": [None]},
])
def test_reject_invalid_author_inputs(tmp_path, author):
    with pytest.raises(ValueError):
        modjson.write_sources(tmp_path, author, SALT)


def test_player_source_rejects_duplicates_and_bad_paths(tmp_path):
    row = {"id": "ring", "name": "Aim", "size": 16, "script": "scripts/crosshairs/ring.lua"}
    with pytest.raises(ValueError, match="Invalid crosshair ID"):
        modjson.write_sources(tmp_path, {"crosshairs": [dict(row, id="../x")]}, SALT)
    modjson.write_sources(tmp_path, {"crosshairs": [row]}, SALT)
    path = tmp_path / "player/crosshairs/ring.decl"
    path.write_text('{ type crosshair, name "Aim", size 16, script "scripts/crosshairs/ring.lua" }')
    assert modjson.read_sources(tmp_path)["crosshairs"] == [row]
    path.write_text('{ type crosshair, name "Aim", name "New" }')
    with pytest.raises(ValueError, match="one value"):
        modjson.read_sources(tmp_path)
    path.write_text('{ type crosshair, name "Aim" }')
    (tmp_path / "mod.json").write_text(json.dumps({"crosshairs": [row]}))
    with pytest.raises(ValueError, match="Duplicate"):
        modjson.read_sources(tmp_path)


def test_registered_reload_is_checked_from_carrier_source(tmp_path):
    modjson.write_sources(tmp_path, {"animation_events": ["meshes/kit/hands.md6"]}, SALT)
    for path, data in {
        "decls/weapon/test.decl": '{ edit = { noAmmoCache = false; handsModelMD6 = "meshes/kit/view.md6"; '
                                  'validAmmoClips = { item[0] = { validAmmoDecl = "decls/ammo/x"; } } } }',
        "decls/ammo/x.decl": "{ edit = { } }",
        "meshes/kit/hands.md6.decl": '{}',
    }.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data)
    assert [finding["kind"] for finding in weapon_contract(tmp_path)["findings"]] == ["weapon.reload"]
    (tmp_path / "meshes/kit/hands.md6.decl").write_text('event "ae_reloadWeaponRight"')
    assert weapon_contract(tmp_path)["ok"]


def test_simulator_exercises_selectable_entry_scripts(tmp_path):
    modjson.write_sources(tmp_path, {
        "player_huds": [{"id": "panel", "name": "Panel", "script": "scripts/huds/panel.lua"}],
        "crosshairs": [{"id": "ring", "name": "Ring", "script": "scripts/crosshairs/ring.lua"}],
    }, SALT)
    for name in ("huds/panel", "crosshairs/ring", "lib/helper"):
        path = tmp_path / f"scripts/{name}.lua"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("api = 1" if "lib/" not in name else 'error("not an entry")')
    assert run_mod_sim(tmp_path).payload["mod"]["loaded"] == 2
    (tmp_path / "scripts/huds/panel.lua").write_text('api = 1\nerror("broken HUD")')
    assert not run_mod_sim(tmp_path).ok
    assert not audit_mod(tmp_path).ok
