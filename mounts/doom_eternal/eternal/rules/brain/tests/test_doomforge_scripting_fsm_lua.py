"""The Eternal FSM -> Lua converter (doomforge.eternal.rules.brain.fsm_lua) and its Lua evaluator harness.

The synthetic decl tests need nothing but this repository. The Tyrant tests use the decls lane TY4
extracted into the snapmap-plus-1-0 campaign (gitignored ``work/TY4/out``) and skip when absent;
the Lua harness runs when a Lua 5.4 interpreter is found (``DOOMFORGE_LUA`` or lane TYG's build).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from mounts.doom_eternal.eternal.rules.brain import fsm_lua, pack as brain_pack
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.core import paths as P
from mounts.sdk.local_paths import lua_env, sdk_lua

REPO = Path(__file__).resolve().parents[6]
CAMPAIGN = REPO / ".re-discipline" / "active" / "snapmap-plus-1-0" / "work"
# The emitter's own cache of Eternal decls (doomforge.eternal.rules.brain.scripts.ensure_decls fills it
# from the Eternal install); the Tyrant tests skip while it is empty.
TY4_OUT = P.cache("tyrant") / "eternal_decls"
BRAIN = brain_pack.load_brain(P.REPO / "doomforge" / "demons" / "tyrant" / "brain.json")   # the Tyrant's
TY4B_DECLS = TY4_OUT
TYRANT = TY4_OUT / "aifsmmanager" / "states" / "aitypes" / "tyrantcombat.decl"
BARON = TY4_OUT / "aifsmmanager" / "states" / "aitypes" / "baroncombat.decl"
LUA_DIR = REPO / "doomforge" / "eternal" / "lua"



def _run_lua(args, **kwargs):
    if args[1] != "-e":
        args = [args[0], str(LUA_DIR / "tests" / "sdk_host.lua"), *args[1:]]
    return subprocess.run(args, env=lua_env(), **kwargs)


def _lua():
    # doomforge/tools/luahost/build.ps1 builds the host from the Lua the product ships
    cand = [os.environ.get("DOOMFORGE_LUA"), str(P.lua_host()),
            shutil.which("lua5.4"), shutil.which("lua54"), shutil.which("lua")]
    for c in cand:
        if c and Path(c).is_file():
            return c
    return None


def test_web_via_entry_counts_later_edges_and_subwebs():
    lua, _ = brain_pack.web_flags_lua("""
        subWeb "combat" {
          node "idle" {
            edge {
              toState "idle"
            }
            edge {
              toState "short"
              blendParms {
              }
            }
          }
          node "short" {
            edge {
              toState "idle"
            }
          }
        }
        subWeb "shield" {
          node "short" {
            edge {
              toState "idle"
              toSubWeb "combat"
            }
          }
        }
    """, "web")
    assert '["web/combat/idle"] = "web/combat/idle"' in lua
    assert '["web/shield/short"] = "web/combat/idle"' in lua
    assert '["web/shield/short"] = true' in lua
    assert '["web/combat/short"] = true' not in lua
    assert '["web/combat/idle"] = true' not in lua


@pytest.mark.parametrize("script", ["test_charge.lua", "test_cloak.lua", "test_chain.lua",
                                     "test_phase.lua", "test_curse.lua"])
def test_combat_modules(script):
    lua = _lua()
    if not lua:
        pytest.skip("no Lua 5.4 interpreter")
    result = _run_lua([lua, "tests/" + script], cwd=LUA_DIR, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


def test_shield_counter_and_summoned_actor_lifetime():
    lua = _lua()
    if not lua:
        pytest.skip("no Lua 5.4 interpreter")
    result = _run_lua([lua, "tests/test_guard.lua"], cwd=LUA_DIR, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


def test_inherited_muzzle_and_attachment_frames(tmp_path):
    from mounts.doom_eternal.eternal.rules.brain import pack

    folder = tmp_path / "md6def" / "md6def"
    folder.mkdir(parents=True)
    child = folder / "child.md6.decl"
    child.write_text('init { inherit "md6def/base.md6" } tag "muzzle" { parent "barrel" }')
    with pytest.raises(FileNotFoundError):
        pack.tag_sources([tmp_path], child)
    (folder / "base.md6.decl").write_text('tag "shield" { parent "hand" } tag "muzzle" { parent "old" }')
    text = "\n".join(pack.tag_sources([tmp_path], child))
    lua, count = pack.tag_parents_lua(text)
    assert count == 2 and '"barrel"' in lua and '"hand"' in lua and '"old"' not in lua


def test_default_shield_charge_pain_and_muzzle_windows():
    lua = _lua()
    if not lua or not sdk_lua():
        pytest.skip("the Lua host and Snapmap+ SDK are required")
    result = _run_lua([lua, "tests/test_shield_combat.lua"], cwd=LUA_DIR, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


def test_hangout_cooldown_uses_the_inherited_source_seconds(tmp_path):
    lua, sdk = _lua(), sdk_lua()
    if not lua or not sdk:
        pytest.skip("the Lua host and Snapmap+ SDK are required")
    folder = tmp_path / "aipositioningparms"
    folder.mkdir()
    (folder / "base.decl").write_text('{\nedit = {\n hangoutCooldownInSeconds = 23.75;\n}\n}\n')
    child = folder / "child.decl"
    child.write_text('{\ninherit = "base";\nedit = {\n data = {\n  minVisibility = 0.7;\n }\n}\n}\n')
    source = brain_pack.resolved_text([tmp_path], child, "aipositioningparms/child.decl")
    module, _ = fsm_lua.convert_raw(source, decl_name="aipositioningparms/child")
    (tmp_path / "hangout.lua").write_text(module, encoding="utf-8")
    result = _run_lua([lua, "tests/test_hangout_cooldown.lua", str(tmp_path), sdk],
                            cwd=LUA_DIR, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


SYNTH = """{
\tedit = {
\t\tlayers = {
\t\t\tnum = 1;
\t\t\titem[0] = "x";
\t\t}
\t\tsubGraphs = {
\t\t\tnum = 1;
\t\t\titem[0] = {
\t\t\t\tclassName = "idAIFSMGraphFSM";
\t\t\t\tobject = {
\t\t\t\t\tname = "f";
\t\t\t\t\tnodes = {
\t\t\t\t\t\tnum = 3;
\t\t\t\t\t\titem[0] = {
\t\t\t\t\t\t\tclassName = "idAIFSMGraphState";
\t\t\t\t\t\t\tobject = {
\t\t\t\t\t\t\t\tname = "a";
\t\t\t\t\t\t\t\tstateType = {
\t\t\t\t\t\t\t\t\tclassName = "idAIState";
\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\tisDefault = true;
\t\t\t\t\t\t\t\tfutureField = 7;
\t\t\t\t\t\t\t}
\t\t\t\t\t\t}
\t\t\t\t\t\titem[1] = {
\t\t\t\t\t\t\tclassName = "idAIFSMGraphState";
\t\t\t\t\t\t\tobject = {
\t\t\t\t\t\t\t\tname = "b";
\t\t\t\t\t\t\t\tstateType = {
\t\t\t\t\t\t\t\t\tclassName = "idShared_ExecuteChildFSM";
\t\t\t\t\t\t\t\t\tobject = {
\t\t\t\t\t\t\t\t\t\trequiredConditions = {
\t\t\t\t\t\t\t\t\t\t\tnum = 1;
\t\t\t\t\t\t\t\t\t\t\titem[0] = {
\t\t\t\t\t\t\t\t\t\t\t\tclassName = "idAICondition_Shared_EnemyInRangeAndAngle";
\t\t\t\t\t\t\t\t\t\t\t\tobject = {
\t\t\t\t\t\t\t\t\t\t\t\t\trange = {
\t\t\t\t\t\t\t\t\t\t\t\t\t\tmaxRange = 50;
\t\t\t\t\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t\t\t\t\t\tmaxAngle = {
\t\t\t\t\t\t\t\t\t\t\t\t\t\tvalue = 60;
\t\t\t\t\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t\t\tonEnterSnippets = {
\t\t\t\t\t\t\t\t\t\t\tnum = 1;
\t\t\t\t\t\t\t\t\t\t\titem[0] = {
\t\t\t\t\t\t\t\t\t\t\t\tclassName = "idAISnippet_Shared_SetFireMode";
\t\t\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t\t\tpainList = {
\t\t\t\t\t\t\t\t\t\t\tnum = 1;
\t\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t\tdebugFlags = "DEBUGFLAG_DISABLED_STATE";
\t\t\t\t\t\t\t}
\t\t\t\t\t\t}
\t\t\t\t\t\titem[2] = {
\t\t\t\t\t\t\tclassName = "idAIFSMGraphState";
\t\t\t\t\t\t\tobject = {
\t\t\t\t\t\t\t\tname = "c";
\t\t\t\t\t\t\t\tstateType = {
\t\t\t\t\t\t\t\t\tclassName = "idAIStateDone";
\t\t\t\t\t\t\t\t}
\t\t\t\t\t\t\t}
\t\t\t\t\t\t}
\t\t\t\t\t}
\t\t\t\t}
\t\t\t}
\t\t}
\t\tlinks = {
\t\t\tnum = 2;
\t\t\titem[0] = {
\t\t\t\tclassName = "idAIFSMGraphTransition";
\t\t\t\tobject = {
\t\t\t\t\tname = "a_To_c";
\t\t\t\t\tstartNode = "a";
\t\t\t\t\tendNode = "c";
\t\t\t\t\ttransitionType = {
\t\t\t\t\t\tclassName = "Shared_DefaultUse";
\t\t\t\t\t}
\t\t\t\t\torderIndex = 1;
\t\t\t\t}
\t\t\t}
\t\t\titem[1] = {
\t\t\t\tclassName = "idAIFSMGraphTransition";
\t\t\t\tobject = {
\t\t\t\t\tname = "a_To_b";
\t\t\t\t\tstartNode = "a";
\t\t\t\t\tendNode = "b";
\t\t\t\t\ttransitionType = {
\t\t\t\t\t\tclassName = "Shared_TargetVisible";
\t\t\t\t\t}
\t\t\t\t\ttransCode = "TRANSCODE_NO";
\t\t\t\t\torderIndex = 0;
\t\t\t\t\tdebugFlags = "DEBUGFLAG_DISABLED_TRANSITION";
\t\t\t\t}
\t\t\t}
\t\t}
\t}
}
"""


def test_synthetic_decl_is_emitted_faithfully():
    lua, rep = fsm_lua.convert(SYNTH, decl_name="synthetic")
    assert (rep["fsms"], rep["states"], rep["links"]) == (1, 3, 2)
    # links listed per state in orderIndex order (item[1] has orderIndex 0)
    assert "links = { 2, 1 }, -- M.links positions in orderIndex order" in lua
    # metres -> units with the original value beside it
    assert "maxRange = 2624.6719 --[[ Eternal 50 m ]]" in lua      # 50 m at 1 / 0.01905 units a metre
    # angles stay
    assert "maxAngle = { value = 60 }" in lua
    # disabled flags decoded, raw flags kept
    assert 'debugFlags = "DEBUGFLAG_DISABLED_STATE"' in lua and "disabled = true" in lua
    assert rep["disabled_states"] == ["b"] and rep["disabled_links"] == ["a_To_b"]
    # unknown keys kept, bare class items become dispatchable entries; an index below num with no
    # item is a default element ({} at its position), as Eternal's decl reader constructs it
    assert "extra = { futureField = 7 }" in lua
    assert '{ class = "idAISnippet_Shared_SetFireMode", params = {} }' in lua
    assert "painList = { {} }" in lua and rep["warnings"]
    assert rep["vocabulary"]["snippets"] == ["idAISnippet_Shared_SetFireMode"]
    assert rep["vocabulary"]["conditions"] == ["idAICondition_Shared_EnemyInRangeAndAngle"]


def test_runtime_omits_the_global_editor_layer_catalogue():
    text = SYNTH.replace('item[0] = "x"', 'item[0] = "another_actor"').replace(
        "subGraphs = {", "layersConfigs = {\n\t\t\tnum = 0;\n\t\t}\n\t\tsubGraphs = {", 1)
    full, _ = fsm_lua.convert(text)
    runtime, _ = fsm_lua.convert(text, runtime=True)
    assert 'M.layers = ' in full and 'M.layersConfigs = ' in full
    assert 'M.layers = ' not in runtime and 'M.layersConfigs = ' not in runtime
    assert 'another_actor' not in runtime


def test_synthetic_module_runs_in_the_evaluator(tmp_path):
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    lua, _ = fsm_lua.convert(SYNTH, decl_name="synthetic")
    g = tmp_path / "g.lua"
    g.write_text(lua, encoding="utf-8")
    script = tmp_path / "t.lua"
    script.write_text(
        'package.path = [[%s/?.lua;]] .. package.path\n'
        'local fsm = require("fsm")\n'
        'local G = dofile([[%s]])\n'
        'local t = 0\n'
        'local C = { Shared_DefaultUse = function() return true end,\n'
        '            Shared_TargetVisible = function() return "TRANSCODE_NO" end,\n'
        '            idAICondition_Shared_EnemyInRangeAndAngle = function() return true end }\n'
        'local S = { idAIState = {}, idAIStateDone = {}, idShared_ExecuteChildFSM = {} }\n'
        'local m = fsm.new(G, C, { states = S, snippets = { idAISnippet_Shared_SetFireMode = function() end } },\n'
        '                  { now = function() return t end })\n'
        'm:step({})\n'
        '-- a_To_b is first by orderIndex but switched off (and b is off): a_To_c wins\n'
        'assert(m:in_state("c"), table.concat(m:active(), ","))\n'
        'print("ok")\n' % (LUA_DIR.as_posix(), g.as_posix()), encoding="utf-8")
    r = _run_lua([lua_exe, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.skipif(not TYRANT.is_file(), reason="TY4 Eternal decls not extracted")
def test_tyrant_counts_and_generic_baron():
    lua, rep = fsm_lua.convert(TYRANT.read_bytes().decode("utf-8", "surrogateescape"), decl_name="tyrantcombat")
    assert (rep["fsms"], rep["states"], rep["links"]) == (13, 119, 185)
    assert sum(len(v) for k, v in rep["vocabulary"].items() if k != "fsm_types") == 60
    assert len(rep["disabled_links"]) == 17 and len(rep["disabled_states"]) == 5
    if BARON.is_file():
        _, b = fsm_lua.convert(BARON.read_bytes().decode("utf-8", "surrogateescape"), decl_name="baroncombat")
        assert (b["fsms"], b["states"], b["links"]) == (6, 68, 145)


def test_default_items_keep_their_index():
    text = "{\n\ta = {\n\t\tnum = 3;\n\t\titem[0] = {\n\t\t\tx = 1;\n\t\t}\n\t\titem[2] = {\n\t\t\tx = 3;\n\t\t}\n\t}\n}\n"
    lua, rep = fsm_lua.convert_raw(text, decl_name="t")
    assert lua.index("{ x = 1 }") < lua.index("{},") < lua.index("{ x = 3 }"), lua
    assert rep["warnings"]


def test_evaluator_semantics_from_eternal(tmp_path):
    """Link matching (no transCode accepts any non-zero code, invertTranscode), minReEnterSeconds
    waits twice its value, the token ladder and its cooldown (DOOMEternalx64vk build 25216728)."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    script = tmp_path / "s.lua"
    body = """
local fsm = require("fsm")
assert(fsm.match_code({}, "TRANSCODE_NO"))
assert(not fsm.match_code({}, false) and not fsm.match_code({}, nil))
assert(fsm.match_code({ transCode = "TRANSCODE_YES" }, true))
assert(not fsm.match_code({ transCode = "TRANSCODE_YES" }, "TRANSCODE_NO"))
assert(fsm.match_code({ transCode = "TRANSCODE_YES", params = { invertTranscode = true } }, "TRANSCODE_NO_LESS_THAN"))
assert(not fsm.match_code({ transCode = "TRANSCODE_YES", params = { invertTranscode = true } }, "TRANSCODE_YES"))
local t = 50
local G = { root = "f", links = {}, fsms = { f = { name = "f", default = "a", states = {
  a = { name = "a", class = "S", params = { minReEnterSeconds = { value = 1 } }, links = {} } } } } }
local m = fsm.new(G, {}, { states = { S = {} }, snippets = {} }, { now = function() return t end,
  allow_missing = true, tokens = { AITOKEN_X = { { difficulty = 0, max = 1, cooldown = 2 } } } })
m.last_exit.a = 50
local inst = { def = G.fsms.f }
t = 51.5; assert(not m:can_enter({}, inst, G.fsms.f.states.a))
t = 52.0; assert(m:can_enter({}, inst, G.fsms.f.states.a))
assert(fsm.token_available_for(m, "AITOKEN_X"))
assert(fsm.token_available_for(m, "AITOKEN_NO_DATA"))
table.insert(fsm.tokens.records, { holder = nil, token = "AITOKEN_X", use = 52 })
assert(not fsm.token_available_for(m, "AITOKEN_X"))
t = 54.01; fsm.purge_tokens(m); assert(fsm.token_available_for(m, "AITOKEN_X"))
print("ok")
"""
    script.write_text("package.path = [[%s/?.lua;]] .. package.path\n" % LUA_DIR.as_posix() + body,
                      encoding="utf-8")
    r = _run_lua([lua_exe, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "ok" in r.stdout, r.stdout + r.stderr


@pytest.mark.skipif(not TYRANT.is_file() or not (TY4B_DECLS / "aiglobalsettings" / "default.decl").is_file(),
                    reason="TY4 / TY4b Eternal decls not extracted")
def test_tyrant_brain_offline_harness(tmp_path):
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    brain_pack.generate([TY4_OUT], tmp_path, BRAIN)
    r = _run_lua([lua_exe, "tests/test_tyrant.lua", str(tmp_path), str(TY4_OUT)], cwd=LUA_DIR,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout


@pytest.mark.skipif(not TYRANT.is_file() or not (TY4B_DECLS / "aiglobalsettings" / "default.decl").is_file(),
                    reason="TY4 / TY4b Eternal decls not extracted")
def test_the_brain_blends_a_forced_node_over_the_default_blend_of_eternals_web():
    """The Tyrant brain's blend_frames is its Eternal animWeb's defaultBlendDuration."""
    import json
    import re
    from mounts.doom_eternal.eternal.read.decls import EternalDecls
    recipe = json.loads((REPO / "doomforge" / "demons" / "tyrant" / "emit.json").read_text(encoding="utf-8"))
    inv = P.resolve(recipe["inventory"], "tyrant")
    if not inv.exists():
        pytest.skip("the Eternal inventory is not on this machine")
    web = EternalDecls(inv).text("animweb", "animweb/characters/monsters/tyrant")
    frames = int(re.search(r"defaultBlendDuration\s+(\d+)", web).group(1))
    brain = (REPO / "doomforge" / "demons" / "tyrant" / "lua" / "tyrant_brain.lua").read_text(encoding="utf-8")
    assert int(re.search(r"blend_frames\s*=\s*(\d+)", brain).group(1)) == frames == 5


@pytest.mark.skipif(not TYRANT.is_file() or not (TY4B_DECLS / "aiglobalsettings" / "default.decl").is_file(),
                    reason="TY4 / TY4b Eternal decls not extracted")
def test_one_demons_sync_kill_never_changes_another_demons_brain(tmp_path):
    """R-SK1: two Tyrants on one brain; the first glory-killed through the sync path (stagger, off-limits player, the
    kill's bodies bound by eternal_sync, ae_kill, the hidden target removed at +9 s); the second keeps entering states
    and starting attacks as without the kill. The live symptom (the bench's never-cleared stagger) is seen."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    brain_pack.generate([TY4_OUT], tmp_path, BRAIN)
    r = _run_lua([lua_exe, "tests/test_sync_kill_isolation.lua", str(tmp_path)], cwd=LUA_DIR,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout


@pytest.mark.skipif(not TYRANT.is_file() or not (P.cache("arachnotron") / "eternal_decls").is_dir(),
                    reason="the Tyrant's and the Arachnotron's Eternal decls not extracted")
def test_two_demons_in_one_lua_state_each_read_their_own_brain_data(tmp_path):
    """R-SK1: a pack's demons share one Lua state, so every module of one demon's data carries the demon's name. The
    Tyrant and the Arachnotron built side by side read their own minThrowDot, approximateNavSpeed, positioning decls and
    behaviour keys (the pack's Arachnotron read the Tyrant's from ai_behavior / ai_positioning / ai_editable)."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    packs = []
    for demon in ("tyrant", "arachnotron"):
        out = tmp_path / demon
        brain = brain_pack.load_brain(P.REPO / "doomforge" / "demons" / demon / "brain.json")
        brain_pack.generate([P.cache(demon) / "eternal_decls"], out, brain)
        assert not any(n.name in ("ai_behavior.lua", "ai_editable.lua", "ai_positioning.lua") for n in out.iterdir())
        packs += [str(out), f"{demon}_brain"]
    r = _run_lua([lua_exe, "tests/test_pack_brain_modules.lua", *packs], cwd=LUA_DIR, capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout


@pytest.fixture(scope="module")
def graph_sources(tmp_path_factory):
    from mounts.doom_eternal.eternal.rules.brain.scripts import ensure_decls
    from mounts.sdk.local_paths import resolve_local_path

    if TYRANT.is_file():
        return TY4_OUT
    try:
        install = Path(resolve_local_path("ETERNAL_INSTALL"))
    except RuntimeError:
        pytest.skip("no extracted brain or Eternal install")
    if not install.is_dir():
        pytest.skip("no extracted brain or Eternal install")
    folder = tmp_path_factory.mktemp("graph")
    ensure_decls(folder, BRAIN, install)
    return folder


def test_adapter_product_rules(tmp_path, graph_sources):
    # TL3 live: md6 tags with their offsets, the left-hand cannon's re-pull, the cannon's damage zone
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    brain_pack.generate([graph_sources], tmp_path, BRAIN)
    r = _run_lua([lua_exe, "tests/test_adapter_product.lua", str(tmp_path)], cwd=LUA_DIR,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout


def test_the_fsm_update_defers_probes_keeps_their_chain_and_updates_a_child_once(tmp_path):
    """R-MV3: Eternal's link loop goes on after a deferral and takes nothing (FUN_140a41510), a CanUse probe
    defers and keeps the chain it found for the child's start (0x140a37190, 0x140a3e620), and an FSM updates
    once per update (FUN_140a3f740's next update time)."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    r = _run_lua([lua_exe, "tests/test_fsm_update.lua"], cwd=LUA_DIR, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout


def test_social_attack_filters_and_target_handoff():
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    run = _run_lua([lua_exe, "tests/test_social_attack.lua"], cwd=LUA_DIR,
                   capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr


def test_firing_intent_collisions_counts_the_ais_whose_cone_holds_the_asker(tmp_path):
    """R-MV3: Eternal's FiringIntentCollisions (0x140a014d0): the cone from each other AI's enemy through it, no
    distance limit, the type mask read as 32 bits (aiMonsterType_t from the brain pack's data)."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    lua, n = brain_pack.monster_types_lua()
    assert n == 68 and "AI_MONSTER_TYRANT = 17179869184," in lua and "AI_MONSTER_HELLKNIGHT = 65536," in lua
    types = tmp_path / "ai_monster_types.lua"
    types.write_text(lua, encoding="utf-8")
    r = _run_lua([lua_exe, "tests/test_firing_intent.lua", str(types)], cwd=LUA_DIR, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout


def test_scripts_folder_rules_are_the_builders_and_it_has_no_size_limit():
    """The product's builder sets no count or size limit on a mod's scripts (b88b9337), so neither does Doomforge:
    a folder of many large scripts is accepted; only an entry file without api = 1 is refused."""
    from mounts.doom_eternal.eternal.rules.brain import scripts as ts

    ok = [{"path": "tyrant.lua", "bytes": 10, "first_line": "api = 1"}]
    ts.check_entry_files(ok)
    with pytest.raises(ts.ScriptsError):
        ts.check_entry_files([{"path": "x.lua", "bytes": 10, "first_line": "local x"}])
    many = ok + [{"path": "lib/f%d.lua" % i, "bytes": 300 * 1024, "first_line": ""} for i in range(200)]
    ts.check_entry_files(many)
    assert not hasattr(ts, "TOTAL_MAX") and not hasattr(ts, "FILES_MAX")


@pytest.mark.skipif(not TYRANT.is_file() or not (TY4B_DECLS / "aiglobalsettings" / "default.decl").is_file(),
                    reason="TY4 / TY4b Eternal decls not extracted")
def test_tyrant_scripts_folder_fits_and_names_only_its_own_libs(tmp_path):
    from mounts.doom_eternal.eternal.rules.brain import scripts as ts

    report = ts.assemble(tmp_path / "scripts", brain=BRAIN)
    assert report["files"] == 1 + len(ts.brain_library(BRAIN)) + len(BRAIN["generated"])
    libs = {p.stem for p in (tmp_path / "scripts" / "lib").glob("*.lua")}
    # the script SDK's libraries come with Snapmap+ and are required by name, not carried
    sdk = sdk_lua()
    if sdk:
        libs |= {p.stem for p in sdk.glob("*.lua")}
        assert not {"enemy", "enemy_snapmap", "enemy_locomotion"} & {p.stem for p in (tmp_path / "scripts" / "lib").glob("*.lua")}
    import re
    for p in (tmp_path / "scripts").rglob("*.lua"):
        for name in re.findall(r'require\("([^"]+)"\)', p.read_text(encoding="utf-8")):
            assert name in libs, f"{p.name} requires {name}, which neither the folder nor Snapmap+ carries"
    lua_exe = _lua()
    if lua_exe:
        for p in (tmp_path / "scripts").rglob("*.lua"):
            r = _run_lua([lua_exe, "-e", "assert(loadfile([[%s]], 't'))" % p], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr


def test_tag_parents_lua_maps_md6_tags_to_their_parent_joint_and_offset():
    # TL3 live: the product's e:tag resolves joints only, so the brain reads a tag's parent joint
    # and places the tag's own offset (2016 units, the joint's frame) when the product gives the axes.
    from mounts.doom_eternal.eternal.rules.brain.pack import tag_parents_lua
    md6 = ('props {\n prop "_info" {\n  tag "seeker_source" {\n   trans ( -0 -0 -2.0864 )\n'
           '   rot ( 0 0 0 1 )\n   parent "arm_lower_rt"\n  }\n  tag "focus_aim" {\n'
           '   trans ( 0 0 1 )\n   parent "origin"\n  }\n }\n}\n')
    lua, n = tag_parents_lua(md6)
    assert n == 2
    assert ('["seeker_source"] = { parent = "arm_lower_rt", trans = { 0, 0, %s }, rot = { 0, 0, 0, 1 } },' % format(round(-2.0864 * UNITS_PER_METRE, 4), 'g')
            in lua)
    assert ('["focus_aim"] = { parent = "origin", trans = { 0, 0, %s }, rot = { 0, 0, 0, 1 } },'
            % format(round(1 * UNITS_PER_METRE, 4), 'g')) in lua
    assert lua.splitlines()[2] == "return {"


def test_fk_effectors_lua_maps_an_override_focus_effector_to_its_md6_tag():
    # TL4 live: the brain's overrideFocusTag "focus_aim_idle" names an Eternal fkGraph effector,
    # not an md6 tag; the product aims only at tags and stopped the mod's scripts on it.
    from mounts.doom_eternal.eternal.rules.brain.pack import fk_effectors_lua
    fk = ('effectors = {\n item[0] = {\n  name = "focus_aim_idle";\n  tagName = "rocket";\n'
          '  chainParentJoint = "gunmain_part02_lf";\n }\n item[1] = {\n  name = "focus_aim";\n'
          '  tagName = "muzzlereference";\n }\n}\n')
    lua, n = fk_effectors_lua(fk)
    assert n == 2
    assert '["focus_aim_idle"] = "rocket",' in lua
    assert '["focus_aim"] = "muzzlereference",' in lua
    assert lua.splitlines()[2] == "return {"




def test_brain_keeps_the_spawn_node_it_uses_from_another_web():
    text = """{
    edit = {
        aiEditable = {
            spawnSettings = {
                entranceAnimPath = "animweb/other/spawn/entry";
            }
        }
    }
}"""
    lua, _ = brain_pack.convert_keys(text, ["edit.aiEditable.spawnSettings.entranceAnimPath"], decl_name="entitydef/x")
    assert 'entranceAnimPath = "spawn/entry"' in lua
    assert "animweb/other" not in lua


def test_keys_mode_picks_the_listed_keys_of_a_large_decl():
    text = ('{\n\tinherit = "ai/base";\n\teditorVars {\n\t\tplaceable = false;\n\t}\n\tedit = {\n\t\tactorConstants = {\n'
            '\t\t\tfootstepEffectTable = "impacteffect/footsteps/ai_x";\n'
            '\t\t\trearFootstepEffectTable = "impacteffect/footsteps/ai_x_rear";\n\t\t\tother = 3;\n\t\t}\n\t}\n}\n')
    lua, rep = brain_pack.convert_keys(text, ["edit.actorConstants.footstepEffectTable",
                                               "edit.actorConstants.rearFootstepEffectTable",
                                               "edit.actorConstants.footstepEffectTable_Sprint"], decl_name="entitydef/x")
    assert rep == {"keys": 2, "asked": 3}
    assert 'footstepEffectTable = "impacteffect/footsteps/ai_x",' in lua
    assert 'rearFootstepEffectTable = "impacteffect/footsteps/ai_x_rear",' in lua
    assert "other" not in lua and "_Sprint" not in lua            # an unset key is absent, an unlisted one is not carried


def test_keys_mode_carries_a_block_whole_with_its_list_order():
    rows = ['{', 'edit = {', 'weaponUseBehaviors = {', 'recoilAnimAlias = "a/shoot";', '}', 'animation = {',
            'aliasRemappings = {', 'num = 2;',
            'item[0] = {', 'sourceAlias = "a/shoot";', 'webNodes = {', 'num = 1;', 'item[0] = "animweb/x/walk";', '}',
            'replacementAlias = "a/shoot_walk";', '}',
            'item[1] = {', 'sourceAlias = "a/shoot";', 'webNodes = {', 'num = 2;', 'item[0] = "animweb/x/loop";',
            'item[1] = "animweb/x/out";', '}', '}',
            '}', 'useMoods = false;', '}', '}', '}', '']
    text = "\n".join(rows)
    lua, rep = brain_pack.convert_keys(text, ["edit.weaponUseBehaviors.recoilAnimAlias", "edit.animation.aliasRemappings"],
                                       decl_name="aibehavior/x")
    assert rep == {"keys": 2, "asked": 2}
    assert 'recoilAnimAlias = "a/shoot",' in lua
    assert 'replacementAlias = "a/shoot_walk"' in lua and '"animweb/x/loop"' in lua and '"animweb/x/out"' in lua
    assert lua.index("a/shoot_walk") < lua.index("animweb/x/loop")     # the rows keep Eternal's order: the first match decides
    assert "useMoods" not in lua


def test_machine_notes_say_which_link_was_taken_and_why_the_others_were_refused(tmp_path):
    """The notes a listener reads (the inspector's brain section): one T per link taken with its class and code,
    one S per evaluation with the reason of every link refused before it, N for an FSM's default state."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    lua, _ = fsm_lua.convert(SYNTH, decl_name="synthetic")
    g = tmp_path / "g.lua"
    g.write_text(lua, encoding="utf-8")
    script = tmp_path / "t.lua"
    script.write_text(
        'package.path = [[%s/?.lua;]] .. package.path\n'
        'local fsm = require("fsm")\n'
        'local G = dofile([[%s]])\n'
        'local t = 0\n'
        'local C = { Shared_DefaultUse = function() return true end,\n'
        '            Shared_TargetVisible = function(ctx) ctx.m:why("behind a wall") return "TRANSCODE_NO" end,\n'
        '            idAICondition_Shared_EnemyInRangeAndAngle = function() return true end }\n'
        'local S = { idAIState = {}, idAIStateDone = {}, idShared_ExecuteChildFSM = {} }\n'
        'local m = fsm.new(G, C, { states = S, snippets = { idAISnippet_Shared_SetFireMode = function() end } },\n'
        '                  { now = function() return t end })\n'
        'local lines = {}\n'
        'm.notes = function(line) lines[#lines + 1] = line end\n'
        'm.note_name = "demon_1"\n'
        'm:step({})\n'
        'for _, l in ipairs(lines) do print(l) end\n' % (LUA_DIR.as_posix(), g.as_posix()), encoding="utf-8")
    r = _run_lua([lua_exe, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    rows = [l.split("\t") for l in r.stdout.splitlines() if l]
    kinds = [x[0] for x in rows]
    assert "N" in kinds and "T" in kinds and "S" in kinds
    assert all(x[1] == "demon_1" for x in rows)
    taken = [x for x in rows if x[0] == "T"]
    assert any(x[6] == "c" and x[8] == "Shared_DefaultUse" for x in taken), taken
    s = [x for x in rows if x[0] == "S" and x[6] == "c"]
    assert s and "b=disabled" in s[0][7], s


def test_the_root_fsm_is_the_one_no_state_runs_as_a_child():
    """fsm_lua.root_fsm: the FSM no state names as its childFSMName; of several, the decl's own name."""
    text = 'childFSMName = "attack";\nchildFSMName = "move";\n'
    assert fsm_lua.root_fsm(["attack", "move", "democombat"], text, "aifsmmanager/states/aitypes/democombat") == \
        "democombat"
    assert fsm_lua.root_fsm(["demo_combat", "dodge", "attack"], 'childFSMName = "attack";',
                            "aifsmmanager/states/aitypes/democombat") == "demo_combat"
    assert fsm_lua.root_fsm(["a", "b"], "", "x/y") == "a"


SECOND = P.cache("arachnotron") / "eternal_decls"
SECOND_BRAIN = P.REPO / "doomforge" / "demons" / "arachnotron" / "brain.json"


@pytest.mark.skipif(not (SECOND / "aifsmmanager" / "states" / "aitypes" / "arachnotroncombat.decl").is_file(),
                    reason="the second demon's Eternal decls are not in its cache (the brain assembly fills it)")
def test_second_demon_brain_offline_harness(tmp_path):
    """The second demon's converted combat graph on the behaviour library and the simulated adapter
    (eternal/lua/tests/test_arachnotron_fsm.lua): it engages from its own root FSM, fires, hangs out (with
    Snapmap+'s perch mode) and leaves its hangout by Eternal's links."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    if not (SECOND / "attackgraph" / "ai" / "arachnotron.decl").is_file():
        pytest.skip("the Arachnotron's Eternal decls are not extracted in this Doomforge home")
    brain_pack.generate([SECOND], tmp_path, brain_pack.load_brain(SECOND_BRAIN))
    r = _run_lua([lua_exe, "tests/test_arachnotron_fsm.lua", str(tmp_path / "arachnotroncombat.lua")],
                       cwd=LUA_DIR, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout


@pytest.mark.skipif(not (SECOND / "aifsmmanager" / "states" / "aitypes" / "arachnotroncombat.decl").is_file(),
                    reason="the second demon's Eternal decls are not in its cache (the brain assembly fills it)")
def test_the_library_answers_as_eternal_does(tmp_path):
    """R-AR5's acceptance cases and one per R-AR6 fix (doomforge/demons/arachnotron/brain_facts.lua): each compares the
    library's answer, on the Arachnotron's converted decls, with DOOM Eternal's own (read in 25216728)."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    from mounts.doom_eternal.eternal.rules.brain import scripts as ts
    ts.assemble(tmp_path / "scripts", brain=brain_pack.load_brain(SECOND_BRAIN))    # the folder the mod carries
    facts = P.REPO / "doomforge" / "demons" / "arachnotron" / "brain_facts.lua"
    r = _run_lua([lua_exe, str(facts), str(LUA_DIR), str(tmp_path / "scripts" / "lib")], cwd=LUA_DIR, capture_output=True,
                       text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 diverge" in r.stdout


def test_the_pack_carries_every_positioning_decl_a_graph_names():
    """R-AR6: positioningParmsDecl and commonParms.positioningParms by path, a dataName beside the AI's own parms."""
    text = ('positioningParmsDecl = "x/aggressive";\npositioningParms = "x/evade";\ndataName = "default_failsafe";\n'
            'dataName_hangout = "hangout";\n')
    assert brain_pack.positioning_names(text, "x/default") == ["x/aggressive", "x/default", "x/default_failsafe", "x/evade"]
    assert brain_pack.library_keys("aibehavior/behaviors/x/default.decl") == ("edit.minThrowDot",
                                                                            "edit.movement.approximateNavSpeed")
    assert brain_pack.library_keys("attackgraph/ai/x.decl") == ()


def test_the_brain_reads_its_pain_lockouts_from_each_demons_damage_state_graph(tmp_path):
    """A demon's pain lockouts are its Eternal damage-state graph's TimeSincePain gates: the brain reads them from the
    graph the mod carries (enemy_brain B.pain_gates), and no demon's spec writes a lockout of its own. Read from the
    graphs: the Tyrant's falter blocks pushback 8 s and its pushback blocks falter 7 s; the Arachnotron's, 6 s and 5 s.
    The demons' cases run where their decls are extracted."""
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    mods = []
    for demon, decls in (("tyrant", TY4_OUT), ("arachnotron", SECOND)):
        brain = brain_pack.load_brain(P.REPO / "doomforge" / "demons" / demon / "brain.json")
        assert f"{demon}_damagestates.lua" in brain["generated"]          # the graph goes into the mod
        spec = (P.REPO / "doomforge" / "demons" / demon / "lua" / f"{demon}_brain.lua").read_text(encoding="utf-8")
        assert f'damagestates = "{demon}_damagestates"' in spec and "pain_exclusion" not in spec
        if (decls / "aidamagestategraph").is_dir():
            brain_pack.generate([decls], tmp_path / demon, brain)
            mods.append(str(tmp_path / demon / f"{demon}_damagestates.lua"))
    r = _run_lua([lua_exe, "tests/test_pain_gates.lua", *mods], cwd=LUA_DIR, capture_output=True, text=True,
                       timeout=60)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout
    lines = set(r.stdout.splitlines())
    if any("tyrant" in m for m in mods):
        assert {"gates tyrant_damagestates.lua PAIN_FALTER PAIN_PUSHBACK 8",
                "gates tyrant_damagestates.lua PAIN_PUSHBACK PAIN_FALTER 7"} <= lines
    if any("arachnotron" in m for m in mods):
        assert {"gates arachnotron_damagestates.lua PAIN_FALTER PAIN_PUSHBACK 6",
                "gates arachnotron_damagestates.lua PAIN_PUSHBACK PAIN_FALTER 5"} <= lines


def test_the_brain_throws_under_eternals_gravity_the_one_number_doomforge_reads():
    """R-AR3: DOOM Eternal's g_gravity is "20.3073" m/(s*s) (25216728, read), the number the gore pieces already use
    (doomforge.eternal.rules.gore.destructibles.ETERNAL_GRAVITY_MPS2); the behaviour library solves a throw under it
    and gives it to the projectile. One number: the library's default is held equal to Doomforge's."""
    import re
    from mounts.doom_eternal.eternal.rules.gore.destructibles import ETERNAL_GRAVITY_MPS2
    text = (LUA_DIR / "eternal_classes.lua").read_text(encoding="utf-8")
    m = re.search(r"^\s*gravity = ([0-9.]+) \* UPM,", text, re.M)
    assert m is not None and float(m.group(1)) == ETERNAL_GRAVITY_MPS2

def test_a_port_fights_whom_2016_chooses_and_its_hits_name_their_attacker(tmp_path, graph_sources):
    # R-TG1: the target is DOOM 2016's (its relations, its pick), the graph's re-pick points switch, a hit names its
    # attacker (eternal/lua/tests/test_targets.lua, on the sim and the Tyrant's converted graph)
    lua_exe = _lua()
    if not lua_exe:
        pytest.skip("no Lua 5.4 interpreter")
    if not sdk_lua():
        pytest.skip("no Snapmap+ script SDK (SNAPMAP_SDK_LUA)")
    brain_pack.generate([graph_sources], tmp_path, BRAIN)
    r = _run_lua([lua_exe, "tests/test_targets.lua", str(tmp_path)], cwd=LUA_DIR, capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr
    assert " 0 failed" in r.stdout
