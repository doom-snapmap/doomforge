from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis import build
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx, PREFIX, TYPE_FOLDER


def context(attrib="SPEED_MODIFICATION", missing=None):
    decl = """{ edit = {
        actions = { num = 1; item[0] = { attrib = "ATTR"; value = 0.75; } }
        trigger = { type = "TRIGGER_TYPE_ALWAYS_ON"; }
        removeAfter = 2300; removeOnDeath = true;
    } }""".replace("ATTR", attrib)
    source = SimpleNamespace(has=lambda *k: k == ("actormodifier", "mod/slow"),
                             tree=lambda *k: parse(decl))
    corpus = SimpleNamespace(has=lambda t, p, block: t == "actorModifier" and p != missing,
                             is_enum_value=lambda v: False)
    return Ctx(source, corpus, None, set())


def test_damage_references_one_timed_modifier_in_the_mod_namespace():
    ctx = context()
    parms = parse('{ actorModifier = "mod/slow"; }')
    for _ in range(2):
        build._speed_modifier(ctx, parms)
    assert len(ctx.out) == 1
    assert TYPE_FOLDER["actorModifier"] == "actormodifier"
    assert build.resolver(ctx)("mod/slow", "edit.damageParms.actorModifier") == PREFIX + "mod/slow"
    edit = ctx.out["actorModifier", "mod/slow"].root.get("edit")
    assert edit.scalar("actions", "item[0]", "type") == '"ACTION_MODIFY_VALUE"'
    assert edit.scalar("actions", "item[0]", "value") == "0.75"
    assert edit.scalar("removeAfter") == "2300" and edit.scalar("removeOnDeath") == "true"


def test_unsupported_modifier_does_not_create_a_reference():
    ctx = context("OTHER")
    build._speed_modifier(ctx, parse('{ actorModifier = "mod/slow"; }'))
    assert not ctx.out and not ctx.carried


def test_gate_cannot_silently_remove_the_timeout():
    ctx = context(missing="edit.removeAfter")
    with pytest.raises(ValueError, match="lost removeAfter"):
        build._speed_modifier(ctx, parse('{ actorModifier = "mod/slow"; }'))
    assert not ctx.out and not ctx.carried
