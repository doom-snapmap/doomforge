"""Weapon pack composition at the same engine paths and author layout used by a single emit."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from mounts.sdk.core import package, paths
from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.sdk.doom2016.weapon.hands import hands_subweb_path
from mounts.doom_eternal.eternal.emit import __main__ as cli
from mounts.doom_eternal.eternal.emit.base import Carried, EmitError
from mounts.doom_eternal.eternal.emit.pack import Pack
from mounts.doom_eternal.eternal.emit.stages.weapon import WeaponStage


def make_pack(tmp_path, monkeypatch):
    weapons = [SimpleNamespace(name=name, id=name) for name in ("first", "second")]
    spec = package.ModSpec(tmp_path / "arsenal.mod.json", "arsenal", "Arsenal", weapons)
    monkeypatch.setattr(package, "load_mod", lambda name: spec)
    pack = Pack(spec.id, tmp_path / "pack", doom_root=tmp_path)
    pack.members = []
    pack.salt, pack.existing = "abcdefgh", None
    return pack


def make_member(pack, tmp_path, name):
    folder = tmp_path / name
    (folder / "lib").mkdir(parents=True)
    (folder / "main.lua").write_text(
        f'api = 1\nowns("weapon/player/{name}")\ndecl("weapon", "weapon/player/{name}")\nrequire("{name}_lib")\n'
    )
    (folder / "lib" / f"{name}_lib.lua").write_text(f'local item = "{name}"\non.tick(item, function() end)\n')
    member = SimpleNamespace(
        owner=name, kind="weapon", pack=pack, files=pack.layer(), report={}, salt=pack.salt, names=NameMap(pack.salt),
        recipe={"scripts": {"folder": str(folder), "libraries": ["doomforge/eternal/lua/weapon_hud.lua"]}, "weapon": {},
                "editor": {"entity_properties": {name: {"switch": {"type": "bool", "default": True}}}}},
        strings={"en": {name: name.title(), "common": "Both"}},
        _hands_subwebs=lambda: [hands_subweb_path(name, salt=pack.salt)],
        _attachment_tags=lambda: [], _clip_events=lambda: [],
    )
    member._put = lambda carried: member.files.__setitem__(carried.path.lower(), carried)
    pack.members.append(member)
    return member


def test_pack_dispatches_member_scripts_and_emits_scoped_panels_and_all_subwebs(tmp_path, monkeypatch):
    pack = make_pack(tmp_path, monkeypatch)
    for name in ("first", "second"):
        member = make_member(pack, tmp_path, name)
        WeaponStage._weapon_scripts(member)
        member._put(Carried(member._hands_subwebs()[0], b"{\n}\n", "decl", "weapon"))
        pack._take(member)
    pack._write()

    scripts = pack.out / "scripts"
    assert sorted(p.name for p in scripts.glob("*.lua")) == ["first.lua", "second.lua"]
    assert not (scripts / "main.lua").exists()
    for name in ("first", "second"):
        assert (scripts / f"{name}.lua").read_text() == (tmp_path / name / "main.lua").read_text()
        assert (scripts / f"lib/{name}_lib.lua").read_text() == (tmp_path / name / "lib" / f"{name}_lib.lua").read_text()
    assert (scripts / "lib/weapon_hud.lua").read_text() == (paths.REPO / "doomforge/eternal/lua/weapon_hud.lua").read_text()
    panels = json.loads((pack.out / "editor/panels.json").read_text())["entity_properties"]
    assert panels == {m.owner: m.recipe["editor"]["entity_properties"][m.owner] for m in pack.members}
    assert json.loads((pack.out / "editor/strings/en.json").read_text()) == {
        "first": "First", "second": "Second", "common": "Both",
    }
    desc = json.loads((pack.out / "mod.json").read_text())
    assert "hands_subwebs" not in desc
    carriers = json.loads((pack.out / "gameplay/carriers.json").read_text())
    assert carriers["hands_subwebs"] == ["decls/hands_subweb/first.decl", "decls/hands_subweb/second.decl"]
    assert desc["snapmap-plus"]["salt"] == pack.salt


def test_changing_weapon_releases_only_its_own_reticle_request(tmp_path):
    host = paths.lua_host()
    if not host.is_file():
        pytest.skip("Lua test host is not built")
    harness = tmp_path / "reticles.lua"
    harness.write_text("""
