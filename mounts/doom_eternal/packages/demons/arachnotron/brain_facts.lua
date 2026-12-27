-- brain_facts.lua (R-AR5's test_eternal_facts.lua, adopted by R-GT1 as the brain checker's acceptance cases, extended
-- by R-AR6 with one case per fix): the Arachnotron's brain library checked against DOOM Eternal's own answers.
--
-- Each case states one Eternal fact (read in DOOMEternalx64vk.25216728 or in Eternal's own decls, evidence named in
-- the case), sets the situation up on the shipped library and the Arachnotron's converted modules, and compares the
-- port's answer with Eternal's. A DIVERGE is a fault of the library.
--
--   lua54 brain_facts.lua <doomforge/eternal/lua> <the mod's scripts/lib folder>
--
-- Run by the brain checker (python -m doomforge.eternal.brain_check arachnotron) and by the brain tests: each line AGREE
-- or DIVERGE. The classes are built as the shipped brain builds them (enemy_brain.class_config on the demon's spec), on
-- the converted modules the mod carries.

local LIB, PACK = assert(arg[1], "usage: <eternal lua dir> <assembled lib dir>"), assert(arg[2], "usage")
package.path = PACK .. "/?.lua;" .. LIB .. "/?.lua;" .. LIB .. "/tests/?.lua;" .. (os.getenv("SNAPMAP_SDK_LUA") or ".") ..
  "/?.lua;" .. package.path

local fsm = require("fsm")
local classes_mod = require("eternal_classes")
local brain_mod = require("enemy_brain")
if not brain_mod.class_config then brain_mod = dofile(LIB .. "/enemy_brain.lua") end   -- a mod emitted before class_config
local Sim = require("sim_adapter")
local UPM = require("units").UNITS_PER_METRE
local G = require("arachnotroncombat")
local SPEC = require("arachnotron_brain").SPEC
local attackgraph = require("arachnotron_attackgraph")
local positioning = require("arachnotron_positioning").edit.data

local results = { agree = 0, diverge = 0 }
local function case(name, eternal, port, evidence)
  local same = eternal == port
  results[same and "agree" or "diverge"] = results[same and "agree" or "diverge"] + 1
  print(string.format("%s %s\n     Eternal: %s | port: %s\n     evidence: %s", same and "AGREE  " or "DIVERGE",
    name, tostring(eternal), tostring(port), evidence))
end

-- the classes as the game builds them (enemy_brain.class_config), with the grenade launcher's speed rows of the
-- component and the throw's tag the spec names
local function world(o)
  o = o or {}
  fsm.reset_tokens(); fsm.reset_warnings()
  local sim = Sim.new({ seed = 3 })
  sim.me.name = "arachnotron"
  local A = sim:adapter()
  local ccfg = brain_mod.class_config(SPEC, {})
  local cls = classes_mod.build(ccfg)
  return sim, A, cls
end
local function machine(sim, A, cls, graph, extra)
  local opts = { adapter = A, now = function() return sim.t end, random = A.random, warn = function() end }
  for k, v in pairs(extra or {}) do opts[k] = v end
  return fsm.new(graph or G, cls.conditions, cls.actions, opts)
end

local function ctx(sim, A, cls, m)
  m = m or machine(sim, A, cls)
  return { m = m, e = sim.me, A = A, inst = {}, state = nil }, m
end

local function link_of(from, to)
  for i, l in ipairs(G.links) do if l.from == from and l.to == to then return l, i end end
end

-- 1 ShouldAttack with no categoryName asks the attack graph's "default" subgraph (constructor FUN_14212bc50).
do
  local sim, A, cls = world()
  sim:place(3, 0)
  local c = ctx(sim, A, cls)
  case("melee from the idle: ShouldAttack with no categoryName, the player 3 m ahead", "TRANSCODE_ATTACK",
       tostring(cls.conditions.Shared_ShouldAttack(c, {})), "FUN_14212bc50; attackgraph/ai/arachnotron default 0..4 m")
  -- 1b VALIDATE_TIMERS: a swipe sets the criteria's attackTimer TIMER_MELEE_ATTACK1 0.5..1 s ahead when its animation
  -- stage ends (FUN_14076d360); the criteria refuse the swipes while it runs (FUN_140901660, FUN_140886550)
  c.m.mem.__pending_attack = nil
  cls.conditions.Shared_ShouldAttack(c, {})
  classes_mod.attack_timers(c.m, c.m.mem.__pending_attack)
  local blocked = cls.conditions.Shared_ShouldAttack(c, {})
  sim.t = sim.t + 1.01
  local again = cls.conditions.Shared_ShouldAttack(c, {})
  case("a swipe's attack timer holds the next swipe 0.5..1 s", "no, then TRANSCODE_ATTACK",
       tostring(blocked or "no") .. ", then " .. tostring(again), "FUN_14076d360, FUN_140901660 VALIDATE_TIMERS")
end

-- 2 timers_setOnTaken (FUN_140a3d040): the big shot holds its aim 0.9 s before the first shot (bs_check -> bs_aim
-- sets bs_aim_timer, bs_aim -> bs_shot requires it). Measured from the aim's start, within one think.
do
  local g = {
    root = "f", fsm_order = { "f" },
    fsms = { f = { name = "f", default = "check", state_order = { "check", "aim", "shot" }, states = {
      check = { name = "check", class = "idAIState", params = {}, links = { 1 } },
      aim = { name = "aim", class = "idAIState", params = {}, links = { 2 } },
      shot = { name = "shot", class = "idAIState", params = {}, links = {} } } } },
    links = {
      { name = "c_a", from = "check", to = "aim", class = "Shared_DefaultUse",
        params = { timers_setOnTaken = { { name = "bs_aim_timer", range = { minRange = 0.9, maxRange = 0.9 } } } } },
      { name = "a_s", from = "aim", to = "shot", class = "Shared_DefaultUse", params = { timers_required = { { name = "bs_aim_timer" } } } },
    },
    vocabulary = { states = { "idAIState" }, transitions = { "Shared_DefaultUse" }, conditions = {}, snippets = {} },
  }
  local sim, A, cls = world()
  local m = machine(sim, A, cls, g)
  local aim_at, shot_at
  for _ = 1, 120 do
    sim.t = sim.t + 1 / 60
    m:update(sim.me)
    if not aim_at and m:in_state("aim") then aim_at = sim.t end
    if not shot_at and m:in_state("shot") then shot_at = sim.t end
  end
  local hold = shot_at - aim_at
  case("big shot aim hold 0.9 s (bs_aim_timer set on taken)", "0.9 (+- one think)",
       math.abs(hold - 0.9) <= 1 / 60 + 1e-6 and "0.9 (+- one think)" or string.format("%.3f", hold),
       "FUN_140a3d040; links L232/L235/L237 and L234")
  -- 2b the converted graph's own links: the three holds are 0.9, 0.7 and 0.5 s
  local holds = {}
  for _, to in ipairs({ "bs_aim" }) do
    for _, l in ipairs(G.links) do
      if l.from == "bs_check" and l.to == to then
        for _, tr in ipairs(l.params.timers_setOnTaken or {}) do holds[#holds + 1] = string.format("%.1f", tr.range.minRange) end
      end
    end
  end
  table.sort(holds)
  case("the graph's three aim holds", "0.5 0.7 0.9", table.concat(holds, " "), "arachnotroncombat L232/L235/L237")
end

-- 3 timers_setOnEvaluate (transition +0xa8): the reposition checks run a few times a second.
do
  local evals = 0
  local g = {
    root = "f", fsm_order = { "f" },
    fsms = { f = { name = "f", default = "idle", state_order = { "idle", "checks" }, states = {
      idle = { name = "idle", class = "idAIState", params = {}, links = { 1 } },
      checks = { name = "checks", class = "idShared_Passthrough_Immediate", params = {}, links = { 2 } } } } },
    links = {
      { name = "i_c", from = "idle", to = "checks", class = "Shared_DefaultUse",
        params = { timers_required = { { name = "next_repos_check" } },
                   timers_setOnEvaluate = { { name = "next_repos_check", range = { minRange = 0.1, maxRange = 0.5 } } } } },
      { name = "c_i", from = "checks", to = "idle", class = "Counted", params = {} },
    },
    vocabulary = { states = { "idAIState", "idShared_Passthrough_Immediate" }, transitions = { "Shared_DefaultUse", "Counted" },
                   conditions = {}, snippets = {} },
  }
  local sim, A, cls = world()
  local conds = {}
  for k, v in pairs(cls.conditions) do conds[k] = v end
  conds.Counted = function() evals = evals + 1; return false end
  local m = fsm.new(g, conds, cls.actions, { adapter = A, now = function() return sim.t end, random = A.random })
  for _ = 1, 60 do sim.t = sim.t + 1 / 60; m:update(sim.me) end
  case("reposition-check throttle: evaluations in 1 s", "2 to 10", evals >= 2 and evals <= 10 and "2 to 10" or tostring(evals),
       "transition +0xa8 timers_setOnEvaluate; L143")
end

-- 4 TargetDistanceFilter cardinalDistanceRange (metres x scale, -1 inapplicable).
do
  local sim, A, cls = world()
  sim:place(12, 0)
  local c = ctx(sim, A, cls)
  local l263, l114 = G.links[263], G.links[114]
  case("no-cannon charge at 12 m (L263, 3..10 m)", "TRANSCODE_NO", tostring(cls.conditions.Shared_TargetDistanceFilter(c, l263.params)),
       "strings 0x142aff8e0 / 0x142aff940")
  case("no-cannon charge at 12 m (L114, 16 m and more)", "TRANSCODE_NO", tostring(cls.conditions.Shared_TargetDistanceFilter(c, l114.params)), "the same")
  sim:place(7, 0)
  case("no-cannon charge at 7 m (L263)", "TRANSCODE_YES", tostring(cls.conditions.Shared_TargetDistanceFilter(c, l263.params)), "the same")
end

-- 5 CanThrowProjectile's facing gate: dot >= minThrowDot (0.5 in aibehavior/behaviors/arachnotron/default).
do
  local sim, A, cls = world()
  local p = { projectileDecl = "projectile/ai/arachnotron/grenade_proj",
              throwAnim = "animweb/characters/monsters/arachnotron/cannon_combat/grenade_cycle" }
  local function throw_at(ang)
    sim:place(20, ang)
    local c = ctx(sim, A, cls)
    c.m.mem.__last_seen = sim.t
    return tostring(cls.conditions.Shared_CanThrowProjectile(c, p) ~= false)
  end
  case("grenade at a target 20 m behind", "false", throw_at(180), "FUN_140a0d900; minThrowDot 0.5")
  case("grenade at a target 70 degrees off (dot 0.34)", "false", throw_at(70), "the same")
  case("grenade at a target 50 degrees off (dot 0.64)", "true", throw_at(50), "the same")
end

-- 6 HasTempMemoryKey defaults (FUN_1407d6f30, FUN_1421a6630).
do
  local sim, A, cls = world()
  local c = ctx(sim, A, cls)
  c.m.mem.num_big_shots = 2
  case("HasTempMemoryKey acceptGreaterThan false, no keyValue, value 2", "false",
       tostring(cls.conditions.idAICondition_Shared_HasTempMemoryKey(c, { keyName = "num_big_shots", acceptGreaterThan = false })), "keyValue 1")
  c.m.mem.num_big_shots = 1
  case("HasTempMemoryKey defaults, value 1", "true",
       tostring(cls.conditions.idAICondition_Shared_HasTempMemoryKey(c, { keyName = "num_big_shots" })), "the same")
  c.m.mem.combo_count = 3
  case("HasTempMemoryKey keyValue 2, value 3 (acceptGreaterThan by default)", "true",
       tostring(cls.conditions.idAICondition_Shared_HasTempMemoryKey(c, { keyName = "combo_count", keyValue = 2 })), "the same")
end

-- 7 a link's own positioning parms (ReachedViablePosition with positioningParmsDecl arachnotron/aggressive).
do
  local sim, A, cls = world()
  sim:place(14, 0)
  local c = ctx(sim, A, cls)
  c.m.mem.__last_seen = sim.t
  case("no-cannon advance stops at 14 m (aggressive parms)", "false",
       tostring(cls.conditions.Shared_ReachedViablePosition(c, G.links[109].params)), "FUN_140a05be0; aipositioningparms/arachnotron/aggressive")
end

-- 8 evades: Shared_Reposition picks a pose of the named set (FUN_140a06220 -> FUN_140983610); the evade after a pain
-- (L145, requiredAnimTypes ANIMTYPE_DODGE, set unnamed) and the dodge (L259, set evade_lateral) play an evade node.
do
  local sim, A, cls = world()
  sim:place(15, 0)
  local c = ctx(sim, A, cls)
  local r = cls.conditions.Shared_Reposition(c, G.links[145].params)
  local goal = c.m.mem.__move_goal
  case("the evade after a pain is an evade clip, not a walk", "TRANSCODE_PERFORM_ACTION cannon_combat/evades",
       tostring(r) .. " " .. tostring(goal and goal.pose and goal.pose:match("[^/]+/[^/]+$")), "FUN_140a06220, FUN_140983610; positionawareness/arachnotron/base")
  c.m.mem.__move_goal = nil
  r = cls.conditions.Shared_Reposition(c, G.links[259].params)
  goal = c.m.mem.__move_goal
  case("the projectile dodge is the evade_lateral set's clip", "TRANSCODE_PERFORM_ACTION cannon_combat/evade_lateral",
       tostring(r) .. " " .. tostring(goal and goal.pose and goal.pose:match("[^/]+/[^/]+$")), "the same; setName evade_lateral")
  local sim2, A2 = Sim.new({ seed = 3 }), nil
  A2 = sim2:adapter()
  local bare = classes_mod.build({ attackgraph = attackgraph, positioning = positioning })
  sim2:place(15, 0)
  local c2 = { m = machine(sim2, A2, bare), e = sim2.me, A = A2, inst = {} }
  case("no position-awareness component: no reposition", "false", tostring(bare.conditions.Shared_Reposition(c2, G.links[145].params)),
       "\"ai->GetPositionAwarenessComponent() == NULL\"")
  -- 8d the pose is a node and one of its anims (the query's "AnimIndex"): the clip the query tested plays, so the
  -- node's blend variable (anim[hangoutIndex], the web module's index_scalar) is set to its index before the force
  sim.fit_index = 4
  c.m.mem.__move_goal = nil
  cls.conditions.Shared_Reposition(c, G.links[145].params)
  cls.actions.states.idShared_Reposition.enter(c, {})
  case("the evade plays the clip the pose query tested", "hangoutIndex 4 cannon_combat/evades",
       "hangoutIndex " .. tostring(sim.anim_vars.hangoutIndex) .. " " .. tostring(c.m.mem.__pose and c.m.mem.__pose:match("[^/]+/[^/]+$")),
       "the pose's AnimIndex (FUN_140983610's debug text); 2016 anim web set-by-name VK 0x14170A950 / GL 0x14170B3C0")
end

-- 9 the big shot's tell: bs_aim's FXConditions raises FX_WEAPON_START_FIRE on the demon's own fx (FUN_14087f270).
do
  local sim, A, cls = world()
  local c = ctx(sim, A, cls)
  local bs_aim = G.fsms.arachnotron_big_shot_attack.states.bs_aim
  for _, sn in ipairs(bs_aim.params.onEnterSnippets) do
    if sn.class == "idAISnippet_Shared_FXConditions" then cls.actions.snippets[sn.class](c, sn.params) end
  end
  local raised = sim.fx_conditions[1]
  case("the aim raises the charge tell's condition on the demon's fx", "FX_WEAPON_START_FIRE true",
       raised and (tostring(raised[1]) .. " " .. tostring(raised[2])) or "nothing", "FUN_14087f270 (ai vtable +0x4c0)")
end

-- 10 awareness: combat needs CONFIRMED (aiAwareness_t UNAWARE < LOST < SUSPECTED < CONFIRMED); a lost player ends it
-- and the demon is handed to DOOM 2016's own search (owner, 2026-11-19).
do
  local sim, A, cls = world()
  sim:place(15, 0)
  local c = ctx(sim, A, cls)
  local l = link_of("idle", "destroy_primary")
  sim.aware = "AIAWARE_LOST"
  local lost = cls.conditions.Shared_SocialRelationAvailable(c, l.params)
  sim.aware = "AIAWARE_CONFIRMED"
  local conf = cls.conditions.Shared_SocialRelationAvailable(c, l.params)
  case("combat at awareness LOST, then CONFIRMED", "TRANSCODE_NO, TRANSCODE_YES", tostring(lost) .. ", " .. tostring(conf),
       "enum table 0x1438926e0; behavior_shared awareness_min AIAWARE_CONFIRMED")
  local b = {}
  local function native_search()
    require("enemy_snapmap").control(A, sim.me, b, true)
    return b.released
  end
  native_search()
  sim.visible = false
  sim.aware = "AIAWARE_LOST"
  local released = native_search() and sim.released == 1
  sim.aware = "AIAWARE_CONFIRMED"
  -- A stale confirmation after loss cannot identify a fresh player life.
  local still_searching = native_search()
  sim.visible = true
  local back = not native_search()
  case("losing the player hands the demon to 2016's search, finding it takes it back", "true true",
       tostring(released and still_searching) .. " " .. tostring(back), "2016 behavior_shared, AC_CanUseSearch VK 0x140601110")
end

-- 11 run versus walk: the advance runs (aa_start walkstate WALKSTATE_RUNNING), the minor reposition walks (ra_start).
do
  local sim, A, cls = world()
  sim:place(30, 0)
  local flags
  A.move_to_entity = function(e, t, r, f) flags = f end
  local c = ctx(sim, A, cls)
  local aa = G.fsms.arachnotron_advance_attack.states.aa_start
  c.state = aa
  cls.actions.states[aa.class].enter(c, aa.params)
  case("the advance asks for a run", "true", tostring(type(flags) == "string" and flags:find("WALKSTATE_RUNNING", 1, true) ~= nil),
       "aa_start walkstate WALKSTATE_RUNNING (idShared_MoveTowardEnemy +0x134)")
end

-- 12 the behaviour-key list: empty for an AI whose decls set none (FUN_140762a20), so HasBehaviorKey is false
-- (FUN_1407d6740) and the big shot and the gatling start from the idle only through their other branches.
do
  local sim, A, cls = world()
  local c = ctx(sim, A, cls)
  case("HasBehaviorKey big_shot with no allowed / disabled keys", "false",
       tostring(cls.conditions.idAICondition_Shared_HasBehaviorKey(c, { behaviorKey = "big_shot" })), "FUN_1407d6740, FUN_140762a20")
  local m2 = machine(sim, A, cls, nil, { behavior_keys = { "movement" } })
  local inst = { def = { params = {} } }
  case("a keyed state with a non-empty list holding none of its keys", "false",
       tostring(m2:can_enter(sim.me, inst, { name = "x", params = { behaviorKeys = { "melee" } } }) == true), "FUN_140a106c0")
end

-- 13 an attack's walk states: the rush swipe only while running (moving subgraph node rush_swipe, VALIDATE_WALKSTATE).
do
  local sim, A, cls = world()
  sim:place(1, 0)
  local c = ctx(sim, A, cls)
  local walking = cls.conditions.Shared_ShouldAttack(c, { categoryName = "moving" })
  c.m.mem.__motion, c.m.mem.__gait = "move", "WALKSTATE_RUNNING"
  sim.goal = { at = sim.t + 5 }
  local running = cls.conditions.Shared_ShouldAttack(c, { categoryName = "moving" })
  case("the rush swipe stopped, then running", "no, TRANSCODE_ATTACK", tostring(walking or "no") .. ", " .. tostring(running),
       "FUN_140901660 VALIDATE_WALKSTATE; attackgraph rush_swipe VALIDITY_USABLE_WHILE_RUNNING")
end

-- 14 the criteria blocks (R-AR7): each check of FUN_140901660 runs under its validatorTypes bit; a block without
-- validatorTypes runs every check for an attack (FUN_140abb020 keeps 0xffffffff) and none for a node or a subgraph
-- (FUN_140abb930 / FUN_140abba00 write 0), and an attack's absent block is the constructor's (0..20 m, the arc 0 +- 45).
-- ShouldAttack's attackFlags reach the request whole (FUN_14090d280 / d360 / d2f0): AIATTACKFLAG_REVALIDATING makes the
-- selection FUN_14090b530 skip the subgraph's and the node's blocks.
do
  local side = { attackName = "side", viaNode = "a/side", validationCriteria = {
    validatorTypes = "VALIDATE_DISTANCE VALIDATE_DIRECTION", arcDirection = { value = 90 }, arcHalfLength = { value = 30 },
    distanceRange = { maxRange = 5 * UPM } } }
  local front = { attackName = "front", viaNode = "a/front" }
  local sg_default = { class = "idDeclAttackSubGraph", params = { name = "default",
    validationCriteria = { arcHalfLength = { value = 10 } },
    nodes = { { class = "idDeclAttackNode", params = { name = "n", validationCriteria = { arcDirection = { value = 0 } },
                                                       attackList = { side } } } } } }
  local sg_bare = { class = "idDeclAttackSubGraph", params = { name = "bare",
    validationCriteria = { validatorTypes = "VALIDATE_DIRECTION", arcHalfLength = { value = 10 } },
    nodes = { { class = "idDeclAttackNode", params = { name = "n", attackList = { front } } } } } }
  local graph = { edit = { subGraphs = { sg_default, sg_bare } } }
  local sim = Sim.new({ seed = 3 })
  local A = sim:adapter()
  local syn = classes_mod.build({ attackgraph = graph, positioning = positioning })
  sim:place(3, 90)
  local c = { m = machine(sim, A, syn), e = sim.me, A = A, inst = {} }
  case("a side attack behind node and subgraph blocks that write no validatorTypes", "TRANSCODE_ATTACK",
       tostring(syn.conditions.Shared_ShouldAttack(c, {})), "FUN_140abb930, FUN_140abba00 (validatorTypes 0); FUN_140901660")
  sim:place(25, 0)
  local far = syn.conditions.Shared_ShouldAttack(c, { categoryName = "bare" })
  sim:place(3, 30)
  local off = syn.conditions.Shared_ShouldAttack(c, { categoryName = "bare" })
  local reval = syn.conditions.Shared_ShouldAttack(c, { categoryName = "bare", attackFlags = "AIATTACKFLAG_REVALIDATING" })
  case("an attack's absent block (0..20 m, 0 +- 45) and the subgraph's 10-degree arc; REVALIDATING skips the subgraph's",
       "no, no, TRANSCODE_ATTACK", tostring(far or "no") .. ", " .. tostring(off or "no") .. ", " .. tostring(reval),
       "FUN_140abaf00 defaults; FUN_14090b530 skips it under bit 0x19 (AIATTACKFLAG_REVALIDATING)")
end

-- 15 the low-level strategy (R-AR7): Shared_LowLevelStrategy (FUN_140a03000) compares the chooser's answer
-- (FUN_1407b1cf0 with FUN_140a0d650's parms: 2 s, 0 s, 2 s, 2 s, 5 s) with strategyList.
do
  local sim, A, cls = world()
  sim:place(20, 0)
  local c = ctx(sim, A, cls)
  local seen = cls.conditions.Shared_LowLevelStrategy(c, { strategyList = { "STRAT_FULL_FIRE" } })
  c.m.mem.__last_fired_at = sim.t - 1
  local covered = cls.conditions.Shared_LowLevelStrategy(c, { strategyList = { "STRAT_COVERED_FIRE" } })
  c.m.mem.__last_damage = sim.t - 0.5
  local hold = cls.conditions.Shared_LowLevelStrategy(c, { strategyList = { "STRAT_HOLD_FIRE" } })
  case("in view: FULL_FIRE; fired at a second ago: COVERED_FIRE; damaged half a second ago: HOLD_FIRE",
       "TRANSCODE_PERFORM_ACTION x3", (seen == covered and covered == hold and tostring(hold) or "differ") .. " x3",
       "FUN_1407b1cf0: TIMER_LAST_DAMAGE, TIMER_LAST_FIRED_AT (enum table 0x14408c6d0)")
end

print(string.format("\n%d agree, %d diverge", results.agree, results.diverge))
os.exit(results.diverge == 0 and 0 or 1)
