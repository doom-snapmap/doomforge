-- adapter_product.lua: the adapter table A of a demon's brain bound to the Snapmap+ script API
-- exactly as the product builds it (API version 1: the entity, world and time calls of lane SC4,
-- the AI calls of lane SC5, the combat calls and hooks of lane SC6, and the calls a full brain
-- needs of lane SC5b: product branch lane/script-SC5b 8d3267d4).
--
-- Every engine read or command of fsm.lua, eternal_classes.lua and eternal_attacks.lua goes
-- through this table, each by the product call's real name and argument order. The mod and the
-- product ship together before 1.0, so every call is made directly: the product's API guard stops the
-- mod's script on a name it does not register, and no Lua stand-in hides a missing engine behaviour.
--
-- Fire, aim and body turn are the engine's own (enemy_weapon, over the product's fire_mode,
-- pull_trigger, release_trigger, focus, hold calls): the adapter holds no fire state, runs no burst
-- timer and sends no turn move. A.fire_tick only keeps the engine's aim focus on the demon's enemy.
-- Standing is ai:hold (the engine ends the pending move and turns the body toward the focus).
--
-- Names: animWeb nodes are written by the converted decls as full paths
-- (animweb/characters/monsters/<demon>/<subweb>/<state>); the product takes and answers
-- "<subweb>/<state>" in the demon's own web, so the prefix is taken off and put back here.
-- Decl and entityDef names are the mod-relative names the converted decls already use
-- (the demon's damage and effect entity decls, as Eternal names them).
--
-- usage: local A = require("adapter_product").new(cfg)   (cfg: see DEFAULT below)

local M = {}

local W = require("enemy_weapon")     -- the product's weapon interface: the engine's fire control
local snapmap = require("enemy_snapmap")
local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre (doomforge/doom2016/units.py)

-- Every fx decl of this mod ends the way DOOM Eternal's FX manager ends an effect (its single stop,
-- FUN_1404D9B60): a stop hides a model at once and its fadeOutTime acts only at the end of its own
-- duration; lights, particles, sounds and ribbons fade; an item stopped while it waits out its delay
-- draws nothing. 2016's stop (VK 0x1416EEEF0) fades every kind that has a fadeOutTime. Asked once per
-- map, before anything spawns; the game's own effects are not named and keep the game's rule.
function M.fx_hard_stops()
  return render.end_effects_at_once()
end

-- A gore piece of Eternal is thrown by its destructible decl alone: each piece's velocity is SET at the
-- activation (idDestructibleMechanic_Generic::OnActivation FUN_140AF8020: the preset at a speed drawn from
-- [minForce, maxForce] plus the decl's force in the owner's axes) and a decl flagged
-- DESTRUCT_FLAG_IGNORE_EXTERNAL_FORCE takes nothing from the hit (FUN_140AF3F10). 2016 throws a breakable's pieces
-- by explosion records, the hit's among them, and its break moves every piece up to 20 units. Asked once per map,
-- before anything spawns; def is the breakable's entityDef, spec what its Eternal decl says (the generated
-- <demon>_destructibles table, units/s and rad/s).
function M.destructible(def, spec)
  return ai.destructible(def, spec)
end

local DEFAULT = {
  web_prefix = nil,         -- the demon's animWeb, "animweb/<its path>/" (the spec's adapter.web_prefix)
  force_blend_frames = nil, -- the animWeb's defaultBlendDuration in frames (30 a second), or nil: no blend
  pull_grace = 0.25,        -- seconds an ordered pull counts as pulled while the engine has not shown it yet
  pull_wait = 1.5,          -- seconds an ordered pull waits for the engine's muzzle test before it is dropped
  strict_muzzle = false,    -- a held weapon needs positive aim and repull readiness, including on the first tick
  explosion_fx = {},        -- explosion decl -> its fxEntityDef (explode() takes the effect entity; the spec's)
  joints = {},              -- md6 tag -> joint the product's getJointHandle resolves, when they differ
  effectors = {},           -- Eternal fkGraph effector name -> the md6 tag it tracks (the fk module): an
                            -- overrideFocusTag names an effector; 2016 aims only at md6 tags
  weapon_hand = nil,        -- nil: the product acts on the aibehavior weaponSlot hand (EQUIP_LEFT_HAND,
                            -- the first ported demon's weapons' equipSlot; product lane SCF2)
  -- the entityDef's startingInventory in order (equip by the decl name, as the product's ai:equip
  -- takes it; the brain's item indices 0..3 are these)
  inventory = {},           -- the entityDef's startingInventory (the spec's adapter.inventory)
  -- the idle turn in place type the demon is held with (ai:hold): the engine turns the body when
  -- the aim focus leaves the aim tracker's yaw limit, by the demon's behavior turnParms entry for it
  idle_turn = "COMBAT",
  turn_done_deg = 10,       -- the facing within which a body turn toward the focus counts as done
  focus_aim_point = "BEST", -- the aim point of an entity focus (Eternal's enemy focus: AIMPOINT_BEST)
  tables = {},              -- controlPointTable name -> knots { {t, v}, ... } (eternal_attacks.table_knots)
  attacks = nil,            -- the demon's attack mechanics module (the spec's attacks), else eternal_attacks
  lasers = nil,             -- the targeting decl's laserCollections (raw): collectionName, lasers { tagName,
                            -- startDelay, ribbonDecl }
  heavy_types = nil,        -- unused: FiringIntentCollisions reads e:monster_type()
}

-- A whole position inside the world: three numbers within the range the product takes (a player fallen out of
-- the map keeps falling, and the product refuses a coordinate past ten million units).
local WORLD = 1e7
-- the intents the Eternal-brained demons of this Lua state publish (A.publish_intent), weak on the demon
local INTENTS = setmetatable({}, { __mode = "k" })
-- The host can use a generic monster enum for imported actors. Preserve the
-- source enum for peer checks between brains sharing this mod's Lua state.
local MONSTER_TYPES = setmetatable({}, { __mode = "k" })
local function in_world(p)
  if type(p) ~= "table" then return false end
  for _, k in ipairs({ "x", "y", "z" }) do
    local v = p[k]
    if type(v) ~= "number" or v ~= v or v > WORLD or v < -WORLD then return false end
  end
  return true
end

local function move_flags(f)
  if type(f) == "table" then return f end
  if type(f) ~= "string" or f == "" then return nil end
  local t = {}
  for w in f:gmatch("%S+") do
    if w == "MOVEFL_ALLOW_RUN_AIMING" then t.run = true; t.aim_while_moving = true
    elseif w == "MOVEFL_ALLOW_STRAFING" or w == "MOVEFL_FORCE_STRAFING" then t.strafe = true
    elseif w == "WALKSTATE_RUNNING" then t.run = true end      -- the state's own walk state (eternal_classes gait_of)
  end
  if next(t) == nil then return nil end
  return t
end
M.move_flags = move_flags

