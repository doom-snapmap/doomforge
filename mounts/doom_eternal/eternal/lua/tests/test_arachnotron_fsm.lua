-- test_arachnotron_fsm.lua: the Arachnotron's combat graph (arachnotroncombat, converted by
-- doomforge.scripting.fsm_lua) on fsm.lua + eternal_classes.lua against the simulated adapter
-- (tests/sim_adapter.lua), and one focused case per class the layer implements (the stubs are
-- tested as stubs: they answer "no", warn once and do nothing).
--
--   lua54 tests/test_arachnotron_fsm.lua <converted graph module, e.g. mods/_cache/arachnotron/arach_fsm.lua>
--   run from doomforge/scripting/lua; the perch cases need Snapmap+'s script SDK (SNAPMAP_SDK_LUA,
--   the folder holding enemy_locomotion.lua) and are skipped without it.

local here = (arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or ".")
package.path = here .. "/?.lua;" .. here .. "/tests/?.lua;" .. here .. "/../../demons/tyrant/lua/?.lua;" .. package.path
package.path = (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path

local GRAPH = assert(arg[1], "usage: test_arachnotron_fsm.lua <converted graph module>")
local graph = dofile(GRAPH)
-- the brain pack folder the graph was written to holds the demon's other converted decls (the attack graph, the
-- positioning parms, the AI component, the position-awareness sets, the animWeb flags): the machine is built with them,
-- as enemy_brain builds it (R-AR6: an empty attack list tested the port against itself)
local PACK = GRAPH:match([[^(.*)[/\][^/\]+$]]) or "."
package.path = PACK .. "/?.lua;" .. package.path
local function pack_module(name) local ok, m = pcall(require, name); return ok and m or nil end
local ATTACKGRAPH = pack_module("arachnotron_attackgraph")
local POSITIONING = pack_module("arachnotron_positioning")
local POSITION_AWARENESS = pack_module("arachnotron_positionawareness")
local WEB = pack_module("arachnotron_web")
local fsm = require("fsm")
local classes_mod = require("eternal_classes")
local Sim = require("sim_adapter")
local has_loco, L = pcall(require, "enemy_locomotion")

local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre (doomforge/units.py)
local failed, cases = 0, 0
local function check(name, ok, detail)
  cases = cases + 1
  if ok then print("PASS " .. name)
  else failed = failed + 1; print("FAIL " .. name .. (detail ~= nil and (": " .. tostring(detail)) or "")) end
end
local function skip(name) print("SKIP " .. name .. " (no enemy_locomotion: set SNAPMAP_SDK_LUA)") end

-- the classes the layer leaves as stubs (eternal_classes.lua, the STUBS block): none since R-AR6 read FXConditions
local EXPECTED_STUBS = {}
table.sort(EXPECTED_STUBS)

-- ------------------------------------------------------------------------------------ world ----
-- a box room (floor z = 0, ceiling z = 600, walls at +-1500) for the perch mode's traces: the enemy the cases place
-- 20 m away (1,050 units since the length scale of M17) stands inside it
local V = has_loco and L.vec or nil
local function room_adapter(sim, A)
  local planes = { { n = V.new(0, 0, 1), d = 0 }, { n = V.new(0, 0, -1), d = -600 },
                   { n = V.new(1, 0, 0), d = -1500 }, { n = V.new(-1, 0, 0), d = -1500 },
                   { n = V.new(0, 1, 0), d = -1500 }, { n = V.new(0, -1, 0), d = -1500 } }
  A.trace = function(from, to)
    local best
    local dir = V.sub(to, from)
    for _, pl in ipairs(planes) do
      local a, b = V.dot(pl.n, from) - pl.d, V.dot(pl.n, to) - pl.d
      if a > 0.001 and b < 0 then
        local t = a / (a - b)
        if not best or t < best.t then best = { t = t, position = V.add(from, V.mul(dir, t)), normal = pl.n } end
      end
    end
    return best
  end
  A.entities_near = function() return {} end
  -- a move puts the demon at its goal at once and is done after the sim's move time
  A.move_to = function(e, pos) sim.goal = { at = sim.t + sim.move_time }; sim.me.pos = { x = pos.x, y = pos.y, z = pos.z } end
  A.place = function(e, pos) sim.me.pos = { x = pos.x, y = pos.y, z = pos.z } end
  A.surface_hold = function() end
end

