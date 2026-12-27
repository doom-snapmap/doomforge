-- brain_facts.lua (R-SO1): the Soldier's brain library checked against DOOM Eternal's own answers.
--
-- Each case states one Eternal fact (read in DOOMEternalx64vk.25216728 or in the Soldier's own decls, evidence named
-- in the case), sets the situation up on the shipped library and the Soldier's converted modules, and compares the
-- port's answer with Eternal's. A DIVERGE is a fault of the library.
--
--   lua54 brain_facts.lua <doomforge/eternal/lua> <the mod's scripts/lib folder>
--
-- Run by the brain checker (python -m doomforge.eternal.brain_check soldier_blaster): each line AGREE or DIVERGE.

local LIB, PACK = assert(arg[1], "usage: <eternal lua dir> <assembled lib dir>"), assert(arg[2], "usage")
package.path = PACK .. "/?.lua;" .. LIB .. "/?.lua;" .. LIB .. "/tests/?.lua;" .. (os.getenv("SNAPMAP_SDK_LUA") or ".") ..
  "/?.lua;" .. package.path

local fsm = require("fsm")
local classes_mod = require("eternal_classes")
local brain_mod = require("enemy_brain")
local Sim = require("sim_adapter")
local UPM = require("units").UNITS_PER_METRE
local G = require("plasmacombat")
local SPEC = require("soldier_brain").SPEC

local results = { agree = 0, diverge = 0 }
local function case(name, eternal, port, evidence)
  local same = eternal == port
  results[same and "agree" or "diverge"] = results[same and "agree" or "diverge"] + 1
  print(string.format("%s %s\n     Eternal: %s | port: %s\n     evidence: %s", same and "AGREE  " or "DIVERGE",
    name, tostring(eternal), tostring(port), evidence))
end

local function world()
  fsm.reset_tokens(); fsm.reset_warnings()
  local sim = Sim.new({ seed = 3 })
  sim.me.name = "soldier"
  local A = sim:adapter()
  local cls = classes_mod.build(brain_mod.class_config(SPEC, {}))
  local m = fsm.new(G, cls.conditions, cls.actions, { adapter = A, now = function() return sim.t end,
                                                       random = A.random, warn = function() end })
  return sim, A, cls, { m = m, e = sim.me, A = A, inst = {}, state = nil }
end

local function link_params(from, to)
  for _, l in ipairs(G.links) do
    if l.from == from and l.to == to then return l.params or {} end
  end
  error("no link " .. from .. " -> " .. to)
end

