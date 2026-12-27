-- eternal_classes.lua: script functions for the Eternal FSM classes a converted graph names
-- (SC1 3.5.3: every class is a Lua function with the decl's parameter names). Written for the
-- first ported demon's combat graph vocabulary (60 classes: 14 states, 22 transition types, 10 conditions,
-- 14 snippets); the classes are Eternal's shared ones, so other demons reuse them.
--
-- Every engine read or command goes through the adapter table A (ctx.A). adapter_product.lua binds A
-- to the Snapmap+ scripting API; tests bind it to a simulation. Distances are units (the graph
-- module has already converted metres). Semantics are those of DOOM Eternal's executable (Steam
-- build 25216728; lanes TY4b and TYG2), cited by function address; the attack mechanics live in
-- eternal_attacks.lua. cfg carries data only (the converted decls and the clip timing).
--
-- usage: local classes = require("eternal_classes").build(cfg)
--        fsm.new(graph, classes.conditions, classes.actions, { adapter = A, tokens = ..., ... })
--        each frame: classes.tick(machine, e, dt) (beam, rockets, seeker); frame events:
--        classes.frame_event(machine, e, name, args); a launched rocket: classes.rocket(...)

local fsm = require("fsm")
local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre (doomforge/doom2016/units.py)
-- the attack mechanics (beam, helix, rain, seeker): cfg.attacks, else the shared eternal_attacks
local has_default_attacks, default_attacks = pcall(require, "eternal_attacks")
local val, has_flag = fsm.val, fsm.has_flag

local M = {}

-- Host weapon names used for capability filters and the source damage buckets.
local weapons = {
  {"super_shotgun", "PW_DB_SHOTGUN", "weapon_supershotgun"},
  {"combat_shotgun", "PW_SHOTGUN", "weapon_shotgun"},
  {"gauss", "PW_BALLISTA", "weapon_gausscannon"},
  {"rocket_launcher", "PW_ROCKET_LAUNCHER", "weapon_rocketlauncher"},
  {"plasma_rifle", "PW_PLASMA", "weapon_plasmagun"},
  {"heavy_assault", "PW_HEAVY_CANNON", "weapon_heavycannon"},
  {"heavy_machine", "PW_HEAVY_CANNON", "weapon_heavycannon"},
  {"chaingun", "PW_CHAINGUN", "weapon_chaingun"},
  {"pistol", "PW_PISTOL", "weapon_pistol"},
  {"chainsaw", "PW_CHAINSAW", "weapon_chainsaw"},
  {"bfg", "PW_BFG", "weapon_bfg"},
}

local function weapon(name)
  for _, row in ipairs(weapons) do
    if type(name) == "string" and name:lower():gsub("_",""):find(row[1]:gsub("_",""), 1, true) then
      return row[2], row[3]
    end
  end
end

M.weapon = weapon

-- FUN_14081d250 (Eternal 25216728) maps the active reticle to a mask.
-- 1440722a0 and 1440b1fa0 are the flag and reticle enums. 2016 supplies
-- the weapon decl, so choose the ordinary unmodified reticle of its peer.
local capabilities = {
  PW_ROCKET_LAUNCHER=0xaac, PW_SHOTGUN=0x2094, PW_HEAVY_CANNON=0x1118,
  PW_DB_SHOTGUN=0x2092, PW_PLASMA=0xaac, PW_CHAINGUN=0x3114,
  PW_BALLISTA=0x918, PW_CHAINSAW=0x8000, PW_BFG=0x4b2c, PW_PISTOL=0x58,
}
local flags = {
  RANGE_SHORT=2, RANGE_MID=4, RANGE_LONG=8, HITSCAN=16, PROJECTILE=32,
  DPS_LOW=64, DPS_MID=128, DPS_HIGH=256, SPLASH=512, FAST=1024, SLOW=2048,
  RAPID_FIRE=4096, HIGH_SPREAD=8192, LOCKON=16384, MELEE=32768,
}
local function capability_mask(s)
  local result = 0
  for flag in (s or ""):gmatch("%S+") do
    result = result | assert(flags[flag], "unknown offensive capability: " .. flag)
  end
  return result
end

local function direct(ctx, to)
  local A, e = ctx.A, ctx.e
  if A.nav_trace then
    local tr = A.nav_trace(e, to)
    return tr and (tr.reached or (tr.fraction or 0) >= .999), tr and tr.position
  end
  local tr = A.trace(A.position(e), to, {ignore=e})
  return not tr or not tr.hit or tr.entity == A.enemy(e), tr and tr.position
end

M.direct = direct

-- a rain marker's life: Eternal's helix launch (0x140964550) spawns the marker at the rocket's point and posts
-- stopAllFX 3.0 s and remove 8.0 s after it (its ring plays one second); the port stops it at the first
M.RAIN_MARK_SECONDS = 3.0

--- A stored path while the filter that stored it preserves it, else nil.
function M.fresh_path(q, now)
  if type(q) ~= "table" then return nil end
  if q.t and now - q.t > (q.keep or 0) then return nil end
  return q
end

-- painType_t (enum table in the Eternal executable); acceptAnyGreaterThan compares these values.
local PAIN_TYPE = {
  PAIN_NONE = 0, PAIN_TWITCH = 1, PAIN_TWITCH_HEAVY = 2, PAIN_FALTER_LIGHT = 3, PAIN_INTERRUPT = 4,
  PAIN_AUGER_LOOP = 5, PAIN_STUN_LOOP = 6, PAIN_FALTER = 7, PAIN_PUSHBACK = 8,
  PAIN_MELEE_D5_FORWARD_REACT = 9, PAIN_MELEE_D5_LEFT_REACT = 10, PAIN_MELEE_D5_RIGHT_REACT = 11,
  PAIN_MELEE_D5_UPPERCUT_REACT = 12, PAIN_STUN = 13, PAIN_AUGER = 14, PAIN_FIRE = 15, PAIN_STAGGER = 16,
  PAIN_STAGGER_VULNERABLE = 17, PAIN_KNOCKDOWN = 18, PAIN_LIVING_RAGDOLL = 19, PAIN_DEATH = 20,
  PAIN_FULL_GIB = 21,
}
M.PAIN_TYPE = PAIN_TYPE

-- painReactionData_t's defaults: an element the list adds is { secondsInPast 4.0, number 1, damageThreshold_perPain 0,
-- totalDamage 0, painType PAIN_FALTER } (the list's resize, FUN_14072fa90); the condition itself defaults to
-- acceptAnyGreaterThan and onlyFromEnemies true, requireAll and onlyFromTarget false (FUN_1421813f0). So an element
-- left empty ({}) is "a falter or any greater pain, from an enemy, with damage, in the last 4 s": twitches, the
-- light falter and the interrupt never count.
M.PAIN_REACTION_DEFAULT = { secondsInPast = 4.0, number = 1, damageThreshold_perPain = 0,
                            totalDamage = 0, painType = "PAIN_FALTER" }
M.PAIN_TAKEN_DEFAULT = { acceptAnyGreaterThan = true, onlyFromEnemies = true, requireAll = false,
                         onlyFromTarget = false }

local DEFAULT_CFG = {
  attackgraph = nil,          -- generated attack graph module (raw decl), required for ShouldAttack
  positioning = nil,          -- generated aipositioningparms data (raw decl edit.data)
  monster_types = nil,        -- generated ai_monster_types module (Eternal's aiMonsterType_t: name -> flag)
  targeting = nil,            -- generated lasertargeter decl (raw, edit)
  waveblast = nil,            -- generated waveblast decl (raw, edit)
  tables = {},                -- controlPointTable name -> knots (eternal_attacks.table_knots)
  -- the demon's own attack facts (the spec's class_config): the rain clip's FIREPOINT time and joint, the
  -- seeker's source tag, the beam damage decl's retrigger and radius
  rain_clip_T = nil,
  rain_launch_tag = nil,
  seeker_tag = nil,
  beam_damage = nil,
  default_fire_mode = "AIFIREMODE_DEFAULT",
  default_item = 0,           -- EquipInventoryItem itemIndex when omitted (TY4 A 3.2)
  -- the node an attack returns to when its attack-graph entry names only the clip (via): the demon's
  -- combat idle (the spec's class_config)
  attack_dest = nil,
  -- animWeb subwebs that are locomotion (idle, walk, run, the stationary turns): while the web plays
  -- one of these no attack clip owns the body (the spec's class_config)
  locomotion_subwebs = {},
  turn_deg = 10,              -- the facing within which the body counts as facing its target
  -- the engine turns the body toward the aim focus by itself once the demon is held (A.face); a
  -- turn that makes no progress for turn_settle_seconds (the focus is inside the aim tracker's yaw
  -- limit, so the engine leaves the body alone and the barrel tracks), or lasts turn_seconds, is over
  turn_settle_seconds = 0.5,
  turn_seconds = 3.0,
  turn_moving_deg = 2,        -- a change of the facing angle that counts as the body still turning
  -- the hanging demon's layer (the second ported demon's)
  locomotion = nil,           -- an enemy_locomotion object with the "perch" mode, or nil: the demon never perches
  node_flags = nil,           -- animWeb node name -> custom flags (string or list): Shared_WebNodeHasCustomFlags
  force_entry = nil,          -- via nodes with exits but no incoming edge from another node
  node_index = nil,           -- animWeb node name -> the variable its blend picks its clip by (anim[hangoutIndex]): a pose
  attack_blend_frames = 6,    -- the blend of an attack graph attack's forced via node (Eternal FUN_14076e130)
  beam_shot_range = nil,      -- the demon's AI component's beamShotRange (enemy_brain: spec.classes.component)
  fsm_event_seconds = 0.25,   -- how long an event sent to the FSM is visible [not established]
  hangout_find_interval = 0.5, -- seconds a spot search is kept (the search traces the room)
  -- the demon's walk speed, units per second: lets the library apply maxTravelTime (a spot more than
  -- maxTravelTime seconds away on foot is not offered); nil: the library's own default, or none
  walk_speed = nil,
  hangout_score = nil,        -- optional function(spot) -> number: the demon's own order of the library's list (higher first)
  -- the demon's hangout aipositioningparms data (R-M5 section 3; distances in units; enemy_brain: spec.classes.hangout);
  -- nil: no hangout search (the cooldown is the library's: spec.perch.cooldown_seconds)
  hangout_parms = nil,
  hangout_arrive_radius = 0.6096 * UPM,   -- FUN_1407c96f0: within 32 units (0.6096 m) of the cover node
  -- the demon's AI component's grenadeLauncherInfo (enemy_brain: spec.classes.component): enemyMoveIntervalToTrigger
  -- from the decl; nil: no grenade launcher (ATRON_UseGrenades answers no)
  grenade_launcher = nil,
  -- the grenade launcher's radius is info+0x9c, which no decl sets and whose default was not read: 2 m is a placeholder
  grenade_launcher_radius = 2 * UPM,
  enemy_sample_interval = 0.1, -- seconds between the 32 enemy position samples (interval not read; 32 x 0.1 s spans the 2.5 s window)
  -- throwing (Shared_CanThrowProjectile, idShared_ThrowProjectile): the gravity a thrown projectile flies under and
  -- its arc is solved under (units/s^2): DOOM Eternal's g_gravity, "20.3073" m/(s*s) in 25216728 (read; the same
  -- number as doomforge.eternal.rules.gore.destructibles.ETERNAL_GRAVITY_MPS2, a test holds them equal), given to
  -- each projectile (M.launch_throw); 2016's 1066 units/s^2 is the same rate. Then the clip rows that launch a
  -- throw (a component's own event names, the demon's spec: { [event] = true }), the tag an arc is tested from
  -- before the clip names one, else the height above the origin, and the demon's height for the dodge box's z
  gravity = 20.3073 * UPM,
  launch_events = nil,
  throw_tag = nil,
  throw_height = 0,
  character_height = nil,
  min_throw_dot = nil,         -- the aiBehavior's minThrowDot (bdef+0x21c): nil reads it from cfg.behavior
  behavior = nil,              -- the keys of the demon's own aiBehavior (its spec's behavior module's edit: minThrowDot)
  positionings = nil,          -- the demon's own positionings module (every positioning decl its graph names)
  simple_targeting = false,    -- the AI's "simple targeting" flag (OC_ShouldMegaBeam skips the muzzle visibility test)
  role_scale = 1,              -- the AI's role scale (ai+0x15c) on maxDistanceFromEnemy
  rage = nil,                  -- the AI's rage configuration (ai+0x5780); nil = none (the second ported demon's)
  path_distance_metres = true, -- PathDistance's distanceRange is metres and the converter leaves it raw (fsm_lua note)
}

local function wrap180(a)
  a = (a + 180) % 360
  if a < 0 then a = a + 360 end
  return a - 180
end

