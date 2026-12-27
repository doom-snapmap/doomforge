import json
from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.emit.stages.brain import BrainStage
from mounts.doom_eternal.eternal.rules.gore import owner_fx


def ai(armor=""):
    return parse('{ class = "idAI2"; edit = { aiEditable = { behaviors = { decl = "leaf"; } } '
                 'actorEditable = { entityDamageComponent = { bodyArmor = { ' + armor + ' } } } } }')


def behavior(condition, blocks):
    return parse('{ edit = { woundFXMappings = { num = 1; item[0] = { mappingType = "FX_ENABLED_WHEN_WOUND_INACTIVE"; '
                 'fxCondition = "' + condition + '"; blocksStartEvent = ' + blocks + '; } } } }')


def test_filter_follows_the_selected_behavior_and_armor_list():
    cond = "FX_START_DEATH_SIGNATURE"
    inputs = {"leaf": parse('{ inherit = "root"; }'), "root": behavior(cond, "true")}
    src = SimpleNamespace(has=lambda k,n:n in inputs, tree=lambda k,n:inputs[n])
    with pytest.raises(ValueError, match=cond):
        owner_fx.supported(src, ai(), [cond])
    inputs["root"] = behavior(cond, "false")
    owner_fx.supported(src, ai(), [cond])
    inputs["root"] = behavior("FX_NONE", "true")
    owner_fx.supported(src, ai(), [cond])
    with pytest.raises(ValueError, match=cond):
        owner_fx.supported(src, ai(f'ignoreFXConditions = {{ num = 1; item[0] = "{cond}"; }}'), [cond])
    owner_fx.supported(src, parse('{ class = "idGoreEntity"; }'), [cond])
    with pytest.raises(ValueError, match="unverified receiver"):
        owner_fx.supported(src, parse('{ class = "unreadClass"; }'), [cond])
    del inputs["root"]
    with pytest.raises(ValueError, match="unavailable source"):
        owner_fx.supported(src, ai(), [cond])


def test_existing_entry_registers_only_the_two_owned_bodies(tmp_path, monkeypatch):
    folder = tmp_path / "scripts"
    folder.mkdir()
    entry = folder / "renamed.lua"
    entry.write_text('api = 1\nreturn require("original")\n')
    run = tmp_path / "run"
    run.mkdir()
    routes={"model/pod":[{"wound":"wounds/pod/shell","condition":"FX_CINEMATIC_1"}],
            "parts/helmet":[{"wound":"wounds/pod/shell","condition":"FX_CINEMATIC_1"}]}
    (run/"gore-expected.json").write_text(json.dumps({"owner_effects":routes}))
    added = []
    obj = SimpleNamespace(recipe={"scripts":{"folder":str(folder)},"demon":"renamed","entity":{"entitydef":"model/pod"}},
        run_generators=True, _run_folder=lambda:run, _demon_gore_hides=lambda:{}, _sync_bodies_lua=lambda:None,
        _destructibles_lua=lambda:None, _wound_pains_lua=lambda:None, _gore_expected=lambda:None,
        report={}, _put=added.append, salt="abcdefgh", names=SimpleNamespace(TOKEN="{{salt}}",detoken=lambda s:s),
        log=lambda line:None)
    from mounts.doom_eternal.eternal.emit.stages import brain
    monkeypatch.setattr(brain.P,"resolve",lambda p,d:folder)
    BrainStage._scripts(obj)
    assert len(added)==1 and added[0].path=="mods/abcdefgh/scripts/renamed.lua"
    assert added[0].body.decode()=='api = 1\n'+owner_fx.registration(routes,"model/pod")+'\nreturn require("original")\n'
    assert b'on.enemy(' not in added[0].body and b'net.is_client()' in added[0].body
    assert added[0].body.count(b'require("enemy").on_spawn("model/pod"') == 1
    assert b'on.spawn("parts/helmet"' in added[0].body
    assert b'on.spawn("model/pod"' not in added[0].body
    assert b'on.enemy("parts/helmet")' not in added[0].body
    (run/"gore-expected.json").write_text("{}")
    added.clear()
    BrainStage._scripts(obj)
    assert added[0].body == b'api = 1\nreturn require("original")\n'


def test_all_owner_fx_are_reserved_before_the_first_allocation(monkeypatch):
    from mounts.doom_eternal.eternal.rules.gore import build
    from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX
    source = {}
    out = {}
    owners = []
    for owner in ("first", "second"):
        fx = owner + "_fx"
        source["entitydef", owner] = parse('{ class = "idGoreEntity"; edit = { fxDecl = "' + fx + '"; } }')
        source["fx", fx] = parse('{ edit = { editEvents = { num = 1; item[0] = { name = "smoke"; '
                                 'startCondition = { num = 1; item[0] = "FX_START_DEATH_SIGNATURE"; } } } } }')
        items = ('num = 1; item[0] = { name = "existing"; startCondition = { num = 1; '
                 'item[0] = "FX_CINEMATIC_1"; } }') if owner == "second" else 'num = 0;'
        out["fx", fx] = SimpleNamespace(root=parse('{ edit = { editEvents = { ' + items + ' } } }'))
        out["goreGraph", owner] = SimpleNamespace(root=parse('{ areaWoundDecl = "' + PREFIX + 'wounds/unit/head"; }'))
        owners.append((owner, owner, owner))
    ctx = SimpleNamespace(src=SimpleNamespace(has=lambda k, n:(k, n) in source, tree=lambda k,n:source[k,n]), out=out)
    wound = parse('{ edit = { effects = { fxToStart = { num = 1; item[0] = "FX_START_DEATH_SIGNATURE"; } } } }')
    def append(ctx, picked, cond, fx, conditions, ary):
        n = int(ary.scalar("num"))
        event = picked[0][1].copy()
        event.key = f"item[{n}]"
        event.get("startCondition").get("item[0]").value = '"' + cond + '"'
        ary.children.append(event)
        ary.get("num").value = str(n + 1)
    monkeypatch.setattr(build, "_carry_events", append)
    legal = {f"FX_CINEMATIC_{i}" for i in range(1,4)}
    routes = owner_fx.carry(ctx, owners, {"head":wound}, "wounds/unit/", legal, [])
    assert [routes[k][0]["condition"] for k in ("first","second")] == ["FX_CINEMATIC_2","FX_CINEMATIC_3"]
