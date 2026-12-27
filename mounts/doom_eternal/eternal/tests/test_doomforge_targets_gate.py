"""Part six runs the shipped Lua and the selected member's graph."""
import shutil

import pytest

from mounts.doom_eternal.eternal.audit.brain import lua_exe
from mounts.doom_eternal.eternal.gate import targets_check
from mounts.doom_eternal.eternal.rules.brain.scripts import ETERNAL, lua_source
from mounts.sdk.local_paths import sdk_lua


GRAPH = """
return {
  root = "combat",
  fsms = {combat = {default = "pick", states = {
    pick = {name = "pick", params = {}, links = {1}},
    commit = {name = "commit", class = "idShared_ExecuteChildFSM",
              params = {commitActionTarget = true}, links = {2}},
  }}},
  links = {
    {fsm = "combat", from = "pick", to = "commit", class = "Shared_SocialRelationAvailable",
     transCode = "TRANSCODE_YES", params = {maxEmotion = "EMOTION_ANGER", setActionTarget = true}},
    {fsm = "combat", from = "commit", to = "pick", params = {}},
  },
}
"""


@pytest.fixture()
def mod(tmp_path):
    if not lua_exe() or not sdk_lua():
        pytest.skip("requires Lua 5.4 and the product SDK")
    lib = tmp_path / "scripts" / "lib"
    lib.mkdir(parents=True)
    for name in ETERNAL:
        shutil.copyfile(lua_source({"demon": "example"}, name), lib / name)
    (lib / "example.lua").write_text(GRAPH, encoding="utf-8")
    return tmp_path


def verdict(mod):
    return targets_check({}, mod, sdk_lua(), {"sources": [{"mode": "fsm", "output": "example.lua"}]})


def test_emitted_member_can_switch_and_credit_another_actor(mod):
    result = verdict(mod)
    assert result["behavior"]["ok"], result["text"]
    assert "PASS the emitted graph switches" in result["text"]
    assert "PASS the beam hits every actor" in result["text"]


def test_retained_candidates_require_a_real_work_time_reselection(mod):
    path = mod / "scripts" / "lib" / "example.lua"
    select = '{class="idAISnippet_Shared_SelectFromPotentialTargets", params={}}'
    graph = GRAPH.replace("setActionTarget = true", "setPotentialTargets = true")
    graph = graph.replace("commitActionTarget = true", "onEnterSnippets={" + select + "},workSnippets={" + select + "}")
    graph = graph.replace("links = {2}", "links = {}")
    path.write_text(graph, encoding="utf-8")
    assert verdict(mod)["behavior"]["ok"]
    path.write_text(graph.replace("workSnippets={" + select + "}", "workSnippets={}"), encoding="utf-8")
    assert not verdict(mod)["behavior"]["ok"]


@pytest.mark.parametrize(("filename", "before", "after", "failure"), [
    ("example.lua", 'default = "pick", states = {',
     'default = "orphan", states = {orphan = {name = "orphan", params = {}, links = {}},',
     "the emitted graph switches"),
    ("example.lua", "links = {2}", "links = {}", "the emitted graph switches"),
    ("adapter_product.lua", "e:set_enemy(t)", "e:set_enemy(e)", "the emitted graph switches"),
    ("adapter_product.lua", "victim:damage(decl, attacker, pos) end",
     "victim:damage(decl, victim, pos) end", "the beam hits every actor"),
])
def test_bad_emitted_behavior_fails_the_gate(mod, filename, before, after, failure):
    path = mod / "scripts" / "lib" / filename
    original = path.read_text(encoding="utf-8")
    assert original.count(before) == 1
    path.write_text(original.replace(before, after), encoding="utf-8")
    result = verdict(mod)
    assert not result["behavior"]["ok"]
    assert f"FAIL {failure}" in result["text"]


def test_absent_emitted_library_cannot_fall_back_to_converter_sources(mod):
    (mod / "scripts" / "lib" / "eternal_attacks.lua").unlink()
    result = verdict(mod)
    assert not result["behavior"]["ok"]
    assert "eternal_attacks" in result["text"]