local hud = dofile(arg[1])
local hidden = false
ui = { hide_widget = function(name, value)
    assert(name == "reticle" and type(value) == "boolean")
    hidden = value
end }
hud.hide_reticle("a", true)
hud.hide_reticle("b", true)
hud.hide_reticle("a", false)
assert(hidden, "the outgoing weapon restored the incoming one's reticle")
hud.hide_reticle("b", false)
assert(not hidden, "holstering the last weapon left the stock reticle hidden")
hud.hide_reticle("b", true)
hud.hide_reticle("b", false)
hud.hide_reticle("a", true)
assert(hidden, "switching in reverse hook order did not hide the reticle")
hud.hide_reticle("a", false)
assert(not hidden)
""")
    subprocess.run([host, harness, paths.REPO / "doomforge/eternal/lua/weapon_hud.lua"], check=True)


@pytest.mark.parametrize("panel", [False, True])
def test_conflicting_pack_metadata_names_its_source(tmp_path, monkeypatch, panel):
    pack = make_pack(tmp_path, monkeypatch)
    first, second = [make_member(pack, tmp_path, name) for name in ("first", "second")]
    pack._take(first)
    if panel:
        second.recipe["editor"]["entity_properties"]["first"] = {"switch": {"type": "bool", "default": False}}
        location = "editor.entity_properties.first.switch.default"
    else:
        second.strings["en"]["common"] = "Different"
        location = "strings.en.common"
    with pytest.raises(EmitError, match=f"second.*{location}"):
        pack._take(second)


def test_prebuilt_binary_collisions_are_discovered_at_merge(tmp_path, monkeypatch):
    pack = make_pack(tmp_path, monkeypatch)
    first, second = [make_member(pack, tmp_path, name) for name in ("first", "second")]
    for member in pack.members:
        member._put(Carried("same", b"abc", "anim", "converted"))
        member._put(Carried("clash", member.owner.encode(), "mesh", "converted"))
    pack._take(first)
    pack._take(second)
    assert pack.shared == {"anim": 1} and pack.files["clash"].body == b"first"
    assert [(d["path"], d["kept"], d["other"]) for d in pack.differing] == [("clash", "first", "second")]


def test_family_hint_collisions_remain_distinct_to_the_product(tmp_path, monkeypatch):
    pack = make_pack(tmp_path, monkeypatch)
    first, second = [make_member(pack, tmp_path, name) for name in ("first", "second")]
    hint = "65536"
    assert pack.weapon_family(first.owner, hint) == hint
    other = pack.weapon_family(second.owner, hint)
    assert other != hint
    assert pack.weapon_family(second.owner, hint) == other


def test_bank_slot_collision_names_both_members_before_discarding_events(tmp_path, monkeypatch):
    pack = make_pack(tmp_path, monkeypatch)
    for name in ("first", "second"):
        member = make_member(pack, tmp_path, name)
        member.recipe.update(sound={}, slots={"bank": "bank" if name == "first" else "Bank"})
        member.inventory = {"audio": {"sfx_pck": {"sha256": "same"}}}
        member.pack_sound_events = {"play_" + name}
    with pytest.raises(EmitError, match="sound bank 'bank' is named by both first and second"):
        pack._sound_banks()


def test_weapon_pack_reaches_pack_cli(tmp_path, monkeypatch):
    pack = make_pack(tmp_path, monkeypatch)
    monkeypatch.setattr(package, "WEAPONS", tmp_path)
    pack.spec.path.write_text("{}")
    calls = []

    def emit(name, out, **opts):
        calls.append((name, out))
        return {"pack": name, "packages": ["first", "second"], "files": 1, "bytes": 17, "salt": pack.salt,
                "salt_reused": True, "stored_once": {"files": 0, "bytes": 0}, "differs": [],
                "degraded": [], "failures": []}

    monkeypatch.setattr(cli, "emit_pack", emit)
    args = cli.parse_args(["arsenal"])
    args.out = pack.out
    assert cli.main(args=args) == 0
    assert calls == [("arsenal", pack.out)]


def test_eternal_weapon_packages_emit_owned_entry_scripts_without_top_level_hooks(tmp_path, monkeypatch):
    weapons = [SimpleNamespace(name=name, id=name) for name in ("combat-shotgun", "plasma-rifle")]
    spec = package.ModSpec(tmp_path / "eternal-weapons.mod.json", "eternal-weapons", "Eternal Weapons", weapons)
    monkeypatch.setattr(package, "load_mod", lambda name: spec)
    pack = Pack(spec.id, tmp_path / "pack", doom_root=tmp_path)
    pack.members = []
    pack.salt, pack.existing = "abcdefgh", None
    for name in ("combat-shotgun", "plasma-rifle"):
        recipe = json.loads((paths.REPO / "doomforge/weapons" / name / "emit.json").read_text(encoding="utf-8"))
        member = SimpleNamespace(
            owner=name, kind="weapon", pack=pack, files=pack.layer(), report={}, salt=pack.salt,
            names=NameMap(pack.salt), recipe=recipe, strings={"en": recipe.get("strings", {})},
            _hands_subwebs=lambda: [], _attachment_tags=lambda: [], _clip_events=lambda: [],
        )
        member._put = lambda carried, m=member: m.files.__setitem__(carried.path.lower(), carried)
        pack.members.append(member)
        WeaponStage._weapon_scripts(member)
        pack._take(member)
    pack._write()

    scripts = pack.out / "scripts"
    assert sorted(p.name for p in scripts.glob("*.lua")) == ["combat-shotgun.lua", "plasma-rifle.lua"]
    for name in ("combat-shotgun", "plasma-rifle"):
        entry = (scripts / f"{name}.lua").read_text(encoding="utf-8")
        assert 'owns("weapon/player/' in entry
        assert 'decl("weapon", "weapon/player/' in entry
        assert "on." not in entry
    assert (scripts / "lib/combat_shotgun.lua").is_file()
    assert (scripts / "lib/plasma_rifle.lua").is_file()
    assert (scripts / "lib/weapon_hud.lua").is_file()
