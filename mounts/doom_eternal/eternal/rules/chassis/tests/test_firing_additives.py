from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis.aibuild import _firing_additives


def test_additive_reuses_the_looping_alias_in_a_separate_weapon_setting():
    edit = parse("""{
        additiveAnimInfos = { num = 1; item[0] = {
            key = "motor"; anim = "weapon/spin"; loopForever = true; wrapMode = "WRAP_REPEAT";
        } }
    }""")
    base = parse('{ recoilAnimAlias = "idle"; }')
    ctx = SimpleNamespace(recipe={"firing_additives": ["motor"]},
                          names=SimpleNamespace(host_behavior="host", behavior="source"), row=lambda *_: None)
    (name, data), = _firing_additives(ctx, edit, base)
    assert name == "recoil:weapon/spin"
    assert data.scalar("recoilAnimAlias") == '"weapon/spin"'
    assert base.scalar("recoilAnimAlias") == '"idle"'
    ctx.recipe["firing_additives"] = ["wrong"]
    with pytest.raises(ValueError, match="missing or ambiguous"):
        _firing_additives(ctx, edit, base)
