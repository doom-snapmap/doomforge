"""Surface and animation-event remaps are per actor, including inherited model declarations."""

import pytest

from mounts.doom_eternal.eternal.rules.animation import md6def, md6grammar


def test_surface_override_is_local_and_requires_a_known_token(monkeypatch):
    table = {"aiarmor": "Flesh"}, frozenset({"Flesh", "Stone"})
    monkeypatch.setattr(md6grammar, "_surftype_tables", lambda: table)
    token = "surfType AiArmor\n"
    translate = md6grammar._translate_joint_group_tokens
    assert translate(token, surface_overrides={"aiarmor": "Stone"})[0] == "surfType Stone\n"
    assert translate(token)[0] == "surfType Flesh\n"
    with pytest.raises(md6grammar.Md6DefBuildError):
        translate(token, surface_overrides={"aiarmor": "Unknown"})
    with pytest.raises(md6grammar.Md6DefBuildError):
        translate(token, surface_overrides={"Other": "Stone"})


def test_event_remaps_do_not_leak_to_another_kind_or_model():
    local = md6def.DeclNamer({})
    parent = md6def.DeclNamer({})
    local.remaps[("damage", "attack")] = "attack_variant"
    assert local("damage", "attack") == parent("damage", "attack_variant")
    assert local("projectile", "attack") == parent("projectile", "attack")
    assert local("damage", "attack") != parent("damage", "attack")

def test_parent_model_is_scoped_only_on_a_single_body_web():
    from mounts.doom_eternal.eternal.rules.animation.animweb import inherited_actor_web

    one = '{\nprops {\nmodelInfos {\n"parent" ""\n}\n}\n}\n'
    many = one.replace('"parent" ""', '"parent" ""\n"other" ""')
    assert '"child" ""' in inherited_actor_web(one, "child", {"parent"})
    assert inherited_actor_web(many, "child", {"parent"}) == many
    assert inherited_actor_web(one, "child", {"other"}) == one
