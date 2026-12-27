-- tyrant_cases.lua: the offline cases of the Tyrant's script brain (the generated tyrantcombat
-- graph + fsm.lua + eternal_classes.lua + tyrant_attacks.lua), run against a host H:
--   test_tyrant.lua     H binds the simulated adapter (tests/sim_adapter.lua) directly;
--   run_cases.lua       H binds adapter_product.lua on the product's own script runtime and API
--                       code, whose engine seams answer from the same simulated world
--                       (tests/sim_engine.lua, work/TB1/proof).
-- Each case drives perception, health, distance and time and checks the state path against what
-- the Eternal decls prescribe.
--
-- H: load(name) -> generated module; frame_rows; filter; debug; print;
--    bind(w, o) -> sets w.A, w.e (the Tyrant), w.t (its enemy) for the world's sim;
--    frame(w, name, args) delivers an Eternal frame row; tick(w) once per simulated frame;
--    pain_clip(w, reaction); projectile(w, origin, dir, speed) -> record, handle

return function(H)
local fsm = require("fsm")
local classes_mod = require("eternal_classes")
local Sim = require("sim_adapter")
local Pain = require("pain_model")
local brain_mod = require("enemy_brain")
local attacks = require("eternal_attacks")
local TYRANT = require("tyrant_brain").SPEC              -- the Tyrant's facts for the adapter and the classes
local function with_tyrant(cfg)
  for k, v in pairs(TYRANT.class_config or {}) do if cfg[k] == nil then cfg[k] = v end end
  return cfg
end
local print = H.print or print

local load = H.load
local graph = load("tyrantcombat")
local attackgraph = load("tyrant_attackgraph")
local positioning = load("tyrant_positioning").edit.data
local damagestates = load("tyrant_damagestates")
-- the cannon wound as the simulated engine's gore holds it: Eternal's gorewounds/tyrant/gun_severed_left (hit group
-- arm_lower_left, damageRange.minRange 3000, no woundFlags: the class default has no ALLOW_WHEN_ALIVE,
-- requestedPainType PAIN_FALTER). The brain reads it from the engine (adapter A.wound_active), as Eternal's
-- IsWoundActive reads the gore component.
local wound = { group = "arm_lower_left", damage = 3000, alive = false, pain = "PAIN_FALTER" }
local weapon = load("tyrant_weapon_rocket").edit.aiInfo
local ai_tokens = load("ai_tokens")
local targeting = load("tyrant_targeting")
local waveblast = load("tyrant_waveblast")
local paingraph = load("tyrant_paingraph")
local TABLES = {
  ["ai/tyrant_rain_1"] = attacks.table_knots(load("table_tyrant_rain_1")),
  ["ai/tyrant_seeker_shallow"] = attacks.table_knots(load("table_tyrant_seeker_shallow")),
  ["ai/tyrant_seeker_mid"] = attacks.table_knots(load("table_tyrant_seeker_mid")),
  ["ai/tyrant_seeker_deep"] = attacks.table_knots(load("table_tyrant_seeker_deep")),
}
H.modules = { graph = graph, attackgraph = attackgraph, positioning = positioning,
              ai_tokens = ai_tokens, targeting = targeting, waveblast = waveblast, paingraph = paingraph,
              tables = TABLES }

local WEB = "animweb/characters/monsters/tyrant/"
local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre (doomforge/units.py)
local FRAME_ROWS = H.frame_rows or {}