local WALK_SPEED = 200
local function world(o)
  o = o or {}
  fsm.reset_tokens()
  fsm.reset_warnings()
  local sim = Sim.new({ seed = o.seed or 7 })
  sim.me.name = "arachnotron"
  local A = sim:adapter()
  if o.room then room_adapter(sim, A) end
  if o.flags_everywhere then A.anim_custom_flags = function() return "AW_CF_MOVE_CYCLE AW_CF_IDLE_CYCLE" end end
  -- the demon's perch spec: the engine's arrival radius, 8 wall facings, the 15 s hangout cooldown and a
  -- walk speed (units/s; an assumed value: the Arachnotron's real one is to be measured) so maxTravelTime holds
  local loco = o.room and L.new(A, { modes = { "ground", "perch" },
                                     perch = { cooldown_seconds = 15, arrive_radius = 0.6096 * UPM,
                                               facings = 8, walk_speed = WALK_SPEED } }) or nil
  -- the demon's component and hangout data as enemy_brain hands them over (aicomponent/arachnotron: beamShotRange
  -- 3 .. 3, grenadeLauncherInfo.enemyMoveIntervalToTrigger 2.5 s; aipositioningparms/arachnotron/default_hangout)
  -- o.bare: no attack graph, positioning parms or pose sets (the hangout mechanism cases, which test the walk, the mount and the
  -- leave links alone; the machine with the real decls is the 12-second run and the facts cases)
  local real = not o.bare
  local cls = classes_mod.build({ attackgraph = (real and ATTACKGRAPH) or { edit = { subGraphs = {} } }, locomotion = loco,
                                  walk_speed = WALK_SPEED,
                                  positioning = real and POSITIONING and POSITIONING.edit.data or nil,
                                  position_awareness = real and POSITION_AWARENESS and POSITION_AWARENESS.edit or nil,
                                  node_flags = o.node_flags or (not o.no_web and WEB and WEB.flags) or nil,
                                  beam_shot_range = { minRange = 3, maxRange = 3 },
                                  grenade_launcher = { enemyMoveIntervalToTrigger = 2.5 },
                                  hangout_parms = { maxTravelTime = 7, minVisibility = 0.4, maxAIAtPoint = 1,
                                                    minDistanceFromEnemy = 1 * UPM, maxDistanceFromEnemy = 999 * UPM,
                                                    maxSecondsAtPosition = 6 } })
  -- the perch cases test the walk to a wall alone: with no gravity no throw is solved (Shared_CanThrowProjectile
  -- answers no), so the grenade lob the graph also offers from the idle does not take the demon first
  if o.room then cls.cfg.gravity = nil end
  local warnings = {}
  local m = fsm.new(graph, cls.conditions, cls.actions, {
    adapter = A, now = function() return sim.t end, random = A.random, tokens = o.tokens, difficulty = 1,
    strict = o.strict ~= false, warn = function(msg) warnings[#warnings + 1] = msg end,
    on_stop = function(mm, e) cls.shutdown(mm, e) end,
  })
  local w = { sim = sim, A = A, e = sim.me, t = sim.enemy_ent, cls = cls, m = m, loco = loco, warnings = warnings }
  function w:place(d, ang, z) sim:place(d, ang, z) end
  function w:run(seconds)
    local dt = 1 / 60
    for _ = 1, math.floor(seconds * 60 + 0.5) do
      sim:tick(dt)
      cls.tick(m, w.e, dt)
      m:update(w.e)
      A.fire_tick(w.e)                          -- the brain's think ends with it (enemy_brain.lua)
    end
  end
  -- direct calls into a class with the context the evaluator would give it
  function w:ctx(state, probe) return { m = m, e = w.e, A = A, inst = m.root or {}, state = state, probe = probe } end
  function w:cond(name, params, link, state) return cls.conditions[name](self:ctx(state), params or {}, link) end
  function w:snip(name, params) return cls.actions.snippets[name](self:ctx(), params or {}) end
  function w:warned(class)
    local n = 0
    for _, s in ipairs(warnings) do if s:find(class, 1, true) then n = n + 1 end end
    return n
  end
  return w
end

local function in_path(m, state_name)
  for _, r in ipairs(m.path) do if r.kind == "enter" and r.to == state_name then return true end end
  return false
end

-- ------------------------------------------------------------------ the graph builds, strict ----
do
  local w = world()
  check("every class the Arachnotron graph names has a function once the layer is built",
        #fsm.missing_classes(graph, w.cls.conditions, w.cls.actions) == 0,
        table.concat(fsm.missing_classes(graph, w.cls.conditions, w.cls.actions), ", "))
  check("a strict machine builds: no class is left to the registry", #w.m.stubbed == 0)
  local got = {}
  for _, s in ipairs(w.cls.stubs) do got[#got + 1] = s end
  check("the stubs are exactly the listed ones (1: the one R-M5 leaves open; R-AR2 built the throw and the dodge)", table.concat(got, "|") == table.concat(EXPECTED_STUBS, "|"),
        table.concat(got, ", "))
end

-- ------------------------------------------------------------- the stub registry in fsm.new ----
do
  local w = world()
  local conds = {}
  for k, v in pairs(w.cls.conditions) do conds[k] = v end
  conds.Shared_ShouldTurn = nil
  local acts = { states = {}, snippets = {} }
  for k, v in pairs(w.cls.actions.states) do acts.states[k] = v end
  for k, v in pairs(w.cls.actions.snippets) do acts.snippets[k] = v end
  acts.snippets.idAISnippet_Shared_ClearMoveDestination = nil
  acts.states.idShared_LightFalter = nil
  local ok_strict, err = pcall(fsm.new, graph, conds, acts, { adapter = w.A, now = function() return 0 end, strict = true })
  check("strict keeps the error for a missing class, naming it",
        not ok_strict and tostring(err):find("Shared_ShouldTurn", 1, true) ~= nil, err)
  fsm.reset_warnings()
  local warnings = {}
  local m = fsm.new(graph, conds, acts, { adapter = w.A, now = function() return 0 end,
                                            warn = function(s) warnings[#warnings + 1] = s end })
  table.sort(m.stubbed)
  check("by default a missing class is registered as a stub, listed on the machine",
        table.concat(m.stubbed, "|") == "snippet idAISnippet_Shared_ClearMoveDestination|state idShared_LightFalter|transition Shared_ShouldTurn",
        table.concat(m.stubbed, ", "))
  check("the caller's tables are not changed", conds.Shared_ShouldTurn == nil and acts.states.idShared_LightFalter == nil)
  local ctx = { m = m, e = w.e, A = w.A, state = {} }
  local r1 = m.cond.Shared_ShouldTurn(ctx, {}, nil)
  local r2 = m.cond.Shared_ShouldTurn(ctx, {}, nil)
  check("a transition stub answers no", r1 == false and r2 == false)
  check("a state stub completes at once", m.act.states.idShared_LightFalter.finished() == true)
  m.act.snippets.idAISnippet_Shared_ClearMoveDestination(ctx, {})
  check("a snippet stub does nothing", m.mem.__move_goal == nil)
  local n = 0
  for _, s in ipairs(warnings) do if s:find("Shared_ShouldTurn", 1, true) then n = n + 1 end end
  check("one warning per class however often it runs", n == 1, n)
end

-- ----------------------------------------------------------------------- a run with an enemy ----
do
  local w = world({ flags_everywhere = true })
  w:place(20, 0)
  local ok, err = pcall(function() w:run(12) end)
  check("the Arachnotron machine runs 12 simulated seconds with an enemy in view without error", ok, err)
  check("it engages: the combat child FSM is entered", in_path(w.m, "idle_primary"), table.concat(w.m:active(), " > "))
  check("it fires its cannon from the idle cycle (trigger pulled, burst through the fire control)",
        #w.sim.trigger_pulls > 0, #w.sim.trigger_pulls)
  local only_stubs = true
  for _, s in ipairs(w.warnings) do
    local known = false
    for _, st in ipairs(EXPECTED_STUBS) do if s:find(st:match("%S+$"), 1, true) then known = true end end
    if not known then only_stubs = false; print("   unexpected warning: " .. s) end
  end
  check("the only warnings are from the listed stubs", only_stubs)
  -- the enemy dies: the machine settles, then stops cleanly
  w.sim.enemy_ent.alive = false
  local ok2, err2 = pcall(function() w:run(2) end)
  check("it runs on after the enemy is dead", ok2, err2)
  w.m:stop(w.e, "test")
  check("it stops", w.m.stopped)
end

-- ----------------------------------------------------------------------------- no node flags ----
do
  local w = world({ no_web = true })
  w:place(20, 0)
  w:run(3)
  check("without animWeb node flags the flag class answers no and warns once",
        not w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_IDLE_CYCLE" }) and
        w:warned("Shared_WebNodeHasCustomFlags") == 1, w:warned("Shared_WebNodeHasCustomFlags"))
end

-- ============================================================ focused cases, implemented classes ==
-- ---- conditions ----
do
  local w = world()
  w:place(20, 0)
  check("idAICondition_Shared_RandomChance: chance 1 always, chance 0 never",
        w:cond("idAICondition_Shared_RandomChance", { chance = 1 }) and not w:cond("idAICondition_Shared_RandomChance", { chance = 0 }))
  local hit = 0
  for _ = 1, 2000 do if w:cond("idAICondition_Shared_RandomChance", { chance = 0.5 }) then hit = hit + 1 end end
  check("idAICondition_Shared_RandomChance: chance 0.5 is about half", hit > 850 and hit < 1150, hit)

  -- EntityClarity (FUN_1407d5d90): the AI's clarity of the enemy's POSITION must be in positionClarities
  -- (when not empty), then the clarity of the entity in the second list (when not empty). Clarity is the
  -- awareness system's, not line of sight: a combat-aware demon that lost sight of the enemy still
  -- answers CONFIDENT (derived), an unaware one has none.
  local cl = { positionClarities = { "CLARITY_CONFIDENT", "CLARITY_PERFECT" } }
  w.sim.visible = true
  check("idAICondition_Shared_EntityClarity: an enemy in view is PERFECT", w:cond("idAICondition_Shared_EntityClarity", cl))
  w.sim.visible = false
  check("idAICondition_Shared_EntityClarity: out of view but combat-aware is CONFIDENT, still listed (awareness, not line of sight)",
        w:cond("idAICondition_Shared_EntityClarity", cl))
  check("idAICondition_Shared_EntityClarity: and not listed when only PERFECT is",
        not w:cond("idAICondition_Shared_EntityClarity", { positionClarities = { "CLARITY_PERFECT" } }))
  w.sim.aware = "AIAWARE_LOST"
  check("idAICondition_Shared_EntityClarity: out of view and only lost: no clarity, not listed",
        not w:cond("idAICondition_Shared_EntityClarity", cl))
  w.sim.aware = "AIAWARE_CONFIRMED"
  local asked = {}
  w.A.entity_clarity = function(e, t, which) asked[#asked + 1] = which; return which == "position" and "CLARITY_CONFIDENT" or "CLARITY_UNKNOWN" end
  check("idAICondition_Shared_EntityClarity: the adapter's clarity wins when it has one", w:cond("idAICondition_Shared_EntityClarity", cl))
  check("idAICondition_Shared_EntityClarity: it is asked for the position's clarity", asked[1] == "position" and #asked == 1, asked[1])
  asked = {}
  check("idAICondition_Shared_EntityClarity: the second list tests the entity's own clarity and both lists must pass",
        w:cond("idAICondition_Shared_EntityClarity", { positionClarities = { "CLARITY_CONFIDENT" }, entityClarities = { "CLARITY_UNKNOWN" } })
        and not w:cond("idAICondition_Shared_EntityClarity", { positionClarities = { "CLARITY_CONFIDENT" }, entityClarities = { "CLARITY_PERFECT" } })
        and not w:cond("idAICondition_Shared_EntityClarity", { positionClarities = { "CLARITY_PERFECT" }, entityClarities = { "CLARITY_UNKNOWN" } })
        and asked[2] == "entity", asked[2])
  check("idAICondition_Shared_EntityClarity: an empty list passes", w:cond("idAICondition_Shared_EntityClarity", {}))
  w.A.entity_clarity = nil
  w.sim.has_enemy = false
  check("idAICondition_Shared_EntityClarity: no enemy, no clarity", not w:cond("idAICondition_Shared_EntityClarity", cl))
  w.sim.has_enemy = true

  -- HasBehaviorKey (FUN_1407d6740): the key is in the AI's behaviour-key list (fsmUser+0x928), which only the AI's
  -- allowed / disabled keys fill (FUN_140762a20; R-AR6): an AI whose decls set none has an empty list and the
  -- condition is false, whatever the active states carry
  do
    local m = w.m
    local saved_root, saved_keys = m.root, m.opts.behavior_keys
    m.root = { state = { params = { behaviorKeys = { "charge_beam" } } } }
    m.opts.behavior_keys = nil
    check("idAICondition_Shared_HasBehaviorKey: an empty list holds no key, even one an active state names",
          not w:cond("idAICondition_Shared_HasBehaviorKey", { behaviorKey = "charge_beam" }))
    m.opts.behavior_keys = { "big_shot", "movement" }
    check("idAICondition_Shared_HasBehaviorKey: a key of the list", w:cond("idAICondition_Shared_HasBehaviorKey", { behaviorKey = "big_shot" }))
    check("idAICondition_Shared_HasBehaviorKey: a key not in the list", not w:cond("idAICondition_Shared_HasBehaviorKey", { behaviorKey = "charge_beam" }))
    check("idAICondition_Shared_HasBehaviorKey: the empty key matches only an empty entry",
          not w:cond("idAICondition_Shared_HasBehaviorKey", {}))
    m.opts.behavior_keys = { "" }
    check("idAICondition_Shared_HasBehaviorKey: and then it does", w:cond("idAICondition_Shared_HasBehaviorKey", {}))
    -- the state gate (FUN_140a106c0): a keyed state is valid on an empty list, and on a list only with one of its keys
    local inst = { def = { params = {} }, state = nil }
    m.opts.behavior_keys = nil
    check("a keyed state can be entered when the AI's list is empty",
          m:can_enter(w.e, inst, { name = "x", params = { behaviorKeys = { "melee" } } }) == true)
    m.opts.behavior_keys = { "movement" }
    check("a keyed state cannot be entered when the list holds none of its keys",
          m:can_enter(w.e, inst, { name = "x", params = { behaviorKeys = { "melee" } } }) == false)
    check("and can when it holds one", m:can_enter(w.e, inst, { name = "x", params = { behaviorKeys = { "melee", "movement" } } }) == true)
    m.root, m.opts.behavior_keys = saved_root, saved_keys
  end

  -- PathDistance (FUN_1407d88e0): no move -> false before the inversion; else the remaining path in
  -- distanceRange (metres in the decl, min 0, max 9.755 by default); the Arachnotron's maxRange 3 with
  -- invertLogic passes when the remaining path is more than 3 m (the inversion is the evaluator's)
  do
    local w4 = world()
    w4:place(20, 0)
    local pd = { distanceRange = { maxRange = 3 } }
    check("idAICondition_Shared_PathDistance: no move in progress is false", not w4:cond("idAICondition_Shared_PathDistance", pd))
    w4.A.move_to(w4.e, { x = 2 * UPM, y = 0, z = 0 })
    w4.m.mem.__move_dest = { x = 2 * UPM, y = 0, z = 0 }
    check("idAICondition_Shared_PathDistance: a move 2 m from its goal is inside 0 .. 3 m", w4:cond("idAICondition_Shared_PathDistance", pd))
    local entity = setmetatable({}, { __index = function(_, key) error("invalid entity field: " .. key) end })
    local entity_pos = { x = 2 * UPM, y = 0, z = 0 }
    local position = w4.A.position
    w4.A.position = function(t)
      if t == entity then return entity_pos end
      return position(t)
    end
    w4.m.mem.__move_dest = entity
    check("PathDistance accepts a pursued entity", w4:cond("idAICondition_Shared_PathDistance", pd))
    entity_pos.x = 5 * UPM
    check("PathDistance follows the moving entity", not w4:cond("idAICondition_Shared_PathDistance", pd))
    entity_pos = nil
    check("PathDistance handles a removed goal", not w4:cond("idAICondition_Shared_PathDistance", pd))
    w4.A.position = position
    w4.m.mem.__move_dest = { x = 5 * UPM, y = 0, z = 0 }
    check("idAICondition_Shared_PathDistance: a move 5 m from its goal is outside 0 .. 3 m", not w4:cond("idAICondition_Shared_PathDistance", pd))
    w4.m.mem.__move_dest = { x = 9 * UPM, y = 0, z = 0 }
    local inside = w4:cond("idAICondition_Shared_PathDistance", {})
    w4.m.mem.__move_dest = { x = 11 * UPM, y = 0, z = 0 }
    check("idAICondition_Shared_PathDistance: the default maximum is 9.755 m", inside and not w4:cond("idAICondition_Shared_PathDistance", {}))
    w4.m.mem.__move_dest = { x = 5 * UPM, y = 0, z = 0 }
    check("idAICondition_Shared_PathDistance: minRange 6 m excludes a 5 m remainder",
          not w4:cond("idAICondition_Shared_PathDistance", { distanceRange = { minRange = 6, maxRange = 20 } }))
    w4.A.move_remaining = function() return 1 * UPM end
    check("idAICondition_Shared_PathDistance: the adapter's move_remaining is the path length", w4:cond("idAICondition_Shared_PathDistance", pd))
    w4.A.move_remaining = function() return nil end
    check("idAICondition_Shared_PathDistance: and nil from it means no move", not w4:cond("idAICondition_Shared_PathDistance", pd))
    -- as the Arachnotron's requiredCondition (invertLogic): passes with no move or a path beyond 3 m
    w4.sim.goal = nil
    local c = { class = "idAICondition_Shared_PathDistance", params = { invertLogic = true, distanceRange = { maxRange = 3 } } }
    w4.A.move_remaining = nil
    check("PathDistance with invertLogic passes when no move is in progress", w4.m:check_condition(w4:ctx(), c))
  end

  check("idAICondition_Shared_IsAllowedToHandleIncomingProjectiles: allowed at the start",
        w:cond("idAICondition_Shared_IsAllowedToHandleIncomingProjectiles"))
  w:snip("idAISnippet_Shared_SetAllowedToHandleIncomingProjectiles", { allowed = false })
  local off = not w:cond("idAICondition_Shared_IsAllowedToHandleIncomingProjectiles")
  w:snip("idAISnippet_Shared_SetAllowedToHandleIncomingProjectiles", {})
  check("SetAllowedToHandleIncomingProjectiles: allowed = false turns it off, the parameter omitted turns it on",
        off and w:cond("idAICondition_Shared_IsAllowedToHandleIncomingProjectiles"))

  check("idAICondition_Shared_HasContextFlags: none held at the start",
        not w:cond("idAICondition_Shared_HasContextFlags", { contextFlags = "AICONTEXT_HANGOUT" }))
  w.m.mem.__context = { AICONTEXT_HANGOUT = true }
  check("idAICondition_Shared_HasContextFlags: held once the context has it",
        w:cond("idAICondition_Shared_HasContextFlags", { contextFlags = "AICONTEXT_HANGOUT" }) and
        not w:cond("idAICondition_Shared_HasContextFlags", { contextFlags = "AICONTEXT_HANGOUT AICONTEXT_OTHER" }))

  local tk = { AITOKEN_HANGOUT_HEAVY = { { difficulty = 0, max = 1, cooldown = 5 } } }
  local w2 = world({ tokens = tk })
  check("idAICondition_Shared_TokensAvailable: a token with room",
        w2:cond("idAICondition_Shared_TokensAvailable", { tokens = { "AITOKEN_HANGOUT_HEAVY" }, checkReserved = true }))
  fsm.token_reserve({ opts = { tokens = tk, difficulty = 1 } }, "AITOKEN_HANGOUT_HEAVY", false)       -- another demon takes the only place
  check("idAICondition_Shared_TokensAvailable: a full token is not available",
        not w2:cond("idAICondition_Shared_TokensAvailable", { tokens = { "AITOKEN_HANGOUT_HEAVY" } }))

  check("idAICondition_Shared_IsPlayingTraversalAnim: none without a traversal source",
        not w:cond("idAICondition_Shared_IsPlayingTraversalAnim"))
  w.A.traversal_playing = function() return true end
  check("idAICondition_Shared_IsPlayingTraversalAnim: the adapter's traversal_playing",
        w:cond("idAICondition_Shared_IsPlayingTraversalAnim") and w:cond("Shared_IsPlayingTraversalAnim") == "TRANSCODE_YES")
  w.A.traversal_playing = function() return false end
  check("Shared_IsPlayingTraversalAnim (the transition type) is the same test", w:cond("Shared_IsPlayingTraversalAnim") == "TRANSCODE_NO")
end

-- HasTempMemoryKey: a counting key that ran out no longer counts (Arachnotron beam loop)
do
  local w = world()
  check("HasTempMemoryKey: a missing key is not held", not w:cond("idAICondition_Shared_HasTempMemoryKey", { keyName = "beamShotsLeft" }))
  w.m.mem.beamShotsLeft = 2
  local held = w:cond("idAICondition_Shared_HasTempMemoryKey", { keyName = "beamShotsLeft" })
  w.m.mem.beamShotsLeft = 0
  check("HasTempMemoryKey: a counting key is held above zero and not at zero",
        held and not w:cond("idAICondition_Shared_HasTempMemoryKey", { keyName = "beamShotsLeft" }))
  -- FUN_1407d6f30 with the constructor's acceptGreaterThan true (FUN_1421a6630): keyValue or more (the Tyrant's use)
  w.m.mem.combo_count = 3
  check("HasTempMemoryKey: keyValue or more passes by default (acceptGreaterThan true), less does not",
        w:cond("idAICondition_Shared_HasTempMemoryKey", { keyName = "combo_count", keyValue = 3 }) and
        w:cond("idAICondition_Shared_HasTempMemoryKey", { keyName = "combo_count", keyValue = 2 }) and
        not w:cond("idAICondition_Shared_HasTempMemoryKey", { keyName = "combo_count", keyValue = 4 }))
  check("HasTempMemoryKey: acceptGreaterThan false is equality",
        not w:cond("idAICondition_Shared_HasTempMemoryKey", { keyName = "combo_count", keyValue = 2, acceptGreaterThan = false }))
end

-- ---- transitions ----
do
  local w = world()
  w:place(20, 0)
  -- Shared_AnimFinished
  w.A.animation_state(w.e, "animweb/x/idle", "animweb/x/into")
  check("Shared_AnimFinished: no while the requested clip plays", not w:cond("Shared_AnimFinished"))
  w.sim:tick(5)
  check("Shared_AnimFinished: yes once it has reached its destination", w:cond("Shared_AnimFinished") == true)

  -- Shared_MoveFailedAny
  check("Shared_MoveFailedAny: no without an adapter answer", not w:cond("Shared_MoveFailedAny"))
  w.A.move_failed = function() return true end
  check("Shared_MoveFailedAny: the adapter's move_failed", w:cond("Shared_MoveFailedAny") == true)
  w.A.move_failed = function() return false end
  check("Shared_MoveFailedAny: a move that did not fail", not w:cond("Shared_MoveFailedAny"))

  -- Shared_ShouldTurn (FUN_140a094a0): checkAllowCancelAttack (default true) gates it; a HORIZONTAL dot
  -- (x, y of unit(enemy - ai) . forward) against minDot, default minThrowDot; below it SHOULD_TURN.
  local TURN = "TRANSCODE_SHOULD_TURN"
  w:place(20, 40)
  check("Shared_ShouldTurn: an enemy 40 degrees off (dot 0.77) is inside the minDot 0.3 cone", not w:cond("Shared_ShouldTurn", { minDot = 0.3 }))
  w:place(20, 100)
  check("Shared_ShouldTurn: an enemy 100 degrees off (dot -0.17) needs a turn",
        w:cond("Shared_ShouldTurn", { minDot = 0.3, checkAllowCancelAttack = false }) == TURN)
  w:place(20, -100)
  check("Shared_ShouldTurn: and to the right as well", w:cond("Shared_ShouldTurn", { minDot = 0.3 }) == TURN)
  -- horizontal only: dead ahead but 10 m up at 10 m out, unit(enemy - ai) = (0.707, 0, 0.707), forward (1, 0, 0): dot 0.707
  w:place(10, 0, 10)
  check("Shared_ShouldTurn: the dot is horizontal: dead ahead and 45 degrees up is 0.707, below minDot 0.8",
        w:cond("Shared_ShouldTurn", { minDot = 0.8 }) == TURN)
  check("Shared_ShouldTurn: and above minDot 0.6", not w:cond("Shared_ShouldTurn", { minDot = 0.6 }))
  w.A.forward = function() return { x = 1, y = 0, z = 0 } end
  check("Shared_ShouldTurn: the same answer from the adapter's forward vector",
        w:cond("Shared_ShouldTurn", { minDot = 0.8 }) == TURN and not w:cond("Shared_ShouldTurn", { minDot = 0.6 }))
  w.A.forward = nil
  -- the AllowCancelAttack gate
  w:place(20, 100)
  w.m.mem.__attack_in_progress = true
  check("Shared_ShouldTurn: not while an attack cannot be cancelled (checkAllowCancelAttack defaults to true)",
        not w:cond("Shared_ShouldTurn", { minDot = 0.3 }))
  check("Shared_ShouldTurn: checkAllowCancelAttack = false skips the gate",
        w:cond("Shared_ShouldTurn", { minDot = 0.3, checkAllowCancelAttack = false }) == TURN)
  w.m.mem.__attack_in_progress = nil
  w.A.allow_cancel_attack = function() return false end
  check("Shared_ShouldTurn: the adapter's allow_cancel_attack is the flag", not w:cond("Shared_ShouldTurn", { minDot = 0.3 }))
  w.A.allow_cancel_attack = function() return true end
  check("Shared_ShouldTurn: and once it allows the turn answers", w:cond("Shared_ShouldTurn", { minDot = 0.3 }) == TURN)
  w.A.allow_cancel_attack = nil
  -- the default threshold: minDot omitted (-2.0, below -1) means the behavior def's minThrowDot
  w.cls.cfg.min_throw_dot = 0.5
  w:place(20, 55)
  check("Shared_ShouldTurn: minDot absent takes minThrowDot: 55 degrees (dot 0.57) is not below 0.5", not w:cond("Shared_ShouldTurn", {}))
  w:place(20, 70)
  check("Shared_ShouldTurn: minDot absent takes minThrowDot: 70 degrees (dot 0.34) is below 0.5", w:cond("Shared_ShouldTurn", {}) == TURN)
  w:place(20, 70)
  check("Shared_ShouldTurn: an explicit minDot wins over minThrowDot", not w:cond("Shared_ShouldTurn", { minDot = 0.2 }))
  w.cls.cfg.min_throw_dot = nil
  w.sim.has_enemy = false
  check("Shared_ShouldTurn: no enemy, no turn", not w:cond("Shared_ShouldTurn", { minDot = 0.3 }))
  w.sim.has_enemy = true

  -- ATRON_UseGrenades (FUN_140a1ca00, FUN_1408fcbf0): the enemy has stayed within the radius of its
  -- sampled position for enemyMoveIntervalToTrigger (2.5 s): PERFORM_ACTION, else NO
  do
    local g = world()
    g:place(20, 0)
    local function samples(secs) for _ = 1, math.floor(secs * 10 + 0.5) do g.sim:tick(0.1); g.cls.tick(g.m, g.e, 0.1) end end
    check("ATRON_UseGrenades: no enemy history yet: NO", g:cond("ATRON_UseGrenades") == "TRANSCODE_NO")
    samples(1)
    check("ATRON_UseGrenades: an enemy seen standing for 1 s is not enough", g:cond("ATRON_UseGrenades") == "TRANSCODE_NO")
    samples(2)
    check("ATRON_UseGrenades: standing for 3 s (a sample older than 2.5 s, the younger ones in the radius): PERFORM_ACTION",
          g:cond("ATRON_UseGrenades") == "TRANSCODE_PERFORM_ACTION")
    g.sim.enemy_ent.pos.x = g.sim.enemy_ent.pos.x + 5 * UPM      -- 5 m, beyond the 2 m radius
    samples(0.5)
    check("ATRON_UseGrenades: the enemy moved outside the radius: NO", g:cond("ATRON_UseGrenades") == "TRANSCODE_NO")
    samples(3)
    check("ATRON_UseGrenades: and again PERFORM_ACTION once it has stood at the new place for the interval",
          g:cond("ATRON_UseGrenades") == "TRANSCODE_PERFORM_ACTION")
    check("ATRON_UseGrenades: the history is a ring of 32 samples", g.m.mem.__enemy_samples.n == 32, g.m.mem.__enemy_samples.n)
    g.sim.enemy_ent.pos.x = g.sim.enemy_ent.pos.x + 1 * UPM       -- 1 m, inside the radius
    samples(0.3)
    check("ATRON_UseGrenades: a small move inside the radius does not reset the wait", g:cond("ATRON_UseGrenades") == "TRANSCODE_PERFORM_ACTION")
    g.cls.cfg.grenade_launcher = nil
    check("ATRON_UseGrenades: no Arachnotron component: NO", g:cond("ATRON_UseGrenades") == "TRANSCODE_NO")
    g.cls.cfg.grenade_launcher = { enemyMoveIntervalToTrigger = 5, radius = 78 }
    check("ATRON_UseGrenades: a longer interval is read from the component's info", g:cond("ATRON_UseGrenades") == "TRANSCODE_NO")
    g.sim.has_enemy = false
    check("ATRON_UseGrenades: no enemy: NO", g:cond("ATRON_UseGrenades") == "TRANSCODE_NO")
  end

  -- OC_ShouldMegaBeam (FUN_140a2ac90): front half-space, seen within 1000 ms, visible from the muzzle
  -- (unless simple targeting), within the positioning parms' maxDistanceFromEnemy x scale: YES
  do
    local b = world()
    b:place(20, 0)
    local YES = "TRANSCODE_YES"
    check("OC_ShouldMegaBeam: an enemy ahead, in view, in range of no limit: YES", b:cond("OC_ShouldMegaBeam") == YES)
    b:place(20, 150)
    check("OC_ShouldMegaBeam: an enemy behind (outside the front half-space): none", not b:cond("OC_ShouldMegaBeam"))
    b:place(20, 85)
    check("OC_ShouldMegaBeam: 85 degrees off is still in the front half-space", b:cond("OC_ShouldMegaBeam") == YES)
    b:place(20, 0)
    b.cls.cfg.simple_targeting = true
    b.sim.visible = false
    b.sim:tick(0.5)
    check("OC_ShouldMegaBeam: seen 0.5 s ago counts as seen within 1000 ms (simple targeting skips the muzzle test)", b:cond("OC_ShouldMegaBeam") == YES)
    b.sim:tick(0.6)
    check("OC_ShouldMegaBeam: not seen for 1.1 s: none", not b:cond("OC_ShouldMegaBeam"))
    b.sim.visible = true
    b.A.can_see_from = function() return false end
    check("OC_ShouldMegaBeam: simple targeting: the muzzle's view is not asked", b:cond("OC_ShouldMegaBeam") == YES)
    b.cls.cfg.simple_targeting = false
    check("OC_ShouldMegaBeam: otherwise the target must be visible from the muzzle: none", not b:cond("OC_ShouldMegaBeam"))
    b.A.can_see_from = function(e, t, tag) return tag == "muzzlereference" end
    check("OC_ShouldMegaBeam: visible from the muzzle: YES", b:cond("OC_ShouldMegaBeam") == YES)
    b.cls.cfg.positioning = { maxDistanceFromEnemy = 15 * UPM }
    check("OC_ShouldMegaBeam: the enemy beyond maxDistanceFromEnemy (15 m < 20 m): none", not b:cond("OC_ShouldMegaBeam"))
    b.cls.cfg.role_scale = 2
    check("OC_ShouldMegaBeam: the role scale multiplies it (30 m): YES", b:cond("OC_ShouldMegaBeam") == YES)
    b.sim.has_enemy = false
    check("OC_ShouldMegaBeam: no enemy: none", not b:cond("OC_ShouldMegaBeam"))
  end

  -- OC_ShouldRage (FUN_140a2b2c0): an AI with no rage configuration never answers (the Arachnotron's case)
  do
    local r = world()
    r:place(20, 0)
    r.A.wants_rage = function() return "taunt" end
    check("OC_ShouldRage: the Arachnotron has no rage configuration: none even when the adapter says it wants to taunt", not r:cond("OC_ShouldRage", {}))
    r.cls.cfg.rage = {}
    check("OC_ShouldRage: with a rage configuration, WantsToTauntRage answers OC_SHOULD_TAUNT_RAGE",
          r:cond("OC_ShouldRage", {}) == "TRANSCODE_OC_SHOULD_TAUNT_RAGE")
    r.A.wants_rage = function() return "angry" end
    check("OC_ShouldRage: and WantsToAngryRage OC_SHOULD_ANGRY_RAGE", r:cond("OC_ShouldRage", {}) == "TRANSCODE_OC_SHOULD_ANGRY_RAGE")
    r.A.wants_rage = function() return nil end
    check("OC_ShouldRage: neither: none", not r:cond("OC_ShouldRage", {}))
    r.A.wants_rage = function() return "angry" end
    r:place(20, 90)
    check("OC_ShouldRage: the facing check (dot below 0.707): none", not r:cond("OC_ShouldRage", {}))
    check("OC_ShouldRage: the facing check off", r:cond("OC_ShouldRage", { checkFacing = false }) == "TRANSCODE_OC_SHOULD_ANGRY_RAGE")
  end

  -- Shared_HasValidMinorPositions (FUN_140a02810): no enemy YES; any node with the enemy's silhouette
  -- visible in [0.5, 1.0]: YES, else NO (the link repos_checks -> bad_vis fires on NO)
  do
    local v = world()
    v:place(20, 0)
    check("Shared_HasValidMinorPositions: without a position set the line of sight stands in: seen is YES",
          v:cond("Shared_HasValidMinorPositions", {}) == "TRANSCODE_YES")
    v.sim.visible = false
    check("Shared_HasValidMinorPositions: not seen is NO (bad_vis)", v:cond("Shared_HasValidMinorPositions", {}) == "TRANSCODE_NO")
    local got
    v.A.has_minor_positions = function(e, t, q) got = q; return false end
    check("Shared_HasValidMinorPositions: the adapter's query answers NO when no node serves", v:cond("Shared_HasValidMinorPositions", {}) == "TRANSCODE_NO")
    check("Shared_HasValidMinorPositions: the query carries the engine's defaults (0.5, 1.0, attack positions allowed, any cover)",
          got.min == 0.5 and got.max == 1.0 and got.allow_attack == true and got.current_cover_only == false)
    v.A.has_minor_positions = function() return true end
    check("Shared_HasValidMinorPositions: and YES when one does", v:cond("Shared_HasValidMinorPositions", { minSilhouetteVisibility = 0.7 }) == "TRANSCODE_YES")
    v.sim.has_enemy = false
    check("Shared_HasValidMinorPositions: no enemy: YES (code 8)", v:cond("Shared_HasValidMinorPositions", {}) == "TRANSCODE_YES")
  end

  -- Shared_LowLevelStrategy (FUN_140a03000): Eternal's chooser (FUN_1407b1cf0) against strategyList
  do
    local s = world()
    s:place(20, 0)
    local P = { strategyList = { "STRAT_COVERED_FIRE" } }
    local now = s.sim.t
    check("Shared_LowLevelStrategy: a target in view and nothing at it: FULL_FIRE, not covered fire",
          not s:cond("Shared_LowLevelStrategy", P) and classes_mod.low_level_strategy(s:ctx()) == "STRAT_FULL_FIRE")
    s.m.mem.__last_aimed_at = now - 1
    check("Shared_LowLevelStrategy: aimed at a second ago with the target in view: COVERED_FIRE (PERFORM_ACTION)",
          s:cond("Shared_LowLevelStrategy", P) == "TRANSCODE_PERFORM_ACTION")
    s.m.mem.__last_damage = now - 1
    check("Shared_LowLevelStrategy: damaged a second ago: HOLD_FIRE", classes_mod.low_level_strategy(s:ctx()) == "STRAT_HOLD_FIRE")
    s.m.mem.__last_damage = now - 3
    s.sim.visible = false
    s.m.mem.__last_seen = now - 6
    check("Shared_LowLevelStrategy: the target unseen 6 s and aimed at: PEEK_ONLY", classes_mod.low_level_strategy(s:ctx()) == "STRAT_PEEK_ONLY")
    s.m.mem.__last_aimed_at = nil
    check("Shared_LowLevelStrategy: unseen and nothing at it: FULL_FIRE", classes_mod.low_level_strategy(s:ctx()) == "STRAT_FULL_FIRE")
    s.sim.aware = "AIAWARE_SUSPECTED"
    check("Shared_LowLevelStrategy: a target held below CONFIRMED: FULL_FIRE", classes_mod.low_level_strategy(s:ctx()) == "STRAT_FULL_FIRE")
    check("Shared_LowLevelStrategy: no warning", s:warned("Shared_LowLevelStrategy") == 0)
  end
  -- the override snippets (FUN_140880320, FUN_14087e4f0, FUN_140882300, FUN_14087e510)
  do
    local o = world()
    o:place(20, 0)
    local IDLE = "animweb/characters/monsters/arachnotron/cannon_combat/gatling_cycle"
    o:snip("idAISnippet_Shared_OverrideIdleAnim", { idleAnim = IDLE })
    check("OverrideIdleAnim: a valid idleAnim becomes the override idle state", o.m.mem.__idle_override == IDLE)
    o:snip("idAISnippet_Shared_ClearOverrideIdleState")
    check("ClearOverrideIdleState: clears it", o.m.mem.__idle_override == nil)
    o:snip("idAISnippet_Shared_OverrideIdleAnim", { idleAnim = IDLE })
    o:snip("idAISnippet_Shared_OverrideIdleAnim", { idleAnim = "" })
    check("OverrideIdleAnim: an invalid (empty) idleAnim clears it", o.m.mem.__idle_override == nil)
    o:snip("idAISnippet_Shared_OverrideIdleAnim", { idleAnim = IDLE })
    o.sim.anim = nil
    local S = o.cls.actions.states
    S.idShared_IdleStage.enter(o:ctx(), { stageModifiers = {} })
    check("an idle stage with an override set asks for the override node (the idle the demon returns to)", o.sim.anim and o.sim.anim.dest == IDLE)
    local told = {}
    o.A.idle_override = function(e, node) told[#told + 1] = node or "nil" end
    o:snip("idAISnippet_Shared_ClearOverrideIdleState")
    check("the adapter's idle_override is told of the override and its clearing", told[1] == "nil")
    o.A.idle_override = nil

    check("the ranged attack speed starts at 190.48", o.cls.ranged_attack_speed(o.m) == 190.48)
    o:snip("idAISnippet_Shared_SetOverrideRangedAttackSpeed", { overrideRangedAttackSpeed = 9999 })
    check("SetOverrideRangedAttackSpeed: a value above 0 replaces it", o.cls.ranged_attack_speed(o.m) == 9999)
    o:snip("idAISnippet_Shared_SetOverrideRangedAttackSpeed", {})
    check("SetOverrideRangedAttackSpeed: the decl default -1 changes nothing", o.cls.ranged_attack_speed(o.m) == 9999)
    o:snip("idAISnippet_Shared_ClearOverrideRangedAttackSpeed")
    check("ClearOverrideRangedAttackSpeed: back to the current value", o.cls.ranged_attack_speed(o.m) == 190.48 and o.m.mem.__ranged_attack_speed_override == -1.0)
  end
end

do
  -- Shared_WebNodeHasCustomFlags (FUN_140a0d420, FUN_1407db040), from cfg.node_flags and from the adapter:
  -- excludeFlags & mask -> NO; requiredFlags & mask -> YES (ONE required flag is enough); else none
  local W = "animweb/characters/monsters/arachnotron/cannon_combat/"
  if ATTACKGRAPH then
    local w = world({flags_everywhere=true})
    w.A.current_animation = function() return W .. "grenade_cycle" end
    check("the attack graph owns the grenade cycle even when its web flags permit an idle turn",
          not classes_mod.body_free(w:ctx()))
    w.A.current_animation = function() return W .. "idle" end
    check("the source idle cycle permits a turn", classes_mod.body_free(w:ctx()))
  end
  local w = world({ node_flags = { [W .. "walk"] = "AW_CF_MOVE_CYCLE", [W .. "idle"] = { "AW_CF_IDLE_CYCLE" },
                                   [W .. "both"] = "AW_CF_MOVE_CYCLE AW_CF_IDLE_CYCLE" } })
  w.A.force_animation(w.e, W .. "walk")
  w.sim:tick(5)
  check("Shared_WebNodeHasCustomFlags: the node's own flag is held",
        w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_MOVE_CYCLE" }) == "TRANSCODE_YES")
  check("Shared_WebNodeHasCustomFlags: another node's flag is not",
        not w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_IDLE_CYCLE" }))
  check("Shared_WebNodeHasCustomFlags: ONE of the required flags suffices (any, not all)",
        w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_MOVE_CYCLE AW_CF_IDLE_CYCLE" }) == "TRANSCODE_YES")
  check("Shared_WebNodeHasCustomFlags: an excluded flag on the node answers NO",
        w:cond("Shared_WebNodeHasCustomFlags", { excludeFlags = "AW_CF_MOVE_CYCLE" }) == "TRANSCODE_NO")
  check("Shared_WebNodeHasCustomFlags: the exclusion wins over a required flag",
        w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_MOVE_CYCLE", excludeFlags = "AW_CF_MOVE_CYCLE" }) == "TRANSCODE_NO")
  check("Shared_WebNodeHasCustomFlags: an excluded flag the node lacks changes nothing",
        w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_MOVE_CYCLE", excludeFlags = "AW_CF_IDLE_CYCLE" }) == "TRANSCODE_YES")
  check("Shared_WebNodeHasCustomFlags: neither list matching: no answer",
        not w:cond("Shared_WebNodeHasCustomFlags", { excludeFlags = "AW_CF_IDLE_CYCLE" }) and not w:cond("Shared_WebNodeHasCustomFlags", {}))
  check("Shared_WebNodeHasCustomFlags: the condition twin answers a plain yes or no",
        w:cond("idAICondition_Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_MOVE_CYCLE" }) == true
        and w:cond("idAICondition_Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_IDLE_CYCLE" }) == false
        and w:cond("idAICondition_Shared_WebNodeHasCustomFlags", { excludeFlags = "AW_CF_MOVE_CYCLE" }) == false)
  w.A.force_animation(w.e, W .. "idle")
  w.sim:tick(5)
  check("Shared_WebNodeHasCustomFlags: a list of flags, and the node playing now",
        w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_IDLE_CYCLE" }) == "TRANSCODE_YES")
  w.A.anim_custom_flags = function() return "AW_CF_MOVE_CYCLE" end
  check("Shared_WebNodeHasCustomFlags: the adapter's anim_custom_flags wins",
        w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_MOVE_CYCLE" }) == "TRANSCODE_YES")
  -- as a graph link: a link with transCode YES takes a YES, not the NO of an excluded flag
  local yes_link = { transCode = "TRANSCODE_YES" }
  check("Shared_WebNodeHasCustomFlags: a link wanting YES does not take the NO of an exclusion",
        fsm.match_code(yes_link, w:cond("Shared_WebNodeHasCustomFlags", { excludeFlags = "AW_CF_MOVE_CYCLE" })) == false
        and fsm.match_code(yes_link, w:cond("Shared_WebNodeHasCustomFlags", { requiredFlags = "AW_CF_MOVE_CYCLE" })) == true)
end

do
  -- idOpenCombat_MegaBeam (FUN_140a27730 / FUN_140a28800 / FUN_140a283f0), the decl of cb_beam:
  -- aim 0.2 s -> charge 0.4 s -> fire 0.5 s, abort 0.6 s
  local P = { usesFireControl = true, weaponIndex = -1, aimTime = { value = 0.2 }, chargeTime = { value = 0.4 },
              fireTime = { value = 0.5 }, abortTime = { value = 0.6 }, bindTagName = "muzzlereference",
              intoNode = "animweb/x/chargeshot_into", aimNode = "animweb/x/chargeshot_aim_hold",
              fireNode = "animweb/x/chargeshot_shot", holdNode = "animweb/x/chargeshot_cycle" }
  local function beam_world(angle)
    local b = world()
    b.cls.cfg.targeting = { edit = { laserPinpoint_ribbonDecl = "sample/sight" } }
    b:place(20, angle or 0)
    b.sim.anim_len[P.intoNode] = 0.3
    b.sim.anim_len[P.fireNode] = 0.2
    return b
  end
  local function run_state(b, secs)
    local S = b.cls.actions.states.idOpenCombat_MegaBeam
    local log = { phase = {} }
    local t0 = b.sim.t
    S.enter(b:ctx(), P)
    for _ = 1, math.floor(secs * 60 + 0.5) do
      b.sim:tick(1 / 60)
      S.update(b:ctx(), P)
      local ph = b.m.mem.__mb and b.m.mem.__mb.phase or nil
      if ph and log.phase[ph] == nil then log.phase[ph] = b.sim.t - t0 end
      if S.finished(b:ctx(), P) and not log.done then log.done = b.sim.t - t0 end
    end
    return S, log
  end
  local b = beam_world(0)
  local S = b.cls.actions.states.idOpenCombat_MegaBeam
  S.enter(b:ctx(), P)
  check("the state adds the authored muzzle sight but leaves it off until an enable",
        b.sim.lasers[P.bindTagName] and b.A.laser_active(b.sim.me, P.bindTagName) == false)
  check("idOpenCombat_MegaBeam: entering plays the intoNode toward the aim node, sets the idle override and focuses the enemy",
        b.sim.anim and b.sim.anim.via == P.intoNode and b.sim.anim.dest == P.aimNode and b.m.mem.__idle_override == P.intoNode
        and b.sim.focus == b.t)
  check("idOpenCombat_MegaBeam: not finished at the start", not S.finished(b:ctx(), P))
  local b2 = beam_world(0)
  local _, log = run_state(b2, 2)
  check("idOpenCombat_MegaBeam: the aim phase starts at once, the charge after aimTime (0.2 s)", log.phase[1] ~= nil and log.phase[1] < 0.05 and math.abs(log.phase[2] - 0.2) < 0.05,
        log.phase[2])
  check("idOpenCombat_MegaBeam: the fire phase starts chargeTime (0.4 s) after the charge", math.abs(log.phase[3] - 0.6) < 0.05, log.phase[3])
  check("idOpenCombat_MegaBeam: it is finished fireTime (0.5 s) after the fire phase starts", log.done and math.abs(log.done - 1.1) < 0.1, log.done)
  check("idOpenCombat_MegaBeam: the beam is fired once by the fire control (trigger pulled once, in the fire phase), mega_beam_complete is set",
        #b2.sim.trigger_pulls == 1 and math.abs(b2.sim.trigger_pulls[1] - 100 - 0.6) < 0.05 and b2.m.mem.mega_beam_complete == true, #b2.sim.trigger_pulls)
  check("idOpenCombat_MegaBeam: the fire phase plays the fireNode into the holdNode and the holdNode is the idle override",
        b2.sim.anim and b2.sim.anim.dest == P.holdNode and b2.sim.anim.via == P.fireNode and b2.m.mem.__idle_override == P.holdNode)
  b2.cls.actions.states.idOpenCombat_MegaBeam.exit(b2:ctx(), P)
  check("the charge state removes the muzzle sight on exit", not b2.sim.lasers[P.bindTagName])
  check("idOpenCombat_MegaBeam: exit clears the override and the phase record", b2.m.mem.__idle_override == nil and b2.m.mem.__mb == nil)
  -- the muzzle off the target: it waits, then aborts once abortTime has run out and the aim node has finished
  local b3 = beam_world(120)
  local _, log3 = run_state(b3, 2)
  check("idOpenCombat_MegaBeam: with the muzzle off the target it never charges, and ends at abortTime (0.6 s) once the aim node has finished",
        log3.phase[2] == nil and log3.done and log3.done >= 0.6 and log3.done < 0.7 and #b3.sim.trigger_pulls == 0 and b3.m.mem.mega_beam_complete == nil, log3.done)
  local b4 = beam_world(120)
  b4.sim.anim_len[P.intoNode] = 9
  local _, log4 = run_state(b4, 2)
  check("idOpenCombat_MegaBeam: the abort needs the aim node finished: while it plays the state waits", log4.done == nil)
  -- the force flag skips the aim wait and the charge wait
  local b5 = beam_world(120)
  b5.m.mem.mega_beam_force_fire = true
  local _, log5 = run_state(b5, 1)
  check("idOpenCombat_MegaBeam: the force flag does not charge a muzzle that is off the target",
        log5.phase[2] == nil and #b5.sim.trigger_pulls == 0)
  local b6 = beam_world(0)
  b6.m.mem.mega_beam_force_fire = true
  local _, log6 = run_state(b6, 1)
  check("idOpenCombat_MegaBeam: mega_beam_force_fire skips the aim and charge waits (fire phase within a few frames)",
        log6.phase[3] ~= nil and log6.phase[3] < 0.1, log6.phase[3])
  -- Without fire control the clip must first switch on the named laser.
  local b7 = beam_world(0)
  local clip = {}
  for k,v in pairs(P) do clip[k] = v end
  clip.usesFireControl = false
  S = b7.cls.actions.states.idOpenCombat_MegaBeam
  S.enter(b7:ctx(), clip)
  S.update(b7:ctx(), clip)
  check("the unlit authored sight holds phase zero", b7.m.mem.__mb.phase == 0)
  b7.A.laser_state(b7.sim.me, clip.bindTagName, true)
  S.update(b7:ctx(), clip)
  check("the clip's enable allows the aim timer to begin", b7.m.mem.__mb.phase == 1)
  S.exit(b7:ctx(), clip)
  local b8 = beam_world(0)
  run_state(b8, .02)
  check("fire control enables the state sight", b8.A.laser_active(b8.sim.me, P.bindTagName) == true)
  local b9 = beam_world(0)
  b9.cls.cfg.targeting = { edit = {} }
  run_state(b9, .02)
  check("a targeter with no requested ribbon adds no sight and continues", not b9.sim.lasers[P.bindTagName]
        and b9.m.mem.__mb.phase == 1)
  local custom = beam_world(0)
  custom.cls.cfg.targeting = { edit = {} }
  custom.A.fire_control_ready = function() return false end
  run_state(custom, .02)
  check("an adapter that supplies its own fire-control gate can still wait without a sight", custom.m.mem.__mb.phase == 0)
  local b10 = beam_world(0)
  local no_tag = {}
  for k,v in pairs(P) do if k ~= "bindTagName" then no_tag[k] = v end end
  S = b10.cls.actions.states.idOpenCombat_MegaBeam
  S.enter(b10:ctx(), no_tag)
  check("a state with no named tag creates no muzzle sight", next(b10.sim.lasers) == nil)
  -- the graph: the beam state ends through Shared_WorkTransCode (ACTION_FINISHED) and takes the beam count down
  local cb = world({ flags_everywhere = true })
  cb:place(20, 0)
  cb.m = fsm.new(graph, cb.cls.conditions, cb.cls.actions, { adapter = cb.A, now = function() return cb.sim.t end, random = cb.A.random,
                 root = "arachnotron_charge_beam_attack", strict = true, warn = function() end,
                 on_stop = function(mm, e) cb.cls.shutdown(mm, e) end })
  cb.m.mem.beamShotsLeft = 1
  local ok, err = pcall(function()
    for _ = 1, 240 do cb.sim:tick(1 / 60); cb.cls.tick(cb.m, cb.e, 1 / 60); cb.m:update(cb.e) end
  end)
  check("the charge-beam FSM runs the beam state from beamShotsLeft: cb_beam entered, one beam fired, the count run out (cb_finished removes the key)",
        ok and in_path(cb.m, "cb_beam") and in_path(cb.m, "cb_finished") and cb.m.mem.beamShotsLeft == nil and #cb.sim.trigger_pulls == 1, err or #cb.sim.trigger_pulls)
  local left_by_finish = false
  for _, r in ipairs(cb.m.path) do if r.kind == "link" and r.from == "cb_beam" and r.to == "cb_idle" then left_by_finish = true end end
  check("cb_beam leaves to cb_idle through its finished link", left_by_finish)
end

do
  -- Shared_FSMEventTransCode
  local w = world()
  local link = { transCode = "TRANSCODE_AC_IN_PAIN_LIGHT" }
  check("Shared_FSMEventTransCode: no event, no answer", not w:cond("Shared_FSMEventTransCode", {}, link))
  w.cls.fsm_event(w.m, "TRANSCODE_AC_IN_PAIN_LIGHT")
  local probe = w.cls.conditions.Shared_FSMEventTransCode(w:ctx(nil, true), {}, link)
  check("Shared_FSMEventTransCode: a CanUse probe sees the event and leaves it", probe == "TRANSCODE_AC_IN_PAIN_LIGHT" and w.m.events.fsm_event ~= nil)
  local other = w:cond("Shared_FSMEventTransCode", {}, { transCode = "TRANSCODE_MEATHOOKED" })
  check("Shared_FSMEventTransCode: a link of another code gets the code (which does not match) and leaves it",
        other == "TRANSCODE_AC_IN_PAIN_LIGHT" and w.m.events.fsm_event ~= nil)
  check("Shared_FSMEventTransCode: the matching link takes it", w:cond("Shared_FSMEventTransCode", {}, link) == "TRANSCODE_AC_IN_PAIN_LIGHT")
  check("Shared_FSMEventTransCode: and consumes it", not w:cond("Shared_FSMEventTransCode", {}, link))
  w.cls.fsm_event(w.m, "TRANSCODE_AC_IN_PAIN_LIGHT")
  w.sim:tick(1)
  check("Shared_FSMEventTransCode: an old event has lapsed", not w:cond("Shared_FSMEventTransCode", {}, link))
  w.cls.pain_event(w.m, "PAIN_FALTER_LIGHT")
  check("pain_event: a light falter raises TRANSCODE_AC_IN_PAIN_LIGHT",
        w:cond("Shared_FSMEventTransCode", {}, link) == "TRANSCODE_AC_IN_PAIN_LIGHT")
  w.cls.pain_event(w.m, "PAIN_STAGGER")
  check("pain_event: a reaction the graph has no link for raises nothing", w.m.events.fsm_event == nil)
end

do
  -- Shared_WorkTransCode: the state's work answers ACTION_FINISHED when done
  local w = world()
  local done = false
  w.cls.actions.states.__test_state = { finished = function() return done end }
  local st = { class = "__test_state", params = {} }
  check("Shared_WorkTransCode: nothing while the state's work runs", not w:cond("Shared_WorkTransCode", {}, nil, st))
  done = true
  check("Shared_WorkTransCode: ACTION_FINISHED when it is done", w:cond("Shared_WorkTransCode", {}, nil, st) == "TRANSCODE_ACTION_FINISHED")
  check("Shared_WorkTransCode: a state class without a finish answers nothing",
        not w:cond("Shared_WorkTransCode", {}, nil, { class = "idShared_Passthrough", params = {} }))
end

-- ---- states ----
do
  local w = world()
  w:place(20, 0)
  local S = w.cls.actions.states
  S.idShared_Default.enter(w:ctx(), { focusOnEnemy = true, animwebSubweb = "AISUBWEB_COMBAT" })
  check("idShared_Default: focusOnEnemy focuses the enemy", w.sim.focus == w.t)
  w.sim.focus = nil
  S.idShared_Default.enter(w:ctx(), {})
  check("idShared_Default: without focusOnEnemy nothing is focused", w.sim.focus == nil)

  check("idShared_Passthrough: a state with no work and not resolved in the evaluation that enters it",
        next(S.idShared_Passthrough) == nil and not w.m:is_immediate({ class = "idShared_Passthrough" }) and
        w.m:is_immediate({ class = "idShared_Passthrough_Immediate" }))

  w.A.animation_state(w.e, "animweb/x/idle", "animweb/x/into")
  check("idShared_LightFalter: not done while the demon's animation plays", not S.idShared_LightFalter.finished(w:ctx(), {}))
  w.sim:tick(5)
  check("idShared_LightFalter: done when it has finished", S.idShared_LightFalter.finished(w:ctx(), {}) == true)
  check("idShared_LightFalter: the state itself starts no animation (animAction = false: no enter work)",
        S.idShared_LightFalter.enter == nil)
end

-- ---- snippets ----
do
  local w = world()
  w:place(20, 0)
  w:snip("idAISnippet_ATRON_SetNumBeamShots")
  check("ATRON_SetNumBeamShots: the component's beamShotRange (3 .. 3) gives 3", w.m.mem.beamShotsLeft == 3, w.m.mem.beamShotsLeft)
  local w2 = world()
  w2.cls.cfg.beam_shot_range = { minRange = 2, maxRange = 4 }
  local seen = {}
  for _ = 1, 200 do w2:snip("idAISnippet_ATRON_SetNumBeamShots"); seen[w2.m.mem.beamShotsLeft] = true end
  check("ATRON_SetNumBeamShots: a wider range draws within it, every value", seen[2] and seen[3] and seen[4] and not seen[1] and not seen[5])

  w.m.mem.__move_goal = { x = 1, y = 2, z = 3 }
  w:snip("idAISnippet_Shared_ClearMoveDestination")
  check("Shared_ClearMoveDestination: the destination is dropped", w.m.mem.__move_goal == nil)

  local pulls = {}
  w.A.trigger = function(e, on) pulls[#pulls + 1] = on end
  w:snip("idAISnippet_Shared_PullWeaponTrigger", { equipSlot = "EQUIP_RIGHT_HAND" })
  w:snip("idAISnippet_Shared_ReleaseWeaponTrigger")
  check("Shared_PullWeaponTrigger / ReleaseWeaponTrigger: the adapter's trigger on, then off",
        #pulls == 2 and pulls[1] == true and pulls[2] == false)

  local tk = { AITOKEN_HANGOUT_HEAVY = { { difficulty = 0, max = 1, cooldown = 60 } } }
  local w3 = world({ tokens = tk })
  fsm.token_reserve({ opts = { tokens = tk, difficulty = 1 } }, "AITOKEN_HANGOUT_HEAVY", false)
  w3:snip("idAISnippet_Shared_ReserveAndUseTokens", { tokens = { { token = "AITOKEN_HANGOUT_HEAVY" } } })
  check("Shared_ReserveAndUseTokens: a full token is not taken without force", fsm.token_holders("AITOKEN_HANGOUT_HEAVY") == 1)
  w3:snip("idAISnippet_Shared_ReserveAndUseTokens", { tokens = { { token = "AITOKEN_HANGOUT_HEAVY", force = true } } })
  check("Shared_ReserveAndUseTokens: force takes it", fsm.token_holders("AITOKEN_HANGOUT_HEAVY") == 2)
  w3:snip("idAISnippet_Shared_ReleaseTokens", { tokens = { "AITOKEN_HANGOUT_HEAVY" } })
  check("Shared_ReleaseTokens: the demon's record is released and cools down",
        fsm.token_holders("AITOKEN_HANGOUT_HEAVY") == 1 and fsm.token_cooling("AITOKEN_HANGOUT_HEAVY") == 1)

  w.sim.focus = nil
  w:snip("idAISnippet_Shared_SetFocusToTarget", { focusInfo = { { focusType = "AIFOCI_LOOK" }, {} } })
  check("Shared_SetFocusToTarget: the aim focus goes to the enemy", w.sim.focus == w.t)

  local before = w.sim.log and #w.sim.log or 0
  w:snip("idAISnippet_Shared_SetUpdateFrequency")
  check("Shared_SetUpdateFrequency: nothing to set (the evaluator updates every think)", (#w.sim.log) == before)
end

-- ---- the hangout (cfg.locomotion) ----
-- Eternal's sequence (R-M5 section 3): the reposition link chooses a hangout node (token free, no
-- gun_severed wound, 15 s cooldown), the demon WALKS there with the ordinary move, ATRON_UseHangout
-- fires when the move has finished within 0.6096 m of the node, the state holds, and the decl's three
-- links end it.
if not has_loco then
  skip("hangout cases")
else
  local HOUT = "HANGOUTSELECT_HANGOUTS_ONLY"
  local function tick_loco(h, secs)
    for _ = 1, math.floor(secs * 60 + 0.5) do h.sim:tick(1 / 60); h.cls.tick(h.m, h.e, 1 / 60) end
  end
  -- the demon has held its position long enough for the reposition step to look for a new one
  local function bored(h)
    h:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT })   -- starts the count at this position
    h.sim:tick(11)
  end
  local function record_goals(h)
    local goals = {}
    local orig = h.A.move_to
    h.A.move_to = function(e, pos, f) goals[#goals + 1] = { pos = pos, mode = h.loco:mode(e) }; return orig(e, pos, f) end
    return goals
  end

  local w = world()
  w:place(20, 0)
  check("ATRON_UseHangout: no locomotion object, no hangout", not w:cond("ATRON_UseHangout"))
  check("Shared_MoveToNewPosition (hangouts only): no locomotion object, no hangout nodes (DOOM 2016 has none)",
        (function() w.sim:tick(11); return w:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT }) end)() == false)
  w.cls.actions.states.idArachnotronCombat_Hangout.enter(w:ctx())
  check("idArachnotronCombat_Hangout: without locomotion the state only sets its context",
        w:cond("idAICondition_Shared_HasContextFlags", { contextFlags = "AICONTEXT_HANGOUT" }))
  w.cls.actions.states.idArachnotronCombat_Hangout.exit(w:ctx())
  check("idArachnotronCombat_Hangout: and clears it on exit",
        not w:cond("idAICondition_Shared_HasContextFlags", { contextFlags = "AICONTEXT_HANGOUT" }))
  w:run(3)
  check("a machine without locomotion never perches", not w.m:in_state("p_hangout"))

  -- the reposition step chooses; nothing teleports; the ordinary move walks to the node
  local h = world({ room = true })
  h:place(20, 0)
  local goals = record_goals(h)
  check("Shared_MoveToNewPosition (hangouts only): the demon has just taken its position: not time to move",
        not h:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT }))
  h.sim:tick(11)
  local r = h:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT, allowCurrentPosition = false })
  local spot = h.m.mem.__hangout_spot
  check("Shared_MoveToNewPosition (hangouts only): after the stay it chooses a wall or ceiling node: SHOULD_MOVE, the goal is the node's floor point",
        r == "TRANSCODE_SHOULD_MOVE" and spot ~= nil and spot.dest.kind ~= "floor" and h.m.mem.__move_goal == spot.dest.base)
  check("the choice moves nothing: the demon is on the ground, no move command was sent", h.loco:mode(h.e) == "ground" and #goals == 0)
  check("ATRON_UseHangout: not before the walk to the node has begun", not h:cond("ATRON_UseHangout"))
  h.cls.actions.states.idShared_RepositionMajor.enter(h:ctx(), {})
  check("the move state walks to the node with the ordinary move (move_to to the floor point, the demon still in ground mode)",
        #goals == 1 and goals[1].pos == spot.dest.base and goals[1].mode == "ground" and h.loco:mode(h.e) == "ground")
  check("ATRON_UseHangout: not while the move is underway", not h:cond("ATRON_UseHangout"))
  h.sim:tick(2)
  check("ATRON_UseHangout: move finished at the node: arrived (code 0xae, OC_REACHED_ATTACK_POS)",
        h:cond("ATRON_UseHangout") == "TRANSCODE_OC_REACHED_ATTACK_POS")
  local base, there = spot.dest.base, h.sim.me.pos
  h.sim.me.pos = { x = base.x + 40, y = base.y, z = base.z }
  check("ATRON_UseHangout: 40 units (0.76 m) from the node is too far (the limit is 0.6096 m = 32 units)", not h:cond("ATRON_UseHangout"))
  h.sim.me.pos = { x = base.x + 23, y = base.y, z = base.z }
  check("ATRON_UseHangout: 23 units (0.44 m) is within", h:cond("ATRON_UseHangout") == "TRANSCODE_OC_REACHED_ATTACK_POS")
  local other = { name = "other arachnotron" }
  h.loco:release(h.e)                                   -- the demon gives the spot up; another demon takes it
  check("the library frees the spot on release", h.loco:holder(spot.dest) == nil)
  check("another demon reserves it", h.loco:reserve(other, spot.dest) == true)
  check("ATRON_UseHangout: a node another demon holds is not a valid cover", not h:cond("ATRON_UseHangout"))
  h.loco:release(other)
  check("and a demon that does not hold the spot cannot use it either until it reserves again", not h:cond("ATRON_UseHangout"))
  check("it reserves it again", h.loco:reserve(h.e, spot.dest) == true)
  h.sim.goal = { at = h.sim.t + 5 }
  check("ATRON_UseHangout: a move still running is not arrival, however near", not h:cond("ATRON_UseHangout"))
  h.sim.goal, h.sim.me.pos = nil, there

  -- the 15 s cooldown from lastHangoutTime (the state sets it when entered and left)
  -- leaving a hangout: the state's links decided when, the link to h_to_new_pos only needs a ground position
  local lv = world({ room = true })
  lv:place(20, 0)
  lv.m.mem.__context = { AICONTEXT_HANGOUT = true }
  check("Shared_MoveToNewPosition (no hangouts) from a hangout: no ground position, no move", not lv:cond("Shared_MoveToNewPosition", { hangoutSelection = "HANGOUTSELECT_NO_HANGOUTS" }))
  lv.sim.new_position = true
  check("Shared_MoveToNewPosition (no hangouts) from a hangout: a ground position is SHOULD_MOVE at once (no stay gate)",
        lv:cond("Shared_MoveToNewPosition", { hangoutSelection = "HANGOUTSELECT_NO_HANGOUTS" }) == "TRANSCODE_SHOULD_MOVE" and lv.m.mem.__move_goal ~= nil)

  local c = world({ room = true })
  c:place(20, 0)
  bored(c)
  check("Shared_MoveToNewPosition (hangouts only): with no hangout in its past a node is chosen",
        c:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT }) == "TRANSCODE_SHOULD_MOVE")
  -- the cooldown is the library's: it starts when the demon mounts and again when it leaves
  local cs = c.m.mem.__hangout_spot.dest
  c.m.mem.__hangout_find, c.m.mem.__hangout_spot = nil, nil
  c.loco:release(c.e)
  c.sim.me.pos = { x = cs.node.x, y = cs.node.y, z = cs.node.z }
  check("the demon mounts the node (the library starts its cooldown)", c.loco:mount(c.e, cs, 0) == true)
  tick_loco(c, 3)
  c.loco:leave(c.e)
  tick_loco(c, 3)
  check("and it is back on the ground", c.loco:grounded(c.e))
  local left = c.loco:cooldown_left(c.e)
  check("the library's cooldown runs from the leave (15 s)", left > 11 and left <= 15, left)
  c.m.mem.__hangout_find = nil
  check("Shared_MoveToNewPosition (hangouts only): within the 15 s cooldown of the last hangout: none",
        not c:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT }))
  c.sim:tick(left - 0.5)
  check("Shared_MoveToNewPosition (hangouts only): still none half a second before it ends", not c:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT }))
  c.sim:tick(1)
  check("Shared_MoveToNewPosition (hangouts only): and a node again after 15 s", c:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT }) == "TRANSCODE_SHOULD_MOVE")
  c.sim.has_enemy = false
  c.m.mem.__hangout_find = nil
  check("Shared_MoveToNewPosition (hangouts only): no enemy, no hangout", not c:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT }))
  local d0 = world({ room = true })
  d0:place(20, 0)
  d0.cls.cfg.hangout_parms = { minDistanceFromEnemy = 3000 * UPM, maxDistanceFromEnemy = 9999 * UPM }
  bored(d0)
  check("Shared_MoveToNewPosition (hangouts only): a spot nearer the enemy than minDistanceFromEnemy is not chosen",
        not d0:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT }))
  local nh = world({ room = true })
  nh:place(20, 0)
  bored(nh)
  check("Shared_MoveToNewPosition: without hangoutSelection the Tyrant's behaviour is unchanged (no node, a plain new position)",
        not nh:cond("Shared_MoveToNewPosition", { allowCurrentPosition = false }) and nh.m.mem.__hangout_spot == nil)

  -- a walk that ends short of the node gives the spot up: no reservation lingers
  local wf = world({ room = true })
  wf:place(20, 0)
  bored(wf)
  wf:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT })
  local wspot = wf.m.mem.__hangout_spot.dest
  check("the chosen spot is reserved at the choice", wf.loco:holder(wspot) == wf.e)
  wf.cls.actions.states.idShared_RepositionMajor.enter(wf:ctx(), {})
  wf.sim.goal = nil
  wf.sim.me.pos = { x = wspot.node.x + 500, y = wspot.node.y, z = wspot.node.z }
  wf.cls.tick(wf.m, wf.e, 1 / 60)
  check("a walk that ended 500 units from the node releases the spot and drops the current cover",
        wf.loco:holder(wspot) == nil and wf.m.mem.__hangout_spot == nil)

  -- the state mounts the node; the wall idle's facing indices
  local s = world({ room = true })
  s:place(20, 0)
  bored(s)
  s:cond("Shared_MoveToNewPosition", { hangoutSelection = HOUT })
  local S = s.cls.actions.states.idArachnotronCombat_Hangout
  s.cls.actions.states.idShared_RepositionMajor.enter(s:ctx(), {})
  s.sim:tick(2)
  S.enter(s:ctx())
  check("idArachnotronCombat_Hangout: entering mounts the chosen node (perch mode) and sets its context",
        s.loco:mode(s.e) == "perch" and s:cond("idAICondition_Shared_HasContextFlags", { contextFlags = "AICONTEXT_HANGOUT" }))
  local traversal = false
  for _ = 1, 400 do
    tick_loco(s, 1 / 60)
    if s.loco:traversing(s.e) then
      traversal = traversal or s:cond("Shared_IsPlayingTraversalAnim") == "TRANSCODE_YES"
    end
  end
  check("the mount is a traversal clip: Shared_IsPlayingTraversalAnim holds while it plays", traversal)
  check("on the node the demon holds (library arrived)", s.loco:arrived(s.e))
  check("on the node no traversal is playing", s:cond("Shared_IsPlayingTraversalAnim") == "TRANSCODE_NO")
  check("HANG_RepathWebToIdle: it mounted facing the enemy: the best facing index is the current one, none",
        s.m.mem.hangoutIndex ~= nil and not s:cond("HANG_RepathWebToIdle"))
  local seen_idx, repath = {}, nil
  local here = s.sim.me.pos
  for k = 0, 7 do
    for _, z in ipairs({ 0, 3 }) do
      local a = k * 45
      s.sim.enemy_ent.pos = { x = here.x + math.cos(math.rad(a)) * 300, y = here.y + math.sin(math.rad(a)) * 300, z = here.z + z * UPM }
      local got = s:cond("HANG_RepathWebToIdle")
      if got then repath = repath or { pos = s.sim.enemy_ent.pos, got = got } end
    end
  end
  check("HANG_RepathWebToIdle: an enemy at another bearing needs the web to repath: REPATH_TO_IDLE (0x48)",
        repath ~= nil and repath.got == "TRANSCODE_REPATH_TO_IDLE")
  s.sim.enemy_ent.pos = repath.pos
  local from = s.m.mem.hangoutIndex
  s:snip("idAISnippet_HANG_SelectTurnIndex", { turnState = "animweb/characters/monsters/arachnotron/wall_hangout/turns" })
  local turn = s.m.mem.__hang_turn
  check("HANG_SelectTurnIndex: the turn is from the current index to the best one, a way (left or right) and a number of facings",
        turn ~= nil and turn.from == from and turn.to == s.m.mem.hangoutIndex and turn.to ~= from
        and (turn.side == "left" or turn.side == "right") and turn.steps >= 1 and turn.steps <= 4
        and turn.to >= 0 and turn.to < 8 and turn.from >= 0 and turn.from < 8,
        turn and (turn.from .. ">" .. turn.to))
  check("HANG_SelectTurnIndex: afterwards the current index is the best one: HANG_RepathWebToIdle answers none", not s:cond("HANG_RepathWebToIdle"))
  -- a turn of a quarter round is two facings
  local count = s.loco:facing_count()
  check("HANG_SelectTurnIndex: the way is the shorter way round the facings ((to - from) mod 8 above 4 turns the other way)",
        (turn.side == "left") == (((turn.to - turn.from) % count) <= count / 2))
  S.exit(s:ctx())
  check("idArachnotronCombat_Hangout: leaving clears the context, drops the node and brings the demon down (dismount)",
        not s:cond("idAICondition_Shared_HasContextFlags", { contextFlags = "AICONTEXT_HANGOUT" })
        and s.m.mem.__hangout_spot == nil and not s.loco:grounded(s.e))
  -- the walk that follows the hangout waits for the dismount (the library places the demon every frame until then)
  local sgoals = record_goals(s)
  s.m.mem.__move_goal = { x = 1, y = 2, z = 0 }
  s.cls.actions.states.idShared_RepositionMajor.enter(s:ctx(), {})
  check("a move ordered while the demon is still coming down waits: nothing is sent, the state is not finished", #sgoals == 0
        and not s.cls.actions.states.idShared_RepositionMajor.finished(s:ctx()))
  tick_loco(s, 2)
  check("and after the dismount it is on the ground again", s.loco:mode(s.e) == "ground")
  check("the waiting move is sent once the demon is on the ground", #sgoals == 1 and sgoals[1].mode == "ground")
  check("ATRON_UseHangout: with the node dropped the idle links do not hang it out again", not s:cond("ATRON_UseHangout"))
  check("and the library's cool-down holds a new node off", s.loco:find("perch", s.e, s.t) == nil)

  -- the whole machine: choose, walk, arrive, hold, leave by the three links
  local function hang_machine(setup)
    local hm = world({ room = true, flags_everywhere = true, bare = true })
    hm:place(20, 0)
    if setup then setup(hm) end
    hm.goals = record_goals(hm)
    local entered
    -- 90 s: the big shot holds its aim 0.9 / 0.7 / 0.5 s now (timers_setOnTaken), so its salvos take longer
    for _ = 1, 60 * 90 do
      hm.sim:tick(1 / 60); hm.cls.tick(hm.m, hm.e, 1 / 60); hm.m:update(hm.e)
      if hm.m:in_state("p_hangout") then entered = hm.sim.t; break end
    end
    hm.entered = entered
    return hm
  end
  local function run_until_left(hm, secs)
    local left
    for _ = 1, math.floor(secs * 60) do
      hm.sim:tick(1 / 60); hm.cls.tick(hm.m, hm.e, 1 / 60); hm.m:update(hm.e)
      if not hm.m:in_state("p_hangout") then left = hm.sim.t; break end
    end
    return left
  end
  local function link_taken(hm, name)
    for _, rec in ipairs(hm.m.path) do if rec.kind == "link" and rec.link == name then return rec end end
    return nil
  end

  local hm = hang_machine()
  local function recent_links(m, n)
    local out = {}
    for i = math.max(1, #m.path - 200), #m.path do
      local r = m.path[i]
      if r.kind == "link" then out[#out + 1] = string.format("%.1f %s>%s", r.t, tostring(r.from), tostring(r.to)) end
    end
    return table.concat(out, " ", math.max(1, #out - n + 1))
  end
  check("the machine takes the hangout (p_hangout entered) and its child FSM runs on the node (h_idle entered)",
        hm.entered ~= nil and in_path(hm.m, "move_to_hangout") and in_path(hm.m, "h_idle"), recent_links(hm.m, 30))
  local walked = false
  for _, g in ipairs(hm.goals) do
    if g.pos == hm.m.mem.__hangout_spot.dest.base and g.mode == "ground" then walked = true; break end
  end
  check("it got there by walking: a move to the node's floor point, issued in ground mode, before the hangout state",
        walked and hm.loco:mode(hm.e) == "perch")
  check("and it was not in the hangout state before it arrived: the state is entered through check_use_hangout",
        link_taken(hm, "check_use_hangout_To_p_hangout") ~= nil and link_taken(hm, "idle_primary_To_p_hangout") == nil)
  check("the hangout state set lastHangoutTime and holds AICONTEXT_HANGOUT", hm.m.timers.lastHangoutTime ~= nil
        and hm:cond("idAICondition_Shared_HasContextFlags", { contextFlags = "AICONTEXT_HANGOUT" }))
  check("the demon holds on the wall (library arrived) while the state runs", (function() tick_loco(hm, 2); return hm.loco:arrived(hm.e) end)())
  -- leave 1: the target not visible for 4 s in the state
  hm.sim.new_position = true            -- the ground position h_to_new_pos goes to
  hm.sim.visible = false
  local t_hide = hm.sim.t
  local left = run_until_left(hm, 8)
  check("it leaves when the target has not been visible for 4 s in the state (link TargetVisible, transCode NO)",
        left ~= nil and link_taken(hm, "p_hangout_To_h_finish") ~= nil and left - hm.entered >= 4, left and (left - hm.entered))
  hm.sim.visible = true
  tick_loco(hm, 3)
  check("and the demon is on the ground again (the dismount ran)", hm.loco:mode(hm.e) == "ground")
  local again = false
  for _ = 1, 60 * 12 do
    hm.sim:tick(1 / 60); hm.cls.tick(hm.m, hm.e, 1 / 60); hm.m:update(hm.e)
    if hm.m:in_state("p_hangout") then again = true; break end
  end
  check("it does not hang out again within the 15 s cooldown", not again)

  -- leave 2: the wound
  local hw = hang_machine()
  hw.sim.new_position = true
  -- gun_severed writes WOUND_FLAGS_ALLOW_WHEN_ALIVE: it opens on the living demon (the sim's alive rule)
  hw.sim.wounds["arachnotron/gun_severed"] = { group = "gun", damage = 1, alive = true }
  hw.sim.loc_damage.gun = 1
  local lw = run_until_left(hw, 3)
  check("it leaves at once when the wound arachnotron/gun_severed is active", lw ~= nil and lw - hw.entered < 1, lw and (lw - hw.entered))

  -- leave 3: 6 s with the trigger not pulled and the enemy beyond 6 m
  local hf = hang_machine()
  hf.sim.new_position = true
  hf.sim.enemy_ent.pos = { x = hf.sim.me.pos.x - 900, y = hf.sim.me.pos.y, z = hf.sim.me.pos.z }
  local lf = run_until_left(hf, 12)
  check("it leaves after 6 s in the state when the trigger is not pulled and the enemy is beyond 6 m",
        lf ~= nil and lf - hf.entered >= 6 and lf - hf.entered < 12, lf and (lf - hf.entered))
  local hn = hang_machine()
  hn.sim.new_position = true
  hn.sim.enemy_ent.pos = { x = hn.sim.me.pos.x + 60, y = hn.sim.me.pos.y, z = hn.sim.me.pos.z }
  check("it stays while the enemy is within 6 m", run_until_left(hn, 10) == nil)

  -- the wound also keeps it from choosing a node at all
  local hx = world({ room = true, flags_everywhere = true })
  hx:place(20, 0)
  hx.sim.wounds["arachnotron/gun_severed"] = { group = "gun", damage = 1, alive = true }
  hx.sim.loc_damage.gun = 1
  hx:run(30)
  check("with the gun severed the reposition link to a hangout never holds (no move_to_hangout, no p_hangout)",
        not in_path(hx.m, "move_to_hangout") and not in_path(hx.m, "p_hangout"))
  -- the token: no room, no hangout
  local tk = { AITOKEN_HANGOUT_HEAVY = { { difficulty = 0, max = 0, cooldown = 1 } } }
  local ht = world({ room = true, flags_everywhere = true, tokens = tk })
  ht:place(20, 0)
  ht:run(30)
  check("with no room in the heavy-hangout token the reposition link never holds either", not in_path(ht.m, "move_to_hangout") and not in_path(ht.m, "p_hangout"))
end

-- ---- the grenade throw (R-AR2 1): Shared_CanThrowProjectile, idShared_ThrowProjectile, a component's launch rows ----
do
  local w = world()
  check("the throw's gravity is DOOM Eternal's g_gravity, 20.3073 m/s^2 (read; 2016's 1066 units/s^2 is the same rate)",
        math.abs(w.cls.cfg.gravity - 20.3073 * UPM) < 1e-6 and math.abs(w.cls.cfg.gravity - 1066) < 0.5, w.cls.cfg.gravity)
  local G = 9.81 * UPM                               -- a test gravity under which the launcher's speeds reach 15 m
  w.cls.cfg.gravity = G
  local launched, pulled = {}, {}
  w.A.launch = function(e, decl, tag, vel) launched[#launched + 1] = { decl = decl, tag = tag, vel = vel }; return { id = #launched } end
  w.A.projectile_gravity = function(p, g) pulled[#pulled + 1] = { p = p, g = g } end
  w.cls.cfg.grenade_launcher = { enemyMoveIntervalToTrigger = 2.5, speedRange = { minRange = 10, maxRange = 20 },
                                 distRange = { minRange = 10, maxRange = 20 } }
  w.cls.cfg.launch_events = { ae_component_launch = true }   -- the demon's spec names its component's launch row
  w.cls.cfg.throw_tag = "launcher"
  w.sim.tags = w.sim.tags or {}
  local P = { projectileDecl = "projectile/ai/x/grenade_proj", throwAnim = "animweb/x/cannon_combat/grenade_cycle" }
  w:place(15, 0)
  local THROW = "TRANSCODE_OC_THROW_PROJECTILE"
  check("Shared_CanThrowProjectile: the target seen and an arc clear: OC_THROW_PROJECTILE", w:cond("Shared_CanThrowProjectile", P) == THROW)
  check("Shared_CanThrowProjectile: no projectile decl: no", not w:cond("Shared_CanThrowProjectile", { throwAnim = P.throwAnim }))
  -- the throw state plays the throw anim the condition chose
  local S = w.cls.actions.states.idShared_ThrowProjectile
  S.enter(w:ctx(), {})
  check("idShared_ThrowProjectile: plays the throw clip", w.sim.anim ~= nil and w.sim.anim.dest == P.throwAnim, w.sim.anim and w.sim.anim.dest)
  -- R-LV6 (live): the state ended one think after its request, before the clip began, and no launch row threw
  check("idShared_ThrowProjectile: not finished before the web is on its node", not S.finished(w:ctx(), {}))
  -- R-AR4: the state's ChildFinished is its action_Animation's end, the web's command to the throw node done. The
  -- node loops (grenade_cycle), so waiting for the web to leave it held the state for good (R-LV7)
  w.sim.t = w.sim.anim.reach
  check("idShared_ThrowProjectile: finished once the web is on its (looping) node", S.finished(w:ctx(), {}))
  local was = w.A.animation_finished
  w.A.animation_finished = function() return false end
  check("idShared_ThrowProjectile: not finished while the engine's command for the node is not done",
        not S.finished(w:ctx(), {}))
  w.A.animation_finished = was
  check("the state leaves the throw's record on the demon (Eternal's exit clears none)", S.exit == nil)
  -- the clip's launch row: the grenade leaves the named tag on an arc that lands on the target
  local tag = { x = w.e.pos.x + 30, y = w.e.pos.y, z = w.e.pos.z + 150 }
  w.sim.tags.grenade_left1 = tag
  w.cls.frame_event(w.m, w.e, "ae_component_launch", { "grenade_left1" })
  local l = launched[1]
  check("the launch row launches the throw's projectile from its tag", l ~= nil and l.decl == P.projectileDecl and l.tag == "grenade_left1")
  if l then
    local to = w.t.pos
    local d = math.sqrt((to.x - tag.x) ^ 2 + (to.y - tag.y) ^ 2)
    local vh = math.sqrt(l.vel.x ^ 2 + l.vel.y ^ 2)
    local T = d / vh
    local z = tag.z + l.vel.z * T - 0.5 * G * T * T
    check("the arc lands on the target (within 1 unit)", math.abs(z - to.z) < 1, z - to.z)
    local speed = math.sqrt(vh * vh + l.vel.z ^ 2)
    check("at the launcher's speed for the tag's distance (speedRange over distRange)",
          math.abs(speed - classes_mod.launcher_speed(w.cls.cfg.grenade_launcher, d)) < 1e-3, speed / UPM)
    check("the lower arc (under 45 degrees up)", l.vel.z < vh, l.vel.z / vh)
    check("the projectile is given the gravity its arc was solved under (the product's p:gravity)",
          #pulled == 1 and pulled[1].p.id == 1 and pulled[1].g == G, pulled[1] and pulled[1].g)
  end
  -- after the state the clip goes on cycling: its rows re-aim and launch (Eternal's record stays on the AI)
  check("a launch row after the state still throws", (function()
    w.cls.frame_event(w.m, w.e, "ae_component_launch", { "grenade_right1" }); return #launched == 2 end)())
  -- the clip's own re-aim: ae_selectAimFocusPoint picks a new aim point, ae_updateTrajectories aims the throw there
  local moved = { x = w.t.pos.x, y = w.t.pos.y + 300, z = w.t.pos.z }
  w.t.pos = moved
  w.cls.frame_event(w.m, w.e, "ae_component_launch", { "grenade_left1" })
  local stale = launched[#launched]
  check("before the clip re-aims the throw keeps its aim (the point the state's enter selected)", stale ~= nil and
        math.abs(stale.vel.y) < 1e-3, stale and stale.vel.y)
  w.cls.frame_event(w.m, w.e, "ae_setAimFocusToEnemy", {})
  check("ae_setAimFocusToEnemy: the aim is the enemy again", w.m.mem.__aim_point == nil)
  w.cls.frame_event(w.m, w.e, "ae_selectAimFocusPoint", { 0.1 })
  check("ae_selectAimFocusPoint: a new aim point from the clip's row", w.m.mem.__aim_point ~= nil and
        math.abs(w.m.mem.__aim_point.y - moved.y) < 1, w.m.mem.__aim_point and w.m.mem.__aim_point.y)
  w.cls.frame_event(w.m, w.e, "ae_updateTrajectories", {})
  w.cls.frame_event(w.m, w.e, "ae_component_launch", { "grenade_left1" })
  local fresh = launched[#launched]
  check("ae_updateTrajectories: the next launch flies to the new aim", fresh ~= nil and fresh ~= stale and
        fresh.vel.y > 1, fresh and fresh.vel.y)
  -- the launcher's speed by distance, clamped at both ends
  local CM = classes_mod
  local gl = w.cls.cfg.grenade_launcher
  check("launcher speed: 10 m/s at 10 m and closer, 20 m/s at 20 m and farther", math.abs(CM.launcher_speed(gl, 5 * UPM) - 10 * UPM) < 1e-6
        and math.abs(CM.launcher_speed(gl, 25 * UPM) - 20 * UPM) < 1e-6 and math.abs(CM.launcher_speed(gl, 12.5 * UPM) - 12.5 * UPM) < 1e-6)
  check("no launcher: no launcher speed", CM.launcher_speed(nil, 10) == nil)
  -- a speed too low for the gravity: the slowest arc that reaches (a degrade the machine notes)
  local from, to = { x = 0, y = 0, z = 0 }, { x = 20 * UPM, y = 0, z = 0 }
  check("throw_velocity: no arc when the speed cannot reach", CM.throw_velocity(from, to, 5 * UPM, G) == nil)
  local vmin = CM.min_throw_speed(from, to, G)
  local v45 = CM.throw_velocity(from, to, vmin * 1.0001, G)
  check("the slowest arc on level ground is the 45-degree arc", v45 ~= nil and math.abs(v45.z / v45.x - 1) < 0.05, v45 and v45.z / v45.x)
  w.cls.cfg.gravity = 20000
  w.A.can_see = function() return true end
  check("Shared_CanThrowProjectile: a launcher too slow for the gravity still throws on the slowest arc", w:cond("Shared_CanThrowProjectile", P) == THROW)
  w.cls.cfg.gravity = 1066
  -- a blocked arc: no throw
  w.sim.world_hit = function(a, b) return b end
  check("Shared_CanThrowProjectile: every segment blocked: no", not w:cond("Shared_CanThrowProjectile", P))
  w.sim.world_hit = nil
  w.sim.has_enemy = false
  check("Shared_CanThrowProjectile: no target: no", not w:cond("Shared_CanThrowProjectile", P))
  w.sim.has_enemy = true
end

-- ---- the projectile dodge (R-AR2 2): Shared_ShouldDeflectProjectile on the product's incoming-projectile query ----
do
  local w = world()
  w:place(20, 0)
  local asked
  local incoming = {}
  w.A.incoming_projectiles = function(e, size) asked = size; return incoming end
  w.cls.cfg.character_height = 105
  local P = { characterBounds = { x = 2, y = 2 }, ignoreAnimation = true }
  check("Shared_ShouldDeflectProjectile: nothing incoming: no", not w:cond("Shared_ShouldDeflectProjectile", P))
  check("the box is the link's characterBounds in units, the demon's height for z",
        asked and math.abs(asked.x - 2 * UPM) < 1e-6 and math.abs(asked.y - 2 * UPM) < 1e-6 and asked.z == 105)
  incoming[1] = { projectile = { id = 1 }, seconds = 0.4 }
  check("Shared_ShouldDeflectProjectile: a projectile whose line enters the box: YES", w:cond("Shared_ShouldDeflectProjectile", P) == "TRANSCODE_YES")
  check("and the projectile and its time are kept for the dodge", w.m.mem.__incoming and w.m.mem.__incoming.seconds == 0.4)
  check("without ignoreAnimation (the dodge clip query is not read): no",
        not w:cond("Shared_ShouldDeflectProjectile", { characterBounds = { x = 2, y = 2 } }))
  w.A.incoming_projectiles = nil
  check("an adapter without the query: no", not w:cond("Shared_ShouldDeflectProjectile", P))
end

-- ---- the move attack ends with its move (R-LV6: 95 s in ma_finish_fire) ----
-- ma_start (idShared_RepositionMajor) starts the move; ma_cycle, ma_firing (idShared_MoveStage) and ma_post_fire,
-- ma_finish_fire (idShared_Passthrough) carry it (Eternal's state flag 0x20), so ma_finish_fire's ChildFinished
-- link to ma_done is the move's end. The states are entered as the graph's links enter them.
do
  local w = world()
  w:place(20, 0)
  local m = w.m
  m.mem.__move_goal = { x = 300, y = 0, z = 0 }
  local inst = { def = graph.fsms.arachnotron_move_attack, depth = 0, entered_at = 0 }
  m.root = inst
  local function go(name) if inst.state then m:exit_state(w.e, inst) end; m:enter_state(w.e, inst, name) end
  for _, s in ipairs({ "ma_start", "ma_cycle", "ma_firing", "ma_post_fire", "ma_finish_fire" }) do go(s) end
  local sdef = graph.fsms.arachnotron_move_attack.states.ma_finish_fire
  check("ma_finish_fire is a passthrough whose first link is ChildFinished to ma_done",
        sdef.class == "idShared_Passthrough" and graph.links[sdef.links[1]].class == "Shared_ChildFinished"
        and graph.links[sdef.links[1]].to == "ma_done")
  check("ma_finish_fire: ChildFinished waits while the carried move runs", not w:cond("Shared_ChildFinished", {}, nil, sdef))
  w.sim.t = w.sim.t + w.sim.move_time + 0.1
  check("ma_finish_fire: ChildFinished answers when the move has ended",
        w:cond("Shared_ChildFinished", {}, nil, sdef) == "TRANSCODE_CHILD_FINISHED")
end

-- ---- the throw ends on its node (R-LV7: 2 grenades a second from g_throw for minutes) ----
-- arachnotron_grenades: g_throw (idShared_ThrowProjectile) -> g_done by ChildFinished, the throw's action_Animation:
-- done once the web is on grenade_cycle, a looping node the web never leaves by itself.
do
  local w = world()
  w:place(15, 0)
  w.cls.cfg.gravity = 9.81 * UPM
  local m = w.m
  local fdef = graph.fsms.arachnotron_grenades
  local sdef = fdef.states.g_throw
  check("g_throw is idShared_ThrowProjectile, its first link ChildFinished to g_done",
        sdef.class == "idShared_ThrowProjectile" and graph.links[sdef.links[1]].class == "Shared_ChildFinished"
        and graph.links[sdef.links[1]].to == "g_done")
  local P = graph.links[graph.fsms.arachnotron_engage_primary.states.g_check.links[1]].params
  check("the throw is offered (OC_THROW_PROJECTILE) toward grenade_cycle",
        w:cond("Shared_CanThrowProjectile", P) == "TRANSCODE_OC_THROW_PROJECTILE" and P.throwAnim:find("grenade_cycle$") ~= nil)
  local inst = { def = fdef, depth = 0, entered_at = w.sim.t }
  m.root = inst
  m:enter_state(w.e, inst, "g_throw")
  w.sim.anim_len[P.throwAnim] = 2.0                -- the cycle's length: a loop, never left by itself
  check("not done before the web is on the node", not w:cond("Shared_ChildFinished", {}, nil, sdef))
  w:run(w.sim.anim.reach - w.sim.t + 0.1)
  check("the throw state has ended: g_done entered once the web is on grenade_cycle", in_path(m, "g_done"),
        table.concat(m:active(), " > "))
  check("the web is still on the throw node (its clip goes on launching)", w.A.current_animation(w.e) == P.throwAnim)
end

-- ---- the stubs ----
do
  local w = world()
  w:place(20, 0)
  local C, S, N = w.cls.conditions, w.cls.actions.states, w.cls.actions.snippets
  for _, key in ipairs(w.cls.stubs) do
    local role, class = key:match("^(%S+) (%S+)$")
    local ctx = w:ctx({ class = class, params = {} })
    if role == "state" then
      S[class].enter(ctx, {})
      check("stub state " .. class .. ": completes at once, warns", S[class].finished(ctx, {}) == true and S[class].stub == true and w:warned(class) == 1)
    elseif role == "snippet" then
      local mem_before = next(w.m.mem)
      N[class](ctx, {}); N[class](ctx, {})
      check("stub snippet " .. class .. ": does nothing, one warning", next(w.m.mem) == mem_before and w:warned(class) == 1)
    else
      check("stub " .. role .. " " .. class .. ": answers no, one warning",
            C[class](ctx, {}, nil) == false and C[class](ctx, {}, nil) == false and w:warned(class) == 1)
    end
  end
end

-- SnapMap's orders reach the demon its own brain drives (Snapmap+'s enemy_snapmap.lua, R-SM2): a Follow order takes
-- the brain's moves, a teleport ends it, an entity order follows the entity, arrival ends a position order
do
  local w = world()
  w:place(1200, 0)
  local errors = {}
  local ran, why = require("snapmap_orders")(w, function(ww, dt) ww:run(dt) end,
                                             function(c, msg) if not c then errors[#errors + 1] = msg end end)
  if not ran then skip("snapmap orders (" .. tostring(why) .. ")")
  else check("snapmap: a Follow order takes the brain's moves and a teleport ends it" ..
             (#errors > 0 and (": " .. table.concat(errors, "; ")) or ""), #errors == 0) end
end

print(("%d cases, %d failed"):format(cases, failed))
os.exit(failed == 0 and 0 or 1)
