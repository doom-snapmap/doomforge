"""Mutation tests for the gates. The pack runs exercise the positive case."""

import json

from mounts.sdk.audit.enemy import audit_enemies
from mounts.sdk.core.decl.decltext import parse, write
from mounts.sdk.doom2016.snapmap.enemy_contract import BLACKBOARD, order_wounds
from mounts.sdk.sim import ai_entity_defs, run_mod_sim


def _put(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_ai_inheritance_and_individual_brain_registration(tmp_path):
    _put(tmp_path, "entities/ai/a.decl", '{ class = "idAI2"; }')
    _put(tmp_path, "entities/child.decl", '{ inherit = "entities/ai/a"; }')
    _put(tmp_path, "entities/ai/fx.decl", '{ inherit = "func/fx"; }')
    _put(tmp_path, "entities/ai/corpse.decl", '{ class = "idGoreEntity"; }')
    _put(tmp_path, "entities/parts/arm.decl", '{ inherit = "ai/shared/attachments/arm"; }')
    assert ai_entity_defs(tmp_path) == ["ai/a", "child"]
    main = _put(tmp_path, "scripts/actor.lua", 'require("enemy").bind("ai/a", {})')
    assert "child" in run_mod_sim(tmp_path).payload["mod"]["error"]
    main.write_text('on.enemy("ai/a")')
    assert "enemy.bind" in run_mod_sim(tmp_path).payload["mod"]["error"]
    src = 'local c=require("enemy").class({})\nc:bind("ai/a"):bind("child")\n'
    for extra in ('if net.is_client() then on.enemy("child") end',
                  'if net.is_client() then on.think("child",function() end) end',
                  'if net.is_client() then error("server module") end'):
        main.write_text(src + extra)
        report = run_mod_sim(tmp_path)
        assert not report.ok and not report.payload["client"]["ok"]
    main.write_text(src)
    report = run_mod_sim(tmp_path)
    assert report.ok, report.payload
    assert report.payload["client"]["server_brains"] == 0
    assert all(len(row["matrix"]) >= 56 for row in report.payload["mod"]["results"])


def test_inherited_archetypes_in_both_realms(tmp_path):
    script = ['local enemy = require("enemy")']
    for kind in ("ground", "stationary", "flight", "boss"):
        _put(tmp_path, f"entities/ai/{kind}.decl", '{ class = "idAI2"; }')
        script.append(f'enemy.{kind}_class():extend({{standoff=42}}):bind("ai/{kind}")')
    _put(tmp_path, "scripts/actor.lua", "\n".join(script))
    report = run_mod_sim(tmp_path)
    assert report.ok, report.payload
    assert report.payload["client"]["server_brains"] == 0
    rows = report.payload["mod"]["results"]
    assert len(rows) == 4
    assert {item for row in rows for item in row["matrix"]} >= {
        "defend flight", "defend anchor", "defend root motion", "fixed lost target"}


def test_wound_order_and_flat_strings(tmp_path):
    _put(tmp_path, "editor/strings.json", json.dumps({"en": {"name": "Test"}}))
    _put(tmp_path, "editor/strings/en.json", "{}")
    operators = ("OTHER", BLACKBOARD, "SYNC_OPERATOR_GORED", BLACKBOARD, "SYNC_OPERATOR_NOT_GORED")
    rows = "".join(f'item[{i}] = {{ operatorType = "{op}"; }}' for i, op in enumerate(operators))
    data = "{ edit = { aiRequirements = { requirements = { num = 5; " + rows + "} } } }"
    sync = _put(tmp_path, "decls/syncinteractions/test.decl", data)
    assert {f["kind"] for f in audit_enemies(tmp_path)["findings"]} == {"sync.predicate_order", "editor.strings"}
    tree = parse(data)
    assert order_wounds(tree) and not order_wounds(tree)
    fixed = write(tree)
    assert fixed.index("OTHER") < fixed.index("NOT_GORED") < fixed.index(BLACKBOARD)
    sync.write_text(fixed)
    (tmp_path / "editor/strings/en.json").unlink()
    _put(tmp_path, "editor/strings.json", json.dumps({"name": "Test"}))
    assert audit_enemies(tmp_path)["ok"]


def test_native_inherited_effect_is_a_delta_only_without_actor_scripts(tmp_path):
    _put(tmp_path, "entities/unit.decl", '{ inherit = "ai/native"; edit = { fxDecl = "effects/body"; } }')
    _put(tmp_path, "effects/body.decl", '{ inherit = "fx/creatures/native"; edit = {} }')
    result = audit_enemies(tmp_path)
    assert result["ok"] and result["native_overlays"] == ["unit"]
    _put(tmp_path, "scripts/brain.lua", "api = 1")
    assert not audit_enemies(tmp_path)["ok"]


def test_fast_and_delayed_burn_are_required_on_the_body(tmp_path):
    _put(tmp_path, "entities/unit.decl", '{ class = "idAI2"; edit = { fxDecl = "effects/body"; } }')
    ramp = ('type = "FX_RENDERPARM"; fadeInTime = 0.95; '
            'renderParmParms = { declRenderParm = "deathfadeopacity"; } ')
    fast = '{ num = 2; item[0] = "FX_START_DEATH_2"; item[1] = "FX_START_DEATH_BFG"; }'
    data = ('{ edit = { editEvents = { num = 2; item[0] = { ' + ramp + 'startCondition = ' + fast +
            '} item[1] = { ' + ramp + 'delay = { x = 3.1; y = 3.1; } '
            'startCondition = { num = 1; item[0] = "FX_START_DEATH_1"; } stopCondition = ' + fast + '} } } }')
    _put(tmp_path, "effects/other.decl", data)
    assert not audit_enemies(tmp_path)["ok"]
    fx = _put(tmp_path, "effects/body.decl", data)
    assert audit_enemies(tmp_path)["ok"]
    for token in ("FX_START_DEATH_1", "FX_START_DEATH_2", "FX_START_DEATH_BFG", "deathfadeopacity",
                  "stopCondition", "3.1"):
        fx.write_text(data.replace(token, "0"))
        assert not audit_enemies(tmp_path)["ok"]


def test_nav_trace_reports_clear_and_clipped_walks(tmp_path):
    _put(tmp_path, "entities/ai/path.decl", '{ class = "idAI2"; }')
    _put(tmp_path, "scripts/path.lua", """
local clear, blocked = false, false
require("enemy").bind("ai/path", {
  think = function(e)
    local from = physics.vec3(20, 10, 0)
    local goal = physics.vec3(120, 30, 0)
    local hit = e:nav_trace(goal, {from=from, clip=true})
    local expected = e:clear_walk_line(goal)
    assert(hit.reached == expected and hit.area == 1)
    assert(hit.fraction == (expected and 1 or .5))
    assert(hit.position.x == (expected and 120 or 70))
    assert(hit.position.y == (expected and 30 or 20))
    assert(e:nav_trace(e).reached and e:nav_trace(nil) == nil)
    if expected then clear = true else blocked = true end
  end,
  death = function() assert(clear and blocked, "both floor trace cases must run") end,
})
""")
    report = run_mod_sim(tmp_path)
    assert report.ok, report.payload
