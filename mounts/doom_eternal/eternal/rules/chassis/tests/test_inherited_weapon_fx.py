from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis import build, names


@pytest.mark.parametrize("key", ["weaponFX", "thirdPersonWeaponFX"])
def test_child_fx_use_carried_weapon_ancestor_model(tmp_path, monkeypatch, key):
    table = tmp_path / "frames.json"
    table.write_text('{"md6def_sources": ["md6def/attachment.md6"]}')
    recipe = {"entity": {"entitydef": "host"}, "animlayer_table": str(table)}
    source = {
        ("entitydef", "actor"): '''{ edit = {
            aiEditable = { behaviors = { decl = "combat"; } }
            startingInventory = { num = 1; item[0] = { inventoryDecl = "volley"; } }
        }}''',
        ("aibehavior", "combat"): "{ edit = {} }",
        ("weapon", "volley"): '{ inherit = "burst"; edit = { ' + key + ' = "flash"; } }',
        ("weapon", "burst"): '{ inherit = "base"; edit = { equipSlot = "SLOT"; } }',
        ("weapon", "base"): '{ edit = { thirdPersonMD6 = "md6def/attachment.md6"; } }',
    }

    def tree(t, n):
        return parse(source[t, n]) if (t, n) in source else None

    owner = names.read("variant", recipe, tree, "actor")
    assert owner.weapon_md6 == "attachment.md6" and owner.weapon_slot == "SLOT"
    out = []
    ctx = SimpleNamespace(
        names=owner, plan={"weapons": ["volley"]}, recipe=recipe, add=out.append, row=lambda *_: None,
        src=SimpleNamespace(tree=tree, has=lambda *k: k in source),
    )
    monkeypatch.setattr(build, "resolver", lambda _: None)
    monkeypatch.setattr(build, "transform", lambda _ctx, t, *_: t)
    monkeypatch.setattr(build, "_inherit", lambda *_: None)
    build.build_weapons(ctx)
    assert out[0].root.scalar("edit", "thirdPersonMD6") == '"mods/{{salt}}/attachment.md6"'
    table.write_text('{"md6def_sources": ["md6def/other.md6"]}')
    assert not names.read("variant", recipe, tree, "actor").weapon_md6


def test_shared_ancestor_pain_resolves_to_the_variant_graph(tmp_path):
    from mounts.doom_eternal.eternal.rules.chassis import aibuild

    table = tmp_path / "animations.json"
    table.write_text('{"decl_stem":"child", "pain_graph":"aipaingraph/shared"}')
    sources = {
        ("entitydef", "actor"): '{ edit = { aiEditable = { behaviors = { decl = "combat"; } } } }',
        ("aibehavior", "combat"): '{ inherit = "ancestor"; edit = {} }',
        ("aibehavior", "ancestor"): '{ edit = { damageBehaviors = { painGraph = "shared"; } } }',
    }

    def tree(t, n):
        return parse(sources[t, n]) if (t, n) in sources else None

    recipe = {"entity": {"entitydef": "host"}, "animlayer_table": str(table)}
    actor = names.read("variant", recipe, tree, "actor")
    assert actor.paingraph == "child"
    edit = parse("{}")
    ctx = SimpleNamespace(names=actor, src=SimpleNamespace(tree=tree, has=lambda *k: k in sources), row=lambda *_: None)
    aibuild._bind_inherited_graphs(ctx, edit)
    assert edit.scalar("damageBehaviors", "painGraph") == '"mods/{{salt}}/child"'
    table.write_text('{"decl_stem":"child", "pain_graph":"aipaingraph/other"}')
    assert names.read("variant", recipe, tree, "actor").paingraph == "shared"


def test_voice_table_replacement_only_touches_explicit_actor_aliases():
    from mounts.doom_eternal.eternal.rules.animation.md6def import DeclNamer

    namer = DeclNamer({}, voice_aliases={"parent": "actor", "ancestor": "actor"})
    for ref in ("parent", "ancestor"):
        assert namer("aiVoiceOver", ref) == "mods/{{salt}}/actor"
        assert namer("damage", ref) == "mods/{{salt}}/" + ref
    assert namer("aiVoiceOver", "") == ""
    assert namer("aiVoiceOver", "neighbor") == "mods/{{salt}}/neighbor"
    assert DeclNamer({})("aiVoiceOver", "parent") == "mods/{{salt}}/parent"


def test_actor_voice_alias_validates_full_inventory_paths(tmp_path, monkeypatch):
    from mounts.doom_eternal.eternal.rules.animation import build as animation
    from mounts.doom_eternal.eternal.rules.animation.table import AnimlayerTableError, Table

    inventory = tmp_path / "source.json"
    row = '{"family":"decl/aivoiceover","name":"generated/decls/aivoiceover/%s.decl","body":{"object":"ref"}}'
    table = Table(decl_stem="actor", voiceover="aivoiceover/voice", inherited_voiceovers=["ancestor"])

    class AliasChecked(Exception):
        pass

    def inspect(decls, *, voice_aliases):
        assert voice_aliases == {"ancestor": "actor"}
        raise AliasChecked

    monkeypatch.setattr(animation, "DeclNamer", inspect)
    inventory.write_text('{"assets":[' + row % "voice" + ']}')
    with pytest.raises(AliasChecked):
        animation.build(inventory, tmp_path, tmp_path, table=table)
    for assets in ("", row % "voice" + "," + row % "ancestor"):
        inventory.write_text('{"assets":[' + assets + ']}')
        with pytest.raises(AnimlayerTableError, match="inherited voice remap"):
            animation.build(inventory, tmp_path, tmp_path, table=table)


def test_animation_manifest_uses_inventory_case_and_keeps_ancestor_identity():
    from mounts.doom_eternal.eternal.rules.animation.build import _in_closure

    decls = {"aivoiceover/child.decl": {}, "damage/strike.decl": {}}
    assert _in_closure(decls, "aiVoiceOver", "Child")
    assert not _in_closure(decls, "aiVoiceOver", "ancestor")
    assert _in_closure(decls, "damage", "damage/strike")
    assert _in_closure(decls, "damage", "strike")