-- aiAwareness_t (DOOMEternalx64vk.25216728, its enum string table 0x1438926e0: AIAWARE_UNAWARE, AIAWARE_LOST,
-- AIAWARE_SUSPECTED, AIAWARE_CONFIRMED, then AIAWARE_MAX): an awareness_min compares these values. CONFIRMED is the
-- highest, the level Eternal's combat needs (behavior_shared leaves combat when SocialRelationAvailable at CONFIRMED
-- fails; R-AR6). The adapter answers in these names (adapter_product: 2016's own four levels, the same set).
local AWARE = { AIAWARE_UNAWARE = 0, AIAWARE_LOST = 1, AIAWARE_SUSPECTED = 2, AIAWARE_CONFIRMED = 3 }
M.AWARE = AWARE

-- Pain anim choice in the pain graph (FUN_14071c8b0, comparison 0x14071d92c..0x14071d951): an anim
-- is accepted when its optionalString equals painString, or both are empty, or the node or the
-- anim has PAINFLAG_IGNORE_OPTIONAL_STRING; a node with no accepted anim hands over along its link
-- (stationary_f -> fallback_f, stationary_p -> fallback_p). Returns the webNode or nil.
function M.select_pain_anim(paingraph, reaction, pain_string, damage_dir)
  local edit = paingraph and (paingraph.edit or paingraph) or {}
  local sub
  for _, sg in ipairs(edit.subGraphs or {}) do
    if sg.params and sg.params.painType == reaction then sub = sg.params end
  end
  if not sub then return nil end
  local nodes = {}
  for _, nd in ipairs(sub.nodes or {}) do nodes[nd.params.name] = nd.params end
  local next_of = {}
  for _, ln in ipairs(edit.links or {}) do next_of[ln.params.startNode] = ln.params.endNode end
  local ps = pain_string or ""
  local function accepted(node, anim)
    local s = anim.optionalString or ""
    return s == ps or (s == "" and ps == "") or has_flag(node.painFlags, "PAINFLAG_IGNORE_OPTIONAL_STRING")
        or has_flag(anim.painFlags, "PAINFLAG_IGNORE_OPTIONAL_STRING")
  end
  for _, nd in ipairs(sub.nodes or {}) do
    local node = nd.params
    if not node.subgraphProxy and not has_flag(node.painFlags, "PAINFLAG_MOVING") and node.anims then
      local seen = {}
      while node and not seen[node.name] do
        seen[node.name] = true
        local fallback_dir
        for _, a in ipairs(node.anims or {}) do
          if accepted(node, a) then
            local dir = a.damageDir or "DAMAGEDIR_FRONT"
            if dir == (damage_dir or "DAMAGEDIR_FRONT") then return a.webNode end
            fallback_dir = fallback_dir or a.webNode
          end
        end
        if fallback_dir then return fallback_dir end
        node = nodes[next_of[node.name]]
      end
      return nil
    end
  end
  return nil
end

-- An outgoing hit belongs to its victim, even if the attacker has since switched targets.
-- Retain just the longest history requested by the graph.
function M.hit_window(graph)
  local seconds
  local function visit(t)
    for key, v in pairs(t) do
      if v == "Shared_LastAttackHit" then seconds = seconds or 0 end
      if key == "requiredDamages" and type(v) == "table" then
        for _, d in ipairs(v) do seconds = math.max(seconds or 0, val(d.secondsInPast, 0)) end
      elseif type(v) == "table" then visit(v) end
    end
  end
  visit(graph)
  return seconds
end

function M.record_hit(m, victim, hit, window)
  if (hit.amount or 0) <= 0 then return end
  local mem, now = m.mem, m.now()
  if victim == mem.__action_target and mem.__attack_started then mem.__attack_hit = true end
  if mem.__last_cast and victim == mem.__last_cast.target then mem.__last_cast.hit = true end
  if window == 0 then return end
  local rows = mem.__hits or {}
  while rows[1] and rows[1].time < now - window do table.remove(rows, 1) end
  rows[#rows + 1] = { victim = victim, time = now, amount = hit.amount, damage = hit.damage_decl or hit.damage }
  mem.__hits = rows
end

function M.build(user_cfg)
  local target_rule = require("enemy_target")   -- who the demon fights: DOOM 2016's rule (the SDK's generic tier)
  local cfg = {}
  for k, v in pairs(DEFAULT_CFG) do cfg[k] = v end
  for k, v in pairs(user_cfg or {}) do cfg[k] = v end
  local attacks = cfg.attacks or (has_default_attacks and default_attacks) or nil
  if not attacks then error("eternal_classes.build needs cfg.attacks (the demon's attack mechanics module)") end

  local C, S, N = {}, {}, {}   -- conditions (and transition types), state classes, snippets
  local rt                     -- the attack runtime record of a machine (defined with the attack runtime below)
  local min_throw_dot          -- the aiBehavior's minThrowDot (defined with Shared_ShouldTurn below)

  local function target(ctx)
    local m, A = ctx.m, ctx.A
    local t = ctx.attack_target or m.mem.__action_target
    if t ~= nil and A.alive(t) then return t end
    return A.enemy(ctx.e)
  end
  M.target = target

  local function commit_target(ctx)
    local A, m, e = ctx.A, ctx.m, ctx.e
    local t = m.mem.__pending_target
    m.mem.__pending_target = nil
    if not t or not target_rule.holds(A, e, t, target_rule.COMBAT) then
      t = target(ctx)
      if t and not target_rule.holds(A, e, t, target_rule.COMBAT) then t = nil end
    end
    m.mem.__action_target = t
    if t and t ~= A.enemy(e) then A.set_enemy(e, t) end
    return t
  end

  local function yesno(b) return b and "TRANSCODE_YES" or "TRANSCODE_NO" end

  local function in_range_angle(ctx, p)
    local A, e, t = ctx.A, ctx.e, target(ctx)
    if not t then return false end
    local d = p.use2Dchecks and A.flat_distance(e, t) or A.distance(e, t)
    local r = p.range or {}
    if ctx.m.notes then
      ctx.m:why(string.format("range %.0f in %s..%s, angle %.0f of %s", d, tostring(r.minRange), tostring(r.maxRange),
        A.angle_to(e, t), tostring(val(p.maxAngle, nil))))
    end
    if r.minRange and d < r.minRange then return false end
    if r.maxRange and d > r.maxRange then return false end
    local vr = p.verticalRange
    if vr then
      local h = math.abs(A.height_delta(e, t))
      if vr.minRange and h < vr.minRange then return false end
      if vr.maxRange and h > vr.maxRange then return false end
    end
    local ma = val(p.maxAngle, nil)
    if ma then
      local ang
      if p.targetRelative then
        local point = p.useMyViewPos and A.eye_position and A.eye_position(e)
        ang = A.target_aim_angle(t, point or e, p.useTargetViewPos)
      else ang = A.angle_to(e, t) end
      if math.abs(ang) > ma then return false end
    end
    return true
  end

  -- Shared_TargetVisible (FUN_140a0cc20): useSimpleCheck = "had a visible enemy within
  -- secondsInPast" (default 0.1 s); otherwise the visibility test of the moment (an anim query in
  -- Eternal, answered DEFERRED first; here the adapter's line of sight, checkMuzzle default true).
  local function visible(ctx, p)
    local A, e, t = ctx.A, ctx.e, target(ctx)
    if not t then return false end
    local now = ctx.m.now()
    local seen = A.can_see(e, t)
    if seen then ctx.m.mem.__last_seen = now end
    if p.useSimpleCheck then
      local past = val(p.secondsInPast, 0.1)
      local ls = ctx.m.mem.__last_seen
      return ls ~= nil and now - ls <= past
    end
    if seen and p.checkMuzzle ~= false and A.can_see_from then
      return A.can_see_from(e, t, "muzzlereference")
    end
    return seen
  end

  local function wound_active(ctx, p)
    local A, e = ctx.A, ctx.e
    local list = p.woundList or {}
    if #list == 0 then return false end
    local all = p.requireAll
    for _, w in ipairs(list) do
      local on = A.wound_active(e, w)
      if all and not on then return false end
      if not all and on then return true end
    end
    return all and true or false
  end

  -- idAICondition_Shared_InterruptWindow (0x1407d7270): the child FSM of the evaluating FSM's
  -- current state, open when its window end is < 0 (unlimited) or later than now.
  local function interrupt_window(ctx)
    local inst = ctx.inst
    if not inst.child then return false end
    return ctx.m:window_open(inst.child.def.name)
  end

  -- idAICondition_Shared_PainTaken (FUN_1407c9240): per element, the pains of the listed type
  -- (== or >= with acceptAnyGreaterThan) newer than secondsInPast with frame damage strictly above
  -- damageThreshold_perPain; it passes with at least `number` of them and totalDamage summed.
  -- requireAll: every element must pass; otherwise one passing element suffices; an empty list
  -- passes.
  local function pain_taken(ctx, p)
    local m = ctx.m
    local list = p.painReactionList or {}
    if #list == 0 then return true end
    local now = m.now()
    local D = M.PAIN_REACTION_DEFAULT
    local all_ok = true
    for _, el in ipairs(list) do
      local past = val(el.secondsInPast, D.secondsInPast)
      local want = el.painType or D.painType
      local need = el.number or D.number
      local thr = el.damageThreshold_perPain or D.damageThreshold_perPain
      local total = el.totalDamage or D.totalDamage
      local n, sum = 0, 0
      local PT = M.PAIN_TAKEN_DEFAULT
      local any_greater = p.acceptAnyGreaterThan
      if any_greater == nil then any_greater = PT.acceptAnyGreaterThan end
      local from_enemies = p.onlyFromEnemies
      if from_enemies == nil then from_enemies = PT.onlyFromEnemies end
      for _, h in ipairs(m.pain_history) do
        local type_ok = true
        if want then
          local a, b = PAIN_TYPE[h.reaction] or -1, PAIN_TYPE[want] or -1
          type_ok = any_greater and (a >= b) or (a == b)
        end
        local enemy_ok = not from_enemies or h.attacker == nil or not ctx.A.enemy or h.attacker == ctx.A.enemy(ctx.e)
        if type_ok and enemy_ok and now - h.t <= past and (h.damage or 0) > thr then
          if not p.onlyFromTarget or h.attacker == nil or h.attacker == target(ctx) then
            n = n + 1; sum = sum + (h.damage or 0)
          end
        end
      end
      local ok = n >= need and sum >= total
      if not ok and m.notes then
        local last = m.pain_history[#m.pain_history]
        m:why(last and string.format("last pain %s %.2f s ago with damage %.0f; %d of %d count", tostring(last.reaction),
          now - last.t, last.damage or 0, n, need) or "no pain yet")
      end
      if ok and not p.requireAll then return true end
      if not ok then all_ok = false end
    end
    return p.requireAll and all_ok or false
  end

  -- The positioning parms a link names, else the AI's own (R-M5 read ReachedViablePosition taking the transition's
  -- positioningParmsDecl, else the AI's; Shared_Reposition's commonParms.positioningParms, else the AI's default,
  -- FUN_140a06220 -> FUN_1407c8f20). A name is an aipositioningparms decl ("<demon>/aggressive"); a dataName
  -- ("aggressive") names the decl of that name beside the AI's own (inferred from the data: every dataName the graphs
  -- write is a decl in the folder of the AI's default parms). The decls are the demon's own positionings module (every
  -- positioning decl the converted graph names, by name: cfg.positionings, which enemy_brain.class_config gives from the
  -- spec). Never a module by a name every demon writes: one Lua state serves every demon of a pack (R-SK1).
  local positionings = cfg.positionings or {}
  local function position_parms(name, data_name)
    local decls = positionings.decls or {}
    if name and name ~= "" and decls[name] then return decls[name] end
    if data_name and data_name ~= "" and positionings.default then
      local sib = positionings.default:gsub("[^/]+$", data_name)
      if decls[sib] then return decls[sib] end
    end
    return cfg.positioning or {}
  end
  M.position_parms = position_parms

  -- ---- attack graph (Shared_ShouldAttack, FUN_140a06a90 / FUN_14090b530) ----
  local subgraphs, attack_clips = {}, {}
  if cfg.attackgraph then
    for _, row in ipairs(cfg.attackgraph.edit.subGraphs) do
      local sg = row.params
      subgraphs[sg.name] = subgraphs[sg.name] or sg
      for _, node in ipairs(sg.nodes or {}) do
        for _, attack in ipairs(node.params.attackList or {}) do
          local via = attack.viaNode or attack.intoNode
          if via then attack_clips[via] = true end
        end
      end
    end
  end
  local function subgraph(name)
    if not cfg.attackgraph then error("ShouldAttack needs cfg.attackgraph (the converted attack graph)") end
    return subgraphs[name]
  end

  -- The demon's walk state as an attack's validWalkStates reads it (FUN_140901660, the VALIDATE_WALKSTATE block): not
  -- moving needs VALIDITY_USABLE_WHILE_STOPPED; moving, the move's walk state: walking needs _WHILE_WALKING, running
  -- _WHILE_RUNNING (and the engine's state 4, outside the move cycle, _OUTSIDE_MOVE_CYCLE, which the port cannot tell
  -- from walking: a move this brain ordered is walking or running by the gait it asked for).
  local WALK_FLAG = { stopped = "VALIDITY_USABLE_WHILE_STOPPED", walking = "VALIDITY_USABLE_WHILE_WALKING",
                      running = "VALIDITY_USABLE_WHILE_RUNNING" }
  local function walk_state(ctx)
    local mem = ctx.m.mem
    if mem.__motion ~= "move" or ctx.A.move_done(ctx.e) then return "stopped" end
    return (mem.__gait == "WALKSTATE_RUNNING" or mem.__gait == "WALKSTATE_SPRINTING")
        and "running" or "walking"
  end
  M.walk_state = walk_state

  -- validatorTypes: a criteria block runs only the checks its written validatorTypes lists; one that writes none runs
  -- every check when it is an attack's (FUN_140abb020 keeps FUN_140abaf00's 0xffffffff) and none when it is a node's or a
  -- subgraph's (FUN_140abb930 / FUN_140abba00 write 0 after it; R-AR7, read). FUN_140901660 tests each check by its bit.
  local function validates(vc, kind, block)
    if vc.validatorTypes == nil then return block == nil or block == "attack" end
    return has_flag(vc.validatorTypes, kind)
  end

  -- aiActionValidationCriteria_t defaults (constructor FUN_140abaf00, read: validatorTypes and validWalkStates every
  -- bit, advancedFlags 0x80, arcDirection 0, arcHalfLength 45, distanceRange 0..20 m on the target predicted
  -- predictionTime ahead, distanceRange_absolute 0..9999 m on the current position, attackTimer none).
  -- The checks in FUN_140901660's order where the port has them: absolute range, VALIDATE_TIMERS (the attackTimer has
  -- run out: its stored point is past, FUN_140886550; then timers_required), VALIDATE_BEHAVIOR_KEYS (the AI's list,
  -- fsm.lua keys_valid), VALIDATE_TOKENS, VALIDATE_WALKSTATE, the distance and the arc.
  -- The second value says which criterion refused (the brain's A note; built only while a listener reads).
  -- block: "attack" (default), "node" or "subgraph": an attack's block the decl leaves out is the constructor's (every
  -- check, 0..20 m, the arc 0 +- 45), a node's or a subgraph's checks nothing.
  local function criteria_ok(ctx, vc, block)
    if not vc then
      if block and block ~= "attack" then return true end
      vc = {}
    end
    local A, e, t, m = ctx.A, ctx.e, target(ctx), ctx.m
    local say = m.notes ~= nil
    if cfg.attack_source and validates(vc, "VALIDATE_PRECONDITIONS", block)
        and not cfg.attack_source(ctx, vc) then return false, "source node" end
    if validates(vc, "VALIDATE_TIMERS", block) then
      if vc.attackTimer and vc.attackTimer ~= "" and m:timer_elapsed(vc.attackTimer) <= 0 then
        return false, say and string.format("attack timer %s %.2f s to go", vc.attackTimer, -m:timer_elapsed(vc.attackTimer)) or "attackTimer"
      end
      if vc.timers_required then
        local ok, why = m:timers_ok(vc.timers_required)
        if not ok then return false, "timer " .. tostring(why) end
      end
    end
    if validates(vc, "VALIDATE_BEHAVIOR_KEYS", block) and not m:keys_valid(vc.behaviorKeys) then return false, "behavior keys" end
    if validates(vc, "VALIDATE_WALKSTATE", block) and vc.validWalkStates then
      local ws = walk_state(ctx)
      if not has_flag(vc.validWalkStates, WALK_FLAG[ws]) then return false, "walk state " .. ws end
    end
    if validates(vc, "VALIDATE_DISTANCE", block) then
      local d = A.flat_distance(e, t)
      local pt = val(vc.predictionTime, 0)
      local dp = d
      if pt > 0 and A.predict and A.flat_distance_to then dp = A.flat_distance_to(e, A.predict(t, pt, A.position(e))) end
      local r = vc.distanceRange or {}
      if dp < (r.minRange or 0) then return false, say and string.format("predicted range %.0f under %.0f", dp, r.minRange or 0) end
      if dp > (r.maxRange or 20 * UPM) then return false, say and string.format("predicted range %.0f over %.0f", dp, r.maxRange or 20 * UPM) end
      local ra = vc.distanceRange_absolute or {}
      if d < (ra.minRange or 0) then return false, say and string.format("range %.0f under %.0f", d, ra.minRange or 0) end
      if d > (ra.maxRange or 9999 * UPM) then return false, say and string.format("range %.0f over %.0f", d, ra.maxRange or 9999 * UPM) end
    end
    if validates(vc, "VALIDATE_DIRECTION", block) then
      local dir = val(vc.arcDirection, 0)
      local half = val(vc.arcHalfLength, 45)
      local off = math.abs(wrap180(A.angle_to(e, t) - dir))
      if off > half then return false, say and string.format("angle %.0f outside arc %.0f +- %.0f", A.angle_to(e, t), dir, half) end
    end
    if validates(vc, "VALIDATE_TOKENS", block) then
      for _, tok in ipairs(vc.requiredTokens or {}) do
        if type(tok) == "string" and not fsm.token_available_for(m, tok) then return false, "token " .. tok end
      end
    end
    if has_flag(vc.advancedFlags, "VALIDITY_VISIBILITY_REQUIRED") and not A.can_see(e, t) then return false, "target not visible" end
    if has_flag(vc.advancedFlags, "VALIDITY_CHECK_DIRECT_NAV_TO_TARGET") and A.nav_trace then
      local tr = A.nav_trace(e, A.position(t))
      if not tr or not (tr.reached or (tr.fraction or 0) >= .999) then return false, "no direct floor path" end
    end
    return true
  end

  -- revalidating: the request carries AIATTACKFLAG_REVALIDATING (ShouldAttack's attackFlags, passed whole into the
  -- request by FUN_14090d280 / d360 / d2f0): FUN_14090b530 then skips the subgraph's and the node's criteria (R-AR7, read)
  local function collect_attacks(ctx, sgname, node_filter, out, seen, no, revalidating)
    seen = seen or {}
    if seen[sgname] then return end
    seen[sgname] = true
    local sg = subgraph(sgname)
    if not sg then return end
    for _, px in ipairs(sg.proxySubgraphNames or {}) do collect_attacks(ctx, px, node_filter, out, seen, no, revalidating) end
    local ok, why = true, nil
    if not revalidating then ok, why = criteria_ok(ctx, sg.validationCriteria, "subgraph") end
    if not ok then
      if no then no[#no + 1] = sgname .. "/*=" .. tostring(why) end
      return
    end
    for _, nd in ipairs(sg.nodes or {}) do
      local np = nd.params
      if (not node_filter or np.name == node_filter) and np.enabled ~= false then
        ok, why = true, nil
        if not revalidating then ok, why = criteria_ok(ctx, np.validationCriteria, "node") end
        if not ok then
          if no then no[#no + 1] = sgname .. "/" .. tostring(np.name) .. "/*=" .. tostring(why) end
        else
          for _, at in ipairs(np.attackList or {}) do
            local via = at.viaNode or at.intoNode
            ok, why = criteria_ok(ctx, at.validationCriteria, "attack")
            if ok then
              ok, why = ctx.A.attack_valid(ctx.e, via, at, np)
              if not ok and not why and no then why = "animation not valid: " .. tostring(via) end
            end
            if ok then
              out[#out + 1] = { subgraph = sgname, node = np.name, name = at.attackName, viaNode = via,
                                destNode = at.destNode, attack = at, weight = at.weight or 1,
                                criteria = { sg.validationCriteria, np.validationCriteria, at.validationCriteria } }
            elseif no then
              no[#no + 1] = sgname .. "/" .. tostring(np.name) .. "/" .. tostring(at.attackName) .. "=" .. tostring(why)
            end
          end
        end
      end
    end
  end

  -- Selection mode 3 (FUN_14090b530): weighted random by `weight` (default 1).
  local function weighted_pick(m, list)
    local total = 0
    for _, a in ipairs(list) do total = total + a.weight end
    if total <= 0 then return list[1] end
    local r = m:uniform() * total
    local acc = 0
    for _, a in ipairs(list) do
      acc = acc + a.weight
      if r < acc then return a end
    end
    return list[#list]
  end

  -- Does the animWeb node now playing carry a custom flag (cfg.node_flags: the demon's generated web module, or
  -- the adapter's anim_custom_flags)? Unknown flags answer no.
  local function node_flags(ctx, cur)
    if ctx.A.anim_custom_flags then return ctx.A.anim_custom_flags(ctx.e) end
    if cfg.node_flags then return cfg.node_flags[cur or ctx.A.current_animation(ctx.e)] end
  end
  local function node_has(have, flag)
    if type(have) == "string" then return have:find(flag, 1, true) ~= nil end
    if type(have) == "table" then for _, f in ipairs(have) do if f == flag then return true end end end
    return false
  end

  local function choose_attack(ctx, p)
    local m = ctx.m
    local category = p.categoryName
    if category == nil or category == "" then category = M.SHOULD_ATTACK_DEFAULT.categoryName end
    local list = {}
    -- the A note: category, node filter, the pick, the attacks that were valid with their weights, the refused
    -- ones with the criterion that refused each
    local no = m.notes and {} or nil
    collect_attacks(ctx, category, p.nodeName, list, nil, no, has_flag(p.attackFlags, "AIATTACKFLAG_REVALIDATING"))
    local pick = #list > 0 and weighted_pick(m, list) or nil
    if no then
      local okl = {}
      for i, a in ipairs(list) do okl[i] = tostring(a.name) .. ":" .. tostring(a.weight) end
      m:note("A", string.format("%s\t%s\t%s\t%s\t%s", tostring(category), tostring(p.nodeName or ""),
        pick and tostring(pick.name) or "-", table.concat(okl, ";"), table.concat(no, ";")),
        "attack/" .. tostring(category) .. "/" .. tostring(p.nodeName or ""), pick ~= nil)
      if not pick then m:why(#no > 0 and no[1] or "no attack in the category") end
    end
    return pick
  end

  -- Shared_ShouldAttack (FUN_140a06a90), its gates in the executable's order:
  --   1. the node now playing has AW_CF_UNINTERRUPTIBLE: no ("currentState.HasCustomFlag( AW_CF_UNINTERRUPTIBLE )");
  --   2. waitForPendingAttackCheck (default true: decls only ever write it false) on a node flagged AW_CF_ATTACK,
  --      or waitForPendingAttackCheckAlways on any node, while the clip has not raised its attack check
  --      (ae_makeAttackCheck sets the AI memory's AttackCheckPending, ae_clearAttackCheck and every attack start
  --      clear it, FUN_14076db90): no ("!ai->GetMemory().AttackCheckPending()"). This is how a melee chain starts
  --      its next attack at the clip's check frame instead of after the clip, and why an attack clip without
  --      the row plays to its end;
  --   3. the target and its awareness, then the attack graph: the link's categoryName, which the class's constructor
  --      (FUN_14212bc50, R-AR5) sets to "default" when the decl writes none.
  M.SHOULD_ATTACK_DEFAULT = { categoryName = "default" }
  C.Shared_ShouldAttack = function(ctx, p)
    local m, t = ctx.m, target(ctx)
    if p.useActionTarget == false then t = ctx.A.enemy(ctx.e) end
    if not t then return false end
    local flags = node_flags(ctx)
    if node_has(flags, "AW_CF_UNINTERRUPTIBLE") then m:why("the node is AW_CF_UNINTERRUPTIBLE"); return false end
    local pending = m.mem.__attack_check ~= nil
    if not pending and (p.waitForPendingAttackCheckAlways
        or (p.waitForPendingAttackCheck ~= false and node_has(flags, "AW_CF_ATTACK"))) then
      m:why("no attack check pending"); return false
    end
    local pick = choose_attack(ctx, p)
    if not pick then return false end
    m.mem.__pending_attack = pick
    return "TRANSCODE_ATTACK"
  end

  -- 0x140a07380 visits the admitted relations until one supplies a viable attack. Keep
  -- the candidate local to this check. A probed link can be passed over for another link.
  C.Shared_ShouldAttack_Social = function(ctx, p)
    if p.waitForPendingAttackCheck ~= false and p.waitForPendingAttackCheck ~= 0
        and not ctx.m.mem.__attack_check and node_has(node_flags(ctx), "AW_CF_ATTACK") then return false end
    local rows = target_rule.relations(ctx.A, ctx.e, {
      minRespect = p.minRespect, maxRespect = p.maxRespect, minEmotion = p.minEmotion, maxEmotion = p.maxEmotion,
      awareness_min = "AIAWARE_CONFIRMED", ambientOnly = p.ambientOnly, range = val(p.maxRange, 190.48) * UPM,
    })
    for _, row in ipairs(rows) do
      local candidate = setmetatable({ attack_target = row.entity }, { __index = ctx })
      local pick = choose_attack(candidate, p)
      if pick then
        ctx.pipe.attack_target, ctx.pipe.attack = row.entity, pick
        return "TRANSCODE_ATTACK"
      end
    end
    return false
  end

  -- ---- the rest of the transition types ----
  C.Shared_DefaultUse = function() return "TRANSCODE_DEFAULT_USE" end
  C.Shared_ChildFinished = function(ctx)
    return ctx.m:child_done(ctx.e, ctx.inst, ctx.state) and "TRANSCODE_CHILD_FINISHED" or false
  end
  C.idAICondition_Shared_ChildFinished = function(ctx) return ctx.m:child_done(ctx.e, ctx.inst, ctx.state) end
  C.Shared_MoveDone = function(ctx) return ctx.A.move_done(ctx.e) and "TRANSCODE_YES" or false end
  C.MoveFailed = function() return false end

  -- Who the demon fights is DOOM 2016's (the owner, 2026-11-23: ports target as 2016's demons do): the condition is
  -- evaluated on the engine's social relations by the SDK's enemy_target.lua, which is 2016's own
  -- Shared_SocialRelationAvailable (VK 0x1405F4930, read): the graph's respect, emotion and awareness bands by name,
  -- playersOnly / noPlayers, filterOutOffLimits, ambientOnly, and the pick (the nearest of the most hostile emotion).
  -- Eternal's class has the same fields and defaults (Eternal ctor FUN_1420ded20, read; its emotion list is one
  -- longer and its range 190.48 m is 2016's 10,000 units). setActionTarget leaves the pick pending for a state that
  -- commits it (a pursuit move or a child FSM with commitActionTarget), so the graph's own re-pick points switch targets;
  -- checkActionTargetObsolete answers whether the committed target is still among the relations. filterOutOffLimits
  -- drops an actor the engine marks off-limits: both games keep one flag per actor (2016 idActor volatile offLimits,
  -- its virtual +0x580, VK 0x140427550 / GL 0x140426600; Eternal's +0x6B8, FUN_140B2FC30, the flag within a time),
  -- which a sync interaction sets on its instigator (2016 idDeclSyncInteraction markInstigatorOffLimits), read
  -- through Snapmap+'s e:off_limits() (A.off_limits). Eternal's own range (FUN_140A09B50): maxRange (metres, default
  -- 190.48), or the int its temp memory holds under rangeString when the key is there; use2DChecks measures it on the
  -- ground plane. The class carries every field it evaluates by name, so the graph's values are this class's whatever
  -- SDK a build reads.
  C.Shared_SocialRelationAvailable = function(ctx, p)
    local metres = val(p.maxRange, nil)
    if p.rangeString and p.rangeString ~= "" and type(ctx.m.mem[p.rangeString]) == "number" then
      metres = ctx.m.mem[p.rangeString]
    end
    local list, pick = target_rule.available(ctx.A, ctx.e, {
      minRespect = p.minRespect, maxRespect = p.maxRespect, minEmotion = p.minEmotion, maxEmotion = p.maxEmotion,
      awareness_min = p.awareness_min, awareness_max = p.awareness_max, playersOnly = p.playersOnly,
      noPlayers = p.noPlayers, ambientOnly = p.ambientOnly, filterOutOffLimits = p.filterOutOffLimits,
      range = metres and metres * UPM or nil, flat = p.use2DChecks == true,
    })
    if p.setPotentialTargets then
      local all = {}
      for i, r in ipairs(list) do all[i] = r.entity end
      ctx.m.mem.__potential_targets = all
    end
    if p.checkActionTargetObsolete then
      local t = ctx.m.mem.__action_target
      for _, r in ipairs(list) do
        if t ~= nil and r.entity == t then return "TRANSCODE_YES" end
      end
      return "TRANSCODE_NO"
    end
    if p.setActionTarget then ctx.m.mem.__pending_target = pick end
    if #list == 0 then return "TRANSCODE_NO" end
    -- 2016 sets the action target only when its pick found one (FUN_1404aad10 returns null when no row of the most
    -- hostile emotion stands at a measurable point): the condition still answers yes
    return "TRANSCODE_YES"
  end

  -- Eternal 25216728, 140880e10 takes the first non-null potential target in
  -- list order and does nothing on an empty list. Recheck the relation here
  -- because the graph can run its work snippets long after collecting it.
  N.idAISnippet_Shared_SelectFromPotentialTargets = function(ctx)
    local A, e, mem = ctx.A, ctx.e, ctx.m.mem
    for _, candidate in ipairs(mem.__potential_targets or {}) do
      if target_rule.holds(A, e, candidate, target_rule.COMBAT)
          and not (A.off_limits and A.off_limits(e, candidate)) then
        mem.__action_target = candidate
        if candidate ~= A.enemy(e) then A.set_enemy(e, candidate) end
        return
      end
    end
  end

  C.Shared_ActionTargetObsolete = function(ctx)
    local mem = ctx.m.mem
    local t = mem.__action_target
    if not t or not target_rule.holds(ctx.A, ctx.e, t, target_rule.COMBAT) then return "TRANSCODE_YES" end
    local possible = mem.__potential_targets or {}
    local obsolete = #possible > 0
    for _, candidate in ipairs(possible) do
      if candidate == t then obsolete = false; break end
    end
    if obsolete then return "TRANSCODE_YES" end
    if ctx.link and (ctx.link.transCode == nil or ctx.link.transCode == "TRANSCODE_NONE") then return false end
    return "TRANSCODE_NO"
  end

  C.OC_EnemyIsDead = function(ctx)
    local t = ctx.m.mem.__action_target or ctx.A.enemy(ctx.e)
    return t ~= nil and not ctx.A.alive(t)
  end

  C.Shared_TargetVisible = function(ctx, p) return yesno(visible(ctx, p)) end
  C.idAICondition_Shared_TargetVisible = function(ctx, p) return visible(ctx, p) end
  C.Shared_EnemyInRangeAndAngle = function(ctx, p) return yesno(in_range_angle(ctx, p)) end
  C.idAICondition_Shared_EnemyInRangeAndAngle = function(ctx, p) return in_range_angle(ctx, p) end

  -- 0x1407d40c0 uses the committed actor's respect and emotion, independent of sight.
  C.idAICondition_Shared_ActionTargetRelation = function(ctx, p)
    local t = target(ctx)
    return t ~= nil and target_rule.holds(ctx.A, ctx.e, t, {
      minRespect = p.minRespect, maxRespect = p.maxRespect, minEmotion = p.minEmotion, maxEmotion = p.maxEmotion,
      range = math.huge,
    })
  end

  -- The SDK's social picker has one pending actor. InsurePendingTargets (0x1407d7110)
  -- seeds an empty selection from the current action target. Subsequent filters read it
  -- without changing the committed enemy, including when their condition is inverted.
  local function pending_target(ctx)
    local t = ctx.m.mem.__pending_target
    if t and ctx.A.alive(t) then return t end
    return target(ctx)
  end
  C.idAICondition_Shared_InsurePendingTargets = function(ctx)
    local t = pending_target(ctx)
    ctx.m.mem.__pending_target = t
    return t ~= nil
  end

  -- I_AM_CLOSEST, 0x1407d9310. Equal distances do not disqualify either actor.
  C.idAICondition_Shared_TargetFilter_IdealRole = function(ctx, p)
    local A, e, t = ctx.A, ctx.e, pending_target(ctx)
    if not t then return false end
    if has_flag(p.filters, "I_AM_CLOSEST") then
      local distance = A.distance(e, t)
      local allowed = {}
      for name in (p.monsters or ""):gmatch("%S+") do allowed[name] = true end
      for _, other in ipairs(A.other_ais(e)) do
        if allowed[other.monster_type] and A.distance(other.entity, t) < distance then return false end
      end
    end
    return true
  end

  -- 0x1407d99d0 measures the vertical band independently of the choice of horizontal
  -- or spatial distance. The filter's ranges in the condition object are in metres.
  C.idAICondition_Shared_TargetFilter_RangeAngle = function(ctx, p)
    local A, e, t = ctx.A, ctx.e, pending_target(ctx)
    if not t then return false end
    local v, r = p.verticalRange or {}, p.range or {}
    local height = A.height_delta(e, t)
    if height < val(v.minRange, -math.huge) * UPM or height > val(v.maxRange, math.huge) * UPM then return false end
    local d = p.use2Dchecks and A.flat_distance(e, t) or A.distance(e, t)
    if d < val(r.minRange, 0) * UPM or d > val(r.maxRange, math.huge) * UPM then return false end
    local angle = math.abs(A.angle_to(e, t))
    return angle >= val(p.minAngle, 0) and angle <= val(p.maxAngle, 180)
  end

  -- 0x1407d5580 rotates the facing about up and tests the two edges of the sector.
  -- The adapter gives signed degrees with positive to the actor's left.
  C.idAICondition_Shared_EnemyInArc = function(ctx, p)
    local t = target(ctx)
    if not t then return false end
    local offset = wrap180(ctx.A.angle_to(ctx.e, t) - val(p.arcDirection, 0))
    return math.abs(offset) <= val(p.arcWidth, 90) * 0.5
  end

  -- 0x140a092d0 with ReachedEntity (0x1408c0d10). Use the host navigator's
  -- path result for the blocked-path bit. Both sight outcomes allow pursuit.
  C.Shared_ShouldMoveTowardEnemy = function(ctx, p)
    local A, e, m = ctx.A, ctx.e, ctx.m
    local t = A.enemy(e)
    if not t or cfg.turretMode or (m.mem.__pursuit_failed_at and m.now() - m.mem.__pursuit_failed_at < 1) then
      return false
    end
    local role = A.encounter_role(e)
    if role == "ROLE_DEFEND" or role == "ROLE_DEFEND_ZONE" then return false end
    if math.abs(A.height_delta(e, t)) <= p.heightTolerance * UPM and A.distance(e, t) < p.range * UPM then
      return false
    end
    local len, _, status = A.path_length(e, t)
    if status == "searching" then return "TRANSCODE_DEFERRED" end
    return len ~= nil
  end

  C.Shared_IsEnemyInRadius = function(ctx, p)
    local t = target(ctx)
    if not t then return "TRANSCODE_NO" end
    local d = p.use2Dchecks and ctx.A.flat_distance(ctx.e, t) or ctx.A.distance(ctx.e, t)
    if ctx.m.notes then ctx.m:why(string.format("range %.0f, radius %.0f", d, p.radius or 0)) end
    return yesno(d <= (p.radius or 0))
  end

  -- FUN_140a05980: straight-line distance against min/maxDistanceFromEnemy (x scale); too near
  -- answers TRANSCODE_NO_LESS_THAN, too far TRANSCODE_NO_GREATER_THAN.
  C.Shared_PositionDistanceValid = function(ctx, p)
    local t = target(ctx)
    if not t then return "TRANSCODE_NO" end
    local pp = position_parms()
    local sc = p.scale or 1
    local d = ctx.A.distance(ctx.e, t)
    if pp.minDistanceFromEnemy and d < pp.minDistanceFromEnemy * sc then return "TRANSCODE_NO_LESS_THAN" end
    if pp.maxDistanceFromEnemy and d > pp.maxDistanceFromEnemy * sc then return "TRANSCODE_NO_GREATER_THAN" end
    if p.checkIdeal then
      if pp.minOptimalDistanceFromEnemy and d < pp.minOptimalDistanceFromEnemy * sc then return "TRANSCODE_NO_LESS_THAN" end
      if pp.maxOptimalDistanceFromEnemy and d > pp.maxOptimalDistanceFromEnemy * sc then return "TRANSCODE_NO_GREATER_THAN" end
    end
    return "TRANSCODE_YES"
  end

  C.Shared_SuperiorPositionAvailable = function(ctx)
    local pos = ctx.A.find_position(ctx.e, target(ctx), "superior", position_parms())
    if pos then ctx.m.mem.__move_goal = pos end
    return yesno(pos ~= nil)
  end

  -- Seconds the demon has stood at its current position (a position is left once the demon is more
  -- than M.POSITION_RADIUS from where the count started).
  M.POSITION_RADIUS = 64
  local function seconds_at_position(ctx)
    local A, e, mem = ctx.A, ctx.e, ctx.m.mem
    local p, now = A.position(e), ctx.m.now()
    local s = mem.__at_position
    if p == nil then return 0 end
    if s == nil or (p.x - s.x) ^ 2 + (p.y - s.y) ^ 2 > M.POSITION_RADIUS ^ 2 then
      s = { x = p.x, y = p.y, t = now }
      mem.__at_position = s
    end
    return now - s.t
  end
  M.seconds_at_position = seconds_at_position

  -- The current position still serves (the demon's default aipositioningparms): the enemy visible and within
  -- the optimal window minOptimalDistanceFromEnemy .. maxOptimalDistanceFromEnemy, or min .. maxDistanceFromEnemy
  -- where the decl names no window. Eternal's MoveToNewPosition (FUN_140a03a00, read) answers SHOULD_MOVE whenever
  -- the best-scored position is not the one the AI stands in ("outside radius of best cover"), and its score adds
  -- the enemy's distance outside the optimal window times factor_enemyDist (the field's help text, read: "enemy
  -- distance from a position, outside of optimal range window, is multiplied by this much and added to overall
  -- position score"), so a place outside the window is not the best while one inside it exists [inferred: the
  -- scoring code itself was not read]. With the outer band alone the demon stood up to maxSecondsAtPosition
  -- between its melee reach and its ranged attacks' minimum (R-TY5).
  local function position_viable(ctx, pp)
    local A, e, t = ctx.A, ctx.e, target(ctx)
    if not t then return false end
    pp = pp or position_parms()
    local lo = pp.minOptimalDistanceFromEnemy or pp.minDistanceFromEnemy
    local hi = pp.maxOptimalDistanceFromEnemy or pp.maxDistanceFromEnemy
    local d = A.flat_distance(e, t)
    if (lo and d < lo) or (hi and d > hi) then return false end
    return A.can_see(e, t)
  end
  M.position_viable = position_viable

  -- SHOULD_MOVE when it is time to move: the demon has held its position maxSecondsAtPosition
  -- (10 s) or the position no longer serves, and a new position exists (TYG vocabulary: "time to
  -- move (maxSecondsAtPosition 10 s, ...)"). Answering SHOULD_MOVE whenever any position existed
  -- sent tep_idle to random_move_p on the frame after it was entered, so the standing barrage
  -- (its combat idle) never ran (TL3: rain, seeker, move, never a trigger pull at 25 m).
  C.Shared_MoveToNewPosition = function(ctx, p)
    local pp = position_parms(nil, p.dataName)
    local held = seconds_at_position(ctx)
    if held < val(pp.maxSecondsAtPosition, 10) and position_viable(ctx, pp) then return false end
    local pos = ctx.A.find_position(ctx.e, target(ctx), p.allowCurrentPosition and "any" or "new", pp)
    if pos then ctx.m.mem.__move_goal = pos; return "TRANSCODE_SHOULD_MOVE" end
    return false
  end

  -- ---- Shared_Reposition: pose positions (read in DOOMEternalx64vk.25216728, R-AR6) ----
  -- The class (evaluate FUN_140a06220) answers no without the AI's position-awareness component ("ai->
  -- GetPositionAwarenessComponent() == NULL"), in turret mode, with disableWhenInjured and an injured state, or with no
  -- target; otherwise it asks the component's query (FUN_140983610) for the set named by setName with the link's
  -- commonParms (its positioningParms, else the AI's own), and answers PERFORM_ACTION ("found a better pose/position")
  -- with the chosen pose in the transition's pipe, deferred while the query runs ("index < 0"), no for none. The set is
  -- an infoSet of the AI's aicomponent/positionawareness decl: its actionAnims (animWeb nodes whose clips land the AI
  -- somewhere: the evades) and its moveOffsets (metres times moveOffsetScale, walked). The query keeps a pose when its
  -- types hold every requiredAnimTypes bit and lie within allowedAnimTypes ("required type", "allowed type"), and when its
  -- landing passes the validityCriteria filters (navigation, enemy distance by the parms, visibility, ...), and scores
  -- the rest (cost, damage, location, visibility, path, direction, distance) [the score's terms are named by the query's
  -- debug text; their weights were not read]. Here: a node's poses are ANIMTYPE_DODGE when the node carries AW_CF_DODGE
  -- (the evade nodes; inferred from the names), a move offset is ANIMTYPE_BASE; a dodge node fits when the product's
  -- animation_fits finds a clip of it that lands, and that clip plays (the node's index variable set to it, R-AR7); a
  -- move offset fits when the engine has a path there and it lies inside the
  -- parms' distance band from the enemy, and the nearest to the optimal window wins.
  local ANIMTYPE_ALL = { "ANIMTYPE_BASE", "ANIMTYPE_SHOOT", "ANIMTYPE_THROW", "ANIMTYPE_CAST", "ANIMTYPE_DODGE" }
  local function type_set(s, default)
    if s == nil or s == "" then return default end
    local t = {}
    for w in tostring(s):gmatch("%S+") do t[w] = true end
    return t
  end
  local function info_set(name)
    local pa = cfg.position_awareness
    if not pa then return nil end
    for _, s in ipairs(pa.infoSets or {}) do
      if (s.name or "") == (name or "") then return s end
    end
    return nil
  end
  M.info_set = info_set
  local function position_idle(name)
    local set = info_set(name)
    local idle = set and set.idleAnim
    return (cfg.reposition_nodes or {})[idle] or idle
  end
  local SELECT_TESTS = { ANIMSELECT_NAVIGATION = "TF_NAV_ENDPOINT", ANIMSELECT_COLLISION = "TF_BOUNDS" }
  local function pose_tests(validity)
    local out = {}
    for w in tostring(validity or ""):gmatch("%S+") do if SELECT_TESTS[w] then out[#out + 1] = SELECT_TESTS[w] end end
    if #out == 0 then out[1] = "TF_NAV_ENDPOINT" end
    return table.concat(out, " ")
  end
  local function poses_of(set)
    local out = {}
    for _, source in ipairs(set.actionAnims or {}) do
      local node = (cfg.reposition_nodes or {})[source] or source
      local flags = cfg.node_flags and cfg.node_flags[node]
      local dodge = type(flags) == "string" and flags:find("AW_CF_DODGE", 1, true) ~= nil
      if type(flags) == "table" then for _, f in ipairs(flags) do if f == "AW_CF_DODGE" then dodge = true end end end
      local kind = (cfg.reposition_types or {})[node] or (dodge and "ANIMTYPE_DODGE" or "ANIMTYPE_BASE")
      out[#out + 1] = { node = node, types = { [kind] = true } }
    end
    local scale = val(set.moveOffsetScale, 1)
    for _, o in ipairs(set.moveOffsets or {}) do
      out[#out + 1] = { offset = { x = val(o.x, 0) * scale * UPM, y = val(o.y, 0) * scale * UPM },
                        types = { ANIMTYPE_BASE = true } }
    end
    return out
  end
  local function types_ok(pose, required, allowed)
    for k in pairs(required) do if not pose.types[k] then return false end end
    for k in pairs(pose.types) do if not allowed[k] then return false end end
    return true
  end
  local function offset_point(ctx, o, anchor)
    local A, e = ctx.A, ctx.e
    local at, f = A.position(anchor or e), A.forward and A.forward(anchor or e) or nil
    local fx, fy = 1, 0
    if f then local l = math.sqrt(f.x * f.x + f.y * f.y); if l > 1e-6 then fx, fy = f.x / l, f.y / l end end
    -- x forward, y left (the AI's own frame) [inferred]
    return { x = at.x + o.x * fx - o.y * fy, y = at.y + o.x * fy + o.y * fx, z = at.z }
  end
  local function choose_pose(ctx, p)
    local A, e, m = ctx.A, ctx.e, ctx.m
    local set = info_set(p.setName)
    if not set then return nil, "no position-awareness set " .. tostring(p.setName or "") end
    local cp = p.commonParms or {}
    local required = type_set(cp.requiredAnimTypes, {})
    local advanced = p.advancedParms or {}
    local all = {}
    for _, k in ipairs(ANIMTYPE_ALL) do all[k] = true end
    local allowed = type_set(cp.allowedAnimTypes, all)
    for k in pairs(required) do allowed[k] = true end
    local pp = position_parms(cp.positioningParms)
    local t = target(ctx)
    local best, best_cost, pending, why = nil, nil, false, "no pose of the set fits"
    -- a walked position must score better than where the AI stands: the query's index 0 is "no better pose/position"
    -- ("index == 0", FUN_140a06220) [the current position's place in the ranking is inferred from that answer]
    local function place_cost(pt)
      local tp = A.position(t)
      local d = math.sqrt((tp.x - pt.x) ^ 2 + (tp.y - pt.y) ^ 2)
      local lo, hi = pp.minDistanceFromEnemy, pp.maxDistanceFromEnemy
      if (lo and d < lo) or (hi and d > hi) then return nil end
      local olo = pp.minOptimalDistanceFromEnemy or lo or d
      local ohi = pp.maxOptimalDistanceFromEnemy or hi or d
      return d < olo and olo - d or d > ohi and d - ohi or 0
    end
    if t and allowed.ANIMTYPE_BASE and not next(required) then
      best_cost = place_cost(A.position(e))
      if best_cost and best_cost <= 0 then return nil, "index == 0: where it stands is as good" end
    end
    for _, pose in ipairs(poses_of(set)) do
      if types_ok(pose, required, allowed) then
        if pose.node then
          local tests = pose_tests(cp.validityCriteria)
          if advanced.extraAnimQueryTests then tests = tests .. " " .. advanced.extraAnimQueryTests end
          local ok, index = A.animation_fits(e, pose.node, tests, nil, p, m.random(0x7FFFFFFF))
          if ok == "pending" then pending = true
          elseif ok then return { pose = pose.node, index = index } end
        else
          local pt = offset_point(ctx, pose.offset, set.moveOffsetFromTarget and t)
          local len = A.path_to and A.path_to(e, pt) or nil
          if len and t then
            local c = place_cost(pt)
            if c then
              if cp.idealDirection == "DIRECTION_EVADE" and cp.idealMinDistanceFromSource then
                c = c + math.max(0, cp.idealMinDistanceFromSource * UPM - len)
              end
              if not best_cost or c < best_cost then best, best_cost = pt, c end
            else
              why = "the offsets leave the parms' distance band"
            end
          end
        end
      end
    end
    if best then return { point = best } end
    if pending then return "pending" end
    return nil, why
  end
  M.choose_pose = choose_pose

  C.Shared_Reposition = function(ctx, p)
    if not cfg.position_awareness then
      ctx.m:why("ai->GetPositionAwarenessComponent() == NULL"); return false
    end
    if not target(ctx) then ctx.m:why("target == NULL"); return false end
    local got, why = choose_pose(ctx, p)
    if got == "pending" then ctx.m:why("index < 0"); return "TRANSCODE_DEFERRED" end
    if not got then ctx.m:why(why); return false end
    ctx.m.mem.__reposition_idle = position_idle(p.setName)
    ctx.m.mem.__move_goal = got.point or got
    return "TRANSCODE_PERFORM_ACTION"
  end

  -- Shared_ReachedViablePosition (FUN_140a05be0; constructor 0x142072e19): the place the AI stands on NOW is
  -- good enough, whether or not its move has ended; this is what stops an advance (advance_p) or a reposition
  -- (random_move_p, move_position_p after 3 s) on the way. In the executable's order, with the positioning parms
  -- of the transition's positioningParmsDecl or the AI's own:
  --   no enemy                                                   -> TRANSCODE_NO_ENEMIES
  --   3D distance over maxDistanceFromEnemy                      -> no
  --   (the bool at +0x118, default true) over maxOptimalDistanceFromEnemy -> no
  --   under minOptimalDistanceFromEnemy                          -> TRANSCODE_MOVE_DONE
  --   the float at +0x108 (default 1): above 0 the enemy must have been visible in the last 0.1 s, at 0 it
  --   must not have been, below 0 visibility is not asked
  --   boundsTraceSize above 0: a bounds trace of that size between the two (deferred in Eternal); a hit on
  --   anything but the enemy -> no
  --   otherwise                                                  -> TRANSCODE_MOVE_DONE
  -- It never answers TRANSCODE_CODE_MOVE: the first ported demon's move_position_p link that asks for that code is dead in
  -- Eternal's own data. The names of the two fields that demon's decl never writes are not known; a decl that
  -- writes them reaches here as p.useOptimalDistance / p.requireVisible when their names are learned.
  C.Shared_ReachedViablePosition = function(ctx, p)
    local A, e, m = ctx.A, ctx.e, ctx.m
    local t = target(ctx)
    if not t then return "TRANSCODE_NO_ENEMIES" end
    local pp = position_parms(p.positioningParmsDecl)
    local d = A.distance(e, t)
    if pp.maxDistanceFromEnemy and d > pp.maxDistanceFromEnemy then
      m:why(string.format("range %.0f over the maximum %.0f", d, pp.maxDistanceFromEnemy)); return false
    end
    if p.useOptimalDistance ~= false and pp.maxOptimalDistanceFromEnemy and d > pp.maxOptimalDistanceFromEnemy then
      m:why(string.format("range %.0f over the optimal maximum %.0f", d, pp.maxOptimalDistanceFromEnemy)); return false
    end
    if pp.minOptimalDistanceFromEnemy and d < pp.minOptimalDistanceFromEnemy then return "TRANSCODE_MOVE_DONE" end
    local want = p.requireVisible == nil and 1 or p.requireVisible
    if want >= 0 then
      local seen = visible(ctx, { useSimpleCheck = true, secondsInPast = 0.1 })
      if want > 0 and not seen then m:why("the enemy is not visible"); return false end
      if want == 0 and seen then m:why("the enemy is visible"); return false end
    end
    local size = val(p.boundsTraceSize, 0)
    if size > 0 and A.trace then
      -- the two entities' own points (vtable +0x688 of the AI, +0x680 of the enemy): here their origins raised
      -- to chest height [approximation: which point each call returns was not read]
      local from, to = A.position(e), A.position(t)
      local tr = A.trace({ x = from.x, y = from.y, z = from.z + 64 }, { x = to.x, y = to.y, z = to.z + 48 },
                         { size = size, ignore = e })
      if tr and tr.hit and tr.entity ~= t then m:why("the bounds trace to the enemy is blocked"); return false end
    end
    return "TRANSCODE_MOVE_DONE"
  end

  -- Shared_FiringIntentCollisions (evaluate 0x140a014d0, constructor 0x14218f840; the position query's pair test
  -- 0x140857cc0, the cone 0x1408579c0, the capsule 0x140858960, the intent segment 0x1407c8b00). Each other AI
  -- has an intent segment from its origin to its enemy and an intent radius: a ranged intent's
  -- desiredFiringSolutionRadius, a melee intent's desiredMeleeIntentRadius (its physics radius when that is not
  -- set), otherwise its physics radius + ai_position_intentExpansionRadius (0.3048 m). An AI counts when its type
  -- is in monsterTypes as Eternal reads the field (32 bits: a type whose flag lies above bit 31 never counts,
  -- aiMonsterType_t), it is within `radius` when that is above 0, and inside perceptionFOV of the asker:
  --   blocking me (only while the asker's own intent is ranged): the asker's origin inside the cone with its
  --     apex at the other AI's enemy, its axis toward the other AI and half-angle atan(intent radius / the
  --     segment's length), with no distance limit (the cone call passes -1.0, 0x142a4c3dc);
  --   I'm blocking: the asker's origin within its own radius + the other's intent radius of the other's segment.
  -- A test runs when its threshold is above 0 and passes when its count reaches it; both must pass. No check
  -- when the enemy is an AI. [inferred: the segment ends at the enemy's origin (0x140874cb0 not read); the
  -- FOV test is the asker's facing to the other AI]
  -- An AI with no published intent is a stock demon of the game: its physics radius is its collision box's
  -- (e:bounds) and its intent radius that + 0.3048 m; an entity without a collision box has the expansion alone.
  local INTENT_EXPANSION = 0.3048 * UPM
  local function type_mask_names(list)
    local mt = cfg.monster_types or {}
    local names = {}
    for w in tostring(list or ""):gmatch("%S+") do
      local v = mt[w]
      if v and v > 0 and v < 0x100000000 then names[w] = true end      -- the field is read as 32 bits
    end
    return names
  end
  local function intent_radius(o)
    local it = o.intent
    if it and it.kind == "ranged" and it.radius then return it.radius end
    if it and it.kind == "melee" then
      if it.radius and it.radius >= 0 then return it.radius end
      return o.radius or 0
    end
    return (o.radius or 0) + INTENT_EXPANSION
  end
  local function in_cone(apex, axis_to, point, half)
    local ax, ay, az = axis_to.x - apex.x, axis_to.y - apex.y, axis_to.z - apex.z
    local vx, vy, vz = point.x - apex.x, point.y - apex.y, point.z - apex.z
    local la, lv = math.sqrt(ax * ax + ay * ay + az * az), math.sqrt(vx * vx + vy * vy + vz * vz)
    if la < 1e-3 or lv < 1e-3 then return false end
    return (ax * vx + ay * vy + az * vz) / (la * lv) >= math.cos(half)
  end
  local function seg_dist(a, b, p)
    local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
    local l2 = dx * dx + dy * dy + dz * dz
    local s = l2 > 0 and math.max(0, math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy + (p.z - a.z) * dz) / l2)) or 0
    local qx, qy, qz = a.x + s * dx - p.x, a.y + s * dy - p.y, a.z + s * dz - p.z
    return math.sqrt(qx * qx + qy * qy + qz * qz)
  end
  -- seen (optional): one short line per other AI, why it counted or not, for the transition's note (joined with
  -- " / " after a " | ": the eval notes separate their refusals with ";", so a ";" would cut it)
  local function firing_intent_counts(A, e, p, me, seen)
    local names = type_mask_names(p.monsterTypes)
    local fov = val(p.perceptionFOV, 180)
    local lim = val(p.radius, -1)
    local my_intent = A.intent_of and A.intent_of(e) or nil
    local my_radius = A.body_radius and A.body_radius(e) or 0
    local ranged = my_intent and my_intent.kind == "ranged"
    local blocking_me, im_blocking = 0, 0
    local function say(o, what)
      if seen then seen[#seen + 1] = (tostring(o.monster_type):gsub("^AI_MONSTER_", ""):lower()) .. " " .. what end
    end
    for _, o in ipairs(A.other_ais(e)) do
      if not names[o.monster_type] then say(o, "type not counted")
      elseif not o.enemy_pos then say(o, "no enemy")
      else
        local d = math.sqrt((o.pos.x - me.x) ^ 2 + (o.pos.y - me.y) ^ 2 + (o.pos.z - me.z) ^ 2)
        local in_fov = fov >= 360 or math.abs(A.angle_to(e, o.entity)) <= fov / 2
        if lim > 0 and d > lim then say(o, string.format("beyond the radius (%.0f)", d))
        elseif not in_fov then say(o, "outside the FOV")
        else
          local r = intent_radius(o)
          local len = math.sqrt((o.pos.x - o.enemy_pos.x) ^ 2 + (o.pos.y - o.enemy_pos.y) ^ 2 + (o.pos.z - o.enemy_pos.z) ^ 2)
          local cone = ranged and len > 1e-3 and in_cone(o.enemy_pos, o.pos, me, math.atan(r, len))
          local seg = seg_dist(o.pos, o.enemy_pos, me) <= (my_radius or 0) + r
          if cone then blocking_me = blocking_me + 1 end
          if seg then im_blocking = im_blocking + 1 end
          say(o, string.format("r %.0f len %.0f%s%s%s", r, len, cone and " blocking me" or "",
                               seg and " I'm blocking" or "", ranged and "" or " (my intent not ranged)"))
        end
      end
    end
    return blocking_me, im_blocking
  end
  C.Shared_FiringIntentCollisions = function(ctx, p)
    local A, e, t = ctx.A, ctx.e, target(ctx)
    if not t then return "TRANSCODE_NO" end
    if t.is_player and not t:is_player() then return "TRANSCODE_NO" end   -- no check when the enemy is an AI
    local tb, ti = val(p.threshold_BlockingMe, 0), val(p.threshold_ImBlocking, 0)
    if tb <= 0 and ti <= 0 then return "TRANSCODE_NO" end
    local seen = {}
    local bm, ib = firing_intent_counts(A, e, p, A.position(e), seen)
    local ok = (tb <= 0 or bm >= tb) and (ti <= 0 or ib >= ti)
    ctx.m:why(string.format("blocking me %d of %d, I'm blocking %d of %d%s", bm, tb, ib, ti,
                            #seen > 0 and (" | " .. table.concat(seen, " / ", 1, math.min(#seen, 6))) or ""))
    return yesno(ok)
  end

  C.Shared_HasSplineToTarget = function(ctx, p)
    local t = target(ctx)
    if not t then return "TRANSCODE_NO" end
    -- Eternal (0x140a02240): every spline of the list is tested; the valid ones go into the transition's pipe
    -- under spline_data_index ("valid splines") and the state the link enters picks one of them (api.on_pipe).
    -- The condition itself stores nothing in the AI's memory: a cast that reaches the plant by another link
    -- finds no spline of an earlier look.
    local valid = {}
    for _, sp in ipairs(p.splines or {}) do
      if type(sp) == "table" then
        local pts = ctx.A.spline_clear(ctx.e, t, sp, val(p.secondsInFuture, 0), p.testFlags)
        if pts then valid[#valid + 1] = { name = sp.name, points = type(pts) == "table" and pts or nil } end
      end
    end
    if #valid == 0 then return "TRANSCODE_NO" end
    if ctx.pipe then ctx.pipe.spline_data_index = valid end
    return "TRANSCODE_YES"
  end

  -- Shared_TargetDistanceFilter's cardinalDistanceRange (transition +0x108, metres, "-1 means inapplicable"; the class
  -- refuses "myOrigin.DistanceSqr( entOrigin ) < Square( cardinalDistanceRangeToUse.GetMin() * scale )" and the GetMax
  -- twin, strings 0x142aff8e0 / 0x142aff940, R-AR5): the straight-line distance outside min .. max times the AI's scale.
  -- The converter leaves the field in metres (as PathDistance's distanceRange); scale is cfg.role_scale.
  local function cardinal_ok(ctx, t, r)
    if type(r) ~= "table" then return true end
    local k = UPM * cfg.role_scale
    local lo, hi = val(r.minRange, -1), val(r.maxRange, -1)
    local d = ctx.A.distance(ctx.e, t)
    if lo > 0 and d < lo * k then ctx.m:why(string.format("range %.0f under %.0f", d, lo * k)); return false end
    if hi > 0 and d > hi * k then ctx.m:why(string.format("range %.0f over %.0f", d, hi * k)); return false end
    return true
  end
  C.Shared_TargetDistanceFilter = function(ctx, p)
    local m, t = ctx.m, target(ctx)
    if not t then return "TRANSCODE_NO" end
    if not cardinal_ok(ctx, t, p.cardinalDistanceRange) then return "TRANSCODE_NO" end
    local key = p.pathKeyMemoryString
    local now = m.now()
    local q = key and m.mem[key]
    local wait = val(p.deferredWaitTime, 0)
    if wait > 0 then          -- the path query answers after deferredWaitTime [inferred]
      local started = m.mem.__path_query_started
      if not started then m.mem.__path_query_started = now; return "TRANSCODE_NO" end
      if now - started < wait then return "TRANSCODE_NO" end
      m.mem.__path_query_started = nil
    end
    local len, pts, status
    if q and type(q) == "table" and now - q.t <= (p.preservePathSeconds or 0) then len, pts = q.len, q.points
    else
      len, pts, status = ctx.A.path_length(ctx.e, t, not (p.forceNoTraversals or p.allowTraversals == false))
      if key and len and not status then m.mem[key] = { len = len, t = now, points = pts, keep = p.preservePathSeconds or 0 } end
    end
    if status == "searching" then return "TRANSCODE_DEFERRED" end
    if not len then return "TRANSCODE_NO" end
    local height = p.maxVerticalDiffBetweenGoalOriginAndTarget
    local endpoint = pts and pts[#pts]
    if height and height >= 0 and endpoint then
      if math.abs(ctx.A.position(t).z - endpoint.z) > height * UPM and ctx.A.grounded and ctx.A.grounded(t) then
        return "TRANSCODE_MOVE_UNREACHABLE"
      end
    end
    local cutoff = p.distanceRatioCutoff
    if cutoff and cutoff > 0 then
      local direct = ctx.A.distance(ctx.e, t)
      if direct > 0 and len / direct > cutoff then return "TRANSCODE_NO" end
    end
    local r = p.pathLengthRange or {}
    return yesno((not r.minRange or len >= r.minRange) and (not r.maxRange or len <= r.maxRange))
  end

  -- LaserTargeter_HasValidSpline (FUN_1409fc020): the traces are queued and the first evaluation
  -- answers DEFERRED ("pending spline checks"); the next answers YES ("valid spline") when at
  -- least minValidTargetingSetNum (default 1) candidates are clear, else NO; a YES stays valid for
  -- lifetimeInSeconds (constructor 0x14214e5eb: default 1.0).
  local function rain_def(name)
    for _, d in ipairs(((cfg.targeting or {}).edit or {}).splineTargetingDefinitions or {}) do
      if d.name == name then return d end
    end
    return nil
  end

  C.LaserTargeter_HasValidSpline = function(ctx, p)
    local m, A, e, t = ctx.m, ctx.A, ctx.e, target(ctx)
    if not t then return "TRANSCODE_NO" end
    local name = p.splineTargetingDefinitionName or "rain"
    local def = rain_def(name)
    if not def then return "TRANSCODE_NO" end
    local now = m.now()
    local rs = m.mem.__rain or {}
    m.mem.__rain = rs
    -- A YES answered from the stored set: the rockets fly to that set (api.rocket, each with its marker).
    if rs.valid_until and now <= rs.valid_until then
      return "TRANSCODE_YES"
    end
    if not rs.pending or ctx.probe then
      if ctx.probe then
        -- CanUse probe: the answer the query would give (no state kept)
        local launch = A.tag(e, cfg.rain_launch_tag)
        local n = attacks.rain_validate(A, e, t, def, cfg.tables, launch, cfg.rain_clip_T,
                                        { skipLastSegment = p.skipLastSegment })
        return yesno(n >= (p.minValidTargetingSetNum or 1))
      end
      rs.pending = now
      return "TRANSCODE_DEFERRED"
    end
    rs.pending = nil
    local launch = A.tag(e, cfg.rain_launch_tag)
    local n, _, P = attacks.rain_validate(A, e, t, def, cfg.tables, launch, cfg.rain_clip_T,
                                          { skipLastSegment = p.skipLastSegment })
    rs.count, rs.point = n, P
    if n >= (p.minValidTargetingSetNum or 1) then
      rs.valid_until = now + val(p.lifetimeInSeconds, 1.0)
      rs.points = attacks.rain_points(def, A.position(e), P, m.random)
      -- The markers are not set here: Eternal spawns a point's marker when a rocket is launched at it (api.rocket).
      if attacks.helix_log then
        local tp, my = A.position(t), A.position(e)
        local parts = {}
        for i, pt in ipairs(rs.points) do parts[i] = ("%.0f,%.0f"):format(pt.x, pt.y) end
        attacks.helix_log(("rain set t=%.3f self=%.0f,%.0f target=%.0f,%.0f,%.0f centre=%.0f,%.0f,%.0f lead=%.2f clear=%d points=%s"):format(
          now, my.x, my.y, tp.x, tp.y, tp.z, P.x, P.y, P.z,
          attacks.rain_lead(def, cfg.rain_clip_T, attacks.vec.len(attacks.vec.sub(tp, my)) / UPM), n,
          table.concat(parts, " ")))
      end
      return "TRANSCODE_YES"
    end
    return "TRANSCODE_NO"
  end

  -- Shared_CanUse (0x140a007a0 answers CAN_USE; the destination's probe decides, fsm.lua can_use): a probe
  -- still waiting on a query answers DEFERRED, which defers the asking evaluation (0x140a37190 returns 7).
  C.Shared_CanUse = function(ctx)
    local ok = ctx.m:can_use(ctx.e, ctx.inst, ctx.target)
    if ok == "deferred" then return "TRANSCODE_DEFERRED" end
    return ok and "TRANSCODE_CAN_USE" or false
  end

  -- Shared_CanPullTrigger (FUN_1409ff7f0): the fire control's CheckPullTrigger with the transition's
  -- validationFlags, which default to every check (constructor: 0xffffffff, triggerPullLead 0). Of those checks
  -- (FUN_1407e1420) the weapon's own (its next pull time, its range) are the engine's weapon_ready here; the first
  -- flag asks for a target the AI is aware of and can see from the muzzle ("no muzzle visibility", "stale sense"):
  -- a demon whose enemy is out of sight does not start a burst. Before this the first ported demon fired its bursts at a hidden
  -- player for as long as it stood in its idle (measured: 23 pulls in 28 s with the player out of sight).
  C.Shared_CanPullTrigger = function(ctx)
    local A, e = ctx.A, ctx.e
    if A.trigger_pulled(e) or not A.weapon_ready(e) then return "TRANSCODE_NO" end
    if not visible(ctx, {}) then ctx.m:why("the target is not visible from the muzzle"); return "TRANSCODE_NO" end
    return "TRANSCODE_YES"
  end

  C.Shared_TriggerPulled = function(ctx) return yesno(ctx.A.trigger_pulled(ctx.e)) end
  C.idAICondition_Shared_TriggerPulled = function(ctx) return ctx.A.trigger_pulled(ctx.e) end

  -- Shared_AnimationValid (0x1409FCA40): every animation of the via node is tried, in an order shuffled at each
  -- query, and the first that passes is the answer (written to the index scalar the node's blend reads). The query
  -- runs over the engine's path search: while it is searching the link answers "wait" and the evaluation is
  -- deferred (0x140A41510 takes no lower link then); before, a searching answer read as no and the state took its
  -- next link in the same evaluation (the quick-vis evade fell to tqv_repo every time).
  C.Shared_AnimationValid = function(ctx, p)
    local m = ctx.m
    if p.useVariationsOnly and cfg.variations_fit
        and not cfg.variations_fit(ctx, p, position_parms(p.positioningParmsDecl)) then
      return "TRANSCODE_NO"
    end
    local tests = p.testTypes
    if cfg.animation_path then
      local failure
      tests, failure = cfg.animation_path(ctx, p, tests, target)
      if failure then return failure end
    end
    local seed = p.randomize ~= false and m.random(0x7FFFFFFF) or nil
    local res, index = ctx.A.animation_fits(ctx.e, p.viaNode, tests, nil, p, seed)
    if res == "pending" then m:why("the animation query is still searching"); return "TRANSCODE_DEFERRED" end
    if not res then return "TRANSCODE_NO" end
    if p.indexScalarName and index then m.mem[p.indexScalarName] = index end
    m.mem.__pending_anim = p.viaNode
    return "TRANSCODE_YES"
  end

  C.idAICondition_Shared_IsWoundActive = function(ctx, p) return wound_active(ctx, p) end
  -- idAICondition_Shared_HasTempMemoryKey (FUN_1407d6f30; constructor FUN_1421a6630 writes keyValue 1, acceptGreaterThan
  -- and acceptEntities true; R-AR5, read): a number key passes when its value equals keyValue, or with acceptGreaterThan
  -- when it is at least keyValue; a string key (strKeyValue set) when it is the same string. A key never set reads 0.
  M.HAS_TEMP_MEMORY_KEY_DEFAULT = { keyValue = 1, acceptGreaterThan = true, acceptEntities = true }
  C.idAICondition_Shared_HasTempMemoryKey = function(ctx, p)
    local D = M.HAS_TEMP_MEMORY_KEY_DEFAULT
    local v = ctx.m.mem[p.keyName]
    if p.strKeyValue ~= nil and p.strKeyValue ~= "" then return v == p.strKeyValue end
    if type(v) ~= "number" then v = (v ~= nil and v ~= false) and 1 or 0 end
    local want = p.keyValue
    if want == nil then want = D.keyValue end
    if v == want then return true end
    local greater = p.acceptGreaterThan
    if greater == nil then greater = D.acceptGreaterThan end
    return greater and v >= want or false
  end
  C.idAICondition_Shared_InterruptWindow = function(ctx) return interrupt_window(ctx) end
  C.idAICondition_Shared_PainTaken = function(ctx, p) return pain_taken(ctx, p) end
  local function encounter_role(ctx, p)
    local role = ctx.A.encounter_role(ctx.e)
    for _, r in ipairs(p.exclude or {}) do if r == role then return false end end
    if p.include and #p.include > 0 then
      for _, r in ipairs(p.include) do if r == role then return true end end
      return false
    end
    return true
  end
  C.idAICondition_Shared_EncounterRole = function(ctx, p) return encounter_role(ctx, p) end
  -- the transition types of the same two tests (the second ported demon's graph uses them as links, the
  -- first's only as conditions): aliases, as Shared_TriggerPulled is of its condition
  C.Shared_EncounterRole = function(ctx, p) return yesno(encounter_role(ctx, p)) end
  C.Shared_PainTaken = function(ctx, p) return yesno(pain_taken(ctx, p)) end
  C.idAICondition_Shared_ReachedTargetAnimState = function(ctx)
    return ctx.A.animation_reached(ctx.e)
  end

  -- ---- state classes ----
  local function set_fire_mode(ctx, mode)
    ctx.m.mem.__fire_mode = mode or cfg.default_fire_mode
    ctx.A.fire_mode(ctx.e, ctx.m.mem.__fire_mode)
  end
  local function fires(ctx)
    local fm = ctx.m.mem.__fire_mode
    return fm == "AIFIREMODE_WEAPON" or fm == "AIFIREMODE_FIREWHENREADY" or fm == "AIFIREMODE_DEFAULT"
  end

  -- ---- motion, turning and the body (the move watchdog, TY11) ----
  -- 2016's move system cancels a move whose animation sits in an idle node for 1 s
  -- (ai_move_maxIdleTime) and restarts the AI, and the idle watchdog trips on a move request nobody
  -- finishes (R-M5-fx-editor-idle section 3). So: while a move a state started is underway, or the
  -- engine is turning the body, the brain requests no animation node (locomotion owns the graph); a
  -- state that must play a node stands the demon first (A.stop = ai:hold: the engine ends the move
  -- request); attack and evade nodes are forced (nothing in the web leads into them). A turn is the
  -- engine's: A.face puts the aim focus on the target and holds the demon, and the engine turns the
  -- body in place when the focus leaves the aim tracker's yaw limit (its idle turn). No move or turn
  -- request is left pending, and a turn is never ordered while an attack clip owns the body. Every
  -- turn of this layer is toward the demon's focus (the enemy or the committed action target), so no
  -- class orders a turn to a point of its own (the hangout's wall turns are the locomotion
  -- library's). mem.__motion: "move" | "turn" | nil, the motion this brain started; mem.__turn the
  -- bookkeeping of the engine's body turn.
  local function turn_over(ctx)
    local mem = ctx.m.mem
    local tr = mem.__turn
    if not tr then return true end
    local A, e = ctx.A, ctx.e
    local t = tr.target or target(ctx)
    if not t or not A.alive(t) or A.turn_done(e) then return true end
    local now = ctx.m.now()
    local ang = math.abs(A.angle_to(e, t))
    if ang <= cfg.turn_deg then return true end
    if math.abs(ang - tr.angle) >= cfg.turn_moving_deg then tr.angle, tr.since = ang, now end
    return now - tr.since >= cfg.turn_settle_seconds or now - tr.t0 >= cfg.turn_seconds
  end
  local function motion_underway(ctx)
    local mem = ctx.m.mem
    if not mem.__motion then return false end
    if mem.__motion == "turn" then
      if turn_over(ctx) then mem.__motion, mem.__turn = nil, nil; return false end
      return true
    end
    if ctx.A.move_done(ctx.e) then mem.__motion = nil; return false end
    return true
  end
  local function release_motion(ctx)
    if motion_underway(ctx) then ctx.A.stop(ctx.e) end
    ctx.m.mem.__motion, ctx.m.mem.__turn = nil, nil
  end
  local function body_free(ctx)
    local cur = ctx.A.current_animation(ctx.e)
    if cur == nil then return true end
    -- A looping attack can also carry the source web's idle or movement flags.
    if attack_clips[cur] then return false end
    local flags = node_flags(ctx, cur)
    if node_has(flags, "AW_CF_ATTACK") or node_has(flags, "AW_CF_UNINTERRUPTIBLE") then return false end
    if node_has(flags, "AW_CF_IDLE_CYCLE")
        or (node_has(flags, "AW_CF_MOVE_CYCLE") and node_has(flags, "AW_CF_SYNCGROUP_LOCO")) then return true end
    for _, sw in ipairs(cfg.locomotion_subwebs) do
      if cur:find("/" .. sw .. "/", 1, true) or cur:sub(1, #sw + 1) == sw .. "/" then return true end
    end
    return false
  end
  -- a turn on the spot toward t, the engine's: false when none is ordered (already facing within the
  -- tolerance, an attack clip owns the body, a motion is underway, or the engine cannot turn this
  -- demon: A.face answers false when its decl has no turnParms entry)
  local function turn_to(ctx, t, point)
    if motion_underway(ctx) or not body_free(ctx) then return false end
    local ang = math.abs(ctx.A.angle_to(ctx.e, t))
    if ang <= cfg.turn_deg then return false end
    if not ctx.A.face(ctx.e, point or t) then return false end
    local now = ctx.m.now()
    ctx.m.mem.__motion = "turn"
    ctx.m.mem.__turn = { t0 = now, angle = ang, since = now, target = t }
    return true
  end
  -- every animation request of a state: the motion it started is stopped first
  local function request_anim(ctx, dest, via, force, frames)
    release_motion(ctx)
    if force then ctx.A.force_animation(ctx.e, dest, via, frames) else ctx.A.animation_state(ctx.e, dest, via) end
  end
  M.motion_underway, M.body_free = motion_underway, body_free

  S.idCombat_Default = {}
  S.idAIState = {}
  S.idWork_Idle = { enter = function() end, finished = function() return false end }
  S.idAction_LoopAnim = { enter = function() end, finished = function() return false end }
  S.idAIStateDone = {}
  S.idAIStateError = { enter = function(ctx) ctx.inst.enter_failed = true end }
  S.idShared_Passthrough_Immediate = {}
  -- idOpenCombat_AttackIdle (enter 0x140a26690): the enemy focus on all four foci at AIMPOINT_BEST
  -- (0x14074bee0 with focus 4; a point focus an earlier state asked for ends here), the idle fire mode, and
  -- the code FSM action_Idle as its child, whose only work (update 0x1409f2ad0) clears a one-think flag the
  -- enter set (ai+0xeb0 bit 3): no transition reads that child (it never finishes and opens no window), so
  -- it is not modelled. Standing is the engine's hold.
  S.idOpenCombat_AttackIdle = {
    enter = function(ctx, p)
      ctx.A.stop(ctx.e); ctx.m.mem.__motion = nil
      local t = target(ctx)
      if t then ctx.A.focus(ctx.e, t) end
      if p.idleFireMode then set_fire_mode(ctx, p.idleFireMode) end
    end,
  }
  S.idShared_ExecuteChildFSM = {
    enter = function(ctx, p)
      if p.commitActionTarget then commit_target(ctx) end
    end,
  }
  -- idShared_FaceEnemy (enter FUN_1409f6db0, update FUN_1409fa2f0): issues a yaw-only turn move
  -- command toward the (known or predicted) enemy and runs the code FSM action_Move; the state
  -- answers ACTION_FINISHED when that child finishes, i.e. when the move system reports the turn
  -- done. Here: the turn is the engine's (A.face: the aim focus on the enemy and ai:hold, so the
  -- engine turns the body in place when the enemy is outside the aim tracker's yaw limit), ordered
  -- once the body is free of an attack clip; the state is done when the body faces the enemy within
  -- the tolerance, or the engine's turn has made no progress for a moment (the enemy is inside the
  -- yaw limit, the barrel tracks it and the body stays), or its time is up.
  local function face_step(ctx)
    local f = ctx.m.mem.__face
    if not f or f.done then return end
    local t = f.useActualEnemy and ctx.A.enemy(ctx.e) or target(ctx)
    if f.record then
      t = f.record.entity
      if not ctx.A.alive(t) or ctx.A.generation(t) ~= f.record.generation then
        if f.sent then release_motion(ctx) end
        f.done = true
        return
      end
    end
    if not t then f.done = true; return end
    if not f.sent then
      if not body_free(ctx) then return end
      local point = f.future and ctx.A.predict and ctx.A.predict(t, f.future, ctx.A.position(ctx.e))
      if turn_to(ctx, t, point) then f.sent = true else f.done = not motion_underway(ctx) end
      return
    end
    if motion_underway(ctx) then return end
    f.done = true
  end
  S.idShared_FaceEnemy = {
    enter = function(ctx, p)
      if p.fireMode then set_fire_mode(ctx, p.fireMode) end
      ctx.m.mem.__face = {future = val(p.secondsInFuture, nil), useActualEnemy = p.useActualEnemy}
      face_step(ctx)
    end,
    update = function(ctx) face_step(ctx) end,
    finished = function(ctx) local f = ctx.m.mem.__face; return f == nil or f.done end,
    exit = function(ctx) ctx.m.mem.__face = nil end,
  }
  -- 0x1409f70a0 turns toward the actor saved by the transition. Keep its spawn
  -- identity across the turn, even if a different enemy wins the next social check.
  S.idShared_FaceEntityInBlackboard = {
    enter = function(ctx, p)
      local rec = ctx.m.mem[p.memoryKey]
      if type(rec) ~= "table" or not rec.entity then ctx.m.mem.__face = nil; return end
      ctx.m.mem.__face = { record = rec }
      face_step(ctx)
    end,
    update = S.idShared_FaceEnemy.update,
    finished = S.idShared_FaceEnemy.finished,
    exit = S.idShared_FaceEnemy.exit,
  }

  -- An attack's timers (FUN_14076d360, read: called when the attack's animation stage ends, FUN_1408ebda0, and by the
  -- throw's enter): the attackTimer of the subgraph's, the node's and the attack's validationCriteria each set
  -- uniform(that block's timeBetweenAttacks) seconds ahead; the attack's own (legacy) attackTimer and its sharedTimer set
  -- uniform(the attack's own timeBetweenAttacks) ahead. VALIDATE_TIMERS then refuses the attack while its timer runs.
  local function range_seconds(m, r)
    if type(r) ~= "table" then return 0 end
    local lo, hi = val(r.minRange, 0), val(r.maxRange, 0)
    if hi <= lo then return lo end
    return lo + (hi - lo) * m:uniform()
  end
  local function attack_timers(m, pick)
    if not pick then return end
    local now = m.now()
    for i = 1, 3 do
      local vc = pick.criteria and pick.criteria[i]
      if vc and vc.attackTimer and vc.attackTimer ~= "" then
        m.timers[vc.attackTimer] = { t = now + range_seconds(m, vc.timeBetweenAttacks) }
      end
    end
    local at = pick.attack or {}
    local s = range_seconds(m, at.timeBetweenAttacks)
    if at.attackTimer and at.attackTimer ~= "" then m.timers[at.attackTimer] = { t = now + s } end
    if at.sharedTimer and at.sharedTimer ~= "" then m.timers[at.sharedTimer] = { t = now + s } end
  end
  M.attack_timers = attack_timers

  S.idShared_Attack = {
    enter = function(ctx, p)
      local at = ctx.m.mem.__pending_attack
      ctx.m.mem.__pending_attack = nil
      ctx.m.mem.__current_attack = at
      if at then
        ctx.m.mem.__attack_in_progress = true
        ctx.m.mem.__attack_started = ctx.m.now()
        ctx.m.mem.__attack_hit = false
        ctx.m.mem.__attack_check = nil          -- an attack's start clears AttackCheckPending (FUN_14076db90)
        -- the clip owns the body: focus on the target (its delta correction steers), no turn; the
        -- attack node is forced (no web edge leads into it), then the web returns to the idle. Eternal's attack
        -- start (FUN_14076e130) forces the via node with a blend of its own, 6 frames (destDuration, FUN_1418fa6e0),
        -- not the web's default (10 frames with a phase-matched start only for a via node of the locomotion sync
        -- group left from a cycle: no attack node of a demon without AW_CF_SYNCGROUP_LOCO attack nodes).
        local t = target(ctx); if t then ctx.A.focus(ctx.e, t) end
        if cfg.attack_select then cfg.attack_select(ctx, at) end
        request_anim(ctx, at.destNode or cfg.attack_dest, at.viaNode, true, cfg.attack_blend_frames)
        ctx.A.attack_started(ctx.e, at)
      end
    end,
    finished = function(ctx) return not ctx.m.mem.__attack_in_progress or ctx.A.animation_finished(ctx.e) end,
    exit = function(ctx)
      if ctx.m.mem.__attack_in_progress then attack_timers(ctx.m, ctx.m.mem.__current_attack) end
      ctx.m.mem.__attack_in_progress = nil
    end,
  }
  -- The gait a move state asks for: its walkstate (idShared_MoveTowardEnemy +0x134, idShared_Reposition*), else its
  -- overrideWalkState, else its stageModifiers' desiredWalkstate (walkState_t; the type info names each "Override for
  -- the walk state" / the state's walkstate). WALKSTATE_RUNNING runs; anything else leaves the gait to 2016's
  -- locomotion. The word rides with the move flags (adapter_product move_flags turns it into the product's run).
  local function gait_of(p)
    local sm = p.stageModifiers or {}
    return p.walkstate or p.overrideWalkState or sm.desiredWalkstate
  end
  local function move_flags_of(ctx, p)
    local g = gait_of(p)
    ctx.m.mem.__move_previous = ctx.A.position(ctx.e)
    ctx.m.mem.__move_distance = 0
    ctx.m.mem.__gait = g
    local flags = p.moveFlags
    if p.desireStrafing then
      flags = (type(flags) == "string" and (flags .. " ") or "") .. "MOVEFL_ALLOW_STRAFING"
    end
    if g == "WALKSTATE_RUNNING" or g == "WALKSTATE_SPRINTING" then
      return (type(flags) == "string" and (flags .. " ") or "") .. "WALKSTATE_RUNNING"
    end
    return flags
  end
  M.gait_of = gait_of

  -- 25216728 FUN_140a06680 and 1420f8790: independent XY and Z tolerances
  -- of 0.6096 m. Pass the projected point only to the selected transition.
  C.Shared_ReturnToAAS = function(ctx, p)
    local origin = ctx.A.position(ctx.e)
    local q = ctx.A.nav_floor(ctx.e, origin)
    if q and (origin.x-q.x)^2 + (origin.y-q.y)^2 <= ((p.distanceXY or 0.6096)*UPM)^2
         and math.abs(origin.z-q.z) <= (p.distanceZ or 0.6096)*UPM then return false end
    ctx.pipe.nav_return = q
    return "TRANSCODE_PERFORM_ACTION"
  end
  S.idShared_ReturnToAAS = {
    enter = function(ctx)
      local mem = ctx.m.mem
      local q = mem.__nav_return
      mem.__nav_return = nil
      -- FUN_1409f9570 retries an absent destination with widened bounds.
      if not q then q = ctx.A.nav_recover(ctx.e, 19.5072 * UPM, 3.81 * UPM) end
      ctx.A.stop(ctx.e)
      mem.__motion, mem.__move_dest = nil, nil
      if not q or ctx.A.move_to(ctx.e, q, nil, 0) == false then
        ctx.inst.enter_failed = true
        return
      end
      mem.__motion, mem.__move_dest = "move", q
    end,
    finished = function(ctx) return ctx.inst.enter_failed or ctx.A.move_done(ctx.e) end,
  }

  -- Eternal 25216728, FUN_140a2fe30 -> FUN_1409f3420. Move to the actor's
  -- spawn position with a 0.001905 metre arrival radius.
  S.idRelaxed_ReturnToSpawnPos = {
    enter = function(ctx)
      local goal = ctx.m.spawn_position
      if goal then
        ctx.A.move_to(ctx.e, goal, nil, 0.001905 * UPM)
        ctx.m.mem.__motion = "move"
        ctx.m.mem.__move_dest = goal
      end
    end,
    finished = function(ctx) return ctx.A.move_done(ctx.e) end,
  }

  S.idShared_MoveTowardEnemy = {
    enter = function(ctx, p)
      if p.fireMode then set_fire_mode(ctx, p.fireMode) end
      -- Both source games commit the selected action target before issuing the pursuit move.
      local t = commit_target(ctx)
      if t then
        ctx.A.focus(ctx.e, t)
        local arrival = has_flag(p.moveFlags, "MOVEFL_DYNAMIC_POSITION") and "stop" or "continue"
        if ctx.A.move_to_entity(ctx.e, t, p.arrivalRadius, move_flags_of(ctx, p), arrival) == false then
          ctx.m.mem.__pursuit_failed_at = ctx.m.now()
        end
        ctx.m.mem.__motion = "move"
        ctx.m.mem.__move_dest = t
      end
    end,
    finished = function(ctx) return ctx.A.move_done(ctx.e) end,
  }
  local reposition = {
    enter = function(ctx, p)
      if p.fireMode then set_fire_mode(ctx, p.fireMode) end
      local goal = ctx.m.mem.__move_goal
      ctx.m.mem.__arrival_idle = p.destIdleAnim or ctx.m.mem.__reposition_idle
      ctx.m.mem.__reposition_idle = nil
      ctx.m.mem.__move_goal = nil
      ctx.m.mem.__pose = nil
      if not goal then goal = ctx.A.find_position(ctx.e, target(ctx), "reposition", position_parms(), p.commonParms) end
      if type(goal) == "table" and goal.pose then
        -- a pose position (Shared_Reposition's pipe): the pose's clip plays, forced as an attack's (no web edge
        -- leads into an evade node); the state ends with it
        local t = target(ctx); if t then ctx.A.focus(ctx.e, t) end
        -- the clip the query tested: Eternal's pose is a node and one of its anims (the query's "AnimIndex"); a 2016
        -- node picks its clip by the variable its blend names (anim[hangoutIndex]), set first (Snapmap+ anim_variable)
        local var = cfg.node_index and cfg.node_index[goal.pose]
        if var and goal.index and ctx.A.anim_variable then ctx.A.anim_variable(ctx.e, var, goal.index) end
        request_anim(ctx, ctx.m.mem.__arrival_idle or cfg.attack_dest, goal.pose, true, cfg.attack_blend_frames)
        ctx.m.mem.__pose = goal.pose
        goal = nil
      end
      if goal then
        local flags = move_flags_of(ctx, p)
        -- This override is in source metres. The pursuit radius, by contrast,
        -- is converted in the graph's unit table.
        local radius = p.overrideArriveRadius and p.overrideArriveRadius * UPM
        -- a demon still coming down from a hangout (the library places it every frame until the
        -- dismount ends) starts the walk when it stands on the ground: api.tick sends it
        local L = cfg.locomotion
        if L and not L:grounded(ctx.e) then
          ctx.m.mem.__move_pending = { goal = goal, flags = flags, radius = radius }
        else
          ctx.A.move_to(ctx.e, goal, flags, radius)
        end
        ctx.m.mem.__motion = "move"
        ctx.m.mem.__move_dest = goal              -- PathDistance's stand-in for the remaining path
        local sp = ctx.m.mem.__hangout_spot       -- the walk to a hangout node has begun: it is the current cover
        if sp and goal == sp.dest.node then sp.walking = true end
      end
      -- facing the enemy while moving is an aim focus (2016 locomotion strafes): a turn would
      -- replace the move
      if p.focusOnEnemy or p.arriveOrientation == "AIARRIVAL_ORIENT_AIM_FOCUS" then
        local t = target(ctx); if t then ctx.A.focus(ctx.e, t) end
      end
    end,
    finished = function(ctx, p)
      if ctx.m.mem.__pose then return ctx.A.animation_finished(ctx.e) end
      local done = ctx.m.mem.__move_pending == nil and ctx.A.move_done(ctx.e)
      if done and ctx.m.mem.__arrival_idle then
        ctx.A.animation_state(ctx.e, ctx.m.mem.__arrival_idle)
        ctx.m.mem.__arrival_idle = nil
      end
      return done
    end,
    exit = function(ctx) ctx.m.mem.__move_pending, ctx.m.mem.__pose, ctx.m.mem.__arrival_idle = nil, nil, nil end,
  }
  S.idShared_Reposition = reposition
  S.idShared_RepositionMajor = reposition
  S.idShared_Animation = {
    enter = function(ctx, p)
      if p.stopsMovement then ctx.A.stop(ctx.e); ctx.m.mem.__motion = nil end
      local via = p.viaNode or p.viaNodeName
      local pending = ctx.m.mem.__pending_anim
      if pending and not via then via = pending end
      ctx.m.mem.__pending_anim = nil
      local dest = p.destinationNode or p.destinationNodeName
      if p.skipViaIfAlreadyThere and dest and ctx.A.current_animation(ctx.e) == dest then via = nil end
      local choices = p.randomDestinationNodes
      if not dest and choices and #choices > 0 then
        local index = (ctx.m.random(32768) - 1) % #choices
        dest = choices[index + 1]
        ctx.m.mem.additive_anim_index = index
      end
      -- focusOnActionTarget is the AI focus, not a turn (the clip owns the body)
      if p.focusOnActionTarget ~= false then local t = target(ctx); if t then ctx.A.focus(ctx.e, t) end end
      -- A selected variation may have only an exit in the web. Asking the
      -- host to find a path to that via retries forever. Enter it directly,
      -- then let the web take its authored path to the same destination.
      local direct = via and cfg.force_entry and cfg.force_entry[via]
      request_anim(ctx, dest, via, p.force or direct, p.forceFrames)
    end,
    finished = function(ctx, p) return ctx.A.animation_finished(ctx.e, p.completionEvent) end,
  }
  -- Stages: overrideCycle is the locomotion cycle the stage wants (idle or walk). While a move or
  -- turn is underway the graph is locomotion's and nothing is requested; standing still, the idle
  -- cycle is asked for (a change, never forced). faceActionTarget: an idle stage turns on the spot
  -- when the body is free and the target is off by more than the tolerance (then no cycle is
  -- requested: the turn plays); a move stage only focuses (a turn would replace the move).
  local function stage_enter(ctx, p, can_turn)
    if p.fireMode then set_fire_mode(ctx, p.fireMode) end
    local sm = p.stageModifiers or {}
    local turning = false
    if sm.faceActionTarget then
      local t = target(ctx)
      if t then
        if can_turn then turning = turn_to(ctx, t) end
        if not turning then ctx.A.focus(ctx.e, t) end
      end
    end
    -- the cycle asked for: the stage's own, else the idle override a state set (OverrideIdleAnim: the
    -- idle the demon returns to); an adapter with idle_override(e, node) has the web do that itself
    local cycle = sm.overrideCycle
    if not cycle and not ctx.A.idle_override then cycle = ctx.m.mem.__idle_override end
    -- The stage's cycle is the one its data names and no other: Eternal's fire stage (t_i_pull_trigger) names the
    -- plain idle, and nothing in its decls or its executable orders a "<cycle>_fire" node (2016's own demons order
    -- idle_fire through overrideCycle, as data).
    if cycle and not turning and not motion_underway(ctx) then ctx.A.animation_state(ctx.e, cycle, nil) end
    if has_flag(p.executionFlags, "FLAGS_PULL_TRIGGER_ON_ENTER") and fires(ctx) then ctx.A.trigger(ctx.e, true) end
  end
  -- A stage starts no action of its own: it carries the move or the idle of the state it was entered from, and
  -- ChildFinished asks that action (fsm.lua carries_action, Eternal's state flag 0x20).
  S.idShared_IdleStage = { enter = function(ctx, p) stage_enter(ctx, p, true) end }
  S.idShared_MoveStage = { enter = function(ctx, p) stage_enter(ctx, p, false) end }

  -- ---- attack runtime (per machine): beam, rocket helices, seeker wave ----
  rt = function(m)
    local r = m.attack_rt
    if not r then
      local lasers = {}
      for _, c in ipairs(((cfg.targeting or {}).edit or {}).laserCollections or {}) do
        lasers[c.collectionName] = c.lasers or {}
      end
      r = { beams = {}, lasers = lasers, lit = {}, helices = {}, seeker = nil, waves = {}, spent = {} }
      m.attack_rt = r
    end
    return r
  end

  -- ---- snippets ----
  -- the laser state of a collection (Eternal ae_setLaserState rows and the SetLaserState snippet):
  -- a damaging laser hurts only while its collection is enabled (EnableLaser) and its state is on
  local function light(m, tag, on)
    local r = rt(m)
    r.lit[tag] = on
    for key, b in pairs(r.beams) do
      if key:sub(1, #tag + 1) == tag .. "#" then attacks.beam_light(b, m.adapter, on) end
    end
  end

  N.idAISnippet_Shared_FeatureCategory = function(ctx, p)
    ctx.m.features[p.category or "?"] = p.op
    -- The seeker states suppress SPLINE_TARGETING while they run and release it on exit: the spline the state
    -- picked is one of the engine's test records, kept while the tests are held and replaced when they run again
    -- [the replacement is inferred; the suppress and release are the decl's]. The stored spline goes with it.
    if p.category == "SPLINE_TARGETING" and p.op == "UNSUPPRESS" then ctx.m.mem.spline_data_index = nil end
  end
  -- recoilStrength default 1.0 (constructor 0x1420ac5f0)
  N.idAISnippet_Shared_SetRecoilAlpha = function(ctx, p) ctx.A.recoil(ctx.e, val(p.recoilStrength, 1.0)) end
  N.idAISnippet_LaserTargeter_UpdateSplineTargetingSequence = function(ctx, p)
    ctx.A.targeting_sequence(ctx.e, "update", p.splineTargetingDefinitionName, p)
  end
  N.idAISnippet_LaserTargeter_EndSplineTargetingSequence = function(ctx, p)
    ctx.m.mem.__rain = nil             -- FUN_140967f30: the stored set is invalidated
    ctx.A.targeting_sequence(ctx.e, "end", p.setName, p)
  end
  -- 0x140882670: vec3Type, else strKeyValue, else copyName, else sumValues (missing = 0), else
  -- keyValue (default 0); temp keys persist until removed.
  N.idAISnippet_Shared_SetTempMemoryKey = function(ctx, p)
    local mem = ctx.m.mem
    if p.vec3Type then mem[p.keyName] = p.vec3Value or p.vec3Type
    elseif p.strKeyValue then mem[p.keyName] = p.strKeyValue
    elseif p.copyName then mem[p.keyName] = mem[p.copyName]
    elseif p.sumValues then mem[p.keyName] = (tonumber(mem[p.keyName]) or 0) + (p.keyValue or 0)
    else mem[p.keyName] = p.keyValue or 0 end
  end
  N.idAISnippet_Shared_RemoveTempMemoryKey = function(ctx, p) ctx.m.mem[p.keyName] = nil end
  N.idAISnippet_Shared_StartSound = function(ctx, p)
    local event = p.shader or (cfg.sound_hooks or {})[p.soundHookName]
    if event then ctx.A.sound(ctx.e, event) end
  end

  -- 0x140881690 copies the first pending target's entity handle to a temporary key.
  N.idAISnippet_Shared_SetBlackboardFromPendingTarget = function(ctx, p)
    local t = ctx.m.mem.__pending_target
    if t and ctx.A.alive(t) then
      ctx.m.mem[p.memoryKey] = { entity = t, generation = ctx.A.generation(t) }
    else
      ctx.m.mem[p.memoryKey] = nil
    end
  end

  -- A baked layer shares the clip's lifetime. A state interruption drops its
  -- scale track with the owning clip. Forget the matching active key as well,
  -- using the animation state's variation index or a new draw (0x140882bb0).
  local function stop_additive(m, key)
    if m.mem.__additives and key then m.mem.__additives[key] = nil end
  end
  N.idAISnippet_Shared_StopAdditiveAnim = function(ctx, p)
    local keys = p.animKeys or {}
    if #keys == 0 then return end
    local index = ctx.m.mem.additive_anim_index
    if not index or index < 0 then index = (ctx.m.random(32768) - 1) % #keys end
    stop_additive(ctx.m, keys[index + 1])
  end

  -- 0x140882ef0 writes allow, initially false (constructor 0x1420ac670).
  -- End a temporary point focus by returning to the selected enemy.
  N.idAISnippet_Shared_TransientFocusSettings = function(ctx, p)
    ctx.m.mem.__transient_focus = p.allow == true
    if not ctx.m.mem.__transient_focus then
      ctx.m.mem.__aim_point = nil
      local t = target(ctx)
      if t then ctx.A.focus(ctx.e, t) end
    end
  end
  N.idAISnippet_Shared_EnableLaser = function(ctx, p)
    local r = rt(ctx.m)
    for _, tag in ipairs(p.tagNames or {}) do
      local on = p.enable == true          -- enable omitted = false (exit snippets omit it to switch off)
      ctx.A.laser(ctx.e, tag, on)
      for i, laser in ipairs(r.lasers[tag] or {}) do
        if laser.damage then
          local key = tag .. "#" .. i
          r.beams[key] = r.beams[key] or attacks.beam_new(laser, cfg.beam_damage)
          attacks.beam_set(r.beams[key], ctx.A, ctx.e, on)
          attacks.beam_light(r.beams[key], ctx.A, r.lit[tag] == true)
        end
      end
    end
  end
  N.idAISnippet_Shared_SetLaserState = function(ctx, p)
    for _, tag in ipairs(p.tagNames or {}) do
      ctx.A.laser_state(ctx.e, tag, p.desireOn == true)
      light(ctx.m, tag, p.desireOn == true)
    end
  end
  N.idAISnippet_Shared_SetFireMode = function(ctx, p) set_fire_mode(ctx, p.fireMode) end
  -- duration default 1.0 s (snippet 0x140881e30 -> FUN_140a3eee0 on the running FSM)
  N.idAISnippet_Shared_SetInterruptWindow = function(ctx, p) ctx.m:set_window(ctx.inst.def.name, val(p.duration, 1.0)) end
  N.idAISnippet_ExtendedSense_StartBoundsQueries = function(ctx, p) ctx.A.bounds_query(ctx.e, p.tagName, p.diameter) end
  --- The aim point `seconds` ahead of the target (Eternal's SelectAimFocusPoint, the snippet and the clip row
  --- ae_selectAimFocusPoint): where a throw is aimed (M.update_throw, M.launch_throw) and the engine's aim point.
  local function select_aim_point(ctx, seconds)
    local t = target(ctx)
    if t then
      local at = ctx.A.predict(t, seconds or 0, ctx.A.position(ctx.e))
      ctx.m.mem.__aim_point = at
      ctx.A.aim_point(ctx.e, at)
    end
  end
  N.idAISnippet_Shared_SelectAimFocusPoint = function(ctx, p) select_aim_point(ctx, val(p.secondsInFuture, 0)) end
  M.select_aim_point = select_aim_point
  N.idAISnippet_Shared_EquipInventoryItem = function(ctx, p) ctx.A.equip(ctx.e, p.itemIndex or cfg.default_item) end
  N.idAISnippet_Shared_OverrideFocus = function(ctx, p)
    local tag = p.overrideFocusTag
    if p.clearFocusTag then tag = nil end
    ctx.A.focus_tag(ctx.e, tag)
  end
  N.idAISnippet_Shared_ForceFaceEnemy = function(ctx, p)
    local t = target(ctx)
    if t then
      local angle = p.requiredAngle_min
      if type(angle) == "table" then angle = angle.value end
      ctx.A.face_body(ctx.e, t, p.lerpFactor, angle)
    end
  end

  -- ======================================================================================
  -- The second ported demon's combat graph (45 classes beyond the first's).
  -- Each carries one comment saying what its meaning rests on: [decl] the parameter block the
  -- graph's data gives it, [sibling] a class above it mirrors, [name] its name and parameters
  -- leave no real doubt, or the finding it was read from in DOOM Eternal's executable (R-M5,
  -- .re-discipline/archive/snapmap-plus-1-0-v1/reports/R-M5-eternal-classes.md, findings
  -- suffixed -25216728). What is partly read or open is in the STUBS block at the end.
  -- ======================================================================================

  -- The AI's context flags (AICONTEXT_*): the set the brain holds for the demon. The hangout state
  -- sets AICONTEXT_HANGOUT while it runs. [name: the flag is named for the state that holds it]
  local function context_set(ctx) local mem = ctx.m.mem; mem.__context = mem.__context or {}; return mem.__context end
  C.idAICondition_Shared_HasContextFlags = function(ctx, p)       -- [decl: contextFlags]
    local set = context_set(ctx)
    for flag in tostring(p.contextFlags or ""):gmatch("%S+") do
      if not set[flag] then return false end
    end
    return true
  end

  N.idAISnippet_Shared_ModifyContextFlags = function(ctx,p)
    local set = context_set(ctx)
    for flag in (p.contextFlags or ""):gmatch("%S+") do
      set[flag] = p.modificationType == "ADD" or nil
    end
  end
  C.idAICondition_Shared_HasDirectNavPathToEnemy = function(ctx)
    local t = target(ctx)
    return t and direct(ctx,ctx.A.position(t)) or false
  end
  -- FUN_1407d46c0 casts the player's eye ray through the named bounds.
  -- The SDK reports the view angle from that eye. Project the width of
  -- the selected box onto the eye's view cone.
  -- Projectile evasion and the player's aim test use the same named volumes.
  cfg.bounds = {}
  for _, row in ipairs(((cfg.behavior or {}).dodging or {}).namedBounds or {}) do
    cfg.bounds[row.name] = row.bounds
  end
  C.idAICondition_Shared_AimedAt = function(ctx, p)
    local t, bounds = target(ctx), cfg.bounds[p.behaviorBoundsName]
    if not t or not bounds then return false end
    local half = math.deg(math.atan(bounds.y*UPM/2, ctx.A.distance(ctx.e,t)))
    return math.abs(ctx.A.target_aim_angle(t, ctx.e, true)) <= half
  end
  -- FUN_1407daae0 performs the weapon and reticle tests before the
  -- exclude / allow (subset) / require checks at +20, +1c, +18.
  C.idAICondition_Shared_TargetOffensiveCapabilities = function(ctx,p)
    local t = target(ctx)
    if not t then return false end
    local w = t.active_weapon and weapon(t:active_weapon())
    if p.require_weapons and (not w or not has_flag(p.require_weapons,w)) then return false end
    if p.allow_weapons and (not w or not has_flag(p.allow_weapons,w)) then return false end
    if w and has_flag(p.exclude_weapons,w) then return false end
    local reticle = w and w:gsub("^PW_", "RETICLE_STYLE_") or "RETICLE_STYLE_NONE"
    for _, r in ipairs(p.excludeReticleStyles or {}) do if r == reticle then return false end end
    if p.allowedReticleStyles and #p.allowedReticleStyles > 0 then
      local allowed = false
      for _, r in ipairs(p.allowedReticleStyles) do if r == reticle then allowed = true end end
      if not allowed then return false end
    end
    local mask = capabilities[w] or 0
    local allow, required = capability_mask(p.allow), capability_mask(p.require)
    return mask & capability_mask(p.exclude) == 0 and (allow == 0 or allow & mask == mask)
       and required & mask == required
  end

  -- idAICondition_Shared_RandomChance: the machine's generator against `chance`. [decl: chance 0.5; name]
  C.idAICondition_Shared_RandomChance = function(ctx, p) return ctx.m:uniform() < val(p.chance, 1) end

  -- idAICondition_Shared_TokensAvailable: every listed token has room, as the token gates of
  -- Shared_CanEnter and the attack criteria read it (fsm.token_available_for). checkReserved is not
  -- modelled (the token model has no reservation apart from the record). [sibling: requiredTokens]
  C.idAICondition_Shared_TokensAvailable = function(ctx, p)
    for _, tok in ipairs(p.tokens or {}) do
      if type(tok) == "string" and not fsm.token_available_for(ctx.m, tok) then return false end
    end
    return true
  end

  -- FUN_1407da580 filters potential targets by their token budget. The SDK token pool
  -- is encounter-wide, so every candidate currently has the same availability.
  C.idAICondition_Shared_TargetFilter_Tokens = C.idAICondition_Shared_TokensAvailable
  -- FUN_140a02f90 reads the attack hit bit separately from the timed damage history.
  C.Shared_LastAttackHit = function(ctx) return ctx.m.mem.__attack_hit == true end
  -- FUN_1407d5010 checks every requirement against the current target's damage samples.
  C.idAICondition_Shared_DamagedTarget = function(ctx, p)
    local victim, now = target(ctx), ctx.m.now()
    if not victim then return false end
    for _, d in ipairs(p.requiredDamages or {}) do
      local since = now - val(d.secondsInPast, 0)
      local count, amount = 0, 0
      for _, h in ipairs(ctx.m.mem.__hits or {}) do
        if h.victim == victim and h.time >= since and h.amount >= (d.damageMin or 0)
           and (not d.damage or h.damage == d.damage) then
          count, amount = count + 1, amount + h.amount
        end
      end
      if count < (d.totalHits or 0) or amount < (d.damageTotal or 0) then return false end
    end
    return true
  end

  -- Warn once per build (the stub registry's warnings are per class; these are per fact the adapter lacks).
  local said = {}
  local function warn_once(ctx, key, text)
    if said[key] then return end
    said[key] = true
    local w = (ctx.m.opts.warn or rawget(_G, "warn") or print)
    w("eternal_classes: " .. text)
  end

  -- idAICondition_Shared_EntityClarity (FUN_1407d5d90; finding eternal-entityclarity-...-25216728): the
  -- entity is the enemy (the context target when the decl byte at +0x18 is 0); the AI's clarity of the
  -- entity's POSITION (FUN_140874f60) must be in positionClarities when that list is not empty, then
  -- the clarity of the entity itself (FUN_140874f00) in the second int list (+0x38, decl name not
  -- read: read here as entityClarities) when it is not empty. Clarity is the awareness system's, not
  -- line of sight. The adapter's entity_clarity(e, t, "position" | "entity") -> CLARITY_* is the
  -- exact source; without it the clarity is derived from what the adapter has: the enemy in view is
  -- PERFECT, an enemy the demon is combat-aware of (awareness) is CONFIDENT, anything less is not
  -- listed. [the enum values, the awareness update rule and that derivation are not read]
  local function clarity_of(ctx, t, which)
    local A = ctx.A
    if A.entity_clarity then return A.entity_clarity(ctx.e, t, which) end
    if A.can_see(ctx.e, t) then return "CLARITY_PERFECT" end
    if (AWARE[A.awareness(ctx.e)] or 0) >= AWARE.AIAWARE_CONFIRMED then return "CLARITY_CONFIDENT" end
    return nil
  end
  local function clarity_in(ctx, t, list, which)
    if not list or #list == 0 then return true end
    local c = clarity_of(ctx, t, which)
    for _, x in ipairs(list) do if x == c then return true end end
    return false
  end
  C.idAICondition_Shared_EntityClarity = function(ctx, p)
    local A = ctx.A
    local t = (p.useEnemy == false) and target(ctx) or A.enemy(ctx.e)
    if not t then return false end
    return clarity_in(ctx, t, p.positionClarities, "position") and clarity_in(ctx, t, p.entityClarities, "entity")
  end

  -- idAICondition_Shared_HasBehaviorKey (FUN_1407d6740): true when the AI's behaviour-key list (idFSMUser::behaviorKeys,
  -- fsmUser+0x928) holds the decl's behaviorKey. The list is filled only from the AI's allowed / disabled keys and its
  -- behaviour sets (fsm.lua Machine:behavior_keys, R-AR6, read): an AI whose decls set none has an empty list, and the
  -- condition is then false. idAICondition_Shared_HasAnyActiveBehaviorKey (FUN_1407d6050): any key of its list in it.
  C.idAICondition_Shared_HasBehaviorKey = function(ctx, p) return ctx.m:has_behavior_key(p.behaviorKey or "") end
  C.idAICondition_Shared_HasAnyActiveBehaviorKey = function(ctx, p)
    for _, k in ipairs(p.behaviorKeys or {}) do if ctx.m:has_behavior_key(k) then return true end end
    return false
  end

  -- idAICondition_Shared_PathDistance (FUN_1407d88e0; finding eternal-shared-pathdistance-...-25216728):
  -- no move in progress -> false (before invertLogic); else the remaining path length of the move
  -- (the +0x20 flag's alternative value, decl name not read, is not modelled) must lie in
  -- distanceRange (min 0, max 9.755 m by default). distanceRange is metres and the converter leaves it
  -- raw. The remaining length is the adapter's move_remaining(e) (units, nil without a move); without
  -- it the straight line to the goal the brain's move states recorded (mem.__move_dest) stands in for
  -- the path.
  local function remaining_path(ctx)
    local A, e, mem = ctx.A, ctx.e, ctx.m.mem
    if A.move_remaining then return A.move_remaining(e) end
    if A.move_done(e) then return nil end
    local dest = mem.__move_dest
    if dest == nil then return nil end
    -- A point has coordinates; an entity must supply its current position.
    local point = type(dest) == "table" and rawget(dest, "x") ~= nil
    local goal = point and dest or A.position(dest)
    local pe = A.position(e)
    if not goal or not pe then return nil end
    return math.sqrt((goal.x - pe.x) ^ 2 + (goal.y - pe.y) ^ 2 + (goal.z - pe.z) ^ 2)
  end
  C.idAICondition_Shared_PathDistance = function(ctx, p)
    local len = remaining_path(ctx)
    if len == nil then return false end
    local r = p.distanceRange or {}
    local k = cfg.path_distance_metres and UPM or 1
    local lo, hi = (r.minRange or 0) * k, (r.maxRange or 9.755) * k
    return len >= lo and len <= hi
  end
  -- FUN_1407d5490: test distance already travelled on a running move, inclusive.
  -- The SDK provides position rather than the source path accumulator.
  C.idAICondition_Shared_DistanceTraveledThisMove = function(ctx, p)
    local mem = ctx.m.mem
    if mem.__motion ~= "move" or ctx.A.move_done(ctx.e) or not mem.__move_previous then return false end
    local r, d = p.distRange or {}, mem.__move_distance
    return d >= (r.minRange or 0)*UPM and d <= (r.maxRange or math.huge)*UPM
  end

  -- Incoming-projectile handling: a flag the states set (SetAllowedToHandleIncomingProjectiles) and the
  -- condition reads; the demon starts allowed (idle_primary re-allows with the parameter omitted, so
  -- the default is true). The deflect decision itself is a stub below. [decl: allowed + usage]
  C.idAICondition_Shared_IsAllowedToHandleIncomingProjectiles = function(ctx)
    return ctx.m.mem.__allow_incoming ~= false
  end
  N.idAISnippet_Shared_SetAllowedToHandleIncomingProjectiles = function(ctx, p)
    ctx.m.mem.__allow_incoming = p.allowed ~= false
  end

  -- A traversal clip is playing: the adapter's traversal_playing(e) when it has one; else the
  -- locomotion object's mount and dismount of a wall or ceiling spot (the SDK's stand-in for
  -- Eternal's hangout traversal); else no. [name + cfg.locomotion]
  local function traversal_playing(ctx)
    local A, L = ctx.A, cfg.locomotion
    if A.traversal_playing then return A.traversal_playing(ctx.e) == true end
    if L then return L:traversing(ctx.e) == true end
    return false
  end
  C.idAICondition_Shared_IsPlayingTraversalAnim = function(ctx) return traversal_playing(ctx) end
  C.Shared_IsPlayingTraversalAnim = function(ctx) return yesno(traversal_playing(ctx)) end   -- [sibling: same test as the condition, as Shared_TriggerPulled]

  -- Shared_AnimFinished: the animation the demon was asked for has reached its destination (the
  -- adapter's anim_finished, which idShared_Animation also ends on). [name + sibling: S.idShared_Animation]
  C.Shared_AnimFinished = function(ctx) return ctx.A.animation_finished(ctx.e) end

  -- Shared_MoveFailedAny: any move of the demon ended in failure; needs the adapter's move_failed(e)
  -- (adapter_product has none: the product's move FSM status word is read only as done / not done),
  -- and answers no without it. [name]
  C.Shared_MoveFailedAny = function(ctx)
    return ctx.A.move_failed ~= nil and ctx.A.move_failed(ctx.e) == true
  end

  -- Shared_ShouldTurn (FUN_140a094a0; finding eternal-shared-shouldturn-...-25216728): with
  -- checkAllowCancelAttack (default true) the AI's AllowCancelAttack flag must be set, else no answer;
  -- no enemy, no answer; dot = the x and y components of unit(enemy - ai) times the AI's forward (a
  -- horizontal dot: height off the demon's plane shortens it); threshold = minDot, or when minDot is
  -- below -1 (the default is -2) the behavior def's minThrowDot; dot below the threshold answers
  -- SHOULD_TURN. The adapter's allow_cancel_attack(e) is the flag; without it an attack in progress
  -- (mem.__attack_in_progress) counts as not cancellable [inferred from the name]. minThrowDot is the demon's
  -- aiBehavior value (min_throw_dot below: cfg.behavior, the demon's own aiBehavior keys).
  local function allow_cancel_attack(ctx)
    local A = ctx.A
    if A.allow_cancel_attack then return A.allow_cancel_attack(ctx.e) == true end
    return not ctx.m.mem.__attack_in_progress
  end
  local function horizontal_dot(ctx, t)
    local A, e = ctx.A, ctx.e
    local d3 = A.distance(e, t)
    if d3 < 1e-6 then return 0 end
    if A.forward and A.position then
      local f, pe, pt = A.forward(e), A.position(e), A.position(t)
      if f and pe and pt then
        return ((pt.x - pe.x) * f.x + (pt.y - pe.y) * f.y) / d3
      end
    end
    -- a level forward: cos(yaw difference) times the horizontal share of the straight line
    return math.cos(math.rad(A.angle_to(e, t))) * A.flat_distance(e, t) / d3
  end
  -- The aiBehavior's minThrowDot (idDeclAIBehavior +0x21c, "min facing dot product to throw a projectile"): cfg, else
  -- the demon's own aiBehavior keys (cfg.behavior), else 0 [the class default was not read].
  min_throw_dot = function()
    if cfg.min_throw_dot ~= nil then return cfg.min_throw_dot end
    return val((cfg.behavior or {}).minThrowDot, 0)
  end
  C.Shared_ShouldTurn = function(ctx, p)
    if p.checkAllowCancelAttack ~= false and not allow_cancel_attack(ctx) then return false end
    local t = ctx.A.enemy(ctx.e)
    if not t then return false end
    local md = val(p.minDot, -2.0)
    local threshold = md >= -1.0 and md or min_throw_dot()
    if horizontal_dot(ctx, t) < threshold then return "TRANSCODE_SHOULD_TURN" end
    return false
  end

  -- Shared_WebNodeHasCustomFlags (transition FUN_140a0d420, condition FUN_1407db040; finding
  -- eternal-shared-webnodehascustomflags-...-25216728): the mask is the custom flags of the AI's
  -- current animWeb state; excludeFlags & mask -> NO; requiredFlags & mask -> YES (ONE required flag is
  -- enough); otherwise no answer. The flags of a node are animWeb data (AW_CF_MOVE_CYCLE,
  -- AW_CF_IDLE_CYCLE: the cycle nodes of the demon's web): cfg.node_flags[node] (a string or list) or
  -- the adapter's anim_custom_flags(e). With neither the answer is no, with one warning.
  local function flag_set(v)
    local set = {}
    if type(v) == "string" then for f in v:gmatch("%S+") do set[f] = true end
    elseif type(v) == "table" then for _, f in ipairs(v) do set[f] = true end end
    return set
  end
  local function web_flags(ctx, p)
    local A = ctx.A
    local have
    if A.anim_custom_flags then
      have = A.anim_custom_flags(ctx.e)
    elseif cfg.node_flags then
      local cur = A.current_animation(ctx.e)
      have = cur and cfg.node_flags[cur] or nil
    else
      warn_once(ctx, "node_flags", "Shared_WebNodeHasCustomFlags has no animWeb node flags (cfg.node_flags or A.anim_custom_flags); it answers no")
      return false
    end
    local set = flag_set(have)
    for f in tostring(p.excludeFlags or ""):gmatch("%S+") do if set[f] then return "TRANSCODE_NO" end end
    for f in tostring(p.requiredFlags or ""):gmatch("%S+") do if set[f] then return "TRANSCODE_YES" end end
    return false
  end
  C.Shared_WebNodeHasCustomFlags = function(ctx, p) return web_flags(ctx, p) end
  C.idAICondition_Shared_WebNodeHasCustomFlags = function(ctx, p) return web_flags(ctx, p) == "TRANSCODE_YES" end
  -- Shared_FSMEventTransCode: the link holds on an event the FSM was sent, by its code (the link's
  -- transCode: TRANSCODE_AC_IN_PAIN_LIGHT, TRANSCODE_MEATHOOKED). api.fsm_event posts one; it is
  -- visible for cfg.fsm_event_seconds and consumed by the link it matches (a CanUse probe leaves it).
  -- Who posts which code is not established; api.pain_event posts the light falter's. [name + decl: transCode]
  C.Shared_FSMEventTransCode = function(ctx, p, link)
    local m = ctx.m
    local ev = m.events.fsm_event
    if not ev or m.now() - ev.t > cfg.fsm_event_seconds then return false end
    local code = ev.data and ev.data.code
    if link and link.transCode == code and not ctx.probe then m:consume("fsm_event") end
    return code
  end

  -- Shared_WorkTransCode: the code the state's own work answers; the state classes answer
  -- ACTION_FINISHED when done (as idShared_FaceEnemy does). [name + sibling: S.idShared_FaceEnemy]
  C.Shared_WorkTransCode = function(ctx)
    local cls = S[ctx.state and ctx.state.class]
    if cls and cls.finished and cls.finished(ctx, ctx.state.params or {}) then return "TRANSCODE_ACTION_FINISHED" end
    return false
  end

  -- ---- states ----
  -- idShared_Default: the combat idle the second ported demon's root settles in; focusOnEnemy focuses the enemy
  -- as idShared_Reposition does. animwebSubweb (AISUBWEB_COMBAT) is the engine's web choice and not
  -- modelled. [sibling: S.idCombat_Default, S.idShared_Reposition focusOnEnemy; partial]
  S.idShared_Default = {
    enter = function(ctx, p)
      if p.focusOnEnemy then local t = target(ctx); if t then ctx.A.focus(ctx.e, t) end end
    end,
  }
  -- idShared_Passthrough: a state with no work of its own that its links leave. It is not resolved in
  -- the evaluation that enters it (only idShared_Passthrough_Immediate is); it carries the action of the state it
  -- was entered from, so its ChildFinished is that move's end (fsm.lua carries_action); its executionFlags
  -- (FLAGS_CLEAR_WEAPON_FOCUS_*, FLAGS_UPDATE_EVERY_FRAME) are not modelled. [sibling: S.idShared_Passthrough_Immediate; partial]
  S.idShared_Passthrough = {}
  -- idShared_LightFalter: animAction = false, so the state starts no animation: the engine plays the
  -- pain clip its pain graph picked, and the state is done when the demon's animation has finished.
  -- returnToIdle and behaviorKeys are not modelled. [decl: animAction=false + the pain note in fsm.lua; partial]
  S.idShared_LightFalter = { finished = function(ctx) return ctx.A.animation_finished(ctx.e) end }

  -- ---- hangout (the wall and ceiling spots of Eternal; cfg.locomotion supplies them) ----
  -- In DOOM Eternal (R-M5 section 3) a hangout spot is a navigation cover node flagged hangout. The
  -- reposition step (repos_major -> move_to_hangout: Shared_MoveToNewPosition, hangoutSelection
  -- HANGOUTSELECT_HANGOUTS_ONLY, the heavy-hangout token free, the wound gun_severed not active)
  -- chooses one with the default_hangout positioning parameters (15 s cooldown) and the demon WALKS
  -- there with the ordinary move system (its move-attack state); ATRON_UseHangout
  -- then fires when the move has finished and the demon is within 0.6096 m of the node; the state
  -- idArachnotronCombat_Hangout is data-driven (child FSM, wall idle web) and the demon leaves it by
  -- the decl's three links (wound, 4 s with the target not visible, 6 s with no trigger and the enemy
  -- beyond 6 m). DOOM 2016 has no hangout cover nodes: here cfg.locomotion (enemy_locomotion, mode
  -- "perch") supplies the spots, and its mount (the jump onto the wall or ceiling) stands in for what
  -- the wall idle's keyframe transforms do in Eternal. Without a locomotion object the demon never
  -- hangs. Every place the library does not fit the engine's sequence is listed in
  -- work/M5/eternal-classes-applied-report.md as a request to the product.
  local function can_hangout()
    local L = cfg.locomotion
    return L ~= nil and L:has("perch")
  end
  local function dist3(a, b) return math.sqrt((a.x - b.x) ^ 2 + (a.y - b.y) ^ 2 + (a.z - b.z) ^ 2) end

  -- The reposition step's choice (finding eternal-hangout-points-...-25216728): only while the demon
  -- stands on the ground and an enemy exists. The library offers every valid spot (find_all: its own
  -- cooldown, the distance band minDistanceFromEnemy .. maxDistanceFromEnemy, minVisibility,
  -- maxTravelTime by the demon's walk speed, room and a free jump); they are put in the demon's order
  -- (cfg.hangout_score, else the library's, nearest the enemy first) and the first one the demon can
  -- reserve is taken (one demon per spot). The list is kept cfg.hangout_find_interval seconds (the
  -- find traces the room). The chosen node is the demon's "current cover" (mem.__hangout_spot).
  local function choose_hangout(ctx)
    if not can_hangout() then return nil end
    local L, m, e, A = cfg.locomotion, ctx.m, ctx.e, ctx.A
    if not L:grounded(e) then return nil end
    local t = A.enemy(e)
    if not t then return nil end
    local now = m.now()
    local c = m.mem.__hangout_find
    if not c or now - c.t >= cfg.hangout_find_interval then
      local hp = {}
      for k, v in pairs(cfg.hangout_parms or {}) do hp[k] = v end
      if cfg.walk_speed then hp.walkSpeed = cfg.walk_speed end
      local list = L:find_all("perch", e, t, hp)
      if cfg.hangout_score then
        table.sort(list, function(a, b) return cfg.hangout_score(a) > cfg.hangout_score(b) end)
      end
      c = { t = now, list = list }
      m.mem.__hangout_find = c
    end
    for _, spot in ipairs(c.list) do
      if L:reserve(e, spot) then return spot end
    end
    return nil
  end

  -- Shared_MoveToNewPosition for the hangout link: the same "time to move" gate as the first ported demon's, then
  -- the candidates are hangouts only. The goal handed to the move state is the node the demon walks
  -- to (the spot's floor point); the ordinary move system does the walking.
  local move_to_new_position = C.Shared_MoveToNewPosition
  C.Shared_MoveToNewPosition = function(ctx, p)
    if p.hangoutSelection ~= "HANGOUTSELECT_HANGOUTS_ONLY" then
      if context_set(ctx).AICONTEXT_HANGOUT then
        -- leaving a hangout (p_hangout -> h_finish -> h_to_new_pos): the state's three links decide WHEN
        -- (and have already held); this link only says where to: a ground position. The stay gate of the
        -- first ported demon's version is not applied. [inferred: the decl gives h_finish no timer]
        local pos = ctx.A.find_position(ctx.e, target(ctx), "new", position_parms())
        if pos then ctx.m.mem.__move_goal = pos; return "TRANSCODE_SHOULD_MOVE" end
        return false
      end
      return move_to_new_position(ctx, p)
    end
    local pp = position_parms()
    if seconds_at_position(ctx) < val(pp.maxSecondsAtPosition, 10) and position_viable(ctx) then return false end
    local dest = choose_hangout(ctx)
    if not dest then return false end
    ctx.m.mem.__hangout_spot = { dest = dest, walking = false }
    ctx.m.mem.__move_goal = dest.node
    return "TRANSCODE_SHOULD_MOVE"
  end

  -- ATRON_UseHangout (FUN_140a1caa0 / FUN_1407c96f0; finding eternal-atron-usehangout-...-25216728):
  -- "arrived at the hangout node": the move has finished, the current cover (the chosen spot, still
  -- free of another demon) is valid and the demon's origin is within 0.6096 m of it; the code is
  -- 0xae (OC_REACHED_ATTACK_POS by its index; the decl links carry no transCode, so any code
  -- fires). The class neither chooses a spot nor tests the token (the reposition link does). The AI
  -- flag word bit 2 (also true) and the "on fake area" test are not modelled. The library's at_node
  -- is the arrival (on the ground, holding the reservation, move done, within the radius) and
  -- spot_valid the cover's validity (room and a free jump; no sight test).
  C.ATRON_UseHangout = function(ctx)
    if not can_hangout() then return false end
    local L, e = cfg.locomotion, ctx.e
    local sp = ctx.m.mem.__hangout_spot
    if not sp or not sp.walking then return false end
    if not L:at_node(e, cfg.hangout_arrive_radius) then return false end
    if not L:spot_valid(e, sp.dest) then return false end
    return "TRANSCODE_OC_REACHED_ATTACK_POS"
  end

  -- The wall idle's facings (hangout indices): the library holds the maths (index 0 up a wall, +x on a
  -- ceiling; spec.perch.facings of them). Engine: FUN_140712aa0 picks the idle anim whose facing is
  -- closest to the enemy.
  -- the current hangoutIndex (ai memory +0xe38): kept in mem.hangoutIndex; from the held facing when unset
  local function current_index(ctx)
    local mem = ctx.m.mem
    if mem.hangoutIndex ~= nil then return mem.hangoutIndex end
    local L = cfg.locomotion
    if not L then return nil end
    return L:facing(ctx.e)
  end
  local function best_index(ctx)
    local L = cfg.locomotion
    local t = ctx.A.enemy(ctx.e)
    if not L or not t then return nil end
    return L:facing_index(ctx.e, ctx.A.position(t), L:facing_count())
  end

  -- idArachnotronCombat_Hangout: the class overrides only the flag word (decl flags 0x801); the demon
  -- is already at the node when the state starts (ATRON_UseHangout), and the decl's snippets, child
  -- FSM and links do the rest. Here entering sets AICONTEXT_HANGOUT and mounts the spot the
  -- reposition step chose (the library's go: approach, jump, hold, facing the enemy); leaving brings
  -- the demon down and drops the current cover, so the idle links do not hang it out again.
  S.idArachnotronCombat_Hangout = {
    enter = function(ctx)
      context_set(ctx).AICONTEXT_HANGOUT = true
      if not can_hangout() then return end
      local L, m, e = cfg.locomotion, ctx.m, ctx.e
      local sp = m.mem.__hangout_spot
      if not sp or not L:grounded(e) then return end
      m.mem.__hangout_find = nil
      m.mem.__motion = nil
      local t = ctx.A.enemy(e)
      local facing                                 -- it mounts facing the enemy
      if t then
        local at = ctx.A.position(t)
        facing = L.facing_index_of(sp.dest, at, L:facing_count()) or at
      end
      if not L:mount(e, sp.dest, facing) then
        L:release(e)
        m.mem.__hangout_spot = nil
        return
      end
      m.mem.hangoutIndex = L:facing(e)
    end,
    exit = function(ctx)
      context_set(ctx).AICONTEXT_HANGOUT = nil
      ctx.m.mem.__hangout_spot, ctx.m.mem.__hangout_find, ctx.m.mem.hangoutIndex = nil, nil, nil
      if can_hangout() then cfg.locomotion:release(ctx.e) end
    end,
  }

  -- HANG_RepathWebToIdle (FUN_140a22880; finding eternal-hang-repathwebtoidle-...-25216728): the best
  -- wall-idle facing index toward the enemy differs from the current hangoutIndex -> REPATH_TO_IDLE
  -- (0x48), else no answer. The link's own gate is the wall idle node (webNodes_include).
  C.HANG_RepathWebToIdle = function(ctx)
    local cur, best = current_index(ctx), best_index(ctx)
    if cur == nil or best == nil or cur == best then return false end
    return "TRANSCODE_REPATH_TO_IDLE"
  end
  -- idAISnippet_HANG_SelectTurnIndex (FUN_14087d910; same finding): recomputes both indices, takes
  -- the turn's direction from their order round the surface (left when the way round is positive),
  -- records the turn (from, to, side, number of facings) for the turns web, and the new index becomes
  -- the current one (Eternal sets it by the clip's ae_setHangoutIndex event); the locomotion object is
  -- told to hold that facing index (the idle's own direction). [which clip of the turns web plays for
  -- (from, to, direction) is the web's data, not read]
  N.idAISnippet_HANG_SelectTurnIndex = function(ctx, p)
    local mem = ctx.m.mem
    local from, to = current_index(ctx), best_index(ctx)
    if from == nil or to == nil or from == to then mem.__hang_turn = nil; return end
    local count = cfg.locomotion:facing_count()
    local diff = (to - from) % count
    if diff > count / 2 then diff = diff - count end
    mem.__hang_turn = { from = from, to = to, side = diff > 0 and "left" or "right", steps = math.abs(diff), node = p.turnState }
    mem.hangoutIndex = to
    cfg.locomotion:set_facing_index(ctx.e, to)
  end
  -- ---- snippets ----
  -- ATRON_SetNumBeamShots: beamShotsLeft is set to a count drawn from the component's beamShotRange
  -- (the demon's AI component: 3 .. 3); the beam state's exit link subtracts one. [name + the component's beamShotRange field + the decrement link]
  N.idAISnippet_ATRON_SetNumBeamShots = function(ctx)
    local r = cfg.beam_shot_range or {}          -- no component data: one shot
    local lo, hi = r.minRange or 1, r.maxRange or r.minRange or 1
    ctx.m.mem.beamShotsLeft = lo + math.floor(ctx.m:uniform() * (hi - lo + 1))
  end
  -- Shared_ClearMoveDestination: the destination a state was handed is dropped. [name + sibling: mem.__move_goal]
  N.idAISnippet_Shared_ClearMoveDestination = function(ctx) ctx.m.mem.__move_goal = nil end
  -- Pull / ReleaseWeaponTrigger: the fire control's trigger, as FLAGS_PULL_TRIGGER_ON_ENTER does it.
  -- equipSlot is not modelled (one weapon is fired at a time). [sibling: stage_enter's A.trigger]
  N.idAISnippet_Shared_PullWeaponTrigger = function(ctx) ctx.A.trigger(ctx.e, true) end
  N.idAISnippet_Shared_ReleaseWeaponTrigger = function(ctx) ctx.A.trigger(ctx.e, false) end
  -- ReleaseTokens: the named tokens go back (the record cools down), as a state's exit gives its own. [sibling: fsm token_give]
  N.idAISnippet_Shared_ReleaseTokens = function(ctx, p)
    for _, tok in ipairs(p.tokens or {}) do
      if type(tok) == "string" then fsm.token_release(ctx.m, tok) end
    end
  end
  -- ReserveAndUseTokens: each token is taken for the demon, as a state's tokens_required are on enter;
  -- force adds the record when the token is full. useAfter is not modelled. [sibling: fsm token_take; partial]
  N.idAISnippet_Shared_ReserveAndUseTokens = function(ctx, p)
    for _, tk in ipairs(p.tokens or {}) do
      if type(tk) == "table" and tk.token then fsm.token_reserve(ctx.m, tk.token, tk.force == true) end
    end
  end
  -- SetFocusToTarget: the aim focus goes to the enemy (focusInfo's types, LOOK among them, are not
  -- told apart: the adapter has one focus). [sibling: S.idShared_Animation focus; partial]
  N.idAISnippet_Shared_SetFocusToTarget = function(ctx)
    local t = target(ctx); if t then ctx.A.focus(ctx.e, t) end
  end
  -- SetUpdateFrequency: how often the AI updates this state; the evaluator updates every think
  -- (fsm.lua header), so there is nothing to set. [sibling: fsm.lua one update per think]
  N.idAISnippet_Shared_SetUpdateFrequency = function() end

  -- ---- classes read from DOOM Eternal's executable (R-M5-eternal-classes.md; build 25216728) ----
  -- Each carries the finding it rests on. Engine transition codes by name: 8 YES, 9 NO, 0x32
  -- PERFORM_ACTION, 0x13 ACTION_FINISHED, a nil/false answer is code 0 (NONE).

  -- The per-machine enemy position history of the demon's AI component (FUN_1408fcbf0: a ring of 32
  -- samples). The sampling interval was not read: cfg.enemy_sample_interval. Sampled by api.tick and
  -- before each use.
  local RING = 32
  local function sample_enemy(m, A, e)
    local t = A.enemy(e)
    local now = m.now()
    local r = m.mem.__enemy_samples
    if not t or not A.alive(t) then m.mem.__enemy_samples = nil; return end
    if r and now - r.last < cfg.enemy_sample_interval then return end
    if not r then r = { n = 0, head = 0, buf = {}, last = now }; m.mem.__enemy_samples = r end
    local p = A.position(t)
    r.head = r.head % RING + 1
    r.buf[r.head] = { x = p.x, y = p.y, z = p.z, t = now }
    r.n = math.min(r.n + 1, RING)
    r.last = now
  end

  -- ATRON_UseGrenades (Check FUN_140a1ca00 / FUN_1408fcbf0; finding eternal-atron-usegrenades-...-25216728):
  -- no such component -> NO; the enemy has stayed within `radius` of where it was for
  -- grenadeLauncherInfo.enemyMoveIntervalToTrigger (2.5 s): some sample older than the window and every
  -- younger sample within the radius of the enemy's current origin -> PERFORM_ACTION, else NO. The
  -- radius default (info+0x9c; the decl does not set it) is cfg.grenade_launcher.radius, a placeholder.
  C.ATRON_UseGrenades = function(ctx)
    local gl = cfg.grenade_launcher
    if not gl then return "TRANSCODE_NO" end
    local radius = gl.radius or cfg.grenade_launcher_radius
    local A, e, m = ctx.A, ctx.e, ctx.m
    sample_enemy(m, A, e)
    local r, t = m.mem.__enemy_samples, A.enemy(e)
    if not r or not t then return "TRANSCODE_NO" end
    local cur, now = A.position(t), m.now()
    local old = false
    for i = 1, r.n do
      local s = r.buf[i]
      if now - s.t >= gl.enemyMoveIntervalToTrigger then old = true
      elseif dist3(s, cur) > radius then return "TRANSCODE_NO" end
    end
    return old and "TRANSCODE_PERFORM_ACTION" or "TRANSCODE_NO"
  end

  -- OC_ShouldMegaBeam (Check FUN_140a2ac90; finding eternal-oc-shouldmegabeam-...-25216728): in order, no
  -- enemy -> none; the enemy in the front half-space; HasSeenEntityWithinTime(enemy, 1000 ms); unless
  -- the AI has the simple-targeting flag the muzzle sees the target; the enemy no farther than the
  -- positioning parms' maxDistanceFromEnemy times the role scale -> YES. The link's own gates
  -- (range and angle, clarity, last_beam 4 s) are the evaluator's. Sources: the adapter's
  -- seen_within(e, t, seconds) (else the last time can_see answered yes in this class or
  -- Shared_TargetVisible) and can_see_from(e, t, "muzzlereference") (else can_see). No distance data
  -- (cfg.positioning) means no limit.
  local function seen_within(ctx, t, secs)
    local A, mem = ctx.A, ctx.m.mem
    if A.seen_within then return A.seen_within(ctx.e, t, secs) == true end
    local now = ctx.m.now()
    if A.can_see(ctx.e, t) then mem.__last_seen = now; return true end
    return mem.__last_seen ~= nil and now - mem.__last_seen <= secs
  end
  local function in_front_half_space(ctx, t)
    local A, e = ctx.A, ctx.e
    if A.forward and A.position then
      local f, pe, pt = A.forward(e), A.position(e), A.position(t)
      if f and pe and pt then
        local dx, dy, dz = pt.x - pe.x, pt.y - pe.y, pt.z - pe.z
        local l = math.sqrt(dx * dx + dy * dy + dz * dz)
        if l < 1e-6 then return true end
        return (dx * f.x + dy * f.y + dz * f.z) / l >= -1.19e-7
      end
    end
    return math.abs(A.angle_to(e, t)) <= 90      -- a level forward: the half-space is the yaw within 90 degrees
  end
  C.OC_ShouldMegaBeam = function(ctx)
    local A, e = ctx.A, ctx.e
    local t = A.enemy(e)
    if not t then return false end
    if not in_front_half_space(ctx, t) then return false end
    if not seen_within(ctx, t, 1.0) then return false end
    if not cfg.simple_targeting then
      local seen
      if A.can_see_from then seen = A.can_see_from(e, t, "muzzlereference") else seen = A.can_see(e, t) end
      if not seen then return false end
    end
    local maxd = position_parms().maxDistanceFromEnemy
    if maxd and A.distance(e, t) > maxd * cfg.role_scale then return false end
    return "TRANSCODE_YES"
  end

  -- OC_ShouldRage (Check FUN_140a2b2c0; finding eternal-oc-shouldrage-...-25216728): an AI with no rage
  -- configuration (ai+0x5780 holds no positive threshold) answers none, "ai doesn't have rage". The
  -- second ported demon has none (no entityDef of its eternal_decls has a rage field) and its only link is
  -- DEBUGFLAG_DISABLED_TRANSITION, so for this demon the class never fires; cfg.rage stays nil. For an
  -- AI that has one: the facing check (decl byte at +0xf8, default 1, name not read: checkFacing)
  -- dot >= 0.707 else none, then WantsToTauntRage -> 0xb7 TAUNT_RAGE, WantsToAngryRage -> 0xb6
  -- ANGRY_RAGE; those two tests (FUN_140700d40, FUN_1407009f0) were not read: the adapter's
  -- wants_rage(e) -> "taunt" | "angry" | nil.
  C.OC_ShouldRage = function(ctx, p)
    if not cfg.rage then return false end
    local A, e = ctx.A, ctx.e
    local t = A.enemy(e)
    if not t then return false end
    if p.checkFacing ~= false and horizontal_dot(ctx, t) < 0.707 then return false end
    local w = A.wants_rage and A.wants_rage(e)
    if w == "taunt" then return "TRANSCODE_OC_SHOULD_TAUNT_RAGE" end
    if w == "angry" then return "TRANSCODE_OC_SHOULD_ANGRY_RAGE" end
    return false
  end

  -- Shared_HasValidMinorPositions (Check FUN_140a02810; finding eternal-shared-hasvalidminorpositions-...-25216728):
  -- no enemy -> YES (8); otherwise the position-awareness query "is there any candidate node from
  -- which the enemy's silhouette visibility is in [minSilhouetteVisibility 0.5, maxSilhouetteVisibility
  -- 1.0] (allowAttackPositions default true)" -> YES, else NO (9) ("no valid positions"); the link
  -- repos_checks -> bad_vis fires on NO. currentCoverOnly (default false) asks the current cover only.
  -- The adapter's has_minor_positions(e, t, { min =, max =, allow_attack =, current_cover_only = }) is
  -- that query; without a position set (the SDK has none) the answer comes from the line of sight to
  -- the enemy from where the demon stands (seen -> YES). The "waiting for checks" DEFERRED answer
  -- belongs to the asynchronous query and is not modelled.
  C.Shared_HasValidMinorPositions = function(ctx, p)
    local A, e = ctx.A, ctx.e
    local t = A.enemy(e)
    if not t then return "TRANSCODE_YES" end
    local ok
    if A.has_minor_positions then
      ok = A.has_minor_positions(e, t, { min = val(p.minSilhouetteVisibility, 0.5), max = val(p.maxSilhouetteVisibility, 1.0),
                                         allow_attack = p.allowAttackPositions ~= false,
                                         current_cover_only = p.currentCoverOnly == true })
    else
      ok = A.can_see(e, t)
    end
    return ok and "TRANSCODE_YES" or "TRANSCODE_NO"
  end

  -- Shared_LowLevelStrategy (Check FUN_140a03000): the AI's current low-level strategy, chosen afresh each time
  -- (FUN_140a0d650 -> the chooser FUN_1407b1cf0, R-AR7, read), compared with strategyList: a match -> PERFORM_ACTION
  -- ("strat == strategyList[ i ]"), else none. The chooser's parms (FUN_140a0d650): 2 s, 0 s, 2 s, 2 s and a 5 s sight
  -- window. With no target, or a target held below AIAWARE_CONFIRMED: STRAT_FULL_FIRE. Else
  --   damaged within 2 s (TIMER_LAST_DAMAGE), or a heavy aim at it not yet ended (TIMER_END_HEAVY_AIMED_AT): HOLD_FIRE;
  --   the target unseen for 5 s, or not seen this frame and not fired at within 2 s (TIMER_LAST_FIRED_AT): PEEK_ONLY
  --     when threatened, else FULL_FIRE;
  --   otherwise COVERED_FIRE when threatened and the AI's volatile flag bit 10 is clear, else FULL_FIRE;
  -- threatened: the AI's volatile flag bit 1, damaged within 2 s, the heavy aim, fired at within 2 s, or aimed at
  -- within 2 s (TIMER_LAST_AIMED_AT). Inputs (ai memory, game seconds; a timer never set counts from 0, as Eternal's):
  -- __last_damage (the brain's damage event), __last_seen (the brain's sight record), __last_fired_at,
  -- __last_aimed_at, __heavy_aim_until, __volatile_flags { [1] = bool, [10] = bool }. The last four have no source in
  -- the port yet (what sets those timers and the two idAIVolatile flags is not read): they read as never set.
  local STRATEGY = { [0] = "STRAT_HOLD_FIRE", [1] = "STRAT_PEEK_ONLY", [2] = "STRAT_COVERED_FIRE", [3] = "STRAT_FULL_FIRE" }
  local function low_level_strategy(ctx)
    local A, e, mem = ctx.A, ctx.e, ctx.m.mem
    local t = target(ctx)
    if not t or not A.alive(t) or A.awareness(e) ~= "AIAWARE_CONFIRMED" then return STRATEGY[3] end
    local now = ctx.m.now()
    local function since(key) return now - (mem[key] or 0) end
    local flags = mem.__volatile_flags or {}
    local damaged = since("__last_damage") < 2
    local heavy = now - (mem.__heavy_aim_until or 0) < 0
    local seen_now = A.can_see(e, t)
    if seen_now then mem.__last_seen = now end
    local seen_recently = seen_now or since("__last_seen") < 5
    local threatened = flags[1] or damaged or heavy or since("__last_fired_at") < 2 or since("__last_aimed_at") < 2
    if damaged or heavy then return STRATEGY[0] end
    if not seen_recently or (not seen_now and since("__last_fired_at") >= 2) then
      return STRATEGY[threatened and 1 or 3]
    end
    if not flags[10] and threatened then return STRATEGY[2] end
    return STRATEGY[3]
  end
  M.low_level_strategy = low_level_strategy
  C.Shared_LowLevelStrategy = function(ctx, p)
    local s = low_level_strategy(ctx)
    for _, x in ipairs(p.strategyList or {}) do
      if x == s then return "TRANSCODE_PERFORM_ACTION" end
    end
    return false
  end
  -- ---- the override snippets (findings eternal-override-idle-snippets-... and
  -- eternal-ranged-attack-speed-override-snippets-...-25216728) ----
  -- OverrideIdleAnim (FUN_140880320): a valid idleAnim becomes the AI memory's override idle state
  -- (FUN_14086df30), an invalid one clears it (FUN_140868e60); ClearOverrideIdleState (FUN_14087e4f0)
  -- clears it. The override replaces the idle node the demon returns to: mem.__idle_override, passed
  -- to the adapter's idle_override(e, node) when it has one (else the idle stage asks for the node).
  local function set_idle_override(ctx, node)
    if node == "" then node = nil end
    ctx.m.mem.__idle_override = node
    if ctx.A.idle_override then ctx.A.idle_override(ctx.e, node) end
  end
  N.idAISnippet_Shared_OverrideIdleAnim = function(ctx, p) set_idle_override(ctx, p.idleAnim) end
  N.idAISnippet_Shared_ClearOverrideIdleState = function(ctx) set_idle_override(ctx, nil) end
  -- SetOverrideRangedAttackSpeed (FUN_140882300): a value above 0 (decl default -1) is written to AI
  -- memory +0xc84; ClearOverrideRangedAttackSpeed (FUN_14087e510) writes -1. +0xc80, the current
  -- ranged attack speed, defaults to 190.48 and idShared_ThrowProjectile rewrites it. The aim lead /
  -- projectile speed reads the override when it is above 0 (inferred): api.ranged_attack_speed(m).
  -- The value is raw engine units (the converter leaves it unconverted).
  M.RANGED_ATTACK_SPEED_DEFAULT = 190.48
  local function set_ranged_override(ctx, v)
    ctx.m.mem.__ranged_attack_speed_override = v
    if ctx.A.ranged_attack_speed_override then ctx.A.ranged_attack_speed_override(ctx.e, v) end
  end
  N.idAISnippet_Shared_SetOverrideRangedAttackSpeed = function(ctx, p)
    local v = val(p.overrideRangedAttackSpeed, -1.0)
    if v > 0 then set_ranged_override(ctx, v) end
  end
  N.idAISnippet_Shared_ClearOverrideRangedAttackSpeed = function(ctx) set_ranged_override(ctx, -1.0) end

  -- ---- idOpenCombat_MegaBeam (hooks FUN_140a27730 / FUN_140a283f0 / FUN_140a28800; finding
  -- eternal-idopencombat-megabeam-...-25216728) ----
  -- Enter: the intoNode plays (then the aim node), the AI focuses the enemy, weaponIndex (>= 0) is
  -- equipped, usesFireControl starts the fire control (the muzzle tag bindTagName is the adapter's),
  -- phase 0. Update: phase 0 switches on the bound laser when usesFireControl is set and waits for
  -- an existing laser to be active. The aim and abort timers then start. Phase 1 (aim):
  -- while the aim timer has not run out and mega_beam_force_fire is not set, the state ends
  -- ("ran out of time aiming") if the abort timer has run out and the aim node has finished; once the
  -- aim timer has run out (or force) the charge starts when the muzzle is on the target (adapter
  -- muzzle_on_target(e, t), else the yaw within the turn tolerance), else the state waits and ends
  -- the same way. Charge start: the charge timer (chargeTime), the fire control locks the target,
  -- phase 2. Phase 2: when the charge timer has run out (or force) the idle override becomes the
  -- holdNode, usesFireControl begins the attack (the trigger), the fireNode plays into the holdNode,
  -- the fire timer (fireTime) starts, phase 3. Phase 3: when the fire timer has run out and the
  -- anim state is not mid-shot the state is finished and mega_beam_complete is set. Exit: the
  -- override, the trigger, the keys and timers are cleared. The state is "finished" (the link's
  -- ACTION_FINISHED, through Shared_WorkTransCode) once it has set done. [the weapon is the fire
  -- control's: what the beam damages is open; "byte +0x138" (start the charge anyway), the saved
  -- weapon index and the anim-state types 8 and 0xb were not read and are not modelled]
  local function mega_beam_sight(m, tag)
    if not tag or tag == "" then return nil end
    local targeter = (cfg.targeting or {}).edit or {}
    if targeter.laserPinpoint_ribbonDecl and targeter.laserPinpoint_ribbonDecl ~= "" then return tag end
    for _, entry in ipairs(rt(m).lasers[tag] or {}) do
      if entry.ribbonDecl and entry.ribbonDecl ~= "" then return tag end
    end
  end
  S.idOpenCombat_MegaBeam = {
    enter = function(ctx, p)
      local A, e, mem = ctx.A, ctx.e, ctx.m.mem
      local sight = mega_beam_sight(ctx.m, p.bindTagName)
      mem.__mb = { phase = 0, done = false, sight = sight }
      if sight then A.laser(e, sight, true) end
      mem.mega_beam_complete = nil
      release_motion(ctx)
      A.animation_state(e, p.aimNode, p.intoNode)
      set_idle_override(ctx, p.intoNode)
      local t = A.enemy(e)
      if t then A.focus(e, t) end
      if (p.weaponIndex or -1) >= 0 then A.equip(e, p.weaponIndex) end
    end,
    update = function(ctx, p)
      local A, e, m = ctx.A, ctx.e, ctx.m
      local mb = m.mem.__mb
      if not mb or mb.done then return end
      local now = m.now()
      local force = m.mem.mega_beam_force_fire == true
      local function finish() mb.done = true end
      if mb.phase == 0 then
        if A.fire_control_ready and not A.fire_control_ready(e) then return end
        if mb.sight then
          if p.usesFireControl then A.laser_state(e, mb.sight, true) end
          if A.laser_active(e, mb.sight) == false then return end
        end
        mb.aim_at, mb.abort_at = now, now
        mb.phase = 1
      end
      if mb.phase == 1 then
        local aim_over = now - mb.aim_at >= val(p.aimTime, 3.0)
        local abort_over = now - mb.abort_at >= val(p.abortTime, 5.0)
        if not aim_over and not force then
          if abort_over and A.animation_finished(e) then finish() end
          return
        end
        local t = A.enemy(e)
        local on_target
        if A.muzzle_on_target then on_target = t ~= nil and A.muzzle_on_target(e, t)
        else on_target = t ~= nil and math.abs(A.angle_to(e, t)) <= cfg.turn_deg end
        if on_target then
          mb.charge_at, mb.phase = now, 2
        elseif abort_over and A.animation_finished(e) then
          finish(); return
        else
          return
        end
      end
      if mb.phase == 2 then
        if not (now - mb.charge_at >= val(p.chargeTime, 1.0) or force) then return end
        set_idle_override(ctx, p.holdNode)
        A.animation_state(e, p.holdNode, p.fireNode)
        if p.usesFireControl then A.trigger(e, true) end
        mb.fire_at, mb.phase = now, 3
        return
      end
      if mb.phase == 3 and now - mb.fire_at >= val(p.fireTime, 4.0) then
        m.mem.mega_beam_complete = true
        finish()
      end
    end,
    finished = function(ctx)
      local mb = ctx.m.mem.__mb
      return mb ~= nil and mb.done == true
    end,
    exit = function(ctx, p)
      local mem = ctx.m.mem
      if mem.__mb and mem.__mb.sight then ctx.A.laser(ctx.e, mem.__mb.sight, false) end
      if p.usesFireControl then ctx.A.trigger(ctx.e, false) end
      set_idle_override(ctx, nil)
      mem.__mb, mem.mega_beam_force_fire = nil, nil
    end,
  }

  -- ---- Throwing: Shared_CanThrowProjectile, idShared_ThrowProjectile and a component's launch rows ----
  -- Read in DOOM Eternal (build 25216728; R-AR2 section 1, envelopes .local/shared-ghidra/ar2/):
  --   Shared_CanThrowProjectile (FUN_1409ff970): needs the link's projectile decl and the injured state's canThrow,
  --     then per target FUN_140a0d900's checks (the target seen in the last 1 s; the facing dot at least the
  --     behaviour's minThrowDot; the XZ distance inside the projectile decl's minRange .. maxRange times the AI's
  --     scale), then an asynchronous trajectory test batch (FUN_1408ffd60 submits, FUN_1409fab50 reads it back:
  --     DEFERRED until it is in) and OC_THROW_PROJECTILE on "trajectory checks out".
  --   The trajectory pick (FUN_140886cb0): of the candidate arcs of up to four sets, an arc counts when more than
  --     90 % of its trace samples are clear (the fraction capped at 0.93; 1.0 when it hits the target), the most
  --     clear wins and a tie goes to the pitch nearest 45 degrees up (or to the wanted speed when the AI's flag
  --     asks); the arc's 40-byte record (the parabolic parms: angle, height, speeds, velocity) is kept on the AI.
  --   idShared_ThrowProjectile Enter (FUN_1409f9720) stores that record and sets the ranged attack speed; the clip
  --     plays the throw anim the condition's query chose; Exit (FUN_1409fa250) restores 190.48.
  -- Not read: the component's own launch row handler (no code reference to its event definition was found) and
  -- the candidate pitches of a set. So the library throws thus (inferred, the live check is R-AR2 section 7):
  --   * the speed: a component's launcher (grenadeLauncherInfo) by the distance, speedRange over distRange, clamped;
  --     without one the slowest arc that reaches (the 45-degree arc on level ground, Eternal's preferred pitch);
  --   * the pitch: the lower arc that lands on the target at that speed under Eternal's gravity (cfg.gravity, which
  --     the projectile is given at its launch); a speed too low to reach takes the slowest arc that reaches (noted
  --     on the machine). Eternal's gravity is 2016's (R-AR3: 20.3073 m/s^2 read, not 9.8), so a launcher speed of
  --     10 to 20 m/s reaches about 5 to 20 m: the speed-by-distance reading of grenadeLauncherInfo is in doubt
  --     (Eternal's own throws reach the attack graph's 15 to 40 m; its enableShortFire is not set in the
  --     component decl read and its class default was not read), see the R-AR3 report;
  --   * clear: the arc traced in segments, more than 90 % clear (Eternal's rule above).
  -- The projectile decl's range gate is not carried (the decl inherits its range and the brain pack reads no
  -- inheritance); the link's own required conditions and the attack graph's ranges still gate the throw.
  M.THROW_SEGMENTS = 12          -- trace segments of an arc (Eternal's sample count was not read)
  M.THROW_CLEAR = 0.9            -- an arc is clear above this fraction of clear segments (FUN_140886cb0)

  local function gravity() return cfg.gravity end

  --- The velocity that lands a projectile from `from` on `to` at `speed` (units/s) under gravity g (units/s^2,
  --- along -z): the lower arc, or the higher with `high`. nil when that speed cannot reach.
  function M.throw_velocity(from, to, speed, g, high)
    local dx, dy, dz = to.x - from.x, to.y - from.y, to.z - from.z
    local d = math.sqrt(dx * dx + dy * dy)
    if d < 1e-3 or not (speed and speed > 0) or not (g and g > 0) then return nil end
    local v2 = speed * speed
    local disc = v2 * v2 - g * (g * d * d + 2 * dz * v2)
    if disc < 0 then return nil end
    local tan = (v2 + (high and 1 or -1) * math.sqrt(disc)) / (g * d)
    local cos = 1 / math.sqrt(1 + tan * tan)
    local vh = speed * cos
    return { x = dx / d * vh, y = dy / d * vh, z = vh * tan }
  end

  --- The slowest speed that reaches `to` from `from` under gravity g: g * (dz + |to - from|), square-rooted (the
  --- 45-degree arc on level ground).
  function M.min_throw_speed(from, to, g)
    local dx, dy, dz = to.x - from.x, to.y - from.y, to.z - from.z
    return math.sqrt(g * (dz + math.sqrt(dx * dx + dy * dy + dz * dz)))
  end

  --- The launch speed a component's launcher gives at horizontal distance d (units), or nil: speedRange over
  --- distRange, clamped at both ends (Eternal metres per second over metres).
  function M.launcher_speed(gl, d)
    if not gl then return nil end
    if not gl.speedRange or not gl.distRange then
      return gl.defaultSpeed and gl.defaultSpeed * UPM or nil
    end
    local s0, s1 = val(gl.speedRange.minRange, 0), val(gl.speedRange.maxRange, 0)
    local d0, d1 = val(gl.distRange.minRange, 0) * UPM, val(gl.distRange.maxRange, 0) * UPM
    local f = d1 > d0 and math.max(0, math.min(1, (d - d0) / (d1 - d0))) or 0
    return (s0 + (s1 - s0) * f) * UPM
  end

  --- The arc's flight from `from` with velocity `vel`: its point after t seconds.
  local function arc_at(from, vel, g, t)
    return { x = from.x + vel.x * t, y = from.y + vel.y * t, z = from.z + vel.z * t - 0.5 * g * t * t }
  end

  --- The fraction of an arc's segments a trace finds clear, from `from` to where it lands on `to` (the last
  --- segment's hit is the landing). `ignore` is the thrower.
  function M.arc_clear(A, from, vel, g, to, ignore)
    local d = math.sqrt((to.x - from.x) ^ 2 + (to.y - from.y) ^ 2)
    local vh = math.sqrt(vel.x * vel.x + vel.y * vel.y)
    if vh <= 0 then return 0 end
    local T, n, clear = d / vh, M.THROW_SEGMENTS, 0
    local prev = from
    for i = 1, n do
      local p = arc_at(from, vel, g, T * i / n)
      local tr = A.trace(prev, p, { ignore = ignore })
      if i == n or not (tr and tr.hit) then clear = clear + 1 end
      prev = p
    end
    return clear / n
  end

  --- The throw at the target from `from`: its velocity and how it was chosen, or nil when no arc is clear.
  function M.solve_throw(ctx, from, to)
    local A, g = ctx.A, gravity()
    if not g then return nil end
    local d = math.sqrt((to.x - from.x) ^ 2 + (to.y - from.y) ^ 2)
    local speed = M.launcher_speed(cfg.grenade_launcher, d)
    local vel = speed and M.throw_velocity(from, to, speed, g) or nil
    local how = speed and "launcher speed" or "slowest arc"
    if not vel then
      if speed then ctx.m:note("throw", "the launcher's speed does not reach under this gravity: the slowest arc") end
      vel = M.throw_velocity(from, to, M.min_throw_speed(from, to, g) * 1.0001, g)
      how = speed and "slowest arc (launcher speed too low)" or how
    end
    if not vel or M.arc_clear(A, from, vel, g, to, ctx.e) <= M.THROW_CLEAR then return nil end
    return vel, how
  end

  -- Where a throw starts before its clip names a tag: the demon's chest height (its own tag when the spec names one)
  local function throw_origin(ctx)
    local A, e = ctx.A, ctx.e
    if cfg.throw_tag then local p = A.tag(e, cfg.throw_tag); if p then return p end end
    local p = A.position(e)
    return { x = p.x, y = p.y, z = p.z + (cfg.throw_height or 0) }
  end

  C.Shared_CanThrowProjectile = function(ctx, p)
    local A, e = ctx.A, ctx.e
    if not p.projectileDecl or p.projectileDecl == "" then return false end      -- "null projectile decl"
    local t = target(ctx)
    if not t or not A.alive(t) then return false end                             -- "targets.Num() == 0"
    if not seen_within(ctx, t, 1.0) then return false end                        -- seen in the last 1 s
    -- FUN_140a0d900: the facing dot (the horizontal one ShouldTurn reads) at least the behaviour's minThrowDot
    local dot = horizontal_dot(ctx, t)
    if dot < min_throw_dot() then
      ctx.m:why(string.format("facing dot %.2f under minThrowDot %.2f", dot, min_throw_dot())); return false
    end
    local to = A.position(t)
    if not M.solve_throw(ctx, throw_origin(ctx), to) then return false end      -- "invalid trajectory"
    -- the record Eternal keeps on the AI: the projectile, the throw node, the target and where the tested arc is aimed
    ctx.m.mem.__throw = { projectile = p.projectileDecl, anim = p.throwAnim, target = t, to = to }
    return "TRANSCODE_OC_THROW_PROJECTILE"                                       -- "trajectory checks out"
  end

  -- idShared_ThrowProjectile (read in DOOM Eternal 25216728, R-AR4 section 1): the class has no update and no finish
  -- of its own (its vtable's update slots [21..23] are the empty 0x140355140). Its Enter (FUN_1409f9720) ends by
  -- starting the code FSM "action_Animation" as the state's child (FUN_140a42840 with the key the static
  -- initialiser FUN_140ec0520 names "action_Animation"), so the graph's ChildFinished link out of the state is that
  -- animation action's end: the web's command to the throw node done. A command is done when the web has reached its
  -- destination and no clip of the node holds a wait handle (FUN_1408f2290 sets AWCMD_STATUS_DONE then; an
  -- ae_animReleaseWaitHandle row releases a held one, FUN_1408f25b0), and the second ported demon's grenade cycles carry no
  -- such row: the throw state ends when the web is on the throw node. The node is a looping idle cycle
  -- (grenade_cycle, WRAP_REPEAT) whose clip launches and re-aims on its own rows; the web leaves it at its
  -- end-relative edge when a later state asks for another node. Before R-AR4 the state waited for the web to leave
  -- the node, which a looping node never does: the brain held g_throw for minutes (R-LV7).
  S.idShared_ThrowProjectile = {
    enter = function(ctx)
      local th = ctx.m.mem.__throw
      release_motion(ctx)
      local t = th and th.target or target(ctx)
      if t then ctx.A.focus(ctx.e, t) end
      if th and th.anim then request_anim(ctx, th.anim, nil, true) end
    end,
    -- The web on the throw node (asked of the node itself: DEST_REACHED alone answered for the request before,
    -- one think after the new one, R-LV6) and the engine's command for it done.
    finished = function(ctx)
      local th, A = ctx.m.mem.__throw, ctx.A
      if not th or not th.anim then return A.animation_finished(ctx.e) end
      return A.current_animation(ctx.e) == th.anim and A.animation_finished(ctx.e)
    end,
    -- Exit (FUN_1409fa250) restores the ranged attack speed and leaves the throw's record on the AI (memory +0x10c0
    -- .. +0x10e0, +0x1060, +0x10a8 are not cleared), so the clip's launch and re-aim rows go on acting after the state:
    -- the record (mem.__throw) is replaced by the next CanThrowProjectile, never cleared here.
  }

  --- The aim a throw's trajectory is solved to now: the aim point the demon last selected (a SelectAimFocusPoint
  --- snippet or clip row), else the target's position.
  local function throw_aim(m, A, t) return m.mem.__aim_point or A.position(t) end

  --- A clip's ae_updateTrajectories row (Eternal's AnimEvent_UpdateTrajectories FUN_14070eea0: a new trajectory test
  --- of the stored throw, from the throw's projectile and node in AI memory, against the AI's current aim): the
  --- throw's arc is aimed where the demon aims now. 2016's own handler (VK 0x1403EF560) tests the native throw's
  --- node and anim index, which a ported brain's throw never sets, so the converter gives the row to the brain alone
  --- (doomforge.eternal.rules.animation.md6def BRAIN_ROWS).
  function M.update_throw(m, e)
    local A, th = m.adapter, m.mem.__throw
    if not th or not th.target or not A.alive(th.target) then return nil end
    th.to = throw_aim(m, A, th.target)
    return th.to
  end

  --- A launch row of a throw clip (the spec's cfg.launch_events: a component's own row, its tag in args[1]): the
  --- projectile of the throw leaves that tag on the arc solved now to where the throw's trajectory was last aimed (its
  --- clip's ae_updateTrajectories row), else to the demon's aim.
  function M.launch_throw(m, e, tag)
    local A, th = m.adapter, m.mem.__throw
    if not th or not A.launch then return nil end
    local ctx = { m = m, A = A, e = e }
    local t = th.target
    if not t or not A.alive(t) then return nil end
    local from = (tag and A.tag(e, tag)) or throw_origin(ctx)
    local to = th.to or throw_aim(m, A, t)
    local g = gravity()
    if not g then return nil end
    local vel = M.solve_throw(ctx, from, to)
    if not vel then
      vel = M.throw_velocity(from, to, M.min_throw_speed(from, to, g) * 1.0001, g)   -- the clip throws anyway
    end
    if not vel then return nil end
    -- what the throw asked for, for the inspector's brain section: where from, where to, the velocity, the gravity
    m:note("L", string.format("%s\t%.0f %.0f %.0f\t%.0f %.0f %.0f\t%.1f %.1f %.1f\t%.1f", tostring(tag),
      from.x, from.y, from.z, to.x, to.y, to.z, vel.x, vel.y, vel.z, g))
    local p = A.launch(e, th.projectile, tag, vel)
    if p and A.projectile_gravity then A.projectile_gravity(p, g) end      -- it falls as the arc was solved
    return p
  end

  -- ---- The projectile dodge: Shared_ShouldDeflectProjectile ----
  -- Read in DOOM Eternal (build 25216728): FUN_140a078c0 builds a box round the AI from the link's characterBounds
  -- (x, y, z: metres, whole sizes; centred on the AI, standing on its origin, turned with it) and asks the AI's
  -- projectile tracker (FUN_1409a9b10) for the incoming projectile: of the tracked projectiles alive, the line from
  -- each along its velocity less the AI's own must enter the box ahead of it (a ray against the box, both distances
  -- at least 0), the nearest wins and its time is its distance from the box's centre over that relative speed. With
  -- ignoreAnimation the condition passes on any such projectile; otherwise it asks the anim web for a dodge clip and
  -- passes only when the time is under its timeThreshold less the clip's offset (not carried: the clip query was not
  -- read, so the link answers no). The product's incoming_projectiles is that query over every projectile in the
  -- world but the demon's own (Eternal's tracker list is the projectiles aimed at it: not read how it is filled).
  -- characterBounds z: the decl gives x and y only and the class default was not read; the demon's height
  -- (cfg.character_height) stands in, else the larger of x and y.
  C.Shared_ShouldDeflectProjectile = function(ctx, p)
    local A, e = ctx.A, ctx.e
    if not A.incoming_projectiles or p.ignoreAnimation ~= true then return false end
    local b = p.characterBounds or {}
    local x, y = val(b.x, 0) * UPM, val(b.y, 0) * UPM
    local z = b.z and val(b.z, 0) * UPM or cfg.character_height or math.max(x, y)
    if x <= 0 or y <= 0 or z <= 0 then return false end
    local list = A.incoming_projectiles(e, { x = x, y = y, z = z })
    if list[1] then
      ctx.m.mem.__incoming = { projectile = list[1].projectile, seconds = list[1].seconds }
      return "TRANSCODE_YES"
    end
    return false
  end

  -- ======================================================================================
  -- The third ported demon's combat graph (plasmacombat): the classes beyond the first two demons'.
  -- Each names the function it was read from in DOOM Eternal's executable (25216728; R-SO1,
  -- .local/shared-ghidra/so1/).
  -- ======================================================================================

  -- Shared_ShouldCharge (FUN_140a077e0): no enemy or a blocked path answers none; the encounter role
  -- ROLE_CHARGE (7) answers SHOULD_MOVE (0x43), any other STOP (0x47). SnapMap assigns no roles
  -- (A.encounter_role), so a SnapMap demon is told STOP and its charge-from-role link never holds.
  C.Shared_ShouldCharge = function(ctx)
    local A, e = ctx.A, ctx.e
    if not target(ctx) then return false end
    if A.encounter_role(e) == "ROLE_CHARGE" then return "TRANSCODE_SHOULD_MOVE" end
    return "TRANSCODE_STOP"
  end

  -- Shared_ChargeMelee (FUN_140a007d0), in its order: the charge_melee timer has expired (ignoreChargeTimer skips
  -- it), no charge move failed within 2.5 s, not in turret mode (a SnapMap demon never is), an enemy on an
  -- unblocked path, aware (CONFIRMED) and seen, not injured (no 2016 counterpart: never), and within range (the
  -- decl's metres, converted, x the AI's scale 1); then yes (0xb0). The timer is set by idShared_ChargeMelee's exit.
  M.CHARGE_FAILED_WINDOW = 2.5
  C.Shared_ChargeMelee = function(ctx, p)
    local A, e, m = ctx.A, ctx.e, ctx.m
    local now = m.now()
    if not p.ignoreChargeTimer and (m.mem.__charge_ready_at or -math.huge) > now then return false end
    if now - (m.mem.__charge_failed_at or -math.huge) < M.CHARGE_FAILED_WINDOW then return false end
    local t = target(ctx)
    if not t then return false end
    if A.awareness(e) ~= "AIAWARE_CONFIRMED" or not A.can_see(e, t) then return false end
    local range = val(p.range, 0)
    return A.distance(e, t) <= range
  end

  -- idShared_ChargeMelee: enter (FUN_1409f69f0) focuses the enemy and moves toward it running (move reason 6),
  -- arriving within 0.1524 m (0.4191 m of a player, Eternal's two constants); exit (FUN_1409f9b90) sets the
  -- charge_melee timer to now + the state's cooldown (+0x130, 3.0 s by its constructor FUN_1420fa9a0). A move
  -- that ends short of the enemy is a failed charge (ChargeMelee's 2.5 s window).
  M.CHARGE_ARRIVAL = { player = 0.4191 * UPM, other = 0.1524 * UPM }
  M.CHARGE_COOLDOWN = 3.0
  S.idShared_ChargeMelee = {
    enter = function(ctx, p)
      local A, e = ctx.A, ctx.e
      local t = target(ctx)
      if not t then return end
      A.focus(e, t)
      local arrive = (A.is_player(t) and M.CHARGE_ARRIVAL.player) or M.CHARGE_ARRIVAL.other
      ctx.m.mem.__charge_arrive = arrive
      -- The entity branch at 0x1409f69f0 uses AIARRIVAL_CONTINUE. A point
      -- stop would ask the arrival clip to finish inside the target.
      A.move_to_entity(e, t, arrive, "WALKSTATE_RUNNING", "continue")
      ctx.m.mem.__motion = "move"
      ctx.m.mem.__move_dest = t
    end,
    finished = function(ctx)
      local t = target(ctx)
      if not t then return true end
      if ctx.A.distance(ctx.e, t) <= (ctx.m.mem.__charge_arrive or 0) then return true end
      if ctx.A.move_done(ctx.e) then ctx.m.mem.__charge_failed_at = ctx.m.now(); return true end
      return false
    end,
    exit = function(ctx, p)
      ctx.m.mem.__charge_ready_at = ctx.m.now() + val(p.intervalInSeconds, val(p.cooldown, M.CHARGE_COOLDOWN))
      ctx.m.mem.__charge_arrive = nil
    end,
  }

  -- Shared_TargetOffLimits (FUN_140a0cb80): YES (8) when the target is off-limits to the AI, else NO (9); the
  -- adapter reads 2016's own off-limits flag of the actor (A.off_limits).
  C.Shared_TargetOffLimits = function(ctx)
    local t = target(ctx)
    return (t and ctx.A.off_limits(ctx.e, t)) and "TRANSCODE_YES" or "TRANSCODE_NO"
  end

  -- idAICondition_Shared_TargetFilter_TargetType (FUN_1407da280): the enemy (the AI's target) kept by kind: a
  -- player while players (default true, inferred from the graph), a non-actor while nonActors, a demon whose
  -- monster type is among monsters; true when it is kept.
  C.idAICondition_Shared_TargetFilter_TargetType = function(ctx, p)
    local A, t = ctx.A, target(ctx)
    if not t then return false end
    if A.is_player(t) then return p.players ~= false end
    local mt = A.monster_type(t)
    if mt == nil then return p.nonActors == true end
    for w in tostring(p.monsters or ""):gmatch("%S+") do if w == mt then return true end end
    return false
  end

  -- COMBAT_ShouldSightEnemy (FUN_140a21a50, 0x30 on a first sight): the one link that asks it enters
  -- oc_sighted_primary, an idCombat_SightedEnemy state the graph disables (DEBUGFLAG_DISABLED_STATE), so Eternal
  -- never takes it; the port answers no and the state completes at once.
  C.COMBAT_ShouldSightEnemy = function() return false end
  S.idCombat_SightedEnemy = { finished = function() return true end }

  -- Code_SetupMove (FUN_1409fbcd0): copies the codeMove_* temporary memory and answers YES (8). It sits in the
  -- graph's test FSM (debugFlags 2, entered only through a disabled link): the port answers YES and copies nothing.
  C.Code_SetupMove = function() return "TRANSCODE_YES" end

  -- idOpenCombat_Rage (Enter FUN_140a27c20): clears the want-taunt or want-rage timer by the entering code, sets
  -- the soonest-taunt and soonest-rage timers to now + the rage interval and plays the rage override. The
  -- third ported demon's only link into it (OC_ShouldRage) is DEBUGFLAG_DISABLED_TRANSITION: it is never entered;
  -- the port's state completes at once.
  S.idOpenCombat_Rage = { finished = function() return true end }

  -- idAISnippet_Shared_SetOverrideTargetOrigin (FUN_140882340): when the FSM instance holds a target-origin vector
  -- (written by no class of the ported graphs), it becomes the override target origin; a named key is set in the
  -- AI's temporary memory for the snippet's seconds. ClearOverrideTargetOrigin (FUN_14087e540) sets the origin
  -- invalid. Nothing of the port reads the origin, so only the memory key is kept.
  N.idAISnippet_Shared_SetOverrideTargetOrigin = function(ctx, p)
    ctx.m.mem.__override_target_origin = nil
    if p.tagName then ctx.m.mem.__override_target_tag = p.tagName end
  end
  N.idAISnippet_Shared_ClearOverrideTargetOrigin = function(ctx)
    ctx.m.mem.__override_target_origin, ctx.m.mem.__override_target_tag = nil, nil
  end

  -- idAISnippet_Shared_SetAttackIntent (FUN_140881360): the AI's attack intent (memory +0xc70 / +0xc78) is the
  -- snippet's intent (unset: its constructor's value, not read, kept as nil); nothing of the port reads it.
  N.idAISnippet_Shared_SetAttackIntent = function(ctx, p)
    ctx.m.mem.__attack_intent = p.intent
  end

  -- ---- STUBS: what the report leaves partly read or open ----
  -- Each is registered by fsm.stub: a state completes at once, a transition or condition answers no,
  -- a snippet does nothing, and the first run warns once with the note below. The note says what is
  -- still unknown (R-M5-eternal-classes.md, "Not read / open").
  -- idAISnippet_Shared_FXConditions (Execute FUN_14087f270, read R-AR6): each of startConditions raises that condition
  -- on the AI's own fx (ai vtable +0x4c0), each of stopConditions ends it (+0x4d0); a delay above 0 (+0x50, the decl
  -- name not read) posts them later instead. The demon's fx decl holds the items of each condition (the big shot's
  -- beam_tell and beam_tell_sound on FX_WEAPON_START_FIRE). On a Snapmap+ without the entity fx-condition call the
  -- tell is not shown, said once.
  N.idAISnippet_Shared_FXConditions = function(ctx, p)
    local A, e = ctx.A, ctx.e
    if (p.serverDelay or 0) > 0 and after then
      local id = A.generation(e)
      after(p.serverDelay / 1000, function()
        if A.generation(e) == id then
          N.idAISnippet_Shared_FXConditions(ctx, {startConditions=p.startConditions, stopConditions=p.stopConditions})
        end
      end)
      return
    end
    local shown = true
    for _, c in ipairs(p.startConditions or {}) do shown = (A.fx_condition and A.fx_condition(e, c, true)) and shown end
    for _, c in ipairs(p.stopConditions or {}) do shown = (A.fx_condition and A.fx_condition(e, c, false)) and shown end
    if not shown then warn_once(ctx, "fx_condition", "FXConditions: this Snapmap+ cannot raise a condition of the demon's own fx; the tell is not shown") end
  end
  local STUBS = {
    states = {},
    transitions = {},
    snippets = {},
  }
  local stub_list = {}
  for role, set in pairs({ state = STUBS.states, transition = STUBS.transitions, snippet = STUBS.snippets }) do
    for class, note in pairs(set) do
      local f = fsm.stub(role, class, note)
      if role == "state" then S[class] = f elseif role == "snippet" then N[class] = f else C[class] = f end
      stub_list[#stub_list + 1] = role .. " " .. class
    end
  end
  table.sort(stub_list)
  -- ---- per-frame and event entry points ----
  local api = { conditions = C, actions = { states = S, snippets = N }, cfg = cfg, stubs = stub_list,
                firing_intent_counts = firing_intent_counts, criteria_ok = criteria_ok }
  if cfg.combat_library then cfg.combat_library.install(api, target) end
  if cfg.throw_runtime then
    cfg.throw_runtime.install(api, M, target, horizontal_dot, min_throw_dot, request_anim, choose_hangout)
  end

  --- Send the FSM an event by its code (Shared_FSMEventTransCode links take it).
  function api.fsm_event(m, code) m:remember("fsm_event", { code = code }) end

  --- Which FSM event code a pain reaction raises [not established: the light falter's is the only one
  -- the second ported demon's graph names for a pain].
  M.PAIN_EVENT = { PAIN_FALTER_LIGHT = "TRANSCODE_AC_IN_PAIN_LIGHT" }
  function api.pain_event(m, reaction)
    local code = M.PAIN_EVENT[reaction]
    if code then api.fsm_event(m, code) end
  end

  --- The ranged attack speed the aim lead uses: the override while one is set (above 0), else the
  -- current value (190.48 unless a throw rewrote it).
  function api.ranged_attack_speed(m)
    local o = m.mem.__ranged_attack_speed_override
    if o and o > 0 then return o end
    return m.mem.__ranged_attack_speed or M.RANGED_ATTACK_SPEED_DEFAULT
  end

  --- A link was taken whose condition left something in its pipe: the state it enters takes it. Eternal's state
  -- enter (0x1409f5960) picks one of the piped valid splines at random and stores it in the AI's memory under the
  -- same key, where ae_waveBlastTelegraph reads it.
  function api.on_pipe(ctx, pipe, link)
    if pipe.nav_return then ctx.m.mem.__nav_return = pipe.nav_return end
    if pipe.attack then
      ctx.m.mem.__pending_target = pipe.attack_target
      if commit_target(ctx) == pipe.attack_target then ctx.m.mem.__pending_attack = pipe.attack end
    end
    local valid = pipe.spline_data_index
    if type(valid) == "table" and #valid > 0 then
      ctx.m.mem.spline_data_index = valid[#valid > 1 and ctx.m.random(#valid) or 1]
    end
  end

  --- Each frame (the AI's think): beams, rocket helices, the seeker wave.
  -- The intent this demon's position queries carry (Eternal: the AI's intent type and its intent radius): a
  -- demon holding its weapon is taken as ranged, with its positioning parms' desiredFiringSolutionRadius; one
  -- holding none has no intent. [inferred: which actions set Eternal's intent type was not read]
  function api.intent(m, e)
    if not e.held then return nil end
    local ok, held = pcall(e.held, e)
    if not ok or not held then return nil end
    return "ranged", (cfg.positioning or {}).desiredFiringSolutionRadius
  end

  function api.tick(m, e, dt)
    if api.combat_tick then api.combat_tick(m, e, dt) end
    if m.mem.__motion == "move" and m.mem.__move_previous then
      local prev, cur = m.mem.__move_previous, m.adapter.position(e)
      if cur then
        m.mem.__move_distance = m.mem.__move_distance +
          math.sqrt((prev.x-cur.x)^2 + (prev.y-cur.y)^2 + (prev.z-cur.z)^2)
        m.mem.__move_previous = cur
      end
    end
    if api.throw_tick then api.throw_tick(m,e,dt) end
    if cfg.locomotion then cfg.locomotion:tick(e, dt) end    -- perch approach, mount, hold, dismount
    sample_enemy(m, m.adapter, e)                            -- the AI component's enemy position ring
    if m.adapter.observe then                                -- the predictor's ring of the enemy's positions
      local en = m.adapter.enemy(e)
      if en then m.adapter.observe(en) end
    end
    local pend = m.mem.__move_pending                        -- a walk waiting for the dismount to end
    if pend and (not cfg.locomotion or cfg.locomotion:grounded(e)) then
      m.mem.__move_pending = nil
      m.adapter.move_to(e, pend.goal, pend.flags, pend.radius)
    end
    -- a walk to a hangout node that ended short of it: the spot is given up so no reservation lingers
    local sp = m.mem.__hangout_spot
    if sp and sp.walking and cfg.locomotion and cfg.locomotion:grounded(e) and m.adapter.move_done(e)
       and not cfg.locomotion:at_node(e, cfg.hangout_arrive_radius) then
      cfg.locomotion:release(e)
      m.mem.__hangout_spot, m.mem.__hangout_find = nil, nil
    end
    local r = rt(m)
    local A, now = m.adapter, m.now()
    for _, b in pairs(r.beams) do attacks.beam_tick(b, A, e, now) end
    api.aftermath(m, e, dt)
  end

  --- What the demon's attacks left in the world: the rockets on their helices, the wave in flight, the emitters of
  -- the waves that ended. Ticked with the brain (api.tick) and after it stopped (the demon died with a wave on its
  -- way: the wave runs to its end and its emitters go when their time is up; nothing is left burning on the floor).
  -- True while anything is left.
  function api.aftermath(m, e, dt)
    local r = rt(m)
    local A, now = m.adapter, m.now()
    local live = {}
    for _, h in ipairs(r.helices) do if attacks.helix_tick(h, A, dt) then live[#live + 1] = h end end
    r.helices = live
    -- every wave in flight (a cast while the wave before is still on its way starts another: Eternal's manager
    -- keeps a list); r.seeker is the latest
    local flying = {}
    for _, w in ipairs(r.waves or {}) do
      local res = attacks.seeker_tick(w, A, e, dt, now)
      if res then
        r.seeker_result = res
        r.spent[#r.spent + 1] = w                  -- its emitters stay until their time is up
        if r.seeker == w then r.seeker = nil end
      else
        flying[#flying + 1] = w
      end
    end
    r.waves = flying
    if r.marks and #r.marks > 0 then               -- rain markers whose time is up
      local keep = {}
      for _, row in ipairs(r.marks) do
        if now >= row[2] then A.stop_effect(row[1]) else keep[#keep + 1] = row end
      end
      r.marks = keep
    end
    if #r.spent > 0 and attacks.seeker_cleanup then
      local keep = {}
      for _, w in ipairs(r.spent) do if attacks.seeker_cleanup(w, A, now) then keep[#keep + 1] = w end end
      r.spent = keep
    end
    return #r.waves > 0 or #r.spent > 0 or #r.helices > 0 or (r.marks ~= nil and #r.marks > 0)
  end

  -- Abort live fronts without detonating or deleting already detached bursts.
  function api.abort_waves(m)
    local r, A = rt(m), m.adapter
    for _, w in ipairs(r.waves or {}) do
      if w.lead_fx then A.stop_effect(w.lead_fx) end
      for _, h in ipairs(w.bodies) do A.stop_effect(h) end
      if w.trash and #w.trash > 0 then r.spent[#r.spent+1] = w end
      w.done, w.reason = "aborted", "interrupted"
    end
    r.waves, r.seeker = {}, nil
  end
  N.idAISnippet_Shared_AbortWaveblast = function(ctx) api.abort_waves(ctx.m) end

  --- The entity is gone: every effect entity its waves still hold is removed now (no think follows).
  function api.release(m, e)
    local r = rt(m)
    local A = m.adapter
    local waves = {}
    for _, w in ipairs(r.waves or {}) do waves[#waves + 1] = w end
    for _, w in ipairs(r.spent) do waves[#waves + 1] = w end
    for _, w in ipairs(waves) do
      if w.lead_fx then A.stop_effect(w.lead_fx); w.lead_fx = nil end
      for _, h in ipairs(w.bodies or {}) do if h then A.stop_effect(h) end end
      for _, row in ipairs(w.trash or {}) do A.stop_effect(row[1]) end
      w.bodies, w.trash = {}, {}
    end
    for _, row in ipairs(r.marks or {}) do A.stop_effect(row[1]) end
    r.seeker, r.waves, r.spent, r.helices, r.marks = nil, {}, {}, {}, {}
  end

  local function A_fx_ok(m) return m.adapter and m.adapter.play_effect ~= nil end

  --- A rocket the AI's weapon launched: attach the helix whose projectileEntityDefs lists its
  -- entityDef (rain rockets follow their rain point's spline).
  function api.rocket(m, e, rocket, def, origin, dir)
    local r = rt(m)
    local helix = attacks.helix_pick(((cfg.targeting or {}).edit or {}).rocketHelixes, def, m.random)
    if not helix then return nil end
    local spline
    if helix.allowSplineTargeting then
      local rs = m.mem.__rain
      if rs and rs.points and #rs.points > 0 then
        r.rain_next = (r.rain_next or 0) + 1
        local pt = rs.points[((r.rain_next - 1) % #rs.points) + 1]
        local def_rain = rain_def("rain")
        -- the point's marker, at the rocket's launch (Eternal's helix launch 0x140964550 spawns the targeting
        -- definition's fxEnt at the point it picks for the rocket), stopped RAIN_MARK_SECONDS later
        if def_rain and def_rain.fxEnt and A_fx_ok(m) then
          local A = m.adapter
          local g = A.ground_below and A.ground_below(pt) or pt
          local h = A.play_effect(def_rain.fxEnt, g)
          if h then
            r.marks = r.marks or {}
            r.marks[#r.marks + 1] = { h, m.now() + M.RAIN_MARK_SECONDS }
          end
        end
        local sp = def_rain and def_rain.splines and def_rain.splines[2] or {}
        spline = attacks.rain_spline(origin, pt, cfg.tables[sp.controlPointTable] or { { t = 0, v = 0 }, { t = 1, v = 0 } },
                                     (sp.maxHeight or 9) * UPM)
      end
    end
    local rec = attacks.helix_attach(helix, rocket, origin, dir, m.random, spline)
    r.helices[#r.helices + 1] = rec      -- every rocket is steered for its whole flight (no cap)
    return rec
  end

  --- md6 frame events the brain consumes (delivered by the adapter's animation callback).
  function api.frame_event(m, e, name, args)
    args = args or {}
    if api.combat_frame and api.combat_frame(m, e, name, args) then return end
    if name == "ae_setContextFlags" or name == "ae_clearContextFlags" then
      N.idAISnippet_Shared_ModifyContextFlags({m=m}, {
        contextFlags=args[1], modificationType=name == "ae_setContextFlags" and "ADD" or "REMOVE",
      })
    elseif name == "ae_fSM_SetInterruptWindow" then
      m:anim_set_window(args[1], args[2])
    elseif name == "ae_playAdditiveAnim" and args[1] then
      m.mem.__additives = m.mem.__additives or {}
      m.mem.__additives[args[1]] = m.now()
    elseif name == "ae_stopAdditiveAnim" then
      stop_additive(m, args[1])
    elseif name == "ae_makeAttackCheck" then
      m.mem.__attack_check = m.now()          -- AttackCheckPending (see Shared_ShouldAttack)
    elseif name == "ae_clearAttackCheck" then
      m.mem.__attack_check = nil
    elseif name == "ae_setBlackboardStringValue" then
      m.mem[args[1]] = args[2]
    elseif name == "ae_removeBlackboardEntry" then
      m.mem[args[1]] = nil
    elseif name == "ae_endSplineTargetingSequence" then
      m.mem.__rain = nil
    elseif cfg.launch_events and cfg.launch_events[name] then
      -- a throw clip's launch row (a component's own event, named by the demon's spec): the throw leaves its tag
      M.launch_throw(m, e, args[1])
    elseif name == "ae_updateTrajectories" then
      M.update_throw(m, e)
    elseif name == "ae_selectAimFocusPoint" then
      -- the clip re-aims (the engine's own row aims the body; this one is the brain's aim point)
      select_aim_point({ m = m, A = m.adapter, e = e }, tonumber(args[1]) or 0)
    elseif name == "ae_setAimFocusToEnemy" then
      m.mem.__aim_point = nil                 -- the aim is the enemy again, no longer a selected point
    elseif name == "ae_setHangoutIndex" then
      -- the wall idle's facing index the clip has reached (Eternal writes it to ai memory +0xe38: HANG_RepathWebToIdle)
      local i = tonumber(args[1])
      if i then
        m.mem.hangoutIndex = i
        if cfg.locomotion and cfg.locomotion.set_facing_index then cfg.locomotion:set_facing_index(e, i) end
      end
    elseif name == "ae_setLaserState" then
      -- (desireOn, tag): the clip's laser rows; the visual is the engine's own row
      local on = args[1] == true or args[1] == 1 or args[1] == "1"
      if args[2] then light(m, args[2], on) end
    elseif name == "ae_waveBlastTelegraph" then
      local A = m.adapter
      local t = M.target({ m = m, A = A, e = e })
      if not t then return end
      if api.wave_ready and not api.wave_ready(m, e, t, args) then return end
      local wave
      for _, w in ipairs(((cfg.waveblast or {}).edit or {}).waveAttacks_new or {}) do
        if w.name == (args[1] or "seeker") then wave = w end
      end
      local P = attacks.seeker_params(wave)
      if api.wave_params then api.wave_params(P, wave) end
      local start = A.tag(e, args[3] or cfg.seeker_tag)
      -- The path the filter stored is temp memory: it is kept preservePathSeconds (5 s on the first ported demon's links into the
      -- seeker states) [inferred from the key's name and Eternal's "temp memory"]. A cast that reaches the plant by a
      -- link without that filter (the combo's own way into the seeker) found the path of the cast before: measured,
      -- two casts 8 s apart ran to the same goal 150 units from the target. An older path is gone: the wave then
      -- runs straight from the tag toward the target, Eternal's third case.
      local nav = M.fresh_path(m.mem.path_data_index, m.now())
      local sp = m.mem.spline_data_index
      local path, kind = attacks.seeker_path(start, nav and nav.points, sp and sp.points, A.position(t))
      local r = rt(m)
      r.seeker = attacks.seeker_launch(P, path, t, m.now(), kind)
      r.waves = r.waves or {}
      r.waves[#r.waves + 1] = r.seeker
      if attacks.seeker_log then
        local tp, goal, q = A.position(t), path[#path], m.mem.path_data_index
        attacks.seeker_log(("cast t=%.3f source=%s points=%d length=%.0f start=%.0f,%.0f,%.0f goal=%.0f,%.0f,%.0f " ..
          "target=%.0f,%.0f,%.0f speed=%.0f nav_age=%s spline=%s"):format(m.now(), tostring(kind), #path,
          rt(m).seeker.total, start.x, start.y, start.z, goal.x, goal.y, goal.z, tp.x, tp.y, tp.z, P.speed,
          type(q) == "table" and q.t and ("%.2f"):format(m.now() - q.t) or "none", sp and tostring(sp.name) or "none"))
      end
    end
  end

  -- Exit snippets are not guaranteed to see the last frame of a cut clip.
  -- Cancel body-owned effects but leave launched attacks in the world.
  function api.interrupt(m, e)
    if api.combat_interrupt then api.combat_interrupt(m, e) end
    if api.guard_interrupt then api.guard_interrupt(m) end
    local r = rt(m)
    local A = m.adapter
    for tag in pairs(r.lasers) do
      A.laser(e, tag, false)
      A.laser_state(e, tag, false)
      r.lit[tag] = false
    end
    for _, b in pairs(r.beams) do
      attacks.beam_set(b, A, e, false)
      attacks.beam_light(b, A, false)
    end
    m.mem.__motion, m.mem.__move_pending = nil, nil
  end

  function api.shutdown(m, e, reason)
    api.interrupt(m, e)
    if api.combat_stop then api.combat_stop(m, e, reason) end
    if cfg.locomotion then cfg.locomotion:forget(e) end      -- the demon is gone: no dismount, its spot freed
  end

  --- The engine chose a pain reaction: the pain graph's anim under the current painString.
  function api.pain_anim(m, paingraph, reaction, damage_dir)
    return M.select_pain_anim(paingraph, reaction, m.mem.painString, damage_dir)
  end

  return api
end

return M
