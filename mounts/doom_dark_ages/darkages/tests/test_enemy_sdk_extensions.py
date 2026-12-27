"""Offline Lua tests for Enemy SDK aim/weapon helpers and Dark Ages FSM extensions."""

import subprocess
from pathlib import Path

from mounts.sdk.core import paths
from mounts.doom_dark_ages.darkages.combat import lua_env


SCRIPT = r"""
local roots = { arg[1], arg[2], arg[3] }
local orig_require = require
function require(name)
  if package.loaded[name] ~= nil then return package.loaded[name] end
  local rel = name:gsub("%.", "/") .. ".lua"
  for _, root in ipairs(roots) do
    local path = root .. "/" .. rel
    local f = io.open(path, "rb")
    if f then
      local src = f:read("a")
      f:close()
      local mod = assert(load(src, "@" .. path, "t"))(name, path)
      package.loaded[name] = mod == nil and true or mod
      return package.loaded[name]
    end
  end
  return orig_require(name)
end

local social = require("enemy_target")
physics = { vec3 = dofile(arg[4].."/mock_values.lua").vec }

-- 1. aimed_at and aimed_duration
local demon = { pos = { x = 100, y = 0, z = 0 } }
function demon:position() return self.pos end
function demon:bounds() return nil end
local player = { pos = { x = 0, y = 0, z = 0 }, fwd = { x = 1, y = 0, z = 0 }, wep = "weapon/player/gauss_rifle" }
function player:position() return self.pos end
function player:bounds() return nil end
function player:axis() return { forward = self.fwd, left = { x = 0, y = 1, z = 0 }, up = { x = 0, y = 0, z = 1 } } end
function player:is_player() return true end
function player:alive() return true end
function player:active_weapon() return self.wep end
function player:weapon_prop(key)
  assert(key == "offensive_capabilities")
  return self.tags
end

local A = {
  position = function(e) return e:position() end,
  forward = function(e) return e:axis().forward end,
  alive = function() return true end,
}

local ok, deg = social.aimed_at(A, demon, player, 15)
assert(ok and deg < 0.01, "direct aim must match")

assert(social.aimed_duration(A, demon, player, 10.0, 15) == 0)
assert(math.abs(social.aimed_duration(A, demon, player, 10.6, 15) - 0.6) < 1e-6)

player.fwd = { x = 0, y = 1, z = 0 } -- looking 90 deg away
local ok2, deg2 = social.aimed_at(A, demon, player, 15)
assert(not ok2 and deg2 > 89, "90 deg off-axis must fail")
assert(social.aimed_duration(A, demon, player, 11.0, 15) == 0, "looking away resets duration")

-- 2. weapon_tags and has_offensive_capabilities
player.tags = "RANGE_LONG DPS_HIGH"
assert(social.has_offensive_capabilities(player, "RANGE_LONG DPS_HIGH", "RANGE_SHORT MELEE"))
assert(not social.has_offensive_capabilities(player, "RANGE_SHORT", ""))
player.wep = "weapon/player/double_barrel"
player.tags = "RANGE_SHORT DPS_HIGH HIGH_SPREAD"
assert(social.has_offensive_capabilities(player, "RANGE_SHORT DPS_HIGH HIGH_SPREAD", "RANGE_LONG"))
assert(not social.has_offensive_capabilities(player, "RANGE_LONG", ""))
player.wep = nil
assert(not social.has_offensive_capabilities(player, "RANGE_LONG", ""), "unknown weapon fails non-empty require")
assert(social.has_offensive_capabilities(player, "", "MELEE"), "empty require passes")

-- 3. Dark Ages combat + flight binding exercises ConditionalSnippets, AimedAt, HasPlayerAimedAtMeForLongEnough, TargetOffensiveCapabilities, FlightMoveYawAngleEnable
render = {}
on = dofile(arg[4].."/mock_hooks.lua")({defs={}})
local data = {
  web = "animweb/test", flags = {}, blend = 0, shots = {}, events = {}, remaps = {}, links = {},
  tokens = {}, components = { flight_offsets = { flightParms = 2, fastFlightParms = 3 } },
  hit_window = 0, twitch_response = {}, projectile_data = {}, pain_cycles = {}, effect_cues = {},
  wound_hides = {}, wound_hit_groups = {}, parry = {}, reflected_hit_on_enter = {}, parry_windows = {},
}
local graph = { root = "r", fsms = { r = { default = "s", states = { s = { links = {} } } } }, links = {}, vocabulary = {} }
local attacks = { edit = { subGraphs = {} } }
local combat = require("darkages_combat").bind("ai/test", data, {
  graph = graph, attacks = attacks, flight = require("darkages_flight"), adapter = A,
})
local C, N = combat.classes.conditions, combat.classes.actions.snippets
assert(C.idAICondition_Shared_AimedAt)
assert(C.Shared_HasPlayerAimedAtMeForLongEnough)
assert(C.idAICondition_Shared_TargetOffensiveCapabilities)
assert(N.idAISnippet_Shared_ConditionalSnippets)
assert(N.idAISnippet_Shared_DebugLog)
assert(N.idAISnippet_Shared_FlightMoveYawAngleEnable)

local now_t = 20.0
local mem = {}
local m = {
  mem = mem,
  now = function() return now_t end,
  check_conditions = function(_, _, conds) return conds[1].ok == true end,
  check_condition = function(_, _, c) return c.ok == true end,
  run_snippets = function(_, _, snips) mem.ran = (mem.ran or 0) + #snips end,
}
player.fwd = { x = 1, y = 0, z = 0 }
player.wep = "weapon/player/gauss_rifle"
player.tags = "RANGE_LONG DPS_HIGH"
A.enemy = function() return player end
local ctx = { e = demon, A = A, m = m }
assert(C.idAICondition_Shared_AimedAt(ctx, { coneAngle = 15 }) == true)
assert(C.Shared_HasPlayerAimedAtMeForLongEnough(ctx, { duration = 0.5 }) == false)
now_t = 20.6
assert(C.Shared_HasPlayerAimedAtMeForLongEnough(ctx, { duration = 0.5 }) == "TRANSCODE_YES")
assert(C.idAICondition_Shared_TargetOffensiveCapabilities(ctx, { require = "RANGE_LONG", exclude = "MELEE" }) == true)

N.idAISnippet_Shared_ConditionalSnippets(ctx, { conditions = { { ok = true } }, snippets = { {}, {} } })
assert(mem.ran == 2)
N.idAISnippet_Shared_ConditionalSnippets(ctx, { conditions = { { ok = false } }, snippets = { {} } })
assert(mem.ran == 2)

N.idAISnippet_Shared_FlightMoveYawAngleEnable(ctx, { enable = false })
assert(mem.flightMoveYawAngle == false)
N.idAISnippet_Shared_FlightMoveYawAngleEnable(ctx, { enable = true })
assert(mem.flightMoveYawAngle == true)

print("ENEMY_SDK_EXTENSIONS_OK")
"""


def test_enemy_sdk_aim_weapon_and_darkages_fsm_extensions(tmp_path):
    host = paths.lua_host()
    env = lua_env()
    sdk_dir = env.get("SNAPMAP_SDK_LUA")
    assert host.is_file() and sdk_dir, "Lua host and SNAPMAP_SDK_LUA are required"
    script = tmp_path / "check.lua"
    script.write_text(SCRIPT, encoding="utf-8")
    root = Path(__file__).resolve().parents[2]
    res = subprocess.run(
        [str(host), str(script), str(root / "darkages/lua"), str(root / "eternal/lua"), str(sdk_dir), str(root / "sim")],
        capture_output=True, text=True, timeout=15,
    )
    assert res.returncode == 0, res.stderr or res.stdout
    assert "ENEMY_SDK_EXTENSIONS_OK" in res.stdout