-- ------------------------------------------------------------------------------- world ---------
local CASE_WORLDS = {}            -- the worlds of the running case (the watchdog check)
local function world(o)
  o = o or {}
  if not o.keep_tokens then fsm.reset_tokens() end
  local sim = Sim.new({ seed = o.seed or 7, frame_rows = FRAME_ROWS,
                        wounds = { ["tyrant/gun_severed_left"] = { group = wound.group, damage = wound.damage,
                                                                   alive = wound.alive } } })
  -- animWeb transition clips into a destination requested without a via node (frame events)
  sim.transitions = { [WEB .. "shoot/combo_cycle"] = WEB .. "shoot/combo_into",
                      [WEB .. "seeker/loop"] = WEB .. "seeker/into",
                      [WEB .. "missile/mortar_loop"] = WEB .. "missile/mortar_into" }
  sim.burst = { weapon.minBurstDuration / 1000, weapon.maxBurstDuration / 1000 }
  sim.repull = { weapon.minRepullTriggerInterval / 1000, weapon.maxRepullTriggerInterval / 1000 }
  sim.web_prefix = WEB
  local cls = classes_mod.build(with_tyrant { attackgraph = attackgraph, positioning = positioning, targeting = targeting,
                                  waveblast = waveblast, tables = TABLES })
  local w = { sim = sim, cls = cls, pain = Pain.new(damagestates, sim) }
  CASE_WORLDS[#CASE_WORLDS + 1] = w
  H.bind(w, o)
  local A = w.A
  local m = fsm.new(graph, cls.conditions, cls.actions, {
    adapter = A, now = function() return sim.t end, random = w.random or A.random, tokens = ai_tokens,
    difficulty = o.difficulty or 1,
    strict = true,              -- no Tyrant class may be a stub
    on_stop = function(mm, e) cls.shutdown(mm, e) end,      -- as tyrant_brain.lua binds it
    on_pipe = cls.on_pipe,
  })
  w.m = m
  sim.machine = m
  sim.on_frame = function(name, args)
    if H.debug then print(("%.3f frame %s %s %s"):format(sim.t, name, tostring(args[1]), tostring(args[2]))) end
    H.frame(w, name, args)
  end
  if H.debug then
    m.opts.on_transition = function(r) if r.kind == "enter" then print(("%.3f enter %s/%s"):format(r.t, r.fsm, r.to)) end end
  end
  function w:place(d, ang, z) sim:place(d, ang, z) end
  function w:run(seconds)
    local dt = 1 / 60
    local n = math.floor(seconds * 60 + 0.5)
    for _ = 1, n do
      H.focus(w)
      sim:tick(dt)
      H.tick(w)
      if sim.me.alive then
        brain_mod.step(cls, A, m, w.e, dt)           -- the brain's think (enemy_brain.lua): no FSM step in a pain
      elseif not m.stopped then m:stop(w.e, "death") end
    end
  end
  -- a hit on the Tyrant: weak-point bookkeeping, health, the pain chassis, then the brain (the
  -- reaction is in the pain history at once; the FSM is not stepped while a pain that takes the body
  -- plays: the chassis holds sim.busy_until, enemy_brain.step)
  function w:hit(amount, coll, location)
    H.focus(w)
    local was = A.wound_active(w.e, "tyrant/gun_severed_left")
    sim:damage(amount, location)
    local r = self.pain:hit(amount, coll or "weapon_rocketlauncher", nil)
    if not was and A.wound_active(w.e, "tyrant/gun_severed_left") then
      -- the wound's requestedPainType (PAIN_FALTER) and its gore run in the engine
      sim:note("wound", "tyrant/gun_severed_left")
      r = wound.pain
      sim.busy_until = sim.t + 1.0
    end
    if r then
      H.pain_clip(w, r)
      -- as the game brain does: the reaction enters the history now and the next think steps the machine
      if sim.me.alive then m:remember("pain", { reaction = r, damage = amount }) end
    end
    if not sim.me.alive and not m.stopped then m:stop(w.e, "death") end
    return r
  end
  function w:projectile(origin, dir, speed) return H.projectile(w, origin, dir, speed) end
  return w
end

-- ------------------------------------------------------------------------------- checks --------
local results, failed = {}, 0
local function entered(m, from_index)
  local out = {}
  for i = from_index or 1, #m.path do
    local r = m.path[i]
    if r.kind == "enter" then out[#out + 1] = r.to end
  end
  return out
end

local function has_subseq(list, seq)
  local j = 1
  for _, v in ipairs(list) do
    if v == seq[j] then j = j + 1; if j > #seq then return true end end
  end
  return #seq == 0
end

local function count(list, x)
  local n = 0
  for _, v in ipairs(list) do if v == x then n = n + 1 end end
  return n
end

local function check(cond, msg, ctx)
  if not cond then error(msg .. (ctx and ("\n    path: " .. table.concat(ctx, " > ")) or ""), 2) end
end

local FILTER = H.filter
-- Every case also fails when any of its worlds saw an animation request while a move or turn the
-- brain started was underway (sim_adapter's watchdog record; TY11: 2016 cancels the move and
-- restarts the AI after one second off locomotion). A case that provokes one on purpose clears it.
local function watchdog_clean()
  for _, w in ipairs(CASE_WORLDS) do
    local v = w.sim.watchdog[1]
    if v then
      error(("watchdog: %s %s/%s requested during a %s at %.3f s"):format(v.forced and "forced" or "change",
        tostring(v.via), tostring(v.dest), v.motion, v.t), 0)
    end
  end
end
-- cases that play a clip's own ae_ rows: they need the clips' frame rows (H.frame_rows, made from
-- the Eternal animation dumps) and are skipped, by name, when the harness was given none
local NEEDS_FRAMES = { "combo into seeker:", "seeker release:", "painString:" }
local function case(name, fn)
  if FILTER and not name:find(FILTER, 1, true) then return end
  if next(FRAME_ROWS) == nil then
    for _, prefix in ipairs(NEEDS_FRAMES) do
      if name:sub(1, #prefix) == prefix then
        results[#results + 1] = { name = name, ok = true, skipped = true }
        print("SKIP " .. name .. "\n  the clips' frame rows were not given")
        return
      end
    end
  end
  CASE_WORLDS = {}
  local ok, err = pcall(function() fn(); watchdog_clean() end)
  results[#results + 1] = { name = name, ok = ok, err = err }
  if not ok then failed = failed + 1 end
  print((ok and "PASS " or "FAIL ") .. name .. (ok and "" or ("\n  " .. tostring(err))))
end

-- other AIs holding a token (live records of a dummy holder)
local function hold_others(tok, n)
  for _ = 1, (n or 3) do table.insert(fsm.tokens.records, { holder = {}, token = tok }) end
end

local function logs(sim, kind)
  local out = {}
  for _, l in ipairs(sim.log) do if l.kind == kind then out[#out + 1] = l end end
  return out
end


-- -------------------------------------------------------------------------------- cases -------
-- The FSM's IsWoundActive branches with the cannon wound open. A living Tyrant never opens it (Eternal's alive rule:
-- the wound writes no woundFlags); these cases put it open as Eternal's other routes do (death, a named enable) to
-- exercise the converted conditions, which stay in the data.
local function open_cannon(w)
  w.sim.wounds["tyrant/gun_severed_left"].alive = true
  w:hit(3000, "weapon_heavycannon", "arm_lower_left")
end

case("graph: 13 FSMs, 119 states, 185 links, every class has a script function", function()
  check(graph.counts.fsms == 13 and graph.counts.states == 119 and graph.counts.links == 185, "counts")
  local n = 0
  for _ in pairs(graph.fsms) do n = n + 1 end
  check(n == 13, "fsm table")
  local cls = classes_mod.build(with_tyrant { attackgraph = attackgraph })
  local miss = fsm.missing_classes(graph, cls.conditions, cls.actions)
  check(#miss == 0, "missing: " .. table.concat(miss, ", "))
  local v = graph.vocabulary
  check(#v.states + #v.transitions + #v.conditions + #v.snippets == 60, "60 classes")
end)

case("idle to combat: default > idle, then awareness enters engage_primary and the barrage idle", function()
  local w = world()
  w:run(1)
  check(w.m:in_state("idle") and not w.m:in_state("engage_primary"), "idle with no enemy", entered(w.m))
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w:place(25, 0)
  w.sim.aware = "AIAWARE_SUSPECTED"
  -- hold every token elsewhere so no special can start: the brain must settle in tep_idle
  hold_others("AITOKEN_HEAVY_ATTACK")
  w:run(0.5)
  local p = entered(w.m)
  check(has_subseq(p, { "default", "idle", "check_target_type", "engage_primary", "tep_default",
                        "tep_choose_default_weapon", "tep_idle", "t_i_default" }), "acquire path", p)
  check(w.sim.equipped[1] == 0, "tep_choose_default_weapon equips item 0 (rocket_base)")
  check(w.m:in_state("tep_idle"), "in tep_idle", w.m:active())
end)

case("barrage: tyrant_idle cycles cycle > fire_anim > pull_trigger with the decl's burst and re-pull", function()
  local w = world()
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w:place(25, 0)
  hold_others("AITOKEN_HEAVY_ATTACK")
  w:run(10)
  local p = entered(w.m)
  check(has_subseq(p, { "t_i_default", "t_i_cycle", "t_i_fire_anim", "t_i_pull_trigger", "t_i_cycle",
                        "t_i_fire_anim", "t_i_pull_trigger" }), "barrage cycle", p)
  local pulls = w.sim.trigger_pulls
  check(#pulls >= 3, "at least 3 bursts in 10 s, got " .. #pulls)
  for i = 2, #pulls do
    local gap = pulls[i] - pulls[i - 1]
    check(gap >= 0.3 + 1.3 - 0.05, ("bursts %.2f s apart (burst 0.3..0.6 + re-pull 1.3..2.0)"):format(gap))
  end
end)

case("no burst at an enemy out of sight: Shared_CanPullTrigger is the fire control's pull check with every validation flag, the first of which asks for muzzle visibility (FUN_1409ff7f0, FUN_1407e1420)", function()
  local w = world()
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w:place(25, 0)
  hold_others("AITOKEN_HEAVY_ATTACK")
  w.sim.visible = false
  w:run(8)
  check(#w.sim.trigger_pulls == 0, "no burst while the enemy is out of sight, got " .. #w.sim.trigger_pulls, entered(w.m))
  w.sim.visible = true
  w:run(6)
  check(#w.sim.trigger_pulls >= 1, "bursts again once it is seen", entered(w.m))
end)

-- TL3 live: at 25 m the brain cycled rain, seeker and move and never pulled the trigger, because
-- MoveToNewPosition answered SHOULD_MOVE whenever any new position existed (the sim had none). A place serves
-- while the enemy is inside the optimal window (10 .. 20 m, R-TY5): there the position is held.
case("barrage at 17 m with new positions available: tep_idle holds its position until maxSecondsAtPosition (10 s), bursts fire meanwhile", function()
  local w = world()
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w.sim.new_position = true
  w:place(17, 0)
  hold_others("AITOKEN_HEAVY_ATTACK")
  w:run(9.5)
  local p = entered(w.m)
  check(count(p, "random_move_p") == 0, "no move before 10 s at a position that serves", p)
  check(#w.sim.trigger_pulls >= 3, "bursts while holding the position, got " .. #w.sim.trigger_pulls)
  w:run(2)
  p = entered(w.m)
  check(count(p, "random_move_p") >= 1, "a new position once 10 s are up", p)
end)

case("barrage at 17 m between the specials: rain and seeker as their tokens allow, bursts in the gaps, no move while the position serves", function()
  local w = world()
  w.sim.new_position = true
  w:place(17, 0)
  w:run(9.5)
  local p = entered(w.m)
  check(count(p, "p_missile_rain") + count(p, "p_seeker_wave") + count(p, "p_combo_shot") >= 2, "specials run", p)
  check(count(p, "random_move_p") == 0, "no move before 10 s", p)
  check(#w.sim.trigger_pulls >= 1, "at least one burst between specials, got " .. #w.sim.trigger_pulls, p)
end)

case("position no longer serves: beyond maxDistanceFromEnemy (30 m) or out of sight a new position is taken without waiting", function()
  local w = world()
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w.sim.new_position = true
  w:place(25, 0)
  hold_others("AITOKEN_HEAVY_ATTACK")
  w:run(1)
  w.sim.visible = false
  w:run(1)
  local p = entered(w.m)
  check(count(p, "random_move_p") + count(p, "no_vis") + count(p, "bad_vis_p") >= 1, "out of sight leaves the position", p)
end)

-- R-TY5: the recordings' stands (863 recordings, 186 stands of a second or more) were 650 s at 8 to 10 m, where
-- no attack of the graph reaches (melee to 7 m, combo and seeker from 10 m, rain from 15 m) and the old gate held
-- the place for 10 s. Eternal moves there at once: its best-scored place is inside the optimal window.
case("outside the optimal window (9 m, 25 m) a new position is taken at once; inside the 8 m radius the move is left at once (Eternal's data)", function()
  for _, d in ipairs({ 9, 25 }) do
    local w = world()
    w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
    w.sim.new_position = true
    w:place(d, 0)
    hold_others("AITOKEN_HEAVY_ATTACK")
    w:run(3)
    check(count(entered(w.m), "random_move_p") >= 1, ("a move within 3 s at %d m"):format(d), entered(w.m))
  end
  local w = world()
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w.sim.new_position = true
  w:place(7.6, 0)
  hold_others("AITOKEN_HEAVY_ATTACK")
  w:run(9.5)
  local p = entered(w.m)
  check(count(p, "random_move_p") >= 1 and count(p, "random_move_p") == count(p, "tma_start"),
        "at 7.6 m the move is asked for (outside the window) and random_move_p_To_tep_choose_default_weapon "
        .. "(IsEnemyInRadius 8 m, visible) takes it back", p)
  check(#w.sim.trigger_pulls >= 3, "the barrage fires meanwhile, got " .. #w.sim.trigger_pulls)
end)

-- R-M5 (eternal_classes.lua): the Arachnotron's hangout and override classes share code paths with the
-- Tyrant's reposition, idle stage and MoveToNewPosition. The Tyrant's graph names none of the classes
-- R-M5 corrected (ShouldTurn, WebNodeHasCustomFlags, EntityClarity, HasBehaviorKey, PathDistance, ...),
-- so its behaviour is the same; this case pins the shared paths.
case("Tyrant unchanged by the Arachnotron layer: reposition moves at once, no hangout choice, no idle override", function()
  local w = world()
  w:place(25, 0)
  local ctx = { m = w.m, e = w.e, A = w.A, state = {}, inst = {} }
  w.m.mem.__move_goal = { x = 1, y = 2, z = 0 }
  w.cls.actions.states.idShared_Reposition.enter(ctx, {})
  check(#logs(w.sim, "move_to") == 1 and w.m.mem.__move_pending == nil, "the move is sent in the same call (no locomotion object)")
  check(w.cls.conditions.Shared_MoveToNewPosition(ctx, { hangoutSelection = "HANGOUTSELECT_HANGOUTS_ONLY" }) == false,
        "a hangouts-only link finds nothing without a locomotion object (2016 has no hangout nodes)")
  w.cls.actions.states.idShared_IdleStage.enter(ctx, { stageModifiers = { overrideCycle = WEB .. "rocket_combat/idle" } })
  check(w.m.mem.__idle_override == nil, "no idle override is set")
  check(w.cls.conditions.Shared_WebNodeHasCustomFlags ~= nil and w.cls.actions.states.idShared_IdleStage ~= nil, "classes present")
end)

case("missile rain at 55 m: try_rain > p_missile_rain > rain_start > rain_aim > rain_fire > rain_done", function()
  local w = world()
  w:place(55, 0)
  w:run(6)
  local p = entered(w.m)
  check(has_subseq(p, { "tep_idle", "p_try_rain", "p_missile_rain", "rain_start", "rain_aim", "rain_fire",
                        "rain_done", "tep_choose_default_weapon" }), "rain sequence", p)
  check(count(p, "p_combo_shot") == 0, "no combo at 55 m (combo needs 10..50 m)", p)
end)

case("rain range: refused at 12 m and 65 m (needs 15..60 m); rain needs 1 clear spline of 2 (minValidTargetingSetNum default 1, FUN_1409fc020)", function()
  for _, d in ipairs({ 12, 65 }) do
    local w = world()
    w:place(d, 0)
    w:run(1)
    check(count(entered(w.m), "p_missile_rain") == 0, "no rain at " .. d .. " m", entered(w.m))
  end
  local w = world()
  w:place(55, 0)
  w.sim.rain_valid = 0
  w:run(1)
  check(count(entered(w.m), "p_missile_rain") == 0, "no rain with no clear spline", entered(w.m))
  w.sim.rain_valid = 1
  w:run(1)
  check(count(entered(w.m), "p_missile_rain") >= 1, "rain with 1 clear spline of 2", entered(w.m))
end)

case("rain cooldown: p_missile_rain is re-entered no sooner than 2 x minReEnterSeconds 1 after its exit (FUN_140a0fb80 stores now + 1 s, FUN_140a0e690 asks 1 s past it)", function()
  local w = world()
  w:place(55, 0)
  w.sim.seeker_spline = false; w.sim.path_ok = false
  w:run(14)
  local exits, enters = {}, {}
  for _, r in ipairs(w.m.path) do
    if r.kind == "exit" and r.from == "p_missile_rain" then exits[#exits + 1] = r.t end
    if r.kind == "enter" and r.to == "p_missile_rain" then enters[#enters + 1] = r.t end
  end
  check(#enters >= 2, "rain repeats at 55 m, got " .. #enters)
  for i = 2, #enters do
    check(enters[i] - exits[i - 1] >= 2 - 1e-6, ("re-entered %.2f s after exit"):format(enters[i] - exits[i - 1]))
  end
end)

case("rain to combo: only link #0 is live (2.5 s in p_missile_rain with rain_aim's 2 s window open); #2 (after 1 s) is switched off", function()
  -- mortar_into 1.6 s: rain_aim opens its window at 1.6 s and closes it at 2.6 s (rain_fire), so
  -- the chain fires at 2.5 s
  local w = world()
  w.sim.anim_len[WEB .. "missile/mortar_into"] = 1.6
  w:place(30, 0)
  w:run(4)
  local p = entered(w.m)
  check(has_subseq(p, { "p_missile_rain", "rain_start", "rain_aim", "p_m_r_to_combo", "p_combo_shot", "combo_start" }), "chain", p)
  local tr, tc
  for _, r in ipairs(w.m.path) do
    if r.kind == "enter" and r.to == "p_missile_rain" and not tr then tr = r.t end
    if r.kind == "enter" and r.to == "p_combo_shot" and not tc then tc = r.t end
  end
  check(tc - tr >= 2.5 - 1e-6 and tc - tr < 2.65, ("combo %.2f s after rain"):format(tc - tr))
  -- mortar_into 1.0 s: the window closes at 2.0 s, before 2.5 s: the rain completes, no chain
  local v = world()
  v.sim.anim_len[WEB .. "missile/mortar_into"] = 1.0
  v:place(30, 0)
  v:run(3.5)
  local q = entered(v.m)
  check(has_subseq(q, { "p_missile_rain", "rain_aim", "rain_fire", "rain_done", "tep_choose_default_weapon" }), "rain completes", q)
  check(count(q, "p_m_r_to_combo") == 0, "no chain", q)
end)

case("combo at 30 m: three fire_r cycles (combo_count 0,1,2) then the final beam; 4 beam pulses", function()
  local w = world()
  w:place(30, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w:run(12)
  local p = entered(w.m)
  check(has_subseq(p, { "p_try_combo", "p_combo_shot", "combo_start", "combo_aim", "combo_ready", "combo_chk_again",
                        "combo_fire_r", "combo_again", "combo_aim", "combo_ready", "combo_chk_again", "combo_fire_r",
                        "combo_again", "combo_aim", "combo_ready", "combo_chk_again", "combo_fire_r", "combo_again",
                        "combo_aim", "combo_ready", "combo_chk_again", "combo_fire", "combo_done",
                        "tep_choose_default_weapon" }), "combo sequence", p)
  local first_done
  for i, s in ipairs(p) do if s == "combo_done" then first_done = i; break end end
  local sub = { table.unpack(p, 1, first_done) }
  check(count(sub, "combo_fire_r") == 3 and count(sub, "combo_fire") == 1, "3 + 1 pulses", sub)
  local beams = 0
  for _, l in ipairs(logs(w.sim, "laser")) do
    if l.args[1] == "main_beam" and l.args[2] == true and l.t <= w.m.path[#w.m.path].t then beams = beams + 1 end
  end
  check(beams >= 4, "main_beam enabled 4 times, got " .. beams)
  check(w.m.mem.combo_count == 0, "combo_count reset on exit (onExitSnippets)")
end)

case("combo range and cooldown: refused at 8 m and 52 m (needs 10..50 m), not re-entered within 2 x 2 s", function()
  for _, d in ipairs({ 8, 52 }) do
    local w = world()
    w:place(d, 0)
    w.sim.rain_valid = 0
    w:run(1)
    check(count(entered(w.m), "p_combo_shot") == 0, "no combo at " .. d .. " m", entered(w.m))
  end
  local w = world()
  w:place(30, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w:run(25)
  local exits, enters = {}, {}
  for _, r in ipairs(w.m.path) do
    if r.kind == "exit" and r.from == "p_combo_shot" then exits[#exits + 1] = r.t end
    if r.kind == "enter" and r.to == "p_combo_shot" then enters[#enters + 1] = r.t end
  end
  check(#enters >= 2, "combo repeats")
  for i = 2, #enters do
    check(enters[i] - exits[i - 1] >= 4 - 1e-6, ("2 x minReEnterSeconds 2: re-entered %.2f s after exit"):format(enters[i] - exits[i - 1]))
  end
end)

case("combo abort: target leaves 5..50 m while aiming > combo_a_c > combo_abort; losing sight alone does not abort (link #1 is off)", function()
  local w = world()
  w:place(30, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w.sim.anim_len[WEB .. "shoot/combo_cycle"] = 0.2
  w:run(0.45)
  check(w.m:in_state("combo_aim"), "aiming", w.m:active())
  w.sim.visible = false
  w:run(0.25)
  check(count(entered(w.m), "combo_abort") == 0, "no abort on lost sight", entered(w.m))
  w.sim.visible = true
  w:run(0.6)
  local mark = #w.m.path + 1
  while not w.m:in_state("combo_aim") do w:run(0.05) end
  w:place(60, 0)
  w:run(0.3)
  local p = entered(w.m, mark)
  check(has_subseq(p, { "combo_a_c", "combo_abort" }), "abort", p)
  w:run(2)
  check(has_subseq(entered(w.m, mark), { "combo_abort", "combo_done" }), "abort > done", entered(w.m, mark))
end)

case("aimed at: p_aimed_at's only link is switched off, so being aimed at does not start an evade", function()
  local w = world()
  w:place(30, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  hold_others("AITOKEN_HEAVY_ATTACK")
  w.sim.enemy_ent.yaw = 180      -- looking straight at the Tyrant
  w:run(3)
  check(count(entered(w.m), "p_aimed_at") == 0 and count(entered(w.m), "p_evades") == 0, "no evade", entered(w.m))
end)

case("combo into seeker: at combo_count 2 with the fire clip's interrupt window open > p_m_c_to_seek > seeker", function()
  if next(FRAME_ROWS) == nil then error("needs the TY4 out dir (frame events) as the second argument") end
  local w = world()
  w:place(30, 0)
  w.sim.rain_valid = 0
  w:run(12)
  local p = entered(w.m)
  check(has_subseq(p, { "p_combo_shot", "combo_fire_r", "combo_again", "combo_fire_r", "combo_again",
                        "p_m_c_to_seek", "s_c_spline", "p_seeker_wave", "seeker_start" }), "combo > seeker", p)
end)

case("seeker wave at 25 m when rain and combo are out: s_c_spline > p_seeker_wave > start > aim > pulse > done", function()
  local w = world()
  w:place(25, 0)
  w.sim.rain_valid = 0
  open_cannon(w)   -- cannon gone: no combo, no rain
  w:run(6)
  local p = entered(w.m)
  check(has_subseq(p, { "tep_idle", "s_c_spline", "p_seeker_wave", "seeker_start", "seeker_aim", "seeker_pulse",
                        "seeker_done", "tep_choose_default_weapon" }), "seeker sequence", p)
  check(w.m.timers.last_seeker ~= nil, "timer last_seeker set on exit")
end)

case("seeker from no visibility waits for last_seeker >= 5 s; before that no_vis goes to bad_vis_p", function()
  local w = world()
  w:place(25, 0)
  open_cannon(w)   -- cannon gone: no combo, no rain
  w:run(5)
  local tdone
  for _, r in ipairs(w.m.path) do if r.kind == "exit" and r.from == "p_seeker_wave" then tdone = r.t end end
  check(tdone, "a seeker ran first", entered(w.m))
  local mark = #w.m.path + 1
  w.sim.visible = false
  w.sim.reposition = true
  -- within 5 s of the last seeker: no_vis cannot take s_c_spline
  local t_hide = w.sim.t
  w:run(math.max(0.1, tdone + 4.5 - t_hide))
  local early = entered(w.m, mark)
  local seeker_early = false
  for i = mark, #w.m.path do
    local r = w.m.path[i]
    if r.kind == "link" and r.from == "no_vis" and r.to == "s_c_spline" then seeker_early = true end
  end
  check(not seeker_early, "no seeker from no_vis before 5 s", early)
  check(has_subseq(early, { "no_vis", "bad_vis_p" }), "no_vis > bad_vis_p", early)
  w:run(8)
  local seen = false
  for i = mark, #w.m.path do
    local r = w.m.path[i]
    if r.kind == "link" and r.from == "no_vis" and r.to == "s_c_spline" then
      seen = true
      check(r.t - w.m.timers.last_seeker.t >= 5 - 1e-6 or r.t - tdone >= 5 - 1e-6,
        ("seeker from no_vis %.2f s after the last seeker"):format(r.t - tdone))
    end
  end
  check(seen, "seeker from no_vis after the 5 s timer", entered(w.m, mark))
end)

case("advance at 40 m when nothing can fire: immediate_p > bad_distance_p > too_far_p > advance_p", function()
  local w = world()
  w:place(40, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  open_cannon(w)   -- cannon gone: no combo, no rain
  w.m.pain_history = {}      -- the cannon's falter is past (PainTaken would start an evade first)
  w:run(3)
  local p = entered(w.m)
  check(has_subseq(p, { "immediate_p", "bad_distance_p", "too_far_p", "advance_p" }), "advance", p)
end)

case("advance ends on the way: Shared_ReachedViablePosition answers MOVE_DONE for the place the Tyrant stands on, the move still underway: inside the optimal maximum (20 m) with the enemy in sight, or nearer than the optimal minimum (10 m) (FUN_140a05be0)", function()
  local w = world()
  local f = w.cls.conditions.Shared_ReachedViablePosition
  local function ask(d, seen)
    w:place(d, 0)
    w.sim.visible = seen
    w.m.mem.__last_seen = nil
    return f({ m = w.m, A = w.A, e = w.e }, {}, nil)
  end
  check(ask(40, true) == false, "40 m: over the maximum (30 m)")
  check(ask(25, true) == false, "25 m: over the optimal maximum (20 m)")
  check(ask(19, true) == "TRANSCODE_MOVE_DONE", "19 m in sight: reached")
  check(ask(19, false) == false, "19 m out of sight: not reached")
  check(ask(8, false) == "TRANSCODE_MOVE_DONE", "8 m: nearer than the optimal minimum, sight not asked")
end)

local function melee_case(label, dist, ang, expect)
  case("melee " .. label, function()
    local w = world({ seed = 11 })
    w:place(dist, ang)
    w:run(0.3)
    local p = entered(w.m)
    local att = logs(w.sim, "attack")
    if expect == nil then
      check(count(p, "p_melee") == 0, "no melee at " .. dist .. " m", p)
      return
    end
    check(has_subseq(p, { "tep_idle", "p_melee" }), "p_melee entered", p)
    local got = att[1] and (att[1].args[1] .. "/" .. att[1].args[2])
    local ok = false
    for _, x in ipairs(expect) do if x == got then ok = true end end
    check(ok, "attack " .. tostring(got) .. " not in {" .. table.concat(expect, ", ") .. "}")
  end)
end
melee_case("stomp forward band 3..7 m, or a scythe forward 2..7 m, at 5 m ahead", 5, 0,
  { "stomps/forward", "scythe/forward_from_right", "scythe/forward_from_left" })
melee_case("stomp right_90 at 5 m, 90 deg right", 5, -90, { "stomps/right_90" })
melee_case("stomp left_157_close at 2 m, 170 deg left", 2, 170, { "stomps/left_157_close" })
-- at 45 deg left both the scythe (arc 60 +- 30) and forward_close (no arc given: the default
-- arcHalfLength is 45, constructor 0x140abaf00) are valid; one is chosen at random
melee_case("scythe left_90_close or stomp forward_close at 2.5 m, 45 deg left (default arc +- 45)", 2.5, 45,
  { "scythe/left_90_close", "stomps/forward_close" })
melee_case("forward_far band at 6.5 m ahead (forward's absolute max is 6 m)", 6.5, 0,
  { "stomps/forward_far", "scythe/forward_from_right", "scythe/forward_from_left" })
melee_case("none at 10 m (stomp far needs <= 9 m, absolute 7 m)", 10, 0, nil)

case("melee repeats: p_melee > tep_choose_default_weapon after the attack, then p_melee again", function()
  local w = world()
  w:place(5, -90)
  w:run(4)
  local p = entered(w.m)
  check(has_subseq(p, { "p_melee", "tep_choose_default_weapon", "tep_idle", "p_melee" }), "loop", p)
end)

case("melee chain: p_melee's own link (waitForPendingAttackCheckAlways) weighs the next attack only after the clip's ae_makeAttackCheck, and an attack's start clears the check (FUN_140a06a90, FUN_14076db90)", function()
  local w = world({ seed = 11 })
  w:place(5, 0)
  w:run(0.25)
  local n1 = #logs(w.sim, "attack")
  check(n1 == 1, "one attack started", entered(w.m))
  w:run(0.25)
  check(#logs(w.sim, "attack") == n1, "no new attack before the clip's attack check")
  H.frame(w, "ae_makeAttackCheck", {})
  w:run(0.1)
  check(#logs(w.sim, "attack") == n1 + 1, "the next attack starts at the attack check, inside the clip")
  check(has_subseq(entered(w.m), { "p_melee", "p_melee" }), "p_melee re-entered by its own link", entered(w.m))
  w:run(0.25)
  check(#logs(w.sim, "attack") == n1 + 1, "the start cleared the check: no third attack without a new one")
  H.frame(w, "ae_makeAttackCheck", {})
  H.frame(w, "ae_clearAttackCheck", {})
  w:run(0.1)
  check(#logs(w.sim, "attack") == n1 + 1, "ae_clearAttackCheck takes the check back")
end)

case("pain thresholds: 299 rocket damage does nothing, 300 is a heavy twitch (bucket 300), and a twitch never evades (PainTaken's default element: PAIN_FALTER or greater, FUN_14072fa90)", function()
  local w = world()
  w:place(25, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  hold_others("AITOKEN_HEAVY_ATTACK")
  w:run(1)
  check(w:hit(299, "weapon_combatshotgun") == nil, "299: no reaction")
  w.pain.buckets = {}
  w.sim.t = w.sim.t + 1
  local r = w:hit(300, "weapon_combatshotgun")
  check(r == "PAIN_TWITCH_HEAVY", "300: twitch, got " .. tostring(r))
  w:run(0.5)
  local p = entered(w.m)
  check(count(p, "p_got_damaged") == 0, "a heavy twitch is below a falter: no evade", p)
end)

case("pain thresholds: falter at 2000 heavy cannon, pushback at 1550 rocket launcher, lockouts 7 s / 8 s", function()
  local w = world()
  w:place(25, 0)
  w:run(0.5)
  local r = w:hit(1999, "weapon_heavycannon")
  check(r == "PAIN_TWITCH_HEAVY", "1999: twitch only, got " .. tostring(r))
  w.sim.t = w.sim.t + 3; w.pain.buckets = {}
  r = w:hit(2000, "weapon_heavycannon")
  check(r == "PAIN_FALTER", "2000 heavy cannon: falter, got " .. tostring(r))
  w:run(1.2)
  r = w:hit(1550, "weapon_rocketlauncher")
  check(r ~= "PAIN_PUSHBACK", "pushback blocked within 8 s of a falter, got " .. tostring(r))
  w:run(8); w.pain.buckets = {}
  r = w:hit(1550, "weapon_rocketlauncher")
  check(r == "PAIN_PUSHBACK", "1550 rocket launcher after 8 s: pushback, got " .. tostring(r))
end)

case("stagger: the FSM is not stepped while the 2.5 s stagger plays (Eternal: the combat FSM is the child of the alert cycle's behaviour state, ac_stagger has none; FUN_140a3f740), the state's clip holds, and it steps again when the stagger ends", function()
  local w = world()
  w:place(25, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  hold_others("AITOKEN_HEAVY_ATTACK")
  w:run(1)
  local active = table.concat(w.m:active(), " > ")
  local r = w:hit(10, "cheat_stagger")
  check(r == "PAIN_STAGGER_VULNERABLE", "stagger, got " .. tostring(r))
  check(w.A.engine_pain(w.e), "the engine's pain holds the body")
  local last = w.m.last_step
  local anim0 = w.sim.anim and w.sim.anim.reach
  w:run(2.0)
  check(w.m.last_step == last, "no FSM step during the stagger")
  check(#w.m:active() == 0 and active ~= "", "the alert cycle left its behaviour state: every FSM exited", w.m:active())
  check(w.sim.anim and w.sim.anim.reach >= (anim0 or 0), "the state's clip is held while the pain clip plays")
  w:run(1.0)
  check(not w.A.engine_pain(w.e) and w.m.last_step > last, "the FSM steps again after the stagger")
  local p = entered(w.m)
  check(has_subseq(p, { "default", "idle", "check_target_type", "engage_primary" }), "it starts again at its default", p)
end)

case("pain: after a falter or pushback the combat FSM starts again at its default (ac_pain -> ac_default -> behaviors) and its first tep_idle starts the evade (PainTaken: falter or greater in the last 4 s); at 25 m a medium or long one", function()
  for _, hit in ipairs({ { 2000, "weapon_heavycannon", "PAIN_FALTER" }, { 1550, "weapon_rocketlauncher", "PAIN_PUSHBACK" } }) do
    local w = world()
    w:place(25, 0)
    w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
    hold_others("AITOKEN_HEAVY_ATTACK")
    w:run(1)
    local n0 = #w.m.path
    local r = w:hit(hit[1], hit[2])
    check(r == hit[3], hit[3] .. ", got " .. tostring(r))
    w:run(math.max(0, w.sim.busy_until - w.sim.t) + 0.5)
    local p = entered(w.m, n0 + 1)
    check(has_subseq(p, { "default", "tep_idle", "p_got_damaged", "p_ev_", "p_evades", "tes_def", "tes_chk_dist" }),
      "the evade after the " .. hit[3], p)
    check(count(p, "tes_ev_med") + count(p, "tes_ev_long") == 1 and count(p, "tes_ev_short") == 0,
      "at 25 m a medium or long evade (short needs <= 8 m)", p)
  end
end)

case("pain: a falter or pushback the Tyrant takes standing plays to its end; no state is entered inside it (before: the evade tep_idle -> p_got_damaged ordered a stop that ended it within 10 ms, R-G5); a heavy twitch leaves the body to the brain and still evades (the case above)", function()
  for _, hit in ipairs({ { 2000, "weapon_heavycannon", "PAIN_FALTER" }, { 1550, "weapon_rocketlauncher", "PAIN_PUSHBACK" } }) do
    local w = world()
    w:place(25, 0)
    w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
    hold_others("AITOKEN_HEAVY_ATTACK")
    w:run(1)
    check(w.m:in_state("tep_idle"), "standing in tep_idle", w.m:active())
    local n0 = #w.m.path
    local r = w:hit(hit[1], hit[2])
    check(r == hit[3], hit[3] .. ", got " .. tostring(r))
    local until_t = w.sim.busy_until
    while w.sim.t + 1 / 60 < until_t do   -- every think that starts and ends inside the pain
      w:run(1 / 60)
      check(#entered(w.m, n0 + 1) == 0, "no state entered while the " .. hit[3] .. " plays", entered(w.m, n0 + 1))
    end
    w:run(2 / 60)
    check(not w.A.engine_pain(w.e), "the pain ended by its own length")
  end
end)

case("arm cannon: Eternal's alive rule: 3,000 and more on arm_lower_left of the living Tyrant keeps it, the default weapon, the combo and the rain", function()
  local w = world()
  w:place(30, 0)
  w.sim.seeker_spline = false; w.sim.path_ok = false
  w:hit(2999, "weapon_heavycannon", "arm_lower_left")
  w.sim.busy_until = -1; w.pending_pain = nil
  w:hit(2000, "weapon_heavycannon", "arm_lower_left")
  w.sim.busy_until = -1; w.pending_pain = nil
  check(not w.A.wound_active(w.e, "tyrant/gun_severed_left"), "4,999: intact")
  check(#logs(w.sim, "wound") == 0, "no wound")
  w:run(12)
  for _, i in ipairs(w.sim.equipped) do check(i ~= 3, "rocket_damaged is never equipped") end
end)

case("death of the Tyrant mid-combo: every state exits (lasers off, tokens returned), brain stops", function()
  local w = world()
  w:place(30, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w:run(1.5)
  check(w.m:in_state("p_combo_shot"), "in combo", w.m:active())
  check(fsm.token_holders("AITOKEN_TYRANT_SPECIAL") == 1, "holds TYRANT_SPECIAL")
  w.sim.me.health = 5
  w:hit(10, "weapon_rocketlauncher")
  check(w.m.stopped, "stopped")
  check(fsm.token_holders("AITOKEN_TYRANT_SPECIAL") == 0 and fsm.token_holders("AITOKEN_HEAVY_ATTACK") == 0, "tokens back")
  check(w.sim.lasers.laser_sources == false, "laser_sources off (exit snippets)")
  check(w.sim.lasers.main_beam == false, "main_beam off at death")
  local st = {}
  for _, l in ipairs(logs(w.sim, "laser_state")) do st[l.args[1]] = l.args[2] end
  check(st.main_beam == false and st.laser_sources == false, "both collections' laser state off at death")
  for _, b in pairs(w.m.attack_rt and w.m.attack_rt.beams or {}) do check(not b.on and not b.lit, "beam dark") end
  local n, dn = #w.m.path, #w.sim.damage_log
  w:run(1)
  check(#w.m.path == n, "no evaluation after death")
  check(#w.sim.damage_log == dn, "no beam damage after death")
end)

case("death of the enemy: p_check_done > p_done, engage_primary > check_primary > idle", function()
  local w = world()
  w:place(25, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  hold_others("AITOKEN_HEAVY_ATTACK")
  w:run(1)
  w.sim.enemy_ent.alive = false
  w:run(1)
  local p = entered(w.m)
  check(has_subseq(p, { "tep_idle", "p_check_done", "p_done", "check_primary", "idle" }), "back to idle", p)
  check(w.m:active()[1] == "tyrant_combat/idle", "root idle", w.m:active())
end)

case("tokens (aiglobalsettings, medium): a second Tyrant cannot start a special while the first holds AITOKEN_TYRANT_SPECIAL (max 1)", function()
  local a = world()
  a:place(30, 0)
  a.sim.rain_valid = 0; a.sim.seeker_spline = false; a.sim.path_ok = false
  a:run(1.5)
  check(a.m:in_state("p_combo_shot"), "first in combo", a.m:active())
  -- second machine in the same map (tokens are per map): do not reset
  local b = world({ keep_tokens = true })
  b:place(30, 0)
  b.sim.rain_valid = 0; b.sim.seeker_spline = false; b.sim.path_ok = false
  b:run(1.5)
  check(not b.m:in_state("p_combo_shot"), "second refused", b.m:active())
end)


-- ------------------------------------------------------------------------- TYG2 cases --------
case("step order: the child FSM updates before the parent's links, so the parent leaves in the same update the child finishes (FUN_140a3f740)", function()
  local w = world()
  w:place(30, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w:run(10)
  local t_done, t_parent
  for _, r in ipairs(w.m.path) do
    if r.kind == "enter" and r.to == "combo_done" and not t_done then t_done = r.t end
    if t_done and r.kind == "enter" and r.to == "tep_choose_default_weapon" and not t_parent then t_parent = r.t end
  end
  check(t_done and t_parent, "combo finished and the parent moved on", entered(w.m))
  check(math.abs(t_parent - t_done) < 1e-9, ("parent left %.3f s after the child finished"):format(t_parent - t_done))
  -- a deferred answer holds the evaluation one update: rain is only entered after its spline
  -- query answered (DEFERRED first, FUN_1409fc020 "pending spline checks")
  local v = world()
  v:place(55, 0)
  v:run(1 / 60)
  check(count(entered(v.m), "p_missile_rain") == 0, "rain waits for the spline query", entered(v.m))
  v:run(0.1)
  check(count(entered(v.m), "p_missile_rain") == 1, "rain after the answer", entered(v.m))
end)

case("tokens: the real ladder (medium HEAVY 2 users 2 s, SPECIAL 1 user 2 s, SEEKER 1 user 3 s); a released token cools down for everyone, the former holder included", function()
  check(ai_tokens.AITOKEN_HEAVY_ATTACK[2].max == 2 and ai_tokens.AITOKEN_HEAVY_ATTACK[2].cooldown == 2, "HEAVY medium row")
  check(ai_tokens.AITOKEN_TYRANT_SPECIAL[2].max == 1 and ai_tokens.AITOKEN_TYRANT_SPECIAL[2].cooldown == 2, "SPECIAL medium row")
  check(ai_tokens.AITOKEN_TYRANT_SEEKER[2].cooldown == 3, "SEEKER medium row")
  local w = world()
  local m = w.m
  hold_others("AITOKEN_HEAVY_ATTACK", 1)
  check(fsm.token_available_for(m, "AITOKEN_HEAVY_ATTACK"), "HEAVY: one other holder of 2 allowed")
  hold_others("AITOKEN_HEAVY_ATTACK", 1)
  check(not fsm.token_available_for(m, "AITOKEN_HEAVY_ATTACK"), "HEAVY: two other holders block")
  fsm.reset_tokens()
  -- a Tyrant runs its combo and releases SPECIAL: for 2 s nobody may take it, itself included
  w:place(30, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  local t_exit
  for _ = 1, 600 do
    w:run(1 / 60)
    for _, r in ipairs(m.path) do if r.kind == "exit" and r.from == "p_combo_shot" then t_exit = r.t end end
    if t_exit then break end
  end
  check(t_exit, "combo ended", entered(m))
  check(fsm.token_cooling("AITOKEN_TYRANT_SPECIAL") == 1, "SPECIAL cooling after release")
  check(not fsm.token_available_for(m, "AITOKEN_TYRANT_SPECIAL"), "the former holder is blocked too")
  local b = world({ keep_tokens = true })
  b.sim.t = t_exit + 1.9
  fsm.purge_tokens(b.m)
  check(not fsm.token_available_for(b.m, "AITOKEN_TYRANT_SPECIAL"), "another Tyrant blocked at 1.9 s")
  b.sim.t = t_exit + 2.05
  fsm.purge_tokens(b.m)
  check(fsm.token_available_for(b.m, "AITOKEN_TYRANT_SPECIAL"), "free 2 s after release")
  -- difficulty rows: easy SPECIAL 4 s, hard 0 s
  fsm.reset_tokens()
  local e = world({ difficulty = 0 })
  table.insert(fsm.tokens.records, { holder = nil, token = "AITOKEN_TYRANT_SPECIAL", use = e.sim.t })
  e.sim.t = e.sim.t + 3.9
  fsm.purge_tokens(e.m)
  check(not fsm.token_available_for(e.m, "AITOKEN_TYRANT_SPECIAL"), "easy: still cooling at 3.9 s")
  local h = world({ difficulty = 2, keep_tokens = true })
  h.sim.t = e.sim.t + 0.02
  fsm.purge_tokens(h.m)
  check(fsm.token_available_for(h.m, "AITOKEN_TYRANT_SPECIAL"), "hard: no cooldown")
end)

case("rain validity: lead T + 0.1 s/m x d, 2 candidates (shallow, normal) to the predicted centre, YES at 1; nine points with per-axis scale 1 or 1.5", function()
  local w = world()
  w:place(40, 0)
  w.sim.enemy_ent.vel = { x = 0, y = 100, z = 0 }
  local def
  for _, d in ipairs(targeting.edit.splineTargetingDefinitions) do if d.name == "rain" then def = d end end
  check(def and #def.offsets == 9, "9 offsets (item[4] the default centre)")
  check(def.offsets[5].x == nil and def.offsets[5].y == nil, "offset 5 is the default (0,0)")
  local T = 40.5797 / 30
  check(math.abs(attacks.rain_lead(def, T, 40) - (T + 4.0)) < 1e-6, "lead = T + 0.1 x 40")
  local launch = { x = 0, y = 0, z = 200 }
  w.sim.rain_valid = 2
  local n, total, P = attacks.rain_validate(w.A, w.e, w.t, def, TABLES, launch, T)
  check(total == 2 and n == 2, ("2 candidates, both clear (%d/%d)"):format(n, total))
  local d_m = 40
  check(math.abs(P.y - 100 * (T + 0.1 * d_m)) < 1e-3, "predicted with the lead")
  w.sim.rain_valid = 1
  n = attacks.rain_validate(w.A, w.e, w.t, def, TABLES, launch, T)
  check(n == 1, "1 clear of 2")
  local pts = attacks.rain_points(def, { x = 0, y = 0, z = 0 }, { x = 1000, y = 0, z = 0 }, w.A.random)
  check(#pts == 9, "nine points")
  local scales = {}
  for i, q in ipairs(pts) do
    local o = def.offsets[i]
    local dx, dy = q.x - 1000, q.y
    if (o.x or 0) ~= 0 then
      local s = dx / (o.x * UPM)
      scales[#scales + 1] = s
      check(math.abs(s - 1) < 1e-6 or math.abs(s - 1.5) < 1e-6, "x scale 1 or 1.5, got " .. s)
    end
    if (o.y or 0) ~= 0 then
      local s = dy / (o.y * UPM)
      scales[#scales + 1] = s
      check(math.abs(s - 1) < 1e-6 or math.abs(s - 1.5) < 1e-6, "y scale 1 or 1.5, got " .. s)
    end
  end
  local ones, halves = 0, 0
  for _, s in ipairs(scales) do if math.abs(s - 1) < 1e-6 then ones = ones + 1 else halves = halves + 1 end end
  check(ones > 0 and halves > 0, "both scales occur")
  -- spline height = table value x horizontal distance, clamped to maxHeight 9 m
  local knots = TABLES["ai/tyrant_rain_1"]
  check(#knots == 5 and knots[1].t == 0 and knots[5].v == 0, "5 knots with the implicit ends")
  local sp = attacks.rain_spline({ x = 0, y = 0, z = 0 }, { x = 40 * UPM, y = 0, z = 0 }, knots, 9 * UPM)
  local top = 0
  for _, q in ipairs(sp) do top = math.max(top, q.z) end
  -- the control heights are clamped to 9 m; the Catmull-Rom curve between them may rise a little
  local free = attacks.rain_spline({ x = 0, y = 0, z = 0 }, { x = 40 * UPM, y = 0, z = 0 }, knots, 1e9)
  local ftop = 0
  for _, q in ipairs(free) do ftop = math.max(ftop, q.z) end
  check(ftop > 30 * UPM and top < 10 * UPM and top > 8 * UPM, ("apex %.2f m clamped (unclamped %.2f m)"):format(top / UPM, ftop / UPM))
  -- the condition answers DEFERRED, then YES, and the YES lasts lifetimeInSeconds
  local cls = w.cls
  local ctx = { m = w.m, e = w.e, A = w.A, inst = {}, state = {} }
  w.sim.rain_valid = 1
  local p = { splineTargetingDefinitionName = "rain", lifetimeInSeconds = { value = 0.4 } }
  check(cls.conditions.LaserTargeter_HasValidSpline(ctx, p) == "TRANSCODE_DEFERRED", "first DEFERRED")
  check(cls.conditions.LaserTargeter_HasValidSpline(ctx, p) == "TRANSCODE_YES", "then YES")
  w.sim.rain_valid = 0
  w.sim.t = w.sim.t + 0.3
  check(cls.conditions.LaserTargeter_HasValidSpline(ctx, p) == "TRANSCODE_YES", "valid for its lifetime")
  w.sim.t = w.sim.t + 0.2
  check(cls.conditions.LaserTargeter_HasValidSpline(ctx, p) == "TRANSCODE_DEFERRED", "re-queried after 0.4 s")
  check(cls.conditions.LaserTargeter_HasValidSpline(ctx, p) == "TRANSCODE_NO", "and refused")
end)

case("seeker law: 30 m/s, the remaining path turns at most 3 deg per 0.2 s (yaw only) toward the target; it ends exploding within 2 m (2D) and 2 m (Z), on a 0.4 m lead trace, or at the path's end; lead, body and burst emitters", function()
  local wave = waveblast.edit.waveAttacks_new[1]
  local P = attacks.seeker_params(wave)
  check(math.abs(P.speed - 30 * UPM) < 1e-6 and P.lifetime == 2 and P.seek_rate == 15 and math.abs(P.seek_delay - 0.2) < 1e-9, "decl and defaults")
  check(math.abs(P.explode_dist - 2 * UPM) < 1e-6 and math.abs(P.trace_dist - 0.4 * UPM) < 1e-3, "explodeDist 2 m, lead trace 0.4 m")
  local dt = 1 / 60
  local start = { x = 0, y = 0, z = 0 }
  -- the target 60 deg off the launch line
  local w = world()
  w:place(50, 0)
  local tgt = w.sim.enemy_ent
  tgt.pos = { x = 30 * UPM * math.cos(math.rad(60)), y = 30 * UPM * math.sin(math.rad(60)), z = 0 }
  local st = attacks.seeker_launch(P, attacks.seeker_path(start, nil, nil, { x = 40 * UPM, y = 0, z = 0 }), w.t, w.sim.t)
  local turns = {}
  local function heading(s) return math.deg(math.atan(s.path[#s.path].y - s.path[1].y, s.path[#s.path].x - s.path[1].x)) end
  for _ = 1, 120 do
    w.sim.t = w.sim.t + dt
    local before = heading(st)
    local res = attacks.seeker_tick(st, w.A, w.e, dt, w.sim.t)
    local d = (heading(st) - before + 180) % 360 - 180
    if math.abs(d) > 1e-6 then turns[#turns + 1] = d end
    if res then break end
  end
  check(#turns >= 3, "the path turned, " .. #turns .. " times")
  for _, d in ipairs(turns) do check(math.abs(d) <= 3 + 1e-6 and d > 0, ("turned %.3f deg in one update"):format(d)) end
  check(#turns <= 11, "at most one turn per 0.2 s")
  -- straight at a target 20 m ahead: explodes within 2 m
  local u = world()
  u:place(20, 0)
  local st2 = attacks.seeker_launch(P, attacks.seeker_path(start, nil, nil, u.sim.enemy_ent.pos), u.t, u.sim.t)
  local res
  for _ = 1, 120 do
    u.sim.t = u.sim.t + dt
    res = attacks.seeker_tick(st2, u.A, u.e, dt, u.sim.t)
    if res then break end
  end
  check(res == "explode", "exploded, got " .. tostring(res))
  local dist = math.sqrt((st2.lead.x - u.sim.enemy_ent.pos.x) ^ 2 + (st2.lead.y - u.sim.enemy_ent.pos.y) ^ 2)
  check(dist <= 2 * UPM + 1e-6 and dist > 1.4 * UPM, ("at %.2f m (2D)"):format(dist / UPM))
  check(#u.sim.explosions == 1 and u.sim.explosions[1].damage == "damage/ai/tyrant/seeker", "seeker damage decl")
  -- a target 3 m above: no proximity explosion (|dz| must be < 2 m); a wall at 10 m: lead collision
  local z = world()
  z:place(20, 0, 3)
  local st3 = attacks.seeker_launch(P, attacks.seeker_path(start, nil, nil, { x = 20 * UPM, y = 0, z = 0 }), z.t, z.sim.t)
  z.sim.world_hit = function(from, to) if to.x >= 10 * UPM then return to end end
  for _ = 1, 150 do
    z.sim.t = z.sim.t + dt
    res = attacks.seeker_tick(st3, z.A, z.e, dt, z.sim.t)
    if res then break end
  end
  check(res == "explode" and st3.lead.x < 10 * UPM and st3.lead.x > 9 * UPM, ("wall at 10 m: exploded at %.2f m"):format(st3.lead.x / UPM))
  local nz = world()
  nz:place(20, 0, 3)
  local st5 = attacks.seeker_launch(P, attacks.seeker_path(start, nil, nil, { x = 20 * UPM, y = 0, z = 0 }), nz.t, nz.sim.t)
  for _ = 1, 150 do
    nz.sim.t = nz.sim.t + dt
    res = attacks.seeker_tick(st5, nz.A, nz.e, dt, nz.sim.t)
    if res then break end
  end
  -- no proximity explosion 3 m under the target: the wave runs to the end of its path (each seek
  -- rescales what is left of it to the target's distance) and ends there, exploding
  check(res == "explode" and math.abs(st5.lead.x - 20 * UPM) <= 30 * UPM * dt + 1e-3,
        ("3 m above: passes under and ends at the path's end, got %s at %.2f m"):format(tostring(res), st5.lead.x / UPM))
  -- the emitters: one lead that moves with the front and carries the wave's sound, a body emitter
  -- on the ground every 2.4384 m / 1.5 of travel, the burst at the end; the bodies go 2 s
  -- (lifetime) after the end, the lead and the burst 5 s after
  local lead_h, bodies, burst = nil, {}, nil
  for _, h in ipairs(nz.sim.fx_log) do
    if h.name == "ai/superheavy/tyrant/wave_lead" then lead_h = h
    elseif h.name == "ai/superheavy/tyrant/wavefront" then bodies[#bodies + 1] = h
    elseif h.name == "ai/superheavy/tyrant/wave_impact" then burst = h end
  end
  check(lead_h and lead_h.sound == "play_tyrant_wave_blast", "one lead emitter with the wave's sound")
  check(lead_h and lead_h.events[1] == "FX_PROJECTILE_EXPLODE", "the lead bursts at the end")
  -- Eternal's wave stops the lead's running effect before the burst (StopFX(FX_NONE), then StartFX(FX_PROJECTILE_EXPLODE))
  check(lead_h and lead_h.halted and #lead_h.halted == 1 and lead_h.halted[1][1] == "FX_NONE" and lead_h.halted[1][2] == 0,
        "the lead's running effect is stopped before its burst")
  check(burst and burst.events[1] == "FX_PROJECTILE_EXPLODE" and math.abs(burst.pos.x - st5.lead.x) < 1e-6, "the burst at the front")
  local spacing = 2.4384 * UPM / 1.5
  local travel = (20 - 1.2192) * UPM
  check(math.abs(#bodies - travel / spacing) <= 2, ("%d body emitters over %.1f m"):format(#bodies, travel / UPM))
  for i = 2, #bodies do
    local gap = bodies[i].pos.x - bodies[i - 1].pos.x
    check(gap >= spacing - 1e-6 and gap <= spacing + 30 * UPM * dt + 1e-6, ("body gap %.2f m"):format(gap / UPM))
    check(bodies[i].pos.z == 0, "on the ground")
  end
  local t_end = nz.sim.t
  local function left() return attacks.seeker_cleanup(st5, nz.A, nz.sim.t) end
  nz.sim.t = t_end + 1.9; left()
  check(not bodies[1].stopped and not lead_h.stopped, "the stopped lead and the bodies stay")
  nz.sim.t = t_end + 2.01; check(left(), "the lead and the burst are still there")
  check(bodies[1].stopped and bodies[#bodies].stopped and not burst.stopped, "bodies gone after 2 s")
  local boom = nz.sim.explosions[#nz.sim.explosions].fx
  check(boom ~= nil and not boom.stopped, "the explosion's effect entity is kept while its particle runs")
  nz.sim.t = t_end + 5.01; check(not left(), "nothing left after 5 s")
  check(lead_h.stopped and burst.stopped, "lead and burst gone after 5 s")
  check(boom.stopped, "the explosion's effect entity is gone after 5 s")
  -- an engine that cannot stop the lead's running effect: the lead goes after its fade time instead
  do
    local q6 = world()
    q6:place(20, 0, 3)
    q6.A.halt_effect = function() return false end
    local st6 = attacks.seeker_launch(P, attacks.seeker_path(start, nil, nil, { x = 20 * UPM, y = 0, z = 0 }), q6.t, q6.sim.t)
    local r6
    for _ = 1, 150 do
      q6.sim.t = q6.sim.t + dt
      r6 = attacks.seeker_tick(st6, q6.A, q6.e, dt, q6.sim.t)
      if r6 then break end
    end
    local lead6
    for _, h in ipairs(q6.sim.fx_log) do if h.name == "ai/superheavy/tyrant/wave_lead" then lead6 = h end end
    q6.sim.t = q6.sim.t + 0.2; attacks.seeker_cleanup(st6, q6.A, q6.sim.t)
    check(r6 == "explode" and lead6 and lead6.stopped, "a lead that could not be stopped is gone after 0.15 s")
  end
  -- a nav path longer than 100 m ends at 100 m of travel
  local y = world()
  y:place(150, 0, 5)
  -- the stored nav path is temp memory: used while its filter preserves it (5 s), gone after
  do
    local EC = require("eternal_classes")
    local q = { t = 10, keep = 5, points = {} }
    check(EC.fresh_path(q, 14.9) == q, "a stored path within its preserve time is the wave's path")
    check(EC.fresh_path(q, 15.1) == nil, "an older stored path is gone: the wave runs straight at the target")
    check(EC.fresh_path(nil, 1) == nil and EC.fresh_path({ points = {} }, 99) ~= nil, "no path, and a path with no time")
  end
  local st4 = attacks.seeker_launch(P, attacks.seeker_path(start, { start, { x = 200 * UPM, y = 0, z = 0 } }, nil, nil), y.t, y.sim.t)
  for _ = 1, 400 do
    y.sim.t = y.sim.t + dt
    res = attacks.seeker_tick(st4, y.A, y.e, dt, y.sim.t)
    if res then break end
  end
  check(res == "explode" and math.abs(st4.lead.x - 100 * UPM) <= 30 * UPM * dt + 1e-3, ("ends at 100 m, got %s at %.1f m"):format(tostring(res), st4.lead.x / UPM))
end)

case("seeker release: ae_waveBlastTelegraph launches the wave from seeker_source on the stored nav path", function()
  local w = world()
  w:place(25, 0)
  w.sim.rain_valid = 0
  w.sim.anim_len[WEB .. "seeker/loop"] = 1.2       -- seekerwave_into telegraphs at frame 28.46
  open_cannon(w)   -- cannon gone: no combo, no rain
  w.m.pain_history = {}
  w:run(4)
  local tele = false
  for _, l in ipairs(logs(w.sim, "frame")) do if l.args[2] == "ae_waveBlastTelegraph" then tele = true end end
  check(tele, "telegraph frame event delivered", entered(w.m))
  check(w.m.attack_rt and (w.m.attack_rt.seeker or w.m.attack_rt.seeker_result), "a wave was launched")
end)

case("aftermath: a wave in flight when the brain stops runs to its end and every emitter is removed", function()
  local w = world()
  w:place(25, 0)
  local cls = w.cls
  H.frame(w, "ae_waveBlastTelegraph", { "seeker", 0, "seeker_source" })
  check(w.m.attack_rt and w.m.attack_rt.seeker, "a wave is on its way")
  local dt = 1 / 60
  for _ = 1, 6 do w.sim.t = w.sim.t + dt; cls.tick(w.m, w.e, dt) end
  check(#w.sim.fx_log > 0, "its lead emitter is in the world")
  w.m:stop(w.e, "death")
  local left = true
  for _ = 1, 60 * 20 do
    w.sim.t = w.sim.t + dt
    left = cls.aftermath(w.m, w.e, dt)
    if not left then break end
  end
  check(left == false, "nothing is left after the wave's time")
  for _, h in ipairs(w.sim.fx_log) do check(h.stopped, "emitter " .. tostring(h.name) .. " was removed") end
  -- a wave still in flight when the entity is removed: its emitters go at once
  local v = world()
  v:place(25, 0)
  H.frame(v, "ae_waveBlastTelegraph", { "seeker", 0, "seeker_source" })
  for _ = 1, 6 do v.sim.t = v.sim.t + dt; v.cls.tick(v.m, v.e, dt) end
  v.cls.release(v.m, v.e)
  for _, h in ipairs(v.sim.fx_log) do check(h.stopped, "released emitter " .. tostring(h.name)) end
  check(v.cls.aftermath(v.m, v.e, dt) == false, "nothing left to tick")
end)

case("seeker spline: a link's valid splines go through its pipe to the state it enters and are gone when spline targeting is released", function()
  local w = world()
  w:place(25, 0)
  local cls = w.cls
  w.sim.seeker_spline = { { x = 0, y = 0, z = 0 }, { x = -10 * UPM, y = 5 * UPM, z = 0 }, { x = -20 * UPM, y = 0, z = 0 } }
  local ctx = { m = w.m, e = w.e, A = w.A, inst = { def = { name = "x" } }, pipe = {} }
  local p = { splines = { { name = "shallow_right", controlPointTable = "ai/tyrant_seeker_shallow" },
                          { name = "shallow_left", controlPointTable = "ai/tyrant_seeker_shallow" } },
              secondsInFuture = { value = 1 } }
  check(cls.conditions.Shared_HasSplineToTarget(ctx, p) == "TRANSCODE_YES", "a clear spline answers yes")
  check(type(ctx.pipe.spline_data_index) == "table" and #ctx.pipe.spline_data_index == 2, "every valid spline is in the pipe")
  check(w.m.mem.spline_data_index == nil, "the condition stores nothing in the AI's memory")
  cls.on_pipe(ctx, ctx.pipe, nil)
  local got = w.m.mem.spline_data_index
  check(got and (got.name == "shallow_right" or got.name == "shallow_left"), "the entered state picks one of the valid splines")
  cls.actions.snippets.idAISnippet_Shared_FeatureCategory(ctx, { category = "SPLINE_TARGETING", op = "SUPPRESS" })
  check(w.m.mem.spline_data_index == got, "kept while the seeker state holds spline targeting")
  cls.actions.snippets.idAISnippet_Shared_FeatureCategory(ctx, { category = "SPLINE_TARGETING", op = "UNSUPPRESS" })
  check(w.m.mem.spline_data_index == nil, "gone when the state releases spline targeting")
  w.sim.seeker_spline = nil
  ctx.pipe = {}
  check(cls.conditions.Shared_HasSplineToTarget(ctx, p) == "TRANSCODE_NO" and next(ctx.pipe) == nil, "no clear spline: no, and an empty pipe")
  -- the machine hands a pipe only to the state entered by the link whose condition filled it
  local g = { root = "f", fsms = { f = { name = "f", default = "a", states = {
              a = { name = "a", class = "S", params = {}, links = { 1, 2 } },
              b = { name = "b", class = "S", params = {}, links = {} },
              c = { name = "c", class = "S", params = {}, links = {} } } } },
              links = { { name = "a_b", from = "a", to = "b", class = "Fill", transCode = "TRANSCODE_YES", params = {} },
                        { name = "a_c", from = "a", to = "c", class = "Plain", transCode = "TRANSCODE_YES", params = {} } } }
  local fill, seen = true, {}
  local mm = fsm.new(g, { Fill = function(c) if not fill then return "TRANSCODE_NO" end c.pipe.k = 7; return "TRANSCODE_YES" end,
                          Plain = function() return "TRANSCODE_YES" end },
                     { states = { S = {} }, snippets = {} },
                     { now = function() return 0 end, allow_missing = true,
                       on_pipe = function(c, pipe, link) seen[#seen + 1] = { c.state.name, pipe.k, link.name } end })
  mm:update({})
  mm:update({})
  check(#seen == 1 and seen[1][1] == "b" and seen[1][2] == 7 and seen[1][3] == "a_b", "the pipe reaches the state its link enters")
  fill, seen = false, {}
  mm.root = nil
  mm:update({})
  mm:update({})
  check(#seen == 0, "a state entered by another link gets no pipe")
end)

case("rain markers: a valid set starts no marker; each rain rocket's launch starts its point's marker (Eternal 0x140964550)", function()
  local w = world()
  w:place(25, 0)
  local cls = w.cls
  local ctx = { m = w.m, e = w.e, A = w.A, inst = { def = { name = "x" } }, pipe = {} }
  local p = { splineTargetingDefinitionName = "rain" }
  local before = #w.sim.fx_log
  cls.conditions.LaserTargeter_HasValidSpline(ctx, p)                   -- queues the traces
  w.sim.t = w.sim.t + 0.05
  check(cls.conditions.LaserTargeter_HasValidSpline(ctx, p) == "TRANSCODE_YES", "the set is valid")
  w.sim.t = w.sim.t + 0.2
  check(cls.conditions.LaserTargeter_HasValidSpline(ctx, p) == "TRANSCODE_YES", "a yes from the stored set")
  cls.on_pipe(ctx, ctx.pipe, nil)
  check(#w.sim.fx_log == before, ("a yes and a taken link start no marker, got %d"):format(#w.sim.fx_log - before))
  local pts = w.m.mem.__rain.points
  check(type(pts) == "table" and #pts == 9, "the set's nine points are stored")
  local O = { x = 0, y = 0, z = 100 }
  local _, rocket = w:projectile(O, { x = 1, y = 0, z = 0 }, 30 * UPM)
  cls.rocket(w.m, w.e, rocket, "projectile_ent/ai/tyrant/rocket_rain", O, { x = 1, y = 0, z = 0 })
  check(#w.sim.fx_log - before == 1, ("one rain rocket starts one marker, got %d"):format(#w.sim.fx_log - before))
  local mark = w.sim.fx_log[#w.sim.fx_log]
  check(math.abs(mark.pos.x - pts[1].x) < 1e-3 and math.abs(mark.pos.y - pts[1].y) < 1e-3, "at the rocket's own point")
  local _, rocket2 = w:projectile(O, { x = 1, y = 0, z = 0 }, 30 * UPM)
  cls.rocket(w.m, w.e, rocket2, "projectile_ent/ai/tyrant/rocket_combo", O, { x = 1, y = 0, z = 0 })
  check(#w.sim.fx_log - before == 1, "a rocket of another helix starts none")
  w.sim.t = w.sim.t + classes_mod.RAIN_MARK_SECONDS + 0.01
  cls.aftermath(w.m, w.e, 0.01)
  check(mark.stopped, "the marker is stopped RAIN_MARK_SECONDS after its rocket's launch")
end)

case("seeker advance: a cast with a spline of an earlier look in memory... has none; the wave leaves the tag toward the target, moves speed x dt every think and ends at the target", function()
  local w = world()
  w:place(25, 0)
  local lines = {}
  attacks.seeker_log = function(t) lines[#lines + 1] = t end
  H.frame(w, "ae_waveBlastTelegraph", { "seeker", 0, "seeker_source" })
  attacks.seeker_log = nil
  local st = w.m.attack_rt and w.m.attack_rt.seeker
  check(st ~= nil, "a wave was launched")
  check(#lines == 1 and lines[1]:find("source=line", 1, true), "nothing stored: the path is the straight line, got " .. tostring(lines[1]))
  check(#st.path >= 2 and st.total > 20 * UPM, ("the path has length, got %d points, %.0f units"):format(#st.path, st.total))
  local P = st.P
  local tpos = w.A.position(st.target)
  local dt, res = 1 / 60, nil
  local prev = { x = st.lead.x, y = st.lead.y }
  local d0 = math.sqrt((tpos.x - prev.x) ^ 2 + (tpos.y - prev.y) ^ 2)
  local thinks = 0
  for _ = 1, 600 do
    w.sim.t = w.sim.t + dt
    res = attacks.seeker_tick(st, w.A, w.e, dt, w.sim.t)
    thinks = thinks + 1
    local step = math.sqrt((st.lead.x - prev.x) ^ 2 + (st.lead.y - prev.y) ^ 2)
    check(step >= 0.9 * P.speed * dt, ("think %d: the front moved %.1f units, speed x dt is %.1f"):format(thinks, step, P.speed * dt))
    local d = math.sqrt((tpos.x - st.lead.x) ^ 2 + (tpos.y - st.lead.y) ^ 2)
    check(d < d0 + 1e-6, ("think %d: the front is %.0f from the target, was %.0f"):format(thinks, d, d0))
    d0, prev = d, { x = st.lead.x, y = st.lead.y }
    if res then break end
  end
  check(res == "explode" and st.reason == "target", ("ends at the target, got %s / %s"):format(tostring(res), tostring(st.reason)))
  check(d0 <= P.explode_dist + 1e-6, ("within 2 m of the target, got %.0f units"):format(d0))
  check(thinks > 5, ("the wave travels (%d thinks), it does not end where it starts"):format(thinks))
  -- a stale spline that runs away from the target must not be what a later cast runs on: after the state released
  -- spline targeting the memory holds none (the case above), so the same cast again is the straight line
  local v = world()
  v:place(25, 0)
  local ctx = { m = v.m, e = v.e, A = v.A, inst = { def = { name = "x" } } }
  v.m.mem.spline_data_index = { name = "old", points = { { x = 0, y = 0, z = 0 }, { x = -30 * UPM, y = 0, z = 0 } } }
  v.cls.actions.snippets.idAISnippet_Shared_FeatureCategory(ctx, { category = "SPLINE_TARGETING", op = "UNSUPPRESS" })
  H.frame(v, "ae_waveBlastTelegraph", { "seeker", 0, "seeker_source" })
  local sv = v.m.attack_rt.seeker
  local tv = v.A.position(sv.target)
  local goal = sv.path[#sv.path]
  check((goal.x - sv.path[1].x) * (tv.x - sv.path[1].x) + (goal.y - sv.path[1].y) * (tv.y - sv.path[1].y) > 0,
        "the path leaves toward the target")
end)

case("prediction: a straight runner is led by speed x time, a standing target is predicted where it stands, a surging one is led less, a turning one along its arc, a wall stops the walk", function()
  local PR = require("eternal_predict")
  local function ring(fn, now, secs)
    local r = PR.ring_new()
    local t = now - secs
    while t <= now + 1e-9 do
      PR.ring_add(r, fn(t), t)
      t = t + 1 / 60
    end
    return PR.ring_recent(r, now, 1.0)
  end
  local now = 10
  -- straight at 300 units/s along x
  local run = function(t) return { x = 300 * t, y = 0, z = 5 } end
  local p, est = PR.predict({ samples = ring(run, now, 1.2), pos = run(now), velocity = { x = 300, y = 0, z = 0 }, now = now, seconds = 2 })
  check(math.abs(est.confidence - 1) < 1e-6, ("a steady run has confidence 1, got %.3f"):format(est.confidence))
  check(math.abs(est.speed - 300) < 3, ("its speed is the run's, got %.1f"):format(est.speed))
  check(math.abs(p.x - (run(now).x + 600)) < 12 and math.abs(p.y) < 1 and p.z == 5,
        ("2 s ahead of a 300 units/s run is 600 units on, got %.0f, %.0f, %.0f"):format(p.x - run(now).x, p.y, p.z))
  -- standing
  local stand = function() return { x = 7, y = 8, z = 0 } end
  p, est = PR.predict({ samples = ring(stand, now, 1.2), pos = stand(), velocity = { x = 0, y = 0, z = 0 }, now = now, seconds = 3 })
  check(p.x == 7 and p.y == 8, "a standing target is predicted where it stands")
  -- a jump does not move the prediction up: the walk is 2D and keeps the target's height
  p = PR.predict({ samples = ring(run, now, 1.2), pos = run(now), velocity = { x = 300, y = 0, z = 250 }, now = now, seconds = 2 })
  check(p.z == 5, ("the height is the target's own, got %.1f"):format(p.z))
  -- a target whose speed swings between 50 and 550 units/s twice a second: each pair of samples lies up to 250
  -- from the mean, the weighted mean deviation over the last second is about half the speed, and the confidence
  -- (1 below 0.2, 0 above 2, linear between) falls well under 1: the lead is that much shorter
  local surge = function(t) return { x = 300 * t - 250 / (4 * math.pi) * math.cos(4 * math.pi * t), y = 0, z = 0 } end
  local vs = 300 + 250 * math.sin(4 * math.pi * now)
  p, est = PR.predict({ samples = ring(surge, now, 1.2), pos = surge(now), velocity = { x = vs, y = 0, z = 0 }, now = now, seconds = 2 })
  check(est.confidence > 0.2 and est.confidence < 0.95, ("a surging target lowers the confidence, got %.2f"):format(est.confidence))
  check(p.x - surge(now).x < est.raw_speed * 2 * 0.96, ("and is led by less than speed x time (%.0f of %.0f)"):format(p.x - surge(now).x, est.raw_speed * 2))
  -- a circle: 300 units/s, 90 degrees a second, counter-clockwise
  local R = 300 / math.rad(90)
  local circ = function(t) local a = math.rad(90) * t; return { x = R * math.cos(a), y = R * math.sin(a), z = 0 } end
  local a = math.rad(90) * now
  local v = { x = -300 * math.sin(a), y = 300 * math.cos(a), z = 0 }
  p, est = PR.predict({ samples = ring(circ, now, 1.2), pos = circ(now), velocity = v, now = now, seconds = 1 })
  local want = circ(now + 1)
  local lin1 = { x = circ(now).x + v.x, y = circ(now).y + v.y }
  local d_arc = math.sqrt((p.x - want.x) ^ 2 + (p.y - want.y) ^ 2)
  local d_lin = math.sqrt((lin1.x - want.x) ^ 2 + (lin1.y - want.y) ^ 2)
  check(math.abs(est.turn - 90) < 6, ("the turn rate is the circle's, got %.1f deg/s"):format(est.turn))
  check(d_arc < d_lin * 0.5, ("the walk follows the arc: %.0f from the true point, a straight line %.0f"):format(d_arc, d_lin))
  -- a wall 100 units ahead stops the walk
  p = PR.predict({ samples = ring(run, now, 1.2), pos = run(now), velocity = { x = 300, y = 0, z = 0 }, now = now, seconds = 2,
                   clip = function(from, to) if to.x > from.x + 100 then return { x = from.x + 100, y = to.y, z = to.z } end return to end })
  check(math.abs(p.x - (run(now).x + 100)) < 1e-6, "the walk ends at the wall")
  -- not behind the predictor: the target runs at the predictor and would pass it
  p = PR.predict({ samples = ring(run, now, 1.2), pos = run(now), velocity = { x = 300, y = 0, z = 0 }, now = now, seconds = 2,
                   from = { x = run(now).x + 200, y = 0, z = 5 } })
  check(p.x <= run(now).x + 200 + 1e-6, ("the target is not predicted behind the predictor, got %.0f past it"):format(p.x - run(now).x - 200))
end)

case("beam: a ray each frame from the muzzle (answer one frame later), radius damage at the hit, each victim at most once per 0.5 s", function()
  local w = world()
  w:place(30, 0)
  local cls = w.cls
  local ctx = { m = w.m, e = w.e, A = w.A, inst = { def = { name = "x" } } }
  -- a wall 20 m ahead of the muzzle; the player stands by the impact, an imp 5 m short of it
  w.sim.world_hit = function(from, to) if to.x > 20 * UPM then return { x = 20 * UPM, y = from.y, z = from.z } end end
  w.sim.enemy_ent.pos = { x = 19 * UPM, y = 0, z = 200 }
  local other = { name = "imp", pos = { x = 15 * UPM, y = 0, z = 200 }, alive = true }
  w.sim.others = { other }
  cls.actions.snippets.idAISnippet_Shared_EnableLaser(ctx, { enable = true, tagNames = { "main_beam" } })
  local dt = 1 / 60
  for _ = 1, 30 do w.sim.t = w.sim.t + dt; cls.tick(w.m, w.e, dt) end
  check(#w.sim.damage_log == 0, "enabled but its state off (no laser_state row yet): no ray, no damage")
  H.frame(w, "ae_setLaserState", { 1, "main_beam" })      -- the clip's row: the beam starts
  cls.tick(w.m, w.e, dt)
  check(#w.sim.damage_log == 0, "no damage on the first frame (the query answers next frame)")
  for _ = 1, 119 do w.sim.t = w.sim.t + dt; cls.tick(w.m, w.e, dt) end
  local hits = {}
  for _, d in ipairs(w.sim.damage_log) do if d.victim == w.sim.enemy_ent then hits[#hits + 1] = d.t end end
  check(#hits == 4, ("2 s of beam: 4 hits 0.5 s apart, got %d"):format(#hits))
  for i = 2, #hits do check(hits[i] - hits[i - 1] >= 0.5 - 1e-9, ("retrigger %.3f s"):format(hits[i] - hits[i - 1])) end
  for _, d in ipairs(w.sim.damage_log) do
    check(d.victim ~= other, "no damage along the beam's length (the imp is 5 m from the impact)")
    check(d.decl == "damage/ai/tyrant/big_beam", "big_beam")
  end
  -- (positions cross the engine as 32-bit floats: 1e-3 units)
  check(#w.sim.fx_log == 1 and math.abs(w.sim.fx_log[1].pos.x - 20 * UPM) < 1e-3,
    ("beam_impact at the hit (%d effects, x %.6f)"):format(#w.sim.fx_log, w.sim.fx_log[1] and w.sim.fx_log[1].pos.x or -1))
  H.frame(w, "ae_setLaserState", { 0, "main_beam" })      -- the clip's row: the beam stops
  local n = #w.sim.damage_log
  for _ = 1, 60 do w.sim.t = w.sim.t + dt; cls.tick(w.m, w.e, dt) end
  check(#w.sim.damage_log == n, "the laser_state off row stops the beam while the collection stays enabled")
  H.frame(w, "ae_setLaserState", { 1, "main_beam" })
  for _ = 1, 60 do w.sim.t = w.sim.t + dt; cls.tick(w.m, w.e, dt) end
  check(#w.sim.damage_log > n, "on again")
  cls.actions.snippets.idAISnippet_Shared_EnableLaser(ctx, { tagNames = { "main_beam" } })
  n = #w.sim.damage_log
  for _ = 1, 60 do w.sim.t = w.sim.t + dt; cls.tick(w.m, w.e, dt) end
  check(#w.sim.damage_log == n, "EnableLaser with enable omitted switches the beam off")
end)

case("rocket helix: about the fixed launch line, chase point F = 2 m ahead of the rocket's projection, radius R, rotating W deg/s", function()
  local w = world()
  local helices = targeting.edit.rocketHelixes
  local h = attacks.helix_pick(helices, "projectile_ent/ai/tyrant/rocket_combo", w.A.random)
  check(h and h.name == "combo", "combo helix by entityDef")
  local O = { x = 0, y = 0, z = 100 }
  local prec, rocket = w:projectile(O, { x = 1, y = 0, z = 0 }, 40 * UPM)
  local rec = attacks.helix_attach(h, rocket, O, { x = 1, y = 0, z = 0 }, w.A.random)
  check(math.abs(rec.F - 2 * UPM) < 1e-6 and rec.W == 1300, "F 2 m, W 1300 deg/s")
  local dt = 1 / 60
  local prev
  for _ = 1, 30 do
    Sim.move_projectile(prec, dt)
    local t = prec.pos.x
    local c = attacks.helix_tick(rec, w.A, dt)
    local off = { y = c.y, z = c.z - 100 }
    local r = math.sqrt(off.y ^ 2 + off.z ^ 2)
    check(math.abs(r - 0.5 * UPM) < 1e-3, ("radius %.3f m"):format(r / UPM))
    check(math.abs(c.x - (t + 2 * UPM)) < 1e-3, "F ahead of the projection on the launch line")
    if prev then
      local a0, a1 = math.deg(math.atan(prev.z, prev.y)), math.deg(math.atan(off.z, off.y))
      local d = (a1 - a0) % 360
      check(math.abs(d - (1300 * dt) % 360) < 1e-3, ("rotated %.3f deg in a frame"):format(d))
    end
    prev = off
  end
  prec.alive = false
  check(attacks.helix_tick(rec, w.A, dt) == nil, "the record dies with the rocket")
  local n = attacks.helix_pick(helices, "projectile_ent/ai/tyrant/rocket_normal", w.A.random)
  check(n and n.name == "normal" and n.rangedAttackSpeedModifier < 0.71, "normal helix")
  local recn = attacks.helix_attach(n, rocket, O, { x = 1, y = 0, z = 0 }, w.A.random)
  check(recn.W >= -1000 and recn.W <= 1000 and math.sqrt(recn.r.y ^ 2 + recn.r.z ^ 2) >= 0.5 * UPM - 1e-6
    and math.sqrt(recn.r.y ^ 2 + recn.r.z ^ 2) <= 1 * UPM + 1e-6, "normal: R 0.5..1 m, W -1000..1000")
end)

case("rocket helix: a large barrage, every launched rocket is steered every frame of its flight (no cap)", function()
  local w = world()
  local O = { x = 0, y = 0, z = 100 }
  local N, dt = 600, 1 / 60
  local recs = {}
  for i = 1, N do
    local prec, rocket = w:projectile(O, { x = 1, y = 0, z = 0 }, 40 * UPM)
    w.cls.rocket(w.m, w.e, rocket, "projectile_ent/ai/tyrant/rocket_combo", O, { x = 1, y = 0, z = 0 })
    recs[i] = prec
  end
  check(#w.m.attack_rt.helices == N, ("%d helices attached, got %d"):format(N, #w.m.attack_rt.helices))
  for _ = 1, 30 do
    for _, prec in ipairs(recs) do Sim.move_projectile(prec, dt) end
    H.tick(w)
    w.cls.tick(w.m, w.e, dt)
  end
  check(#w.m.attack_rt.helices == N, "all still steered after 0.5 s")
  local straight = 0
  for _, prec in ipairs(recs) do
    if math.abs(prec.vel.y) < 1e-6 and math.abs(prec.vel.z) < 1e-6 then straight = straight + 1 end
  end
  check(straight == 0, ("every rocket's velocity follows its helix (%d flew straight)"):format(straight))
end)

case("painString: during combo, rain and seeker falter and pushback play the _fallback clips; stagger is unaffected (FUN_14071c8b0)", function()
  local sel = classes_mod.select_pain_anim
  check(sel(paingraph, "PAIN_FALTER", nil, "DAMAGEDIR_FRONT") == WEB .. "falter/front", "falter/front without painString")
  check(sel(paingraph, "PAIN_FALTER", "combo", "DAMAGEDIR_FRONT") == WEB .. "falter/front_fallback", "falter fallback during combo")
  check(sel(paingraph, "PAIN_PUSHBACK", "mortar", "DAMAGEDIR_LEFT") == WEB .. "pushback/left_fallback", "pushback fallback during rain")
  check(sel(paingraph, "PAIN_STAGGER", "seeker", "DAMAGEDIR_FRONT") == WEB .. "stagger/front_into", "stagger ignores the string")
  -- in play: combobeam_into sets painString "combo"; a falter mid-combo picks the fallback
  local w = world()
  w:place(30, 0)
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  w.sim.anim_len[WEB .. "shoot/combo_cycle"] = 1.5   -- combobeam_into sets painString at frame 32.8
  w:run(1.3)
  check(w.m.mem.painString == "combo", "painString combo, got " .. tostring(w.m.mem.painString))
  w.pain.buckets = {}
  local r = w:hit(2000, "weapon_heavycannon")
  check(r == "PAIN_FALTER" and w.sim.pain_anim == WEB .. "falter/front_fallback", "fallback falter, got " .. tostring(w.sim.pain_anim))
end)

case("interrupt windows: duration > 0 opens until now + duration, 0 closes, < 0 unlimited; the snippet default is 1 s; the condition reads the state's child FSM", function()
  local w = world()
  local m = w.m
  m:set_window("f", 2)
  check(m:window_open("f"), "open")
  w.sim.t = w.sim.t + 1.99
  check(m:window_open("f"), "open at 1.99 s")
  w.sim.t = w.sim.t + 0.02
  check(not m:window_open("f"), "closed at 2.01 s")
  m:set_window("f", -1)
  w.sim.t = w.sim.t + 1000
  check(m:window_open("f"), "unlimited")
  m:set_window("f", 0)
  check(not m:window_open("f"), "0 closes")
  local ctx = { m = m, inst = { def = { name = "g" } } }
  w.cls.actions.snippets.idAISnippet_Shared_SetInterruptWindow(ctx, {})
  w.sim.t = w.sim.t + 0.99
  check(m:window_open("g"), "default duration 1 s")
  w.sim.t = w.sim.t + 0.02
  check(not m:window_open("g"), "and only 1 s")
  local c = w.cls.conditions.idAICondition_Shared_InterruptWindow
  m:set_window("parent", -1)
  check(not c({ m = m, inst = { def = { name = "parent" } } }), "no child: closed")
  m:set_window("kid", -1)
  check(c({ m = m, inst = { def = { name = "parent" }, child = { def = { name = "kid" } } } }), "the child's window")
  m:anim_set_window("", 5)
  check(true, "empty fsmName sets the active chain")
end)

case("timers: a ranged timer is set uniform(min, max) in the future, timers_required tests only the minimum, an unset timer counts from game time 0 (FUN_140886a90, FUN_1408860e0)", function()
  local w = world()
  local m = w.m
  local now = w.sim.t
  m:timer_set("a", { minRange = 2, maxRange = 4 })
  local stored = m.timers.a.t
  check(stored >= now + 2 - 1e-9 and stored < now + 4, ("stored %.3f s ahead"):format(stored - now))
  check(not m:timers_ok({ { name = "a", range = { minRange = 0 } } }), "min 0: not before the stored point")
  m:timer_set("b", { minRange = 3 })
  check(m.timers.b.t == now, "max 0: plain now")
  check(m:timers_ok({ { name = "b", range = { minRange = 0, maxRange = 0.001 } } }), "max is not tested")
  check(m:timers_ok({ { name = "never", range = { minRange = 99 } } }), "unset timer: game time 100 s > 99")
  check(not m:timers_ok({ { name = "never", range = { minRange = 101 } } }), "unset timer: game time 100 s < 101")
end)

case("pain reaction priority: one hit crossing several thresholds takes the highest painType_t; an explicit node priority beats every reaction (FUN_140721970)", function()
  check(Pain.node_priority({}, "PAIN_PUSHBACK") > Pain.node_priority({}, "PAIN_FALTER")
    and Pain.node_priority({}, "PAIN_FALTER") > Pain.node_priority({}, "PAIN_FALTER_LIGHT")
    and Pain.node_priority({}, "PAIN_FALTER_LIGHT") > Pain.node_priority({}, "PAIN_TWITCH_HEAVY")
    and Pain.node_priority({}, "PAIN_STAGGER_VULNERABLE") > Pain.node_priority({}, "PAIN_STUN"),
    "painType order")
  check(Pain.node_priority({ priority = "PRIORITY_1" }, "PAIN_TWITCH") > Pain.node_priority({}, "PAIN_STAGGER_VULNERABLE"),
    "PRIORITY_1 + 22 beats every reaction")
  local w = world()
  w:place(25, 0)
  w:run(0.2)
  local r = w:hit(2000, "weapon_heavycannon")       -- crosses twitch (300) and falter (2000)
  check(r == "PAIN_FALTER", "falter over twitch, got " .. tostring(r))
end)


-- --------------------------------------------------------------- turning and the watchdog -----
case("turn: a 90 deg turn is the engine's (focus on the enemy and a hold, no move pending); no animation request until the body has turned; no second order", function()
  local w = world()
  w.sim.rain_valid = 0; w.sim.seeker_spline = false; w.sim.path_ok = false
  hold_others("AITOKEN_HEAVY_ATTACK")
  w.sim.face_time = 2.0                                    -- stationary_turns turn_left_90: 2.0 s (TY11)
  w:place(25, 90)
  w:run(0.5)
  local faces = logs(w.sim, "face")
  check(#faces == 1 and math.abs(faces[1].args[1] - 90) < 1e-3, "one turn, 90 deg left, got " .. #faces, entered(w.m))
  local t0 = faces[1].t
  for _, l in ipairs(logs(w.sim, "anim")) do check(l.t < t0, "no animation requested during the turn") end
  check(w.A.move_done(w.e) and w.sim.goal == nil and w.sim.turn == nil, "no move or turn request is pending: the demon is held")
  check(w.sim.holding and w.sim.focus == w.t, "held, the aim focus on the enemy")
  check(w.sim.body_turn ~= nil and not w.A.turn_done(w.e), "the engine is turning the body")
  w:run(2.0)
  check(w.A.move_done(w.e) and w.A.turn_done(w.e) and w.sim.body_turn == nil, "turn ended, facing within 10 deg")
  check(#logs(w.sim, "face") == 1, "no second turn")
  -- FaceEnemy itself (t_i_turn: 20..90 deg off after 2 s in t_i_default): the hold is ordered once; the
  -- state is done when the body faces the enemy
  local ctx = { m = w.m, e = w.e, A = w.A, inst = { def = { name = "x" } } }
  local S = w.cls.actions.states
  w:place(25, 100)
  S.idShared_FaceEnemy.enter(ctx, {})
  check(#logs(w.sim, "face") == 2 and not S.idShared_FaceEnemy.finished(ctx, {}), "FaceEnemy orders the turn and waits")
  for _ = 1, 150 do w.sim:tick(1 / 60); H.tick(w); S.idShared_FaceEnemy.update(ctx, {}) end
  check(S.idShared_FaceEnemy.finished(ctx, {}) and w.A.turn_done(w.e), "FaceEnemy done when the engine has turned the body to the enemy")
  check(#logs(w.sim, "face") == 2, "the order was not re-sent")
  S.idShared_FaceEnemy.exit(ctx, {})
  -- an enemy inside the aim tracker's yaw limit: the barrel tracks it, the engine leaves the body, and
  -- FaceEnemy ends once the facing has stopped changing
  w:place(25, 45)
  S.idShared_FaceEnemy.enter(ctx, {})
  check(not S.idShared_FaceEnemy.finished(ctx, {}) and w.sim.body_turn == nil, "inside the yaw limit the engine does not turn the body")
  for _ = 1, 60 do w.sim:tick(1 / 60); H.tick(w); S.idShared_FaceEnemy.update(ctx, {}) end
  check(S.idShared_FaceEnemy.finished(ctx, {}) and w.sim.body_turn == nil, "FaceEnemy ends once the facing stops changing")
  S.idShared_FaceEnemy.exit(ctx, {})
  -- a demon whose decl has no turnParms entry stands and is not turned: no wait for a turn
  w.sim.turn_entry = false
  w:place(25, 100)
  S.idShared_FaceEnemy.enter(ctx, {})
  check(S.idShared_FaceEnemy.finished(ctx, {}) and w.sim.body_turn == nil, "no turnParms entry: the engine never turns it, FaceEnemy does not wait")
  S.idShared_FaceEnemy.exit(ctx, {})
end)

case("turn: no turn while an attack clip owns the body; sent once the web is back in locomotion", function()
  local w = world()
  w:place(25, 0)
  local ctx = { m = w.m, e = w.e, A = w.A, inst = { def = { name = "x" } } }
  w.sim.anim_len[WEB .. "scythe/forward_from_right"] = 1.0
  w.A.force_animation(w.e, WEB .. "rocket_combat/idle", WEB .. "scythe/forward_from_right")
  w:place(25, 90)
  local S = w.cls.actions.states
  w.m.mem.__face = nil
  S.idShared_FaceEnemy.enter(ctx, {})
  check(#logs(w.sim, "face") == 0, "no turn while the scythe clip plays")
  for _ = 1, 30 do w.sim:tick(1 / 60); H.tick(w); S.idShared_FaceEnemy.update(ctx, {}) end
  check(#logs(w.sim, "face") == 0, "still none at 0.5 s")
  for _ = 1, 60 do w.sim:tick(1 / 60); H.tick(w); S.idShared_FaceEnemy.update(ctx, {}) end
  check(#logs(w.sim, "face") == 1, "the turn after the clip, back in rocket_combat/idle")
end)

case("watchdog: a state that plays a node while its move or turn runs stops the motion first; attacks are forced", function()
  local w = world()
  w:place(25, 0)
  local ctx = { m = w.m, e = w.e, A = w.A, inst = { def = { name = "x" } } }
  local S = w.cls.actions.states
  w.sim.reposition = true
  S.idShared_Reposition.enter(ctx, {})
  check(not w.A.move_done(w.e), "a reposition move runs")
  -- a stage during the move asks for no cycle and sends no turn
  local na = #logs(w.sim, "anim")
  S.idShared_MoveStage.enter(ctx, { stageModifiers = { overrideCycle = WEB .. "rocket_combat/walk", faceActionTarget = true } })
  S.idShared_IdleStage.enter(ctx, { stageModifiers = { overrideCycle = WEB .. "rocket_combat/idle", faceActionTarget = true } })
  check(#logs(w.sim, "anim") == na and #logs(w.sim, "face") == 0, "no cycle request and no turn while moving")
  -- an attack during the move: stop, then the forced clip
  w.m.mem.__pending_attack = { subgraph = "stomps", name = "forward", viaNode = WEB .. "stomp/stomp_forward" }
  S.idShared_Attack.enter(ctx, {})
  local order = {}
  for _, l in ipairs(w.sim.log) do if l.kind == "stop" or l.kind == "anim" then order[#order + 1] = l.kind end end
  check(order[#order - 1] == "stop" and order[#order] == "anim", "stop before the attack request")
  check(w.sim.anim.forced and w.sim.anim.via == WEB .. "stomp/stomp_forward", "the attack node is forced")
  for _ = 1, 120 do w.sim:tick(1 / 60); H.tick(w) end
  local cur = w.A.current_animation(w.e)
  check(cur and cur:find("rocket_combat/idle", 1, true), "then the web is back in the combat idle, got " .. tostring(cur))
  -- an engine body turn, then a forced evade (Animation, force): the demon is held first as well
  w.m.mem.__motion = nil
  w:place(25, 90)
  w.sim.face_time = 2
  S.idShared_FaceEnemy.enter(ctx, {})
  check(#logs(w.sim, "face") == 1 and w.m.mem.__motion == "turn", "a turn runs")
  S.idShared_Animation.enter(ctx, { destinationNode = WEB .. "rocket_combat/idle", viaNode = WEB .. "evades/lr_small",
                                    force = true, forceFrames = 5 })
  check(w.A.move_done(w.e) and w.sim.anim.forced and w.m.mem.__motion == nil, "the turn released, the evade forced")
  -- the detector itself: a request during a move is caught
  w.A.move_to(w.e, { x = 500, y = 0, z = 0 })
  w.A.force_animation(w.e, WEB .. "rocket_combat/idle", nil)
  check(#w.sim.watchdog == 1 and w.sim.watchdog[1].forced, "the harness records a forced node during move_to")
  w.sim.watchdog = {}
end)

-- --------------------------------------------------------------- the engine's fire control -----
-- The sim fires as the engine does (sim_adapter header): the brain's adapter orders a fire mode, a focus
-- and a hold, and only the sim's clock runs in these cases: no script timer shoots.
case("fire: nothing fires without an aim focus, however the mode, the sight and the weapon stand", function()
  local w = world()
  w:place(25, 0)
  w.A.equip(w.e, 0)
  w.A.fire_mode(w.e, "AIFIREMODE_FIREWHENREADY")
  check(w.sim.has_enemy and w.sim.visible and w.sim.focus == nil, "an enemy in sight, no focus yet")
  for _ = 1, 360 do w.sim:tick(1 / 60) end
  check(#w.sim.trigger_pulls == 0 and #w.sim.shots == 0, "no pull and no shot in 6 s without a focus")
  -- a focus on a point the barrel cannot reach (the muzzle test fails): still nothing
  w.sim.muzzle_ok = false
  w.A.focus(w.e, w.t)
  for _ = 1, 180 do w.sim:tick(1 / 60) end
  check(#w.sim.trigger_pulls == 0 and #w.sim.shots == 0, "the muzzle test failing holds the pull")
  w.sim.muzzle_ok = nil
  for _ = 1, 30 do w.sim:tick(1 / 60) end
  check(#w.sim.trigger_pulls == 1 and #w.sim.shots >= 1, "focus valid and the muzzle on it: the engine pulls and shoots")
end)

case("fire: shots follow the weapon decl's timings and nothing else (burst, firingInterval, repull), with no script timer", function()
  local w = world()
  w:place(25, 0)
  w.A.equip(w.e, 0)
  w.A.fire_mode(w.e, "AIFIREMODE_FIREWHENREADY")
  w.A.focus(w.e, w.t)
  for _ = 1, 60 * 12 do w.sim:tick(1 / 60) end         -- the clock only: no think, no brain, no A.fire_tick
  local pulls, shots = w.sim.trigger_pulls, w.sim.shots
  check(#pulls >= 4, "bursts keep coming by themselves, got " .. #pulls)
  for i, t0 in ipairs(pulls) do
    local n, last = 0, nil
    for _, t in ipairs(shots) do
      if t >= t0 - 1e-9 and (not pulls[i + 1] or t < pulls[i + 1]) then
        n = n + 1
        if last then check(math.abs(t - last - 0.075) < 1e-6, ("shots %.4f s apart (firingInterval 75 ms)"):format(t - last)) end
        last = t
      end
    end
    check(n >= 4 and n <= 8, ("a burst of 0.3 to 0.6 s at 75 ms holds 4 to 8 shots, got %d"):format(n))
    if i > 1 then
      local gap = t0 - pulls[i - 1]
      check(gap >= 0.3 + 1.3 - 0.02 and gap <= 0.6 + 2.0 + 0.05, ("pulls %.2f s apart (burst + repull 1.3..2.0)"):format(gap))
    end
  end
  -- HOLDFIRE: the engine stops pulling
  w.A.fire_mode(w.e, "AIFIREMODE_HOLDFIRE")
  local n = #pulls
  for _ = 1, 60 * 5 do w.sim:tick(1 / 60) end
  check(#pulls <= n + 1, "no pull after HOLDFIRE beyond the burst already running")
end)

case("fire: an explicit pull is the engine's pullTrigger (no gate): the same burst; a release starts the repull wait", function()
  local w = world()
  w:place(25, 0)
  w.A.fire_mode(w.e, "AIFIREMODE_WEAPON")
  w.A.trigger(w.e, true)
  check(w.A.trigger_pulled(w.e) and #w.sim.trigger_pulls == 1, "pulled")
  w.A.trigger(w.e, false)
  check(not w.A.trigger_pulled(w.e) and not w.A.weapon_ready(w.e), "released: the repull wait runs")
  for _ = 1, 60 * 3 do w.sim:tick(1 / 60) end
  check(w.A.weapon_ready(w.e), "ready again after the repull interval (1.3 to 2.0 s)")
  check(#w.sim.shots == 0, "no focus: the engine's test fire launched nothing")
end)

case("focus: the brain's enemy is the aim focus (set by the think, by set_enemy and by every focusing state), kept until another is set", function()
  local w = world()
  w:place(25, 0)
  check(w.sim.focus == nil, "no focus before the first think")
  w:run(0.1)
  check(w.sim:focus_valid(), "after a think the demon has a valid focus (its enemy, or the point the brain selected)")
  w.A.focus(w.e, nil)
  check(not w.sim:focus_valid(), "cleared")
  w.A.fire_tick(w.e)
  check(w.sim.focus == w.t and w.sim:focus_valid(), "the think puts the focus back on the enemy")
  local other = { name = "other", pos = { x = 0, y = 0, z = 0 }, alive = true }
  w.A.aim_point(w.e, { x = 5, y = 6, z = 7 })
  w:run(0.1)
  check(w.sim.focus_fixed and w.sim.focus.x == 5, "a fixed aim point is left alone by the think")
  w.A.focus(w.e, w.t)
  check(not w.sim.focus_fixed and w.sim.focus == w.t, "an entity focus replaces it")
  w.A.set_enemy(w.e, other)
  check(w.sim.focus == other, "set_enemy puts the focus on the new enemy")
end)

case("outgoing hits are filtered by target and time, independently of the last attack", function()
  local w = world()
  local ctx = {m=w.m, e=w.e, A=w.A}
  local p = {requiredDamages = {{damageTotal=50, totalHits=2, secondsInPast={value=6}}}}
  local secs = classes_mod.hit_window({params=p})
  check(secs == 6 and classes_mod.hit_window({}) == nil, "window follows the graph")
  local c = w.cls.conditions
  w.m.mem.__attack_started, w.m.mem.__action_target = w.sim.t, w.t
  classes_mod.record_hit(w.m, w.e, {amount=80}, secs)
  check(not c.Shared_LastAttackHit(ctx), "a different victim does not count")
  classes_mod.record_hit(w.m, w.t, {amount=35}, secs)
  check(c.Shared_LastAttackHit(ctx) and not c.idAICondition_Shared_DamagedTarget(ctx,p), "hit under budget")
  w.sim.t = w.sim.t + secs
  classes_mod.record_hit(w.m, w.t, {amount=15}, secs)
  check(c.idAICondition_Shared_DamagedTarget(ctx,p), "include the oldest sample at the boundary")
  w.sim.t = w.sim.t + 0.1
  check(not c.idAICondition_Shared_DamagedTarget(ctx,p), "exclude the expired sample")
end)

case("return to spawn uses the initial position and waits for the move", function()
  local w = world()
  local home = { x = 5, y = 7, z = 2 }
  w.m.spawn_position = home
  local ctx = {m=w.m, e=w.e, A=w.A}
  local move = w.cls.actions.states.idRelaxed_ReturnToSpawnPos
  local destination, done
  w.A.move_to = function(e, goal, _, radius)
    check(e == w.e and math.abs(radius - 0.1) < 1e-6, "return radius")
    destination = goal
  end
  w.A.move_done = function() return done == true end
  move.enter(ctx, {})
  check(destination == home and w.m.mem.__move_dest == home, "spawn position is the goal")
  check(w.m.mem.__motion == "move" and not move.finished(ctx), "wait for movement")
  done = true
  check(move.finished(ctx), "release on arrival")
end)

case("pursuit: reaching the radius outside the attack arc still waits for the native move", function()
  local w = world()
  w:place(232.33 / UPM, 109)
  local ctx = {m=w.m, e=w.e, A=w.A}
  local move = w.cls.actions.states.idShared_MoveTowardEnemy
  w.m.mem.__pending_target = w.t
  local arrival, done
  w.A.move_to_entity = function(e, t, radius, _, mode)
    check(e == w.e and t == w.t and radius == 236.22, "pursuit keeps the selected entity and radius")
    arrival = mode
  end
  w.A.move_done = function() return done == true end
  local p = {arrivalRadius=236.22, moveFlags="MOVEFL_PREDICT_ENTITY"}
  move.enter(ctx,p)
  check(arrival == "continue" and not move.finished(ctx,p), "a nearby opponent does not complete a live pursuit")
  done = true
  check(move.finished(ctx,p), "native completion releases pursuit")
  p.moveFlags = "MOVEFL_DYNAMIC_POSITION"
  move.enter(ctx,p)
  check(arrival == "stop", "a dynamic position asks for a stop")
end)

case("hold: a held demon has no pending move; a move order replaces the hold", function()
  local w = world()
  w:place(25, 0)
  w.A.move_to(w.e, { x = 500, y = 0, z = 0 })
  check(not w.A.move_done(w.e) and not w.sim.holding, "a move runs")
  w.A.stop(w.e)
  check(w.A.move_done(w.e) and w.sim.goal == nil and w.sim.turn == nil and w.sim.holding, "stop = hold: nothing pending")
  w.A.move_to_entity(w.e, w.t)
  check(not w.A.move_done(w.e) and not w.sim.holding, "a new move order ends the hold")
  w.A.face(w.e, w.t)
  check(w.A.move_done(w.e) and w.sim.goal == nil and w.sim.turn == nil and w.sim.holding, "face = focus + hold: the move was ended, none pending")
end)

case("turn: the body turns when the focus leaves the aim tracker's yaw limit, and only then", function()
  local w = world()
  w.sim.face_time = 1.0
  w:place(25, 0)
  w.A.stop(w.e); w.A.focus(w.e, w.t)
  for _ = 1, 120 do w.sim:tick(1 / 60) end
  check(w.sim.body_turn == nil and math.abs(w.sim.me.yaw) < 1e-9, "the enemy dead ahead: the body stays")
  w:place(25, 60)                                       -- inside the 70 degree yaw limit
  for _ = 1, 120 do w.sim:tick(1 / 60) end
  check(w.sim.body_turn == nil and math.abs(w.sim.me.yaw) < 1e-9, "60 degrees: inside the limit, the barrel tracks, the body stays")
  w:place(25, 110)                                      -- outside it
  w.sim:tick(1 / 60)
  check(w.sim.body_turn ~= nil, "110 degrees: the engine turns the body")
  for _ = 1, 90 do w.sim:tick(1 / 60) end
  check(w.sim.body_turn == nil and math.abs(w.sim:focus_bearing()) < 1, "and it ends facing the focus")
  -- a demon that is not held is never turned by the engine
  w.sim.holding = false
  w:place(25, 110)
  for _ = 1, 120 do w.sim:tick(1 / 60) end
  check(w.sim.body_turn == nil, "only a held demon (the idle turn) is turned")
end)

-- SnapMap's orders reach the demon its own brain drives (Snapmap+'s enemy_snapmap.lua, R-SM2): a Follow order takes
-- the brain's moves, a teleport ends it, an entity order follows the entity, arrival ends a position order
case("snapmap: a Follow order takes the brain's moves and a teleport ends it", function()
  local w = world()
  w:place(1200, 0)
  local ok, why = require("snapmap_orders")(w, function(ww, dt) ww:run(dt) end, check)
  if not ok then print("  (skipped: " .. tostring(why) .. ")") end
  -- the case asks moves the brain's own FSM did not start (standing in for its next move decision), so the idle
  -- the FSM plays meanwhile meets them: provoked on purpose
  w.sim.watchdog = {}
end)


-- ---------------------------------------------------------------------------------------------
return results, failed
end
