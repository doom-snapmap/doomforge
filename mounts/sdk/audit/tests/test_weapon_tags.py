import json

from mounts.sdk.audit.fx import audit_fx


def test_weapon_fx_arrays_require_info_tags_on_the_model_for_that_view(tmp_path):
    def put(name, body):
        dst = tmp_path / name
        dst.parent.mkdir(exist_ok=True, parents=True)
        dst.write_text(body, encoding="ascii")
    put("mod.json", json.dumps({"name": "Tag test", "snapmap-plus": {"format": 2, "salt": "1234abcd"}}))
    put("decls/weapon/test.decl", '''{ edit = {
        weaponFX = "effects/first"; thirdPersonWeaponFX = "effects/third";
        handsModelMD6 = "meshes/first.md6"; thirdPersonMD6 = "meshes/third.md6";
    } }''')
    def model(group, name):
        return '{\n props {\n prop "' + group + '" {\n tag "' + name + '" {\n parent "bone"\n }\n }\n }\n}'
    def action(tag):
        return '{ edit = { editEvents = { num = 1; item[0] = { tagNames = { num = 1; item[0] = "' + tag + '"; } } } } }'
    put("effects/first.decl", action("sight"))
    put("effects/third.decl", action("barrel"))
    put("meshes/first.md6.decl", model("some_other_prop", "sight"))
    put("meshes/third.md6.decl", model("_info", "sight"))
    failed = audit_fx(tmp_path)["findings"]
    assert {row["tag"] for row in failed if row["kind"] == "weapon_fx.missing_owner_tag"} == {"sight", "barrel"}
    put("meshes/first.md6.decl", model("_info", "sight"))
    put("meshes/third.md6.decl", model("_info", "barrel"))
    assert not audit_fx(tmp_path)["findings"]


def test_custom_firing_tag_does_not_satisfy_native_attack_muzzle(tmp_path):
    from mounts.sdk.audit.fx import _weapon_tags

    def put(name, body):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(body, encoding="ascii")

    put("mod.json", json.dumps({"name": "Muzzle test", "snapmap-plus": {"format": 2, "salt": "1234abcd"}}))
    put("decls/weapon/test.decl", '{ edit = { weaponFX = "effects/shot"; handsModelMD6 = "meshes/gun.md6"; } }')
    put("effects/shot.decl", '{ edit = { editEvents = { num = 1; item[0] = { '
        'tagNames = { num = 1; item[0] = "source_flash"; } '
        'startCondition = { num = 1; item[0] = "FX_WEAPON_START_FIRE"; } } } } }')
    model = '{\nprops {\nprop "_info" {\ntag "source_flash" {\nparent "barrel"\n}\n%s\n}\n}\n}'
    put("meshes/gun.md6.decl", model % '')
    assert [row["kind"] for row in _weapon_tags(tmp_path)] == ["weapon_fx.missing_native_muzzle"]
    put("meshes/gun.md6.decl", model % 'tag "muzzle" {\nparent "barrel"\n}')
    assert not _weapon_tags(tmp_path)
