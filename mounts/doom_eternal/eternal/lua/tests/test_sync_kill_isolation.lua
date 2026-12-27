-- test_sync_kill_isolation.lua: one demon's sync kill never changes another demon's brain (R-SK1).
--
-- Two Tyrants of one mod run on one brain (enemy_brain.lua through tyrant_brain.lua): one brain table, one class
-- library, the attack tokens (fsm.tokens), the SnapMap records (enemy_snapmap) and eternal_sync's binding shared, as
-- in the game's one Lua state per mod. The adapter is the sim's (one per world, chosen by the demon a call is about),
-- so adapter_product.lua's own per-mod tables (INTENTS, its per-entity records) are not exercised here; each is keyed
-- on its own entity and nothing of the sync path writes them (R-SK1 report section 6).
-- Each Tyrant answers from its own simulated world (tests/sim_adapter.lua); the player is one entity both see. The
-- first Tyrant is glory-killed as the live bench saw it (R-LV8, lv8vk18-bk2-kill.json): a taken stagger, the sync
-- binding the player (off-limits, the other Tyrant's sight of it lost for a moment), the kill's bodies spawned and
-- bound by eternal_sync.lua, its ae_kill death, its hidden target removed at +9 s. Twelve seconds after the kill the
-- player stands 700 units in front of the second Tyrant for 25 s, which must keep entering states and starting
-- attacks as it does in the same run without the kill.
--
-- The live run that stopped the second Tyrant (R-LV8) had the bench's `ai_alwaysStagger 1` write PAIN_STAGGER into
-- every AI's pain field, which no alert-cycle state then clears (R-SK1 report): the case "stale" puts that field on
-- the second Tyrant and checks this test sees the symptom (no state, no attack), so it can fail.
--
-- usage: lua54 tests/test_sync_kill_isolation.lua <generated pack dir>   (run from doomforge/eternal/lua)

local here = (arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or ".")
local PACK = assert(arg[1], "usage: test_sync_kill_isolation.lua <pack dir>")
package.path = here .. "/?.lua;" .. here .. "/tests/?.lua;" .. here .. "/../../demons/tyrant/lua/?.lua;"
  .. here .. "/../../doom2016/lua/?.lua;" .. PACK .. "/?.lua;" .. package.path
package.path = (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path   -- Snapmap+'s script SDK

local UPM = require("units").UNITS_PER_METRE
local Sim = require("sim_adapter")
local fsm = require("fsm")

-- the product's globals the brain reads (a release build: nothing listens to the brain's notes)
warn = function() end
physics = physics or {}
physics.noting, physics.note = function() return false end, function() end
game = { difficulty = function() return 1 end }
render = { end_effects_at_once = function() return true end }
ai = { destructible = function() return true end }
local pending = {}
after = function(s, fn) pending[#pending + 1] = { fn = fn } end

local failed, total = 0, 0
local function case(name, fn)
  total = total + 1
  local ok, err = pcall(fn)
  if not ok then failed = failed + 1 end
  print((ok and "PASS " or "FAIL ") .. name .. (ok and "" or ("\n  " .. tostring(err))))
end

-- the Tyrant's attacks: the states of its engage FSM that start the rain, the seeker wave and the rocket combo
-- (tyrantcombat: tyrant_engage_primary's p_missile_rain, p_seeker_wave, p_combo_shot)
local ATTACK_STATES = { p_missile_rain = true, p_seeker_wave = true, p_combo_shot = true }

local ENTITY = { position = function(self) return self.pos end, wound_damage_counts = function() return true end,
                 get = function(self, k) if k == "name" then return self.name end end,
                 wounds_open = function() return { "gk_front_head" } end }
-- calls of the product adapter the sim does not model: what spawn names to the engine once
local QUIET = { wound_hides = true, rear_footsteps = true, posed_legs = true, fk_reference_pose = true,
                eternal_interrupts = true, block_pain = true, pain_string = true, recoil_tick = true }

--- One run: two Tyrants 1,400 units apart; kill = "sync" glory-kills the first, "none" does not; stale = true puts
-- the bench's never-cleared stagger on the second at the kill's time. Returns what the second Tyrant did in the 25 s.
local function run(kill, stale)
  fsm.reset_tokens()
  package.loaded["tyrant_brain"] = nil
  package.loaded["enemy_brain"] = nil
  package.loaded["enemy_snapmap"] = nil
  package.loaded["adapter_product"] = nil
  local s1, s2 = Sim.new({ seed = 3 }), Sim.new({ seed = 5 })
  s2.me.pos = { x = 1400, y = 0, z = 0 }
  s2.me.yaw = 90
  s2.me.name = "tyrant_2"
  local player = s1.enemy_ent
  s2.enemy_ent = player
  for _, s in ipairs({ s1, s2 }) do setmetatable(s.me, { __index = ENTITY }) end
  s1:place(600 / UPM, 0)                    -- the bench: the player 600 units in front of the first Tyrant
  s2.has_enemy = true
  local A1, A2 = s1:adapter(), s2:adapter()
  local of = { [s1.me] = A1, [s2.me] = A2 }
  player.off_limits = false
  -- one adapter for both, as the game's: each call answers from the world of the demon it is about
  local D = {}
  local keys = {}
  for k in pairs(A1) do keys[k] = true end
  for k in pairs(QUIET) do keys[k] = true end
  for k in pairs(keys) do
    D[k] = function(a, b, ...)
      local A = of[a] or (k == "target_aim_angle" and of[b]) or A1
      local f = A[k]
      if f == nil then return QUIET[k] and true or nil end
      return f(a, b, ...)
    end
  end
  D.off_limits = function(e, t) return t ~= nil and t.off_limits == true end
  D.units_per_metre = UPM
  local brain = require("tyrant_brain").new({ adapter = D })
  brain.spawn(s1.me)
  brain.spawn(s2.me)
  local seen = { enter = 0, states = {} }
  brain.brains[s2.me].m.opts.on_transition = function(r)
    if r.kind == "enter" and seen.on then
      seen.enter = seen.enter + 1
      seen.states[r.to] = (seen.states[r.to] or 0) + 1
    end
  end
  local dt = 1 / 60
  local t = 0
  local function step(seconds, each)
    for _ = 1, math.floor(seconds / dt + 0.5) do
      t = t + dt
      for _, s in ipairs({ s1, s2 }) do s:tick(dt) end
      if each then each(t) end
      for _, e in ipairs({ s1.me, s2.me }) do brain.think(e, dt) end
      for i = #pending, 1, -1 do local p = table.remove(pending, i); p.fn() end
    end
  end
  step(4)                                   -- both fight: the first Tyrant at 600 units, the second at 1,500
  if kill == "sync" then
    local k0 = t
    s1.busy_until = s1.t + 1.0              -- the kill's stagger: a pain the alert cycle took, ended by its state
    if stale then s2.busy_until = math.huge end   -- the bench's ai_alwaysStagger on every AI, never cleared
    step(1.0)
    -- the sync binds the player: off-limits to the demons (markInstigatorOffLimits), out of the other's sight
    player.off_limits = true
    s2.visible = false
    -- the kill's bodies: the pre-cut helper bound to the first Tyrant by the mod's sync table (eternal_sync.lua)
    local reg = { spawn = {}, frame = {} }
    local sync = require("eternal_sync")
    sync.bind({ ["characters/monsters/tyrant/gore/chainsaw/tyrant_cstorsohorizontal"] = { nodes = { "gk_front_head" } } },
              { spawn = function(def, fn) reg.spawn[def] = fn end,
                frame_event = function(def, c, fn) reg.frame[def .. "|" .. c] = fn end },
              function() end, after)
    local helper = setmetatable({ broke = {} }, { __index = {
      sync_partner = function() return s1.me end,
      wounds_open = function() return { "gk_front_head" } end,
      run_event = function() return true end,
      break_constraint = function(self, name) self.broke[#self.broke + 1] = name; return true end } })
    reg.spawn["characters/monsters/tyrant/gore/chainsaw/tyrant_cstorsohorizontal"](helper)
    step(0.25)
    s2.visible = true
    reg.frame["characters/monsters/tyrant/gore/chainsaw/tyrant_cstorsohorizontal|eternal"](helper,
      { "breakConstraint", "ragdoll_CSTorsoHorizontalA_Spine_Part03_Md_to_ragdoll_CSHead_Head_Part01_Md", "( 1 1 0 )" })
    step(2.4)                               -- the kill plays; the player is released (ae_releasePlayerFromSync)
    player.off_limits = false
    step(0.75)
    s1.me.alive = false                     -- ae_kill: the first Tyrant dies
    s1.me.health = 0
    brain.death(s1.me)
    step(k0 + 9 - t)                        -- its hidden target is removed at +9 s
    brain.remove(s1.me)
    step(k0 + 12 - t)
  else
    step(12)
  end
  -- twelve seconds after: the player 700 units in front of the second Tyrant for 25 s
  s2:place(700 / UPM, 0)
  seen.on = true
  step(25)
  local attacks = 0
  for name, n in pairs(seen.states) do if ATTACK_STATES[name] then attacks = attacks + n end end
  seen.attacks = attacks
  print(("  %s%s: the second Tyrant entered %d states, %d attack states"):format(kill, stale and " (stale)" or "",
    seen.enter, attacks))
  seen.stopped = brain.brains[s2.me].m.stopped
  seen.first_kept = brain.brains[s1.me] ~= nil
  return seen
end

local function states(seen)
  local out = {}
  for k, n in pairs(seen.states) do out[#out + 1] = k .. " " .. n end
  table.sort(out)
  return table.concat(out, ", ")
end

local control
case("control: with no kill the second Tyrant enters states and starts attacks in the 25 s", function()
  control = run("none")
  assert(control.enter >= 5, "states entered " .. control.enter .. ": " .. states(control))
  assert(control.attacks >= 1, "attacks " .. control.attacks .. "; states " .. states(control))
end)

case("the first Tyrant's sync kill leaves the second Tyrant's brain running: states and attacks as without it", function()
  local k = run("sync")
  assert(not k.first_kept, "the killed Tyrant's brain was released at its removal")
  assert(not k.stopped, "the second Tyrant's machine was stopped")
  assert(k.enter >= 5, "states entered " .. k.enter .. " (control " .. control.enter .. "): " .. states(k))
  assert(k.attacks >= 1, "attacks " .. k.attacks .. " (control " .. control.attacks .. "); states " .. states(k))
end)

case("stale: the bench's never-cleared stagger on the second Tyrant is the live symptom, and this test sees it", function()
  local k = run("sync", true)
  assert(k.enter == 0 and k.attacks == 0, ("with the stale stagger: %d states, %d attacks (the live run: none)")
    :format(k.enter, k.attacks))
end)

print(("%d cases, %d passed, %d failed"):format(total, total - failed, failed))
os.exit(failed == 0 and 0 or 1)