-- product ai:awareness() -> the Eternal names the brain compares. 2016's levels are Eternal's four (unaware, lost,
-- suspected, confirmed: aiAwareness_t in both games, Eternal's enum table 0x1438926e0 in 25216728; R-AR6)
local AWARE = { unaware = "AIAWARE_UNAWARE", lost = "AIAWARE_LOST", suspected = "AIAWARE_SUSPECTED",
                confirmed = "AIAWARE_CONFIRMED" }

function M.new(user)
  local cfg = {}
  for k, v in pairs(DEFAULT) do cfg[k] = v end
  for k, v in pairs(user or {}) do cfg[k] = v end
  local attacks = require(cfg.attacks or "eternal_attacks")
  local predictor = require("eternal_predict")
  local A = {}
  local st = setmetatable({}, { __mode = "k" })   -- per entity script-side records
  local function S(e) local s = st[e]; if not s then s = {}; st[e] = s end; return s end

  local prefix = cfg.web_prefix
  local plen = #prefix
  local function to_web(node)
    if node and node:sub(1, plen):lower() == prefix:lower() then return node:sub(plen + 1) end
    return node
  end
  local function from_web(node)
    if node == nil then return nil end
    return prefix .. node
  end
  A.to_web, A.from_web = to_web, from_web
  -- md6 tag -> the joint the product's getJointHandle resolves (the tags module's rows are
  -- { parent, trans, rot }; a plain string row names the joint)
  local function joint(name)
    local v = cfg.joints[name]
    if type(v) == "table" then return v.parent end
    return v or name
  end

  -- time and chance (the runtime's clock and its per-map seeded generator)
  A.now = function() return now() end
  A.random = function(n) return math.random(n) end

  -- perception
  A.enemy = function(e) return e:enemy() end
  -- The engine supplies team, faction and the tag transform. Physical binding
  -- is independent of lifetime ownership (a free-moving summon can still be owned).
  function A.summon(owner, def, tag, bound, target, use_tag_axis)
    local sdk = require("enemy")
    if sdk.suspended(owner) then return nil, "owner does not control the body" end
    local child, why = owner:summon(def, tag, bound == true, use_tag_axis ~= false)
    if not child then return nil, why end
    if not sdk.own(owner, child, target or A.enemy(owner)) then
      child:remove()
      return nil, "summoned actor must be bound as a helper"
    end
    return child
  end

  -- A failed detach leaves the child in the owner's retirement tree.
  function A.release_summon(owner, child, bound)
    local sdk = require("enemy")
    if sdk.phase.busy(child) or (bound and not child:release_summon()) then return false end
    return sdk.disown(owner, child)
  end
  A.alive = function(t) return t ~= nil and t:alive() == true end
  A.position = function(t) return t:position() end
  A.bounds = function(t) return t:bounds() end
  A.center = function(t)
    local p = t:position()
    local a,b = t:bounds()
    if not a or not b then return p end
    return {x=p.x+(a.x+b.x)*.5, y=p.y+(a.y+b.y)*.5, z=p.z+(a.z+b.z)*.5}
  end
  A.nav_area = function(e,p) return e:nav_area(p) end
  A.nav_trace = function(e,to,from) return e:nav_trace(to, {from=from,clip=true}) end
  A.nav_floor = function(e, p)
    local q = A.ground_below(p)
    if q and e:nav_area(q) then return q end
  end
  A.nav_recover = function(e, limit, height)
    local origin = e:position()
    -- The SDK exposes floor tests and clipped traces. Probe outward from
    -- the actor, then trace back from the first walkable ring to its edge.
    local best, dist
    for i = 0, 5 do
      local radius = limit / 2^(5-i)
      for j = 0, 7 do
        local theta = math.pi*j/4
        local q = A.nav_floor(e, {x=origin.x+radius*math.cos(theta),
                                   y=origin.y+radius*math.sin(theta), z=origin.z+height})
        if q and math.abs(origin.z-q.z) <= height then
          local tr = e:nav_trace(origin, {from=q,clip=true})
          if tr and tr.position and e:nav_area(tr.position) then q = tr.position end
          local d = (q.x-origin.x)^2 + (q.y-origin.y)^2 + (q.z-origin.z)^2
          if not dist or d < dist then best, dist = q, d end
        end
      end
      if best then return best end
    end
  end
  A.eye_position = function(e) return e:eye_position() end
  A.generation = function(t) return t:spawn_id() end
  A.tag_frame = function(e, tag) return e:tag_frame(tag) end
  A.distance = function(e, t) return e:distance(t) or math.huge end
  A.flat_distance = function(e, t)
    local a, b = e:position(), t:position()
    if not a or not b then return math.huge end
    return math.sqrt((a.x - b.x) ^ 2 + (a.y - b.y) ^ 2)
  end
  A.flat_distance_to = function(e, p)
    local a = e:position()
    return math.sqrt((a.x - p.x) ^ 2 + (a.y - p.y) ^ 2)
  end
  A.height_delta = function(e, t) return t:position().z - e:position().z end
  A.angle_to = function(e, t) return e:angle_to(t) or 180 end
  A.can_see = function(e, t) return e:can_see(t) == true end
  -- the product resolves the name as a tag, then as a joint (SCF2); a tag the model does not carry is asked again
  -- as the joint the spec maps it to (cfg.joints)
  A.can_see_from = function(e, t, tag)
    local r = e:can_see_from(t, tag)
    if r == nil and joint(tag) ~= tag then r = e:can_see_from(t, joint(tag)) end
    return r == true
  end
  A.awareness = function(e) return AWARE[e:awareness() or "unaware"] or "AIAWARE_UNAWARE" end
  -- DOOM 2016's social relations of the demon, as its senses keep them every think (Snapmap+'s ai:relations: who it
  -- hates, players, bots and demons of other teams alike, the engine's team rule and its percepts included); nil on a
  -- Snapmap+ without the call. Who the demon fights is chosen from them (the SDK's enemy_target.lua).
  A.relations = function(e)
    if e.relations == nil then return nil end
    return e:relations()
  end
  -- product view_angle_to: degrees between t's aim and the direction to e (0..180)
  A.target_aim_angle = function(t, e, use_view) return t:view_angle_to(e, use_view and true or false) or 180 end
  -- t is off-limits to the demon: the engine's own flag on the actor (Snapmap+'s e:off_limits(): 2016's idActor
  -- volatile offLimits, which a sync interaction sets on its instigator, as Eternal's actor flag is). Not an actor,
  -- or a Snapmap+ without the call: not off-limits.
  A.off_limits = function(e, t)
    if t == nil or type(t) ~= "userdata" and type(t) ~= "table" or t.off_limits == nil then return false end
    return t:off_limits() == true
  end
  -- what kind of thing a target is (TargetFilter_TargetType): a player, else a demon's monster type, else nil (an
  -- entity that is no actor)
  A.is_player = function(t) return t:is_player() == true end
  A.monster_type = function(t) return MONSTER_TYPES[t] or t:monster_type() end
  A.encounter_role = function() return "ROLE_NONE" end  -- SnapMap encounters assign no roles
  -- Where t will be in secs seconds, as Eternal's AI predicts it (eternal_predict.lua: the target's recent
  -- positions give a speed, a turn rate and a confidence; a jinking target is predicted where it stands, a
  -- target running at a wall, at the wall). from: the predictor's position (the target is not predicted
  -- behind it). The ring of positions is fed by A.observe each think and by every prediction.
  local rings = setmetatable({}, { __mode = "k" })
  -- the meshes of the demon's model that go when the engine shows the gore wound (a decl of this mod)
  A.wound_hides = function(e, wound, meshes)
    return e:wound_hides(wound, meshes)
  end
  A.observe = function(t)
    if t == nil then return end
    local ok, p = pcall(t.position, t)
    if not ok or not p then return end
    local r = rings[t]
    if not r then r = predictor.ring_new(); rings[t] = r end
    predictor.ring_add(r, p, now())
  end
  local function walk_clip(t)
    -- Eternal clips the walk on the navigation mesh; here a line through the world at half the target's height
    return function(from, to)
      local up = 40
      local a, b = { x = from.x, y = from.y, z = from.z + up }, { x = to.x, y = to.y, z = to.z + up }
      local ok, tr = pcall(physics.trace, a, b, { ignore = t })
      if not ok or tr == nil or tr.entity ~= nil then return to end
      local dx, dy = tr.position.x - a.x, tr.position.y - a.y
      local l = math.sqrt(dx * dx + dy * dy)
      local back = math.min(l, 24)                       -- the target's own half width short of the wall
      if l < 1e-6 then return { x = from.x, y = from.y, z = to.z } end
      return { x = tr.position.x - dx / l * back, y = tr.position.y - dy / l * back, z = to.z }
    end
  end
  A.predict = function(t, secs, from)
    local p, v = t:position(), t:velocity()
    if not v then return p end                          -- an entity without physics velocity stands
    A.observe(t)
    local n = now()
    local point, est = predictor.predict({ samples = predictor.ring_recent(rings[t], n, predictor.KNOBS.confidenceSampleWindow),
                                           pos = p, velocity = v, now = n, seconds = secs, from = from,
                                           clip = walk_clip(t) })
    if A.predict_log then
      A.predict_log(("secs=%.2f pos=%.0f,%.0f,%.0f vel=%.0f,%.0f,%.0f speed=%.0f turn=%.1f conf=%.2f point=%.0f,%.0f,%.0f"):format(
        secs, p.x, p.y, p.z, v.x, v.y, v.z, est.speed, est.turn, est.confidence, point.x, point.y, point.z))
    end
    return point
  end
  A.entities_near = function(pos, r) return physics.entities_near(pos, r) end

  -- Eternal's IsWoundActive asks the gore component whether the wound is active (FUN_1407d7c40 -> FUN_140c52610:
  -- its active list), so the behaviour a wound switches and the wound the player sees are one state. The port asks
  -- the engine the same: e:wounds_open() lists the gore nodes active or about to show on the demon, and the converter
  -- names each node as its wound's leaf (doomforge.eternal.rules.gore.graph region_subgraphs). The brain keeps no
  -- count of its own (R-GV1: a second count on the damage zone took the cannon away while the engine, counting only
  -- hits inside the wound's spheres, never opened the wound, so the gun stayed whole). Read once per game time.
  A.wound_active = function(e, wound)
    local s = S(e)
    local now = A.now()
    if s.wounds_at ~= now then
      s.wounds_at = now
      s.wounds_open = {}
      local open, why = e:wounds_open()
      if open == nil then
        if not s.wounds_said then
          s.wounds_said = true
          warn("brain: the demon's open wounds could not be read (" .. tostring(why) .. "); no wound counts as open")
        end
      else
        for _, node in ipairs(open) do s.wounds_open[node] = true end
      end
    end
    return s.wounds_open[tostring(wound):match("[^/]+$")] == true
  end

  -- navigation
  A.path_length = function(e, t)
    local goal = t:position()
    -- a target between lives or out of the world has no full position (TL4: the brain stopped on it)
    if not in_world(goal) then return nil end
    -- A completed navigation query supplies both the measured length and the actual final waypoint.
    local points, length = e:path_points(t, true)
    if not points then return nil, nil, length end
    if length == nil then
      -- API 1 hosts predating the optional length return only the waypoints of that same query.
      local from = e:position()
      if not in_world(from) then return nil end
      length = 0
      for _, p in ipairs(points) do
        local dx, dy, dz = p.x - from.x, p.y - from.y, p.z - from.z
        length = length + math.sqrt(dx*dx + dy*dy + dz*dz)
        from = p
      end
    end
    return length, points
  end
  A.grounded = function(t)
    if t:is_player() then return t:get("physicsObj.current.groundPlane") end
    if t:monster_type() then return t:is_on_ground() end
  end
  A.find_position = function(e, t, kind, parms)
    local pp = parms or {}
    local lo, hi = pp.minOptimalDistanceFromEnemy, pp.maxOptimalDistanceFromEnemy
    return e:firing_position({
      target = t, kind = kind, min = pp.minDistanceFromEnemy, max = pp.maxDistanceFromEnemy,
      ideal = (lo and hi) and (lo + hi) / 2 or nil, visible = pp.idealVisibility ~= 0, parms = pp,
    })
  end
  A.ground_below = function(pos) return physics.ground_below(pos) end
  -- physics.trace(from, to, [opts]) -> {position, normal, fraction, entity} or nil
  A.trace = function(from, to, opts)
    opts = opts or {}
    local r = opts.size and opts.size > 0 and math.min(opts.size, 512) or nil
    local tr = physics.trace(from, to, { radius = r, ignore = opts.ignore })
    if tr == nil then return { hit = false, position = to } end
    return { hit = true, position = tr.position, normal = tr.normal, entity = tr.entity, world = tr.entity == nil,
             fraction = tr.fraction }
  end
  -- A line stopped by what stops a demon: the world and, unlike a shot, a Blocking Box with Block
  -- Demons ticked. nil when the way is clear.
  A.trace_demon = function(from, to, opts)
    opts = opts or {}
    -- MASK_DEMON tests room geometry and demon blockers. Only actions that
    -- also react to player contact should stop their probe at a player.
    local mask = physics.MASK_DEMON
    if opts.include_players then mask = mask | physics.CONTENTS_PLAYER end
    local tr = physics.trace(from, to, { radius = opts.size, ignore = opts.ignore, mask = mask })
    if tr == nil then return nil end
    return { position = tr.position, normal = tr.normal, entity = tr.entity }
  end
  -- The length of the engine's own path from the demon to a point (its navigation, so the map's
  -- blocking volumes and the navigation Snapmap+ bakes for them are honoured), or nil when the
  -- demon cannot get there.
  A.path_to = function(e, point)
    if not in_world(point) then return nil end
    return e:path_length(point)
  end
  -- Put the demon somewhere itself, with its whole orientation (the perch mode: the engine's
  -- navigation knows no walls). angles = { pitch =, yaw =, roll = } in degrees. The demon's own
  -- turning steers toward aiVolatile.physics.bodyOrientation.idealDir every update (a shortest-arc
  -- turn, DOOM 2016 0x1404A6860), so the facing is written there too or the engine turns it back.
  A.place = function(e, pos, angles)
    e:set_position(pos)
    if angles then
      e:run_event("setAngles", angles)
      local pitch, yaw = math.rad(angles.pitch or 0), math.rad(angles.yaw or 0)
      e:set("aiVolatile.physics.bodyOrientation.idealDir",
            { x = math.cos(pitch) * math.cos(yaw), y = math.cos(pitch) * math.sin(yaw), z = -math.sin(pitch) })
    end
  end
  -- Take the demon off the engine's ground physics while a script holds it, and give it back.
  -- The AI sets its physics to walking or flying at every movement update from its own default
  -- movement mode (aiConstants.movement.defaultMovementMode; flying when it is AIMOVEMODE_AIR), so
  -- that is what is changed: a write to the physics' movementType alone lasts one update. Flying
  -- physics applies no gravity, no step and no drop to the ground (0x1404CC160, 0x1404CDAE0).
  local own_mode = setmetatable({}, { __mode = "k" })
  A.surface_hold = function(e, on)
    local path = "aiConstants.movement.defaultMovementMode"
    if on then
      if own_mode[e] == nil then own_mode[e] = e:get(path) end
      e:set(path, "AIMOVEMODE_AIR")
      e:set("aiVolatile.physics.object.movementType", "AI_MOVE_FLYING")
    else
      e:set(path, own_mode[e] or "AIMOVEMODE_GROUND")
      own_mode[e] = nil
      e:set("aiVolatile.physics.object.movementType", "AI_MOVE_WALKING")
    end
  end
  A.forward = function(x) local ax = x:axis(); return ax and ax.forward or nil end
  A.definition = function(x) return x:definition() end
  -- ai:spline_clear(target, { table = knots, roll = degrees }, seconds, flags) -> true, points |
  -- false | nil: the product bends the curve by the spline's control table across the line
  A.spline_clear = function(e, t, spline, seconds, flags)
    local knots = cfg.tables[spline.controlPointTable]
    if knots == nil then
      error(("the seeker spline %s names the table %s, which the brain was not given"):format(
        tostring(spline.name), tostring(spline.controlPointTable)), 2)
    end
    local ok, pts = e:spline_clear(t, { table = knots, roll = spline.roll }, seconds, flags)
    if ok then return pts or true end
    return false
  end
  local KNOWN_ANIM_TESTS = {
    TF_NAV_DIRECT = "TF_NAV_DIRECT",
    TF_NAV_ENDPOINT = "TF_NAV_ENDPOINT",
    TF_NAV_GROUND = "TF_NAV_GROUND",
    TF_CLAMP_TO_GROUND = "TF_CLAMP_TO_GROUND",
    TF_BOUNDS = "TF_BOUNDS",
    TF_EYE_VISIBILITY = "TF_EYE_VISIBILITY",
    TF_MUZZLE_VISIBILITY = "TF_MUZZLE_VISIBILITY",
    TF_TRANSLATION_TO_ENEMY = "TF_TRANSLATION_TO_ENEMY_FORCE",
    TF_TRANSLATION_TO_ENEMY_FORCE = "TF_TRANSLATION_TO_ENEMY_FORCE",
    TF_AVOID_ENEMY_FOV = "TF_AVOID_ENEMY_FOV",
    VALIDATE_ANIM_DELTA = "VALIDATE_ANIM_DELTA",
    TF_FLIGHT_LINE = "TF_FLIGHT_LINE",
  }
  local function anim_tests(tests)
    if type(tests) ~= "string" then return tests end
    local out, seen = {}, {}
    for w in tests:gmatch("%S+") do
      local mapped = KNOWN_ANIM_TESTS[w]
      if mapped and not seen[mapped] then seen[mapped] = true; out[#out + 1] = mapped end
    end
    return #out > 0 and table.concat(out, " ") or nil
  end
  -- true, the animation's index | false | "pending" while the engine's path search for it runs
  A.animation_fits = function(e, via, tests, side, p, seed)
    local ok, why = e:animation_fits(to_web(via), { tests = anim_tests(tests), side = side, seed = seed })
    if ok == true then return true, why end
    if ok == nil and why == "searching" then return "pending" end
    return false
  end
  A.attack_valid = function(e, via, at, node)
    return e:animation_fits(to_web(via), { tests = "VALIDATE_ANIM_DELTA", side = 0 }) == true
  end
  -- The other AIs of the map, for Eternal's position queries (FiringIntentCollisions): every living entity
  -- with a monster type, at any distance, with what the query reads of it: its origin, its monster type, its
  -- enemy's position, its body radius and its intent (an Eternal-brained demon's own; see A.publish_intent).
  A.other_ais = function(e, origin, radius)
    local out = {}
    for _, o in ipairs(physics.entities_near(origin or e:position(), radius or WORLD)) do
      if o ~= e and o:alive() and o.monster_type then
        local okt, mt = pcall(A.monster_type, o)
        if okt and mt then
          local oke, en = false, nil
          if o.enemy then oke, en = pcall(o.enemy, o) end
          out[#out + 1] = { entity = o, pos = o:position(), monster_type = mt, enemy = oke and en or nil,
                            enemy_pos = (oke and en and en:position()) or nil,
                            radius = A.body_radius(o), intent = INTENTS[o] }
        end
      end
    end
    return out
  end
  -- An entity's body radius, units: the larger horizontal half extent of its collision box (e:bounds), nil
  -- for an entity without a box. The mod and the product ship together, so the call is always there;
  -- the pcall covers an entity removed since the list was taken.
  A.body_radius = function(o)
    local ok, mn, mx = pcall(o.bounds, o)
    if not ok or type(mn) ~= "table" or type(mx) ~= "table" then return nil end
    return math.max(-mn.x, -mn.y, mx.x, mx.y, 0)
  end
  -- What an Eternal-brained demon tells the position queries of the others about itself, every think: its
  -- intent ("ranged", "melee" or nil) and its intent radius in units (Eternal: desiredFiringSolutionRadius for
  -- a ranged intent, desiredMeleeIntentRadius for a melee one). Keyed on the demon itself; one Lua state per
  -- mod, so the demons of one mod see each other's.
  A.publish_intent = function(e, intent, radius)
    MONSTER_TYPES[e] = cfg.monster_type
    INTENTS[e] = intent and { kind = intent, radius = radius } or nil
  end
  A.intent_of = function(e) return INTENTS[e] end

  -- animation (the demon's own animWeb; the product parks it for script control)
  --
  -- The engine's pain holds the body. The engine plays a pain reaction of the pain graph by itself (its own alert
  -- cycle state, which the product's park yields to). A request sent while that state runs replaces its pain
  -- command, and the state then waits for a clip that no longer ends (measured: the reaction stayed current 13 s);
  -- and a pain cuts the clip the brain last asked for, so a state waiting for that destination waits for good
  -- (measured: seeker_start 15 s). So a request made during an engine pain is kept and sent when the pain ends,
  -- and a request the pain cut while it was still the body's (not reached, or its node still playing) is sent again.
  local TWITCH = { PAIN_TWITCH = true, PAIN_TWITCH_HEAVY = true }      -- additive: they do not take the body
  local function engine_pain(e)
    local p = e:pain()
    return p ~= nil and not TWITCH[p]
  end
  --- True while the engine plays a pain that takes the body (any reaction but the additive twitches). The brain
  -- does not step its machine then (enemy_brain.step): Eternal's combat FSM is a child of the alert cycle's
  -- behaviour state, and a pain moves the alert cycle to ac_pain, which has none.
  A.engine_pain = engine_pain
  -- A request is sent with its time: the engine takes it at its next animation update, so until the game time moves
  -- on its answers (DEST_REACHED, an event) are still the previous request's. A state that requests and is asked
  -- whether it finished in the same think (a child FSM's start taking the chain a CanUse probe kept, which updates
  -- the new state at once) read "finished" and left its evade before the clip began (R-LV3, the quick-vis evades).
  local function send_anim(e, r)
    S(e).sent_at = now()
    if r.force then
      if r.via and r.dest then e:force_animation_via(to_web(r.dest), to_web(r.via), r.blend)
      else e:force_animation(to_web(r.dest or r.via), r.blend) end
    else
      local d = to_web(r.dest or r.via)
      if r.via then e:animation_state(d, to_web(r.via)) else e:animation_state(d) end
    end
  end
  local function request_anim(e, r)
    local s = S(e)
    s.pursuit = nil
    s.request, s.dest = r, r.dest or r.via
    if engine_pain(e) then s.held = r; s.pained = true; return end
    s.held = nil
    send_anim(e, r)
  end
  -- A via clip can outlive the graph state that requested it. Native
  -- pursuit issued in that interval starts a move, but the via's return
  -- to idle then replaces its locomotion without finishing the move.
  local function crossing_via(e, s)
    local r = s.request
    return r and r.dest and r.via and
        (s.held or s.sent_at == now() or e:current_animation() == to_web(r.via))
  end
  --- Every think, before the brain: follows the engine's pain (see above).
  A.pain_tick = function(e)
    local s = S(e)
    if engine_pain(e) then s.pained = true; return end
    local r = s.request
    if s.pained then
      s.pained = nil
      local again = s.held or (s.live and r) or nil
      s.held = nil
      if again then send_anim(e, again) end
      return
    end
    -- is the last request still the body's? Not reached yet, or the web is on its node (a cycle, a clip playing)
    if r then
      local cur = e:current_animation()
      local reached = e:animation_event("DEST_REACHED") == true
      s.live = not reached or cur == to_web(r.dest or r.via) or (r.via ~= nil and cur == to_web(r.via))
      -- A forced attack can have two authored exits. When the host takes
      -- the idle edge instead of the requested loop, the attack state
      -- waits forever. Finish only the outstanding destination, never
      -- replay the via (which has already fired its projectile).
      if r.attack and r.via and r.dest and not reached then
        if cur == to_web(r.via) then
          r.played = true
        elseif r.played and cur and cur:match("/idle$") and cur ~= to_web(r.dest) and not s.pursuit then
          request_anim(e, {dest=r.dest, force=true, blend=r.blend})
        end
      end
    end
    local p = s.pursuit
    if p and not crossing_via(e, s) then
      s.pursuit = nil
      if A.alive(p.target) and A.generation(p.target) == p.id then
        A.move_to_entity(e, p.target, p.radius, p.flags, p.arrival)
      end
    end
  end
  A.animation_state = function(e, dest, via)
    request_anim(e, { dest = dest, via = via })
  end
  -- Eternal forces "via" then "dest" (the evades: a forced clip, then back to the idle); the
  -- product's force_animation (ssaction_ForceAnimState) takes one node, so a forced via needs the
  -- requested anim_force_via
  -- A forced node is blended in over the frames the state gives (Eternal's forceFrames) or, when it gives
  -- none (the attack graph's attacks), over the animWeb's own default blend (cfg.force_blend_frames: the web's
  -- defaultBlendDuration). Without either the product forces with no blend and the pose snaps (measured: the
  -- muzzle moved 2,000 to 8,000 units/s in the body frame on entering a stomp or a scythe).
  A.force_animation = function(e, dest, via, frames)
    frames = frames or cfg.force_blend_frames
    local blend = frames and math.min(10, math.max(0, frames / 30)) or nil
    request_anim(e, { dest = dest, via = via, force = true, blend = blend })
  end
  -- a request completes when its destination node plays (Eternal's idShared_Animation and
  -- idShared_Attack end on the destination reached unless a completionEvent is named; the
  -- destinations are often looping states, which never "finish")
  A.animation_finished = function(e, event)
    if S(e).held then return false end           -- kept for the end of the engine's pain: not sent yet
    if S(e).sent_at == now() then return false end   -- sent this think: the engine has not taken it yet
    return e:animation_event(event or "DEST_REACHED") == true
  end
  A.current_animation = function(e) return from_web(e:current_animation()) end
  A.animation_reached = function(e, dest)
    local s = S(e)
    return s.held == nil and s.sent_at ~= now() and s.dest ~= nil and (dest == nil or dest == s.dest)
       and e:current_animation() == to_web(s.dest)
  end
  -- A tag's own position and forward axis. The product is asked for the md6 tag itself first
  -- (requested: e:tag resolves the model's tags with their offsets); while it resolves joints only,
  -- the tag's parent joint is used, and the tag's offset and rotation are applied when e:tag also
  -- returns the joint's left and up axes (with the forward axis alone they cannot be placed:
  -- seeker_source is then 110 units up the arm from where Eternal launches the wave).
  local function qaxis(q)   -- the x axis of quaternion (x, y, z, w)
    local x, y, z, w = q[1], q[2], q[3], q[4]
    return 1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y)
  end
  local function in_frame(o, f, l, u, a, b, c)
    return { x = o.x + f.x * a + l.x * b + u.x * c, y = o.y + f.y * a + l.y * b + u.y * c,
             z = o.z + f.z * a + l.z * b + u.z * c }
  end
  A.tag = function(e, name)
    local row = cfg.joints[name]
    if type(row) == "table" then
      local ok, p, f = pcall(e.tag, e, name)
      if ok and p ~= nil then return p, f end
    end
    local p, f, l, u = e:tag(joint(name))
    if p == nil then error(("e:tag(\"%s\") found no such joint on the demon"):format(joint(name)), 2) end
    if type(row) == "table" and f and l and u then
      local t = row.trans or { 0, 0, 0 }
      local z = { x = 0, y = 0, z = 0 }
      p = in_frame(p, f, l, u, t[1], t[2], t[3])
      if row.rot then f = in_frame(z, f, l, u, qaxis(row.rot)) end
    end
    return p, f
  end

  -- movement and aim
  A.move_to = function(e, pos, flags, radius)
    S(e).pursuit = nil
    return e:move_to(pos, radius, move_flags(flags))
  end
  A.move_to_entity = function(e, t, radius, flags, arrival)
    local s = S(e)
    if crossing_via(e, s) then
      s.pursuit = {target=t, id=A.generation(t), radius=radius, flags=flags, arrival=arrival}
      return true
    end
    s.pursuit = nil
    if arrival and snapmap.pursue then return snapmap.pursue(e, t, radius, move_flags(flags), arrival == "stop") end
    return e:move_to_entity(t, radius, move_flags(flags))
  end
  A.move_done = function(e) return not S(e).pursuit and e:move_done() ~= false end
  -- Let DOOM finish leaving idle or search before giving a combat animation or move.
  A.release = function(e) return e:release(true) == true end
  A.reclaim = function(e) return not snapmap.reclaim or snapmap.reclaim(e) end
  -- A variable of the demon's anim web by name (Snapmap+'s ai:anim_variable: the engine's own set-by-name on the
  -- animator): a node whose blend picks its clip by it (anim[hangoutIndex]) plays the clip the brain chose. False when
  -- the web has no variable of that name.
  A.anim_variable = function(e, name, value) return e:anim_variable(name, value) == true end
  -- Standing is the engine's: ai:hold ends the demon's pending move request (the engine's ClearMove,
  -- so the idle watchdog has none to count) and orders the engine's idle with a turn in place type.
  -- With the aim focus on a target the engine then turns the body toward it when the focus leaves the
  -- aim tracker's yaw limit (R-M5-fire-aim-turn section 3). Nothing is left pending.
  A.stop = function(e)
    S(e).pursuit = nil
    S(e).face = nil
    W.hold(e, cfg.idle_turn)
  end
  -- Degrees from the body's facing to t (an entity, or a position table).
  local function bearing(e, t)
    if type(t) == "table" and rawget(t, "x") ~= nil then
      local p, yaw = e:position(), e:yaw()
      if not p or not yaw then return nil end
      return (math.deg(math.atan(t.y - p.y, t.x - p.x)) - yaw + 180) % 360 - 180
    end
    return e:angle_to(t)
  end
  -- A turn on the spot toward t: the aim focus goes to t and the demon is held, and the engine turns
  -- the body. Answers whether the engine can turn it (the demon's decl has a turnParms entry for the
  -- idle turn type and body rotation is on); when not, the demon stands and does not turn.
  A.face = function(e, t)
    if t == nil then return false end
    S(e).pursuit = nil
    S(e).face = t
    W.focus(e, t, cfg.focus_aim_point)
    return W.hold(e, cfg.idle_turn) == true
  end
  -- The body faces the last face target within cfg.turn_done_deg: two engine reads compared (the
  -- engine has no completion flag for its turn in place).
  A.turn_done = function(e)
    local t = S(e).face
    if t == nil then return true end
    local b = bearing(e, t)
    return b == nil or math.abs(b) <= cfg.turn_done_deg
  end
  -- The aim focus (ai:focus): an entity is tracked, a position is fixed, nil clears. The engine's
  -- fire gate fails without a valid focus, so the demon's enemy is always its focus: set here by
  -- every state that focuses, by set_enemy, and by A.fire_tick each think.
  -- An entity is focused at Eternal's aim point: its enemy focus (FUN_14074bee0 from FUN_1406fbba0,
  -- FUN_14076db90, FUN_14087f5f0) sets all four foci to the enemy with aimPoint 0xb, AIMPOINT_BEST in its
  -- enum (2016's BEST is 10: Eternal adds AIMPOINT_MEAT_HOOK at 10).
  A.focus = function(e, t) W.focus(e, t, cfg.focus_aim_point) end
  A.face_body = function(e, t, fraction, min_angle)
    if snapmap.face_body then return snapmap.face_body(e, t, fraction, min_angle) end
    return e:face(t)
  end
  A.aim_point = function(e, pos) W.focus(e, pos) end
  A.clear_enemy = function(e)
    local cleared = e:set_enemy(nil, { clear = true })
    W.focus(e, nil)
    return cleared
  end
  A.set_enemy = function(e, t)
    if not t then return A.clear_enemy(e) end
    if e:set_enemy(t) == false then return false end
    W.focus(e, t, cfg.focus_aim_point)
    return true
  end
  -- An overrideFocusTag names an EFFECTOR of the fk graph. 2016's set-focus-tag (VK 0x1404C64B0) looks up the
  -- effector of that name (VK 0x14041A4E0) and the md6 tag of the same name; a name that is no effector logs
  -- "can't find effector named ..., defaulting" and takes effector 0, the ORIENTATION effector. The converter
  -- gives every focus effector a tag of its own name, so the name goes to the engine as written (it was mapped
  -- to the tag Eternal's effector tracks, `rocket`, which is no effector: the idle aim then stood 15 degrees to
  -- one side and the engine's test fire refused every idle burst).
  A.focus_tag = function(e, tag) e:focus_tag(tag) end

  -- weapon: the engine's fire control (enemy_weapon). The engine fires a demon's weapon by itself:
  -- in a firing fire mode (FIREWHENREADY, SPRAYWHENREADY) it pulls the trigger when its fire gate
  -- passes, holds it for a burst drawn from the weapon decl's skillSettings, releases it, waits the
  -- repull interval, and launches each shot at the weapon's firingInterval. The gate needs an aim
  -- focus with a target the demon is aware of, the aim tracker caught up with it, the weapon in
  -- range, and the muzzle test: a ray from the muzzlereference tag through a sphere at the aim focus
  -- point. 2016 runs the aim: the engine's own aim tracker turns the barrel (an fkGraph and a
  -- trackingParmsList entry, which the converter emits for the demon) toward the focus point, and the
  -- muzzle test passes once the barrel is on it (R-M5-fire-aim-turn sections 1 and 2). A demon with no
  -- valid focus never fires, so the focus is this adapter's one duty toward the fire control. The
  -- product's calls: product-engine-fire-report.md.
  -- The item the demon already holds is not equipped again: the brain names its default weapon every time it
  -- returns to its idle state (Eternal's EquipInventoryItem on the link back), and an equip of the engine puts
  -- the weapon away and out again, which restarts its wait before the next pull. What the demon holds is the
  -- ENGINE's answer (ai:held), never this adapter's memory of its last order: a clip equips by its own event
  -- (the rocket combo's ae_equipInventoryItem 1), and an adapter that remembered "item 0" skipped the equip on
  -- the way back, so the idle bursts fired the combo's rockets. An ai:held that fails (the entity is gone) gives every order.
  A.equip = function(e, i)
    local n = math.tointeger(i) or 0
    local item = cfg.inventory[n + 1] or n
    local s = S(e)
    local held = nil
    local ok, v = pcall(e.held, e)
    if ok then held = v end
    if held ~= nil and held == item and s.hand then return s.hand end
    if cfg.strict_automatic then
      s.automatic = nil
      W.fire_mode(e, "AIFIREMODE_HOLDFIRE")
    end
    s.hand = W.equip(e, item)
    s.pull = nil
    return s.hand
  end
  local function can_pull(e, held)
    local ok, aimed = pcall(W.on_target, e, "firing")
    if not cfg.strict_muzzle then return not ok or aimed ~= false end
    if not ok or aimed ~= true then return false end
    if held then return true end
    local known, ready = pcall(W.ready, e)
    return known and ready == true
  end
  -- Do not arm automatic fire before focus and equip have settled. Keep
  -- the host responsible for the native burst length and shot cadence.
  local function update_automatic(e, order)
    local held = W.pulled(e) == true
    local allow = can_pull(e, held)
    if held then order.fired = true end
    if allow ~= order.active then
      order.active = allow
      if not allow and held then A.trigger(e, false) end
      -- An automatic mode in the animation overrides WEAPON. Only an
      -- actual state HOLDFIRE also suppresses these automatic clip rows.
      W.fire_mode(e, allow and order.mode or "AIFIREMODE_HOLDFIRE")
    end
  end
  A.waiting_first_burst = function(e)
    local a = S(e).automatic
    return a and not a.fired and now() - a.requested <= cfg.pull_wait
  end
  -- Eternal's "no mode" leaves the demon's own mode (the engine's spawn default) alone
  A.fire_mode = function(e, mode)
    if mode == nil or mode == "AIFIREMODE_DEFAULT" then return end
    if cfg.strict_automatic then
      if mode == "AIFIREMODE_MAX" then return end
      local s = S(e)
      if mode == "AIFIREMODE_FIREWHENREADY" or mode == "AIFIREMODE_SPRAYWHENREADY" then
        if not s.automatic or s.automatic.mode ~= mode then
          s.automatic = {mode=mode, requested=now()}
        end
        update_automatic(e, s.automatic)
        return
      end
      s.automatic = nil
    end
    if mode == "AIFIREMODE_HOLDFIRE" then
      -- An Eternal state holds fire while its clips fire by their own events (ae_setFireMode WEAPON,
      -- ae_aIPullTrigger). DOOM 2016's fire think takes the clip's mode only when the state's mode is
      -- not HOLDFIRE (R-M5-fire-aim-turn section 1: "either 0 = HOLDFIRE"), so a holding state there
      -- silences the clip too: measured live, the rocket combo's pulls did nothing. WEAPON fires only
      -- on a pull and releases at the burst's end, which is what the Eternal state means: the trigger
      -- is released now and the mode set to WEAPON.
      -- Only a held trigger is released: a release of the engine starts the weapon's wait before its next pull.
      if A.trigger_pulled(e) then A.trigger(e, false) end
      W.fire_mode(e, cfg.strict_automatic and "AIFIREMODE_HOLDFIRE" or "AIFIREMODE_WEAPON")
      return
    end
    W.fire_mode(e, mode)
  end
  -- An explicit pull or release: the engine's pullTrigger and releaseTrigger events. The engine's trigger word
  -- reads pulled only after its fire control has thought again, while Eternal's reads pulled at once: a state that
  -- pulls on enter and leaves when the trigger is no longer pulled (the first ported demon's idle and walking rocket bursts:
  -- t_i_pull_trigger, tma_pull_trigger) left in the same think, the next state released the trigger and no rocket
  -- was ever fired (measured: 0 shots of the default weapon in every run; the demon stood and looked at a
  -- player 7 m away). An ordered pull therefore counts as pulled until the engine has shown it pulled once, or
  -- for cfg.pull_grace seconds when the engine does not take it.
  -- The engine's test fire releases the trigger at once when the muzzle is more than 8 degrees off the aim
  -- (cos 0.99, idAI2::TestFireWeapon), and Eternal's tracker has the weapon on the target when its state pulls
  -- (perfect tracking). So the pull is given to the engine when the engine's own muzzle test passes (the firing
  -- form of the cycle and the aim tracker bring the weapon up). Drop a stale order after cfg.pull_wait.
  local function give_pull(e, s)
    s.pull.pending = false
    s.pull.t = now()
    if cfg.strict_automatic then
      if W.pulled(e) then s.pull.seen = true; return end
      if not s.automatic then W.fire_mode(e, "AIFIREMODE_WEAPON") end
    end
    W.trigger(e, true, false)
  end
  A.trigger = function(e, on)
    local s = S(e)
    if not on then
      s.pull = nil
      W.trigger(e, false, false)
      if cfg.strict_automatic and not s.automatic then W.fire_mode(e, "AIFIREMODE_HOLDFIRE") end
      return
    end
    s.pull = { t0 = now(), t = now(), seen = false, pending = true }
    if can_pull(e) then give_pull(e, s) end
  end
  A.pull_tick = function(e)
    local s = S(e)
    local p = s.pull
    if not p or not p.pending then return end
    if now() - p.t0 > cfg.pull_wait then s.pull = nil
    elseif can_pull(e) then give_pull(e, s) end
  end
  A.trigger_pulled = function(e)
    local s = S(e)
    local held = W.pulled(e) == true
    local p = s.pull
    if p and not p.pending then
      if held then p.seen = true
      elseif p.seen or now() - p.t > cfg.pull_grace then s.pull = nil end
    end
    return held or s.pull ~= nil
  end
  A.weapon_ready = function(e) return W.ready(e) == true end
  -- once a think: the focus follows the enemy; the pull, burst, release and shots are the engine's
  -- A pull can wait for the muzzle only while the requesting state owns the body.
  A.fire_tick = function(e)
    A.recoil_tick(e)
    W.tick(e, 0)
    if not engine_pain(e) then
      local order = S(e).automatic
      if order then
        update_automatic(e, order)
      elseif cfg.strict_automatic then
        local pull = S(e).pull
        if pull and not pull.pending then
          if not can_pull(e, true) then A.trigger(e, false)
          elseif not A.trigger_pulled(e) then W.fire_mode(e, "AIFIREMODE_HOLDFIRE") end
        end
      end
      A.pull_tick(e)
    end
    A.laser_tick(e)
  end

  -- Called after the interrupted state's exit snippets. They can themselves
  -- queue a clip during a pain. No request from that state may be replayed.
  function A.interrupt(e)
    local s = S(e)
    s.pursuit = nil
    if s.automatic then A.fire_mode(e, "AIFIREMODE_HOLDFIRE") end
    s.pull, s.face, s.held, s.request, s.dest = nil, nil, nil, nil, nil
    s.live, s.pained, s.sent_at, s.recoil_state = nil, nil, nil, nil
    INTENTS[e] = nil
    W.suspend(e)
    W.clear(e)
  end

  function A.forget(e)
    st[e], INTENTS[e], MONSTER_TYPES[e] = nil, nil, nil
    W.clear(e)
  end
  -- Recoil. Eternal plays the weapon's recoil clip at every shot at the state's strength (SetRecoilAlpha), and
  -- first passes its alias through the behaviour decl's animation.aliasRemappings for the web node now playing
  -- (0x140717740 -> 0x140716C20): the first row whose source alias and node match gives its replacement, and a
  -- row without one gives no alias: nothing plays (the recoil clip is a delta on one stance; on another stance
  -- four copies lift the feet). 2016 has no remapping: its recoil play takes the alias of the weapon-use entry
  -- the AI has selected, so the converter writes one entry per replacement (RECOIL_ENTRY .. alias) and the entry
  -- of the node now playing is selected here (ai:weapon_use). Where the mod has no such entry, a row without a replacement plays the default clip at no weight (the same pose) and a row
  -- with one keeps the default clip.
  local RECOIL_ENTRY = "recoil:"         -- doomforge/eternal/rules/chassis/aibuild.py RECOIL_ENTRY
  local recoil_entry = {}                -- web node (lower case) -> the weapon-use entry Eternal's rows give it
  for _, row in ipairs(cfg.alias_remaps or {}) do
    if cfg.recoil_alias ~= nil and row.sourceAlias == cfg.recoil_alias then
      for _, node in ipairs(row.webNodes or {}) do
        local k = node:lower()
        if recoil_entry[k] == nil then recoil_entry[k] = RECOIL_ENTRY .. (row.replacementAlias or "") end
      end
    end
  end
  local has_remaps = next(recoil_entry) ~= nil
  local function recoil_apply(e, state_set)
    local s = S(e)
    local entry = "default"
    if has_remaps then
      local cur = e:current_animation()
      entry = cur and recoil_entry[from_web(cur):lower()] or "default"
      if s.use_entry ~= entry then s.use_entry = entry; s.use_ok = e:weapon_use(entry) == true end
    end
    local weight = s.recoil_state or 1
    if entry == RECOIL_ENTRY and not s.use_ok then weight = 0 end
    -- a state's own strength is written whenever the state sets it; between states only a change is
    if state_set or (weight ~= s.recoil_sent and (s.recoil_sent ~= nil or weight ~= 1)) then
      e:recoil(weight)
      s.recoil_sent = weight
    end
  end
  A.recoil = function(e, a) S(e).recoil_state = a; recoil_apply(e, true) end
  A.recoil_tick = function(e) if has_remaps then recoil_apply(e) end end
  -- Lasers. Eternal's laser targeter (FUN_1409671c0, FUN_14096d760, FUN_14096ec70) makes the lasers
  -- of a name when a state enables it (a collection of the targeting decl: one laser per entry,
  -- each on a tag with a start delay and a ribbon; any other name is one laser on that tag), and
  -- ae_setLaserState switches the lasers whose tag or collection is the name, each after its start
  -- delay. 2016's laser targeter draws the same laser (a ribbon from the tag along its direction
  -- to the trace hit) but has no collections and no delays and makes its entries only inside two
  -- stock states, so the entry is made with the product's ai:laser_add and the collections and
  -- delays are kept here. Entries keep the native insertion order.
  local function lval(x) if type(x) == "table" then x = x.value end; return x or 0 end
  local function lasers_named(name)
    for _, c in ipairs(cfg.lasers or {}) do
      if c.collectionName == name then return c.lasers or {}, name end
    end
    return { { tagName = name } }, nil
  end
  local function matches_laser(rec, name)
    return name == "" or rec.tag == name or rec.collection == name
  end
  A.laser = function(e, name, on)
    local s = S(e)
    s.lasers = s.lasers or {}
    if not on then
      for i = #s.lasers, 1, -1 do
        local rec = s.lasers[i]
        if matches_laser(rec, name) then
          e:laser_remove(rec.tag)
          table.remove(s.lasers, i)
        end
      end
      return
    end
    local list, collection = lasers_named(name)
    for _, l in ipairs(list) do
      local tag = l.tagName
      if tag then
        for _, rec in ipairs(s.lasers) do
          if rec.tag == tag then return end
        end
        local ok, why = e:laser_add(tag, l.ribbonDecl)
        if ok then
          table.insert(s.lasers, { tag = tag, collection = collection, delay = lval(l.startDelay) })
        elseif not s.laser_said then
          s.laser_said = true
          warn(("the laser on %s was not made: %s"):format(tag, tostring(why)))
        end
      end
    end
  end
  A.laser_state = function(e, name, on)
    for _, rec in ipairs(S(e).lasers or {}) do
      if matches_laser(rec, name) then
        rec.active = on
        if on and rec.delay > 0 then
          rec.due = now() + rec.delay
        else
          rec.due = nil
          e:laser_state(rec.tag, on and true or false)
        end
      end
    end
  end
  A.laser_active = function(e, name)
    for _, rec in ipairs(S(e).lasers or {}) do
      if matches_laser(rec, name) then return rec.active == true end
    end
  end
  -- once a think: a laser whose start delay has passed goes on
  A.laser_tick = function(e)
    local lasers = S(e).lasers
    if not lasers then return end
    local t = now()
    for _, rec in ipairs(lasers) do
      if rec.due and t >= rec.due then
        rec.due = nil
        e:laser_state(rec.tag, true)
      end
    end
  end
  -- The rear feet's footstep table (Eternal rearFootstepEffectTable): decl names as the Eternal
  -- entityDef has them, which are the mod's own.
  A.rear_footsteps = function(e, front, rear)
    return e:rear_footsteps(front, rear)
  end
  -- The legs as the clips pose them drive 2016's leg rig (Eternal's rig IK starts from the blended
  -- pose with every additive layer; 2016's rig starts from two joints its own clips animate).
  A.posed_legs = function(e)
    return e:posed_legs()
  end
  -- The fk effectors' reference pose from the poseReferenceAnim the fkGraph names (Eternal FUN_140746e70
  -- takes it first; 2016's FUN_140418bf0 takes the anim web's current leaf first, and the effector origin
  -- jumps when a blend's new clip becomes the heavier one).
  A.fk_reference_pose = function(e)
    return e:fk_reference_pose()
  end
  -- The interrupt mode of the demon's animation orders. Eternal's AI command (FUN_1408f2d40) carries intrBlend
  -- MULTI and its processor (FUN_1408f0ee0) gives a forced via ForceAndChangeState (MULTI), a forced node
  -- ForceState (YES); 2016's script orders give a change NO and a forced via ForceState (YES). While a blend
  -- runs from a node without AW_CF_USE_MULTIPLE_INTERRUPT, NO waits, YES ends the blend at once, MULTI nests.
  A.eternal_interrupts = function(e)
    return e:eternal_interrupts()
  end
  A.bounds_query = function() end            -- ExtendedSense bounds queries: nothing the FSM reads
  A.targeting_sequence = function() end      -- the rain targeting set lives in the brain
  A.attack_started = function(e)
    local r = S(e).request
    if r and r.force then r.attack = true end
  end
  A.projectile_position = function(p) return p:position() end
  A.projectile_alive = function(p) return p ~= nil and p:alive() == true and p:position() ~= nil end
  A.steer_projectile = function(p, point) p:steer(point) end
  -- a projectile of the mod's own (its Eternal decl name) from a tag with an exact velocity, units per second
  A.launch = function(e, decl, tag, velocity) return e:launch(decl, joint(tag), velocity) end
  -- the projectiles whose line enters a box of `size` (units; x forward, y left, z up) standing on the demon:
  -- { { projectile = p, seconds = t }, ... }, soonest first
  A.incoming_projectiles = function(e, size) return e:incoming_projectiles(size) or {} end
  -- a launched projectile falls at g units per second squared from now on
  A.projectile_gravity = function(p, g) return p:set_gravity(g) end

  -- damage and effects (the mod's own decls and effect entities)
  A.damage = function(victim, decl, attacker, pos) victim:damage(decl, attacker, pos) end
  -- the explosion's effect entity starts on its detonation condition (Eternal's explosion decl
  -- raises it on the fxEntityDef it spawns)
  A.explode = function(pos, dmg, explosion, attacker)
    local h = weapon.explode(pos, dmg, explosion and cfg.explosion_fx[explosion] or nil, attacker)
    if h then pcall(render.play_effect, h, "FX_DETONATE_START") end
    return h
  end
  A.play_effect = function(name, pos, dir) return render.play_effect(name, pos, dir) end
  A.move_effect = function(h, pos, dir) if h then render.move_effect(h, pos, dir) end end
  A.stop_effect = function(h) if h then render.stop_effect(h) end end
  -- stop the items of an effect entity that started on a condition (FX_NONE: the ones that run from its spawn),
  -- leaving the entity in the world; false when the product cannot
  A.halt_effect = function(h, condition)
    if not h then return false end
    local ok, r = pcall(render.stop_effect, h, condition)
    return ok and r ~= false
  end
  -- raise a start condition of an effect entity's own fx decl (FX_...); false when it has none such
  A.effect_event = function(h, condition)
    if not h then return false end
    local ok, r = pcall(render.play_effect, h, condition)
    return ok and r ~= false
  end
  -- raise / end a condition of the demon's own fx decl (Eternal's FXConditions snippet: the AI's fx start and stop,
  -- FUN_14087f270 -> ai vtable +0x4c0 / +0x4d0)
  -- Snapmap+'s play_effect(e, condition) / stop_effect(e, condition): the engine's idEntity StartFX / StopFX on the
  -- entity's own fx decl (script_api_combat.c, located by signature on both renderers), for an entity of this mod only
  A.fx_condition = function(e, condition, on)
    if not e then return false end
    local ok, r
    if on == false then ok, r = pcall(render.stop_effect, e, condition) else ok, r = pcall(render.play_effect, e, condition) end
    return ok and r ~= false
  end
  -- an Eternal sound event on an entity: the mod's sound decl of that event (the product resolves the short name to the mod's)
  A.sound = function(ent, event)
    if not ent or not event then return false end
    local ok, r = pcall(ent.play_sound, ent, event)
    return ok and r ~= false
  end

  -- pain: the engine's; the brain sets the painString selector and the falter/pushback lockout
  A.pain_string = function(e, s) e:pain_string(s) end
  A.block_pain = function(e, reaction, seconds) e:block_pain(reaction, seconds) end
  -- a pain asked of the engine with no hit (a wound's requested pain): the engine's own pain start picks the clip and
  -- refuses while the demon plays a pain at least as strong or the reaction is blocked (true, or false and why)
  A.wound_pain = function(e, reaction, damage, joint)
    if joint then
      for _, row in ipairs(e:joints() or {}) do
        if row.name == joint then return e:request_pain(reaction, damage, row.index) end
      end
      return false, "wound joint is absent from the current skeleton"
    end
    return e:request_pain(reaction, damage)
  end
  A.pain_anim = function() end               -- the engine plays the clip the pain graph picks
  A.units_per_metre = UPM
  return A
end

return M
