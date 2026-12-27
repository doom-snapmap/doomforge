-- test_targets.lua: who a ported demon fights and how its hits land, as DOOM 2016's demons do (R-TG1), on the sim.
--
-- The engine keeps a demon's social relations every think (players, bots and demons of other teams; who hurt it);
-- the brain reads them through the SDK's enemy_target.lua (2016's Shared_SocialRelationAvailable), the generic tier
-- gives an enemy when none is held (enemy_snapmap.acquire), and the graph's own re-pick points switch (the
-- condition's setActionTarget, Shared_ActionTargetObsolete, a state's commitActionTarget). Every hit a library
-- attack deals names its attacker, so the product sends it through the victim's own Damage, whatever it is.
--
--   lua54 tests/test_targets.lua [<a pack dir holding tyrantcombat.lua>]   (run from doomforge/eternal/lua)
-- With a pack, the Tyrant's own re-pick links are evaluated too.

local here = (arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or ".")
local PACK = arg[1]
local emitted = arg[1] == "--emitted"
if emitted then
  -- Use the same mod-first module order as the product. Only the simulator comes from this checkout.
  -- This gate runs directly, outside the Python FSM test launcher.
  dofile(here .. "/tests/sdk_host.lua")
  package.path = arg[2] .. "/?.lua;" .. arg[3] .. "/?.lua"
  package.cpath = ""
  PACK = nil