-- 1 Shared_ChargeMelee (FUN_140a007d0): within its range (the link's 3.429 m), aware and seen, the charge is taken;
-- past the range it is not.
do
  local sim, A, cls, c = world()
  local p = link_params("oc_move_to_position", "oc_transient_charge")
  sim:place(3.0, 0)
  local near = cls.conditions.Shared_ChargeMelee(c, p)
  sim:place(4.0, 0)
  local far = cls.conditions.Shared_ChargeMelee(c, p)
  case("ChargeMelee: the player 3 m ahead yes, 4 m no (range 3.429 m)", "true, false",
       tostring(near) .. ", " .. tostring(far), "FUN_140a007d0; plasmacombat oc_move_to_position_To_oc_transient_charge")
end

-- 2 idShared_ChargeMelee's exit sets the charge_melee timer to now + 3 s (FUN_1409f9b90, constructor FUN_1420fa9a0):
-- ChargeMelee answers no for 3 s, then yes.
do
  local sim, A, cls, c = world()
  local p = link_params("oc_move_to_position", "oc_transient_charge")
  sim:place(3.0, 0)
  cls.actions.states.idShared_ChargeMelee.exit(c, {})
  sim.t = sim.t + 2.9
  local held = cls.conditions.Shared_ChargeMelee(c, p)
  sim.t = sim.t + 0.2
  local again = cls.conditions.Shared_ChargeMelee(c, p)
  case("a finished charge holds the next for 3 s", "false, true", tostring(held) .. ", " .. tostring(again),
       "FUN_1409f9b90 (+0x130 cooldown), FUN_1420fa9a0 (3.0)")
end

-- 3 a charge that ends short of its enemy is a failed charge: ChargeMelee answers no for 2.5 s (FUN_140a007d0).
do
  local sim, A, cls, c = world()
  local p = link_params("oc_move_to_position", "oc_transient_charge")
  sim:place(3.0, 0)
  local st = cls.actions.states.idShared_ChargeMelee
  st.enter(c, {})
  sim.t = sim.t + 10
  st.finished(c, {})
  c.m.mem.__charge_ready_at = nil
  local held = cls.conditions.Shared_ChargeMelee(c, p)
  sim.t = sim.t + 2.6
  local again = cls.conditions.Shared_ChargeMelee(c, p)
  case("a charge ending short of the enemy holds the next for 2.5 s", "false, true",
       tostring(held) .. ", " .. tostring(again), "FUN_140a007d0 (the failed-charge window)")
end

-- 4 Shared_ShouldCharge (FUN_140a077e0): SnapMap gives no encounter role, so the role charge is told STOP.
do
  local sim, A, cls, c = world()
  sim:place(8, 0)
  case("ShouldCharge without an encounter role", "TRANSCODE_STOP", tostring(cls.conditions.Shared_ShouldCharge(c, {})),
       "FUN_140a077e0: ROLE_CHARGE (7) answers 0x43, any other role 0x47")
end

-- 5 Shared_TargetOffLimits (FUN_140a0cb80): no off-limits volumes in SnapMap: NO, so the slug retry never gives up
-- for off-limits.
do
  local sim, A, cls, c = world()
  sim:place(8, 0)
  case("TargetOffLimits in SnapMap", "TRANSCODE_NO", tostring(cls.conditions.Shared_TargetOffLimits(c, {})),
       "FUN_140a0cb80; plasmacombat slug_retry_To_slug_done (TRANSCODE_YES)")
end

-- 6 TargetFilter_TargetType (FUN_1407da280): with the player as its enemy the Soldier takes the primary attack, not
-- the destroy-object branch (players = false, nonActors = true).
do
  local sim, A, cls, c = world()
  sim:place(8, 0)
  local object = cls.conditions.idAICondition_Shared_TargetFilter_TargetType(c, { players = false, nonActors = true })
  local primary = cls.conditions.idAICondition_Shared_TargetFilter_TargetType(c, { monsters = "AI_MONSTER_IMP" })
  case("TargetFilter_TargetType on the player: destroy-object no, primary yes", "false, true",
       tostring(object) .. ", " .. tostring(primary), "FUN_1407da280 (+0x20 players, +0x21 nonActors)")
end

local web = require(SPEC.web).flags
for _, name in ipairs({ "slug_start", "slug_fix" }) do
  local sim, _, cls, ctx = world()
  local state = G.fsms.plasma_slug.states[name]
  local count = 0
  for i = 1, 6 do
    ctx.m.random = function(n) return n == 32768 and i + 6 or 1 end
    cls.actions.states[state.class].enter(ctx, state.params)
    local dest = SPEC.adapter.web_prefix .. "rifle_combat/plasma_aim_v" .. i
    if sim.anim and sim.anim.dest == dest and sim.anim.forced == (name == "slug_fix") and web[dest]
        and ctx.m.mem.additive_anim_index == i - 1 then
      count = count + 1
    end
  end
  case(name .. " chooses each of the Soldier's six plasma aim nodes", 6, count,
       "plasmacombat/plasma_slug randomDestinationNodes and Eternal 25216728 FUN_1409f5960")
end

do
  local sim, _, _, ctx = world()
  sim:place(8, 0)
  ctx.m.opts.root = "plasma_slug"
  for _ = 1, 120 do
    ctx.m:update(ctx.e)
    if #sim.trigger_pulls > 0 then break end
    sim:tick(1 / 60)
  end
  local entered = {}
  for _, row in ipairs(ctx.m.path) do
    if row.kind == "enter" then entered[row.to] = row.t end
  end
  local fired = entered.slug_charge and entered.slug_converge and entered.slug_fire
      and entered.slug_fire - entered.slug_converge >= 0.4 and #sim.trigger_pulls > 0
  case("the slug reaches its chosen aim, converges for 0.4 seconds and pulls the trigger", true, fired == true,
       "plasmacombat/plasma_slug; Eternal 25216728 FUN_1407d89b0 compares the animator's target and current nodes")
end

do
  local sim, A, cls, ctx = world()
  local reached = cls.conditions.idAICondition_Shared_ReachedTargetAnimState
  A.animation_state(ctx.e, "rifle_combat/plasma_aim_v2")
  ctx.state = {params = {destinationNode = "rifle_combat/idle"}}
  local pending = reached(ctx)
  sim.t = sim.anim.reach
  case("ReachedTargetAnimState follows the outstanding command across FSM states", "false, true",
       tostring(pending) .. ", " .. tostring(reached(ctx)), "Eternal 25216728 FUN_1407d89b0")
end

print(string.format("\n%d agree, %d diverge", results.agree, results.diverge))
os.exit(results.diverge == 0 and 0 or 1)