else
  package.path = here .. "/?.lua;" .. (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" ..
    (PACK and (PACK .. "/?.lua;") or "") .. package.path
end

local fsm = require("fsm")
local classes_mod = require("eternal_classes")
local attacks = require("eternal_attacks")
local snapmap = require("enemy_snapmap")
local Sim = dofile(here .. "/tests/sim_adapter.lua")
local product = require("adapter_product").new({web_prefix = ""})

-- An animation chosen by the transition still needs a forced entry when no
-- other web node has an edge to it. Preserve the requested exit and blend.
do
  local cls = classes_mod.build({force_entry={["shield/short"]=true}})
  local enter = cls.actions.states.idShared_Animation.enter
  local ctx = {m={mem={__pending_anim="shield/short"}},e={},A={
    force_animation=function(_,dest,via,blend)
      assert(dest=="combat/idle" and via=="shield/short" and blend==5)
      return true
    end,
    animation_state=function(_,dest,via) assert(dest=="combat/idle" and via=="combat/short") end,
  }}
  local p = {destinationNode="combat/idle",forceFrames=5,focusOnActionTarget=false}
  enter(ctx,p)
  assert(ctx.m.mem.__pending_anim==nil)
  p.viaNode="combat/short"
  enter(ctx,p)
end

local failed, total = 0, 0
local function case(name, ok, detail)
  total = total + 1
  if not ok then failed = failed + 1 end
  print((ok and "PASS " or "FAIL ") .. name .. (ok and "" or ("\n  " .. tostring(detail))))
end

-- the sim's world: the player (the world's enemy), a bot and a demon of another team, a demon of the Tyrant's own
local function world()
  fsm.reset_tokens(); fsm.reset_warnings()
  local sim = Sim.new({ seed = 5 })
  local A = sim:adapter()
  sim:place(30, 0)                                   -- the player 30 m ahead, hated
  sim.enemy_ent.is_player = function() return true end
  local function ent(name, x, emotion, player)
    local o = { name = name, pos = { x = x, y = 300, z = 0 }, yaw = 0, alive = true, vel = { x = 0, y = 0, z = 0 },
                emotion = emotion }
    if player then o.is_player = function() return true end else o.monster_type = "demon" end
    sim.others[#sim.others + 1] = o
    return o
  end
  local bot = ent("bot", 600, "destroy", true)        -- a bot of the other team, nearer than the player
  local rival = ent("rival", 900, "anger")            -- a demon of the other team: hated less
  local mate = ent("mate", 100, "squadmate")          -- the Tyrant's own team
  local enemy = nil
  sim.me.state = {}
  sim.me.enemy = function() return enemy end
  sim.me.focus = function() end
  sim.me.set_enemy = function(_, t) enemy = t end
  sim.me.relations = A.relations
  A.enemy = product.enemy
  A.relations = product.relations
  A.set_enemy = product.set_enemy
  local cls = classes_mod.build({ attacks = attacks })
  local m = fsm.new({ fsms = {}, links = {} }, cls.conditions, cls.actions,
                    { adapter = A, now = function() return sim.t end, random = A.random, warn = function() end })
  local ctx = { m = m, e = sim.me, A = A, inst = {}, state = nil }
  return { sim = sim, A = A, cls = cls, ctx = ctx, bot = bot, rival = rival, mate = mate,
           enemy = function() return enemy end }
end

do
  local w = world()
  snapmap.acquire(w.A, w.sim.me)
  local flags
  w.A.move_to_entity = function(e, t, radius, opts) flags = opts end
  local enter = w.cls.actions.states.idShared_MoveTowardEnemy.enter
  enter(w.ctx, {desireStrafing=true, walkstate="WALKSTATE_RUNNING"})
  case("a pursuit can request both strafing and running", flags=="MOVEFL_ALLOW_STRAFING WALKSTATE_RUNNING", flags)
  enter(w.ctx, {desireStrafing=false, walkstate="WALKSTATE_RUNNING"})
  case("an ordinary chase keeps its gait", flags=="WALKSTATE_RUNNING", flags)
end

-- 1 the generic tier gives 2016's pick: the nearest of the most hostile, a bot like any player, never its own team
do
  local w = world()
  snapmap.acquire(w.A, w.sim.me)
  case("with no enemy, 2016's pick: the nearest of the most hostile (a bot of the other team)", w.enemy() == w.bot,
       w.enemy() and w.enemy().name)
  w.bot.alive = false
  snapmap.acquire(w.A, w.sim.me)
  case("a dead enemy is replaced: the player, hated as much and next nearest", w.enemy() == w.sim.enemy_ent,
       w.enemy() and w.enemy().name)
  w.sim.enemy_ent.alive = false
  snapmap.acquire(w.A, w.sim.me)
  case("then the demon of the other team", w.enemy() == w.rival, w.enemy() and w.enemy().name)
  w.rival.alive = false
  snapmap.acquire(w.A, w.sim.me)
  case("the last dead enemy is cleared without selecting an ally", w.enemy() == nil, w.enemy() and w.enemy().name)
end

-- 1b R-LV8's situation: single player, no co-op tracking, a script-driven port, the player in view at 800 units, its
-- awareness word not yet raised (no forced awareness); once with the adapter's A.relations, once with a library emitted
-- before the adapter had it (the rows then come from Snapmap+'s own e:relations())
do
  for _, old_adapter in ipairs({ false, true }) do
    local w = world()
    w.sim.others = {}
    w.sim.me.pos = { x = 0, y = 0, z = 0 }
    w.sim.enemy_ent.pos = { x = 800, y = 0, z = 0 }
    w.sim.aware = "AIAWARE_UNAWARE"
    w.sim.visible = true
    if old_adapter then
      w.A.relations = nil
    end
    snapmap.acquire(w.A, w.sim.me)
    case("a port in single player engages the player it sees at 800 units" .. (old_adapter and
         " (an adapter without A.relations)" or ""), w.enemy() == w.sim.enemy_ent, w.enemy() and w.enemy().name)
    w.sim.visible = false
    local w2 = world()
    w2.sim.others = {}
    w2.sim.aware = "AIAWARE_UNAWARE"
    w2.sim.visible = false
    snapmap.acquire(w2.A, w2.sim.me)
    case("unseen and unaware it waits" .. (old_adapter and " (old adapter)" or ""), w2.enemy() == nil)
  end
end

-- 1c R-LV8 lv8vk18 (the Arachnotron's "has an NaN focus point!" every frame once it engaged): a relation with no range
-- whose entity stands at no measurable point (NaN, infinite, or beyond a float's square) is never 2016's pick, so the
-- Arachnotron's own combat checks (links 138, 148, 285: DESTROY_AT_ALL_COSTS..ANGER, up to PEER, CONFIRMED,
-- setActionTarget) never commit it and the generic tier never makes it the enemy: nothing focuses it
do
  for _, where in ipairs({ { "a NaN point", 0 / 0 }, { "an infinite point", math.huge }, { "2e19 units", 2e19 } }) do
    local w = world()
    w.sim.others = {}
    w.sim.me.pos = { x = 0, y = 0, z = 0 }
    w.sim.enemy_ent.pos = { x = 800, y = 0, z = 0 }
    w.sim.aware = "AIAWARE_CONFIRMED"
    w.sim.visible = true
    local odd = { name = "odd", pos = { x = where[2], y = 0, z = 0 }, yaw = 0, alive = true, vel = { x = 0, y = 0, z = 0 },
                  emotion = "destroy_at_all_costs", unlimited = true, aware = "AIAWARE_CONFIRMED" }
    w.sim.others[1] = odd
    local band = { minEmotion = "EMOTION_DESTROY_AT_ALL_COSTS", maxEmotion = "EMOTION_ANGER", maxRespect = "RESPECT_PEER",
                   awareness_min = "AIAWARE_CONFIRMED", setActionTarget = true }
    local C = w.cls.conditions
    local yes = C.Shared_SocialRelationAvailable(w.ctx, band)
    case("at " .. where[1] .. " (more hostile than the player): it counts as a relation, nothing is committed",
         yes == "TRANSCODE_YES" and w.ctx.m.mem.__pending_target == nil,
         tostring(yes) .. " " .. tostring(w.ctx.m.mem.__pending_target and w.ctx.m.mem.__pending_target.name))
    odd.emotion = "destroy"
    C.Shared_SocialRelationAvailable(w.ctx, band)
    case("at " .. where[1] .. " (as hostile as the player): the player is committed",
         w.ctx.m.mem.__pending_target == w.sim.enemy_ent, w.ctx.m.mem.__pending_target and w.ctx.m.mem.__pending_target.name)
    odd.emotion = "destroy_at_all_costs"
    snapmap.acquire(w.A, w.sim.me)
    case("at " .. where[1] .. ": the generic tier never makes it the enemy", w.enemy() ~= odd,
         w.enemy() and w.enemy().name)
  end
end

-- 2 the condition: setActionTarget leaves the pick pending; the bands are the graph's
do
  local w = world()
  local C = w.cls.conditions
  local yes = C.Shared_SocialRelationAvailable(w.ctx, { maxEmotion = "EMOTION_ANGER", awareness_min = "AIAWARE_SUSPECTED",
                                                        setActionTarget = true })
  case("the Tyrant's combat check finds relations and leaves 2016's pick pending",
       yes == "TRANSCODE_YES" and w.ctx.m.mem.__pending_target == w.bot, tostring(yes))
  local none = C.Shared_SocialRelationAvailable(w.ctx, { minEmotion = "EMOTION_FRIENDLY", maxEmotion = "EMOTION_PARTNER",
                                                         minRespect = "RESPECT_LEADER" })
  case("a friendly band finds no one to follow", none == "TRANSCODE_NO", tostring(none))
  C.Shared_SocialRelationAvailable(w.ctx, { maxEmotion = "EMOTION_ANGER", noPlayers = true, setActionTarget = true })
  case("noPlayers: the demon of the other team, no bot and no player", w.ctx.m.mem.__pending_target == w.rival,
       w.ctx.m.mem.__pending_target and w.ctx.m.mem.__pending_target.name)
  w.bot.off = true
  w.A.off_limits = function(_, t) return t.off == true end    -- the engine's flag (a sync interaction's instigator)
  C.Shared_SocialRelationAvailable(w.ctx, { maxEmotion = "EMOTION_ANGER", filterOutOffLimits = true, setActionTarget = true })
  case("filterOutOffLimits: a bot the engine marks off-limits is passed over for the player",
       w.ctx.m.mem.__pending_target == w.sim.enemy_ent, w.ctx.m.mem.__pending_target and w.ctx.m.mem.__pending_target.name)
  w.ctx.m.mem.rangeKey = 10
  local far = C.Shared_SocialRelationAvailable(w.ctx, { maxEmotion = "EMOTION_ANGER", maxRange = { value = 40 },
                                                        rangeString = "rangeKey" })
  local wide = C.Shared_SocialRelationAvailable(w.ctx, { maxEmotion = "EMOTION_ANGER", maxRange = { value = 40 } })
  case("Eternal's range: the temp memory's value under rangeString (10 m: no one that near), else maxRange (40 m)",
       far == "TRANSCODE_NO" and wide == "TRANSCODE_YES", tostring(far) .. " " .. tostring(wide))
  w.bot.off = nil
  w.sim.aware = "AIAWARE_LOST"
  for _, o in ipairs(w.sim.others) do o.aware = "AIAWARE_LOST" end
  local lost = C.Shared_SocialRelationAvailable(w.ctx, { maxEmotion = "EMOTION_ANGER", awareness_min = "AIAWARE_CONFIRMED" })
  case("below the band's awareness there is no relation (2016's search takes over)", lost == "TRANSCODE_NO", tostring(lost))
end

do
  local w = world()
  local select_target = w.cls.actions.snippets.idAISnippet_Shared_SelectFromPotentialTargets
  local mem = w.ctx.m.mem
  select_target(w.ctx)
  case("empty potential targets leave the enemy unset", w.enemy() == nil)
  mem.__potential_targets = { w.rival, w.bot, w.sim.enemy_ent }
  select_target(w.ctx)
  case("select the first potential target, even when a nearer player is more hostile",
       mem.__action_target == w.rival and w.enemy() == w.rival)
  w.rival.emotion = "neutral"
  select_target(w.ctx)
  case("a potential target that changed teams no longer qualifies", w.enemy() == w.bot)
  w.bot.alive = false
  select_target(w.ctx)
  case("skip dead entries in a retained candidate list", w.enemy() == w.sim.enemy_ent)
  mem.__potential_targets = {}
  select_target(w.ctx)
  case("an empty list leaves the current pick alone", w.enemy() == w.sim.enemy_ent)
end

-- A new pick stays pending until a commit. Obsolescence tests the committed target against the candidate set.
do
  local w = world()
  local C, S = w.cls.conditions, w.cls.actions.states
  w.bot.alive = false
  local p = { maxEmotion = "EMOTION_ANGER", awareness_min = "AIAWARE_SUSPECTED", setActionTarget = true }
  C.Shared_SocialRelationAvailable(w.ctx, p)
  S.idShared_ExecuteChildFSM.enter(w.ctx, { commitActionTarget = true })
  case("the commit makes the pick the demon's enemy", w.enemy() == w.sim.enemy_ent and
       w.ctx.m.mem.__action_target == w.sim.enemy_ent, w.enemy() and w.enemy().name)
  C.Shared_SocialRelationAvailable(w.ctx, p)
  case("nothing changed: the target is not obsolete", C.Shared_ActionTargetObsolete(w.ctx) == "TRANSCODE_NO")
  w.rival.emotion = "destroy_at_all_costs"
  C.Shared_SocialRelationAvailable(w.ctx, p)
  case("hurt by the other team's demon: a new pick leaves the committed player valid",
       w.ctx.m.mem.__pending_target == w.rival and C.Shared_ActionTargetObsolete(w.ctx) == "TRANSCODE_NO")
  C.Shared_SocialRelationAvailable(w.ctx, { maxEmotion = "EMOTION_ANGER", setPotentialTargets = true })
  case("the player remains eligible alongside the newly preferred demon",
       C.Shared_ActionTargetObsolete(w.ctx) == "TRANSCODE_NO")
  C.Shared_SocialRelationAvailable(w.ctx, { maxEmotion = "EMOTION_ANGER", noPlayers = true, setPotentialTargets = true })
  case("the committed player becomes obsolete when the candidate set contains only hostile demons",
       C.Shared_ActionTargetObsolete(w.ctx) == "TRANSCODE_YES")
  S.idShared_ExecuteChildFSM.enter(w.ctx, { commitActionTarget = true })
  case("the next commit switches the engine's enemy", w.enemy() == w.rival, w.enemy() and w.enemy().name)
  local still = C.Shared_SocialRelationAvailable(w.ctx, { checkActionTargetObsolete = true })
  case("checkActionTargetObsolete: the committed target is still among the relations", still == "TRANSCODE_YES")
  C.Shared_SocialRelationAvailable(w.ctx, p)
  w.rival.emotion = "neutral"
  case("team change invalidates a committed hostile", C.Shared_ActionTargetObsolete(w.ctx) == "TRANSCODE_YES")
  S.idShared_ExecuteChildFSM.enter(w.ctx, { commitActionTarget = true })
  case("pending choice cannot restore an ally", not w.ctx.m.mem.__action_target and not w.ctx.m.mem.__pending_target)
  case("and no longer once it is not hostile", C.Shared_SocialRelationAvailable(w.ctx,
       { maxEmotion = "EMOTION_ANGER", checkActionTargetObsolete = true }) == "TRANSCODE_NO")
end

-- 4 Exercise a reachable pick and commit in this member's combat graph.
local function reachable(graph, fsm_name, start, children)
  local seen = {}
  local function visit(name, state_name)
    local state = graph.fsms[name].states[state_name]
    if not state or state.disabled or seen[state] then return end
    seen[state] = true
    local child = state.childFSM and graph.fsms[state.childFSM]
    if children and child then visit(state.childFSM, child.default) end
    for _, index in ipairs(state.links or {}) do
      local link = graph.links[index]
      if not link.disabled then visit(name, link.to) end
    end
  end
  visit(fsm_name, start)
  return seen
end

local function switches_on(link, commit)
  local w = world()
  local pick = w.cls.conditions[link.class]
  local enter = w.cls.actions.states[commit.class].enter
  w.bot.emotion = "neutral"
  if pick(w.ctx, link.params) ~= link.transCode then return false end
  enter(w.ctx, commit.params)
  if w.enemy() ~= w.sim.enemy_ent or w.A.enemy(w.sim.me) ~= w.sim.enemy_ent then return false end
  w.bot.emotion = "destroy_at_all_costs"
  if pick(w.ctx, link.params) ~= link.transCode then return false end
  enter(w.ctx, commit.params)
  return w.enemy() == w.bot and w.A.enemy(w.sim.me) == w.bot
end

-- A different graph can enter a child once, retain the ordered list, and
-- select again in a work snippet. Test both actual snippet bindings. The
-- host stays alive but becomes ineligible while the child is running.
local function switches_in_place(link, state)
  if not state or state.disabled then return false end
  local w = world()
  local function select_from(snippets)
    for _, s in ipairs(snippets or {}) do
      if s.class == "idAISnippet_Shared_SelectFromPotentialTargets" and not s.disabled then
        w.cls.actions.snippets[s.class](w.ctx, s.params)
        return true
      end
    end
    return false
  end
  if w.cls.conditions[link.class](w.ctx, link.params) ~= link.transCode then return false end
  if not select_from(state.params.onEnterSnippets) or w.enemy() ~= w.sim.enemy_ent then return false end
  w.A.off_limits = function(_, t) return t == w.sim.enemy_ent end
  return select_from(state.params.workSnippets) and w.enemy() == w.bot and w.A.enemy(w.sim.me) == w.bot
end

local function graph_switches(graph)
  local active = reachable(graph, graph.root, graph.fsms[graph.root].default, true)
  for source in pairs(active) do
    for _, index in ipairs(source.links or {}) do
      local link = graph.links[index]
      if not link.disabled and link.class == "Shared_SocialRelationAvailable" and
         link.transCode == "TRANSCODE_YES" then
        if link.params.setPotentialTargets and switches_in_place(link, graph.fsms[link.fsm].states[link.to]) then
          return true
        end
        -- The commit must be reachable from this pick, and able to return to it during combat.
        for commit in pairs(reachable(graph, link.fsm, link.to)) do
          if link.params.setActionTarget and commit.params.commitActionTarget and
             reachable(graph, link.fsm, commit.name)[source] and
             switches_on(link, commit) then return true end
        end
      end
    end
  end
  return false
end

if emitted then
  case("the emitted graph switches a live enemy from the host to the newly preferred bot",
       graph_switches(require(arg[4])), arg[4])
end
if PACK then
  local ok, G = pcall(require, "tyrantcombat")
  if ok and G and G.links then
    local found = {}
    for _, l in ipairs(G.links) do
      if l.class == "Shared_SocialRelationAvailable" and l.params and l.params.setActionTarget then found[l.from] = l end
    end
    case("the Tyrant's graph picks its target again in combat (engage_primary -> check_primary)",
         found.idle ~= nil and found.engage_primary ~= nil, "links: " .. table.concat((function()
           local t = {} for k in pairs(found) do t[#t + 1] = k end return t end)(), ","))
    local w = world()
    local l = found.engage_primary
    if l then
      local r = w.cls.conditions.Shared_SocialRelationAvailable(w.ctx, l.params)
      case("its re-pick on the engine's relations", r == "TRANSCODE_YES" and w.ctx.m.mem.__pending_target == w.bot, tostring(r))
    end
  else
    case("the pack holds the Tyrant's combat graph", false, tostring(G))
  end
end

-- 5 the library's hits name their attacker (the beam's and the seeker's): the product's damage route reaches any actor
do
  local w = world()
  local hits = {}
  local function record(victim, decl, attacker)
    hits[#hits + 1] = {victim = victim, attacker = attacker, decl = decl}
  end
  w.bot.damage, w.rival.damage = record, record
  w.A.damage = product.damage
  w.A.tag = function() return { x = 0, y = 0, z = 100 }, { x = 1, y = 0, z = 0 } end
  w.A.trace = function(from, to) return { hit = true, position = { x = 600, y = 300, z = 0 } } end
  w.A.entities_near = function() return { w.bot, w.rival, w.sim.me } end
  w.A.play_effect = function() return {} end
  w.A.move_effect = function() end
  local st = attacks.beam_new({ tagName = "muzzle", damage = "damage/beam" }, {})
  attacks.beam_set(st, w.A, w.sim.me, true)
  attacks.beam_light(st, w.A, true)
  attacks.beam_tick(st, w.A, w.sim.me, 1)
  attacks.beam_tick(st, w.A, w.sim.me, 2)
  local victims = {}
  local every = #hits == 2
  for _, h in ipairs(hits) do
    victims[h.victim] = true
    every = every and h.attacker == w.sim.me and h.decl == "damage/beam"
  end
  every = every and victims[w.bot] and victims[w.rival]
  case("the beam hits every actor at its end, each hit naming the demon as its attacker (the engine's team rule then "
       .. "decides)", every, #hits)
end

print(string.format("%d cases, %d failed", total, failed))
os.exit(failed == 0 and 0 or 1)
