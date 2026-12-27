-- sim_engine.lua: the simulated world of sim_adapter.lua behind the PRODUCT's engine seams, for
-- the offline proof under the product's own script runtime (work/TB1/proof). The C proof
-- harness installs the product's fake-engine tables (sh_script_engine, sh_script_ai_engine,
-- sh_script_combat_engine) whose functions call ENGINE.<op>(...) here; the product's own API
-- code (script_api_entity.c, _world.c, _ai.c, _combat.c) sits between the brain and this file.
--
-- What it answers is the engine's side only: positions, facing, the catalogue events the AI
-- calls post (ssaction_*, setFocus, pullTriggerRight, equipInventoryItemByIndex, setLaserState,
-- ...), the animWeb node now playing, perception, the move FSM's status word, the trigger word,
-- path queries, traces, spawned effect entities, the damage event and radius damage. Each is
-- turned into the Sim's own bookkeeping (sim:adapter() functions), so the cases read the same
-- logs as with the simulated adapter. Also the requested calls (work/TB1/api-requests.md),
-- answered as the product would once it has them: ENGINE.request(name, id, ...).
--
-- The animation layer: frame rows of the Eternal clips (TY4) become the ae_notify text of the
-- TY5 scheme (notify_text), which the brain's frame routing reads.

local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre (doomforge/units.py)
local E = { ents = {}, by_rec = setmetatable({}, { __mode = "k" }), world_ms = 0 }

-- kinds as the product numbers them (script_api_common.h)
E.KIND_OTHER, E.KIND_AI, E.KIND_PLAYER = 1, 2, 3

local function S(id) local x = E.ents[id]; return x and x.sim, x and x.rec end

--- Register a sim record as an engine entity; returns its spawn id.
function E.register(sim, rec, kind, def, own)
  local id = E.by_rec[rec]
  if id then return id end
  id = __eng_new(kind, def, own and 1 or 0)
  E.ents[id] = { sim = sim, rec = rec, kind = kind, def = def }
  E.by_rec[rec] = id
  return id
end

function E.id_of(rec) return E.by_rec[rec] end

--- Every record the sim holds now has an engine entity (others added by a case later).
function E.sync()
  for id, x in pairs(E.ents) do
    local s = x.sim
    if s and s.others and not s.__synced_others then s.__synced_others = {} end
    if s and s.others then
      for _, o in ipairs(s.others) do
        if not E.by_rec[o] then E.register(s, o, E.KIND_AI, "ai/demon/imp", false) end
      end
    end
  end
  for id, x in pairs(E.ents) do
    local live = x.rec.alive ~= false
    if x.live ~= live then x.live = live; __eng_live(id, live and 1 or 0) end
  end
end

local function A(sim) sim.__A = sim.__A or sim:adapter(); return sim.__A end

-- ------------------------------------------------------------------ common engine ----------
function E.origin(id)
  local s, r = S(id)
  if not r or not r.pos then return nil end
  if r.alive == false and r.speed then return nil end      -- a projectile that is gone
  return r.pos.x, r.pos.y, r.pos.z
end

function E.yaw(id)
  local _, r = S(id)
  return r and r.yaw or 0
end

function E.place(id, x, y, z, yaw)
  local _, r = S(id)
  if not r then return end
  if x then r.pos = { x = x, y = y, z = z } end
  if yaw then r.yaw = yaw end
end

function E.health(id)
  local s, r = S(id)
  if not r then return nil end
  if r.health then return r.health, 10000 end
  return (r.alive ~= false) and 100 or 0, 100
end

function E.time_ms() return math.floor(E.world_ms + (E.current and E.current.t or 0) * 1000) end

-- The animWeb node now playing, "<subweb>/<state>": the via node, then the destination for one
-- first look once reached, then the web moves on (a destination's clip ended).
function E.anim_node(id)
  local s, r = S(id)
  if not s or r ~= s.me or not s.anim then return nil end
  local a = s.anim
  local web = s.web_prefix
  local node
  if s.t < a.reach then         -- the via clip, or the web's transition into the destination
    node = a.via or (s.transitions or {})[a.dest or ""] or ((a.dest or "") .. "_into")
  elseif a.dest and not a.dest_shown then a.dest_shown = true; node = a.dest     -- seen once when reached
  else node = s.rest_node or (web .. "rocket_combat/idle") end
  if not node then return nil end
  if node:sub(1, #web) == web then node = node:sub(#web + 1) end
  return node
end

function E.spawn(def, x, y, z, yaw)
  local s = E.current
  local rec = { name = def, pos = { x = x, y = y, z = z }, yaw = yaw, alive = true, fx = true }
  local id = E.register(s, rec, E.KIND_OTHER, def, true)
  if s then
    s.fx_log[#s.fx_log + 1] = rec
    s.spawned = s.spawned or {}
    s.spawned[#s.spawned + 1] = rec
  end
  return id
end

-- A trace through the sim's world: rain spline candidates against the ceiling the case set
-- (rain_valid), the case's world geometry (world_hit), nothing else. Returns nil (clear) or
-- fraction, end x, y, z, normal x, y, z, hit spawn id (0 = the world).
function E.trace(fx, fy, fz, tx, ty, tz, ignore)
  local s = (ignore and E.ents[ignore] and E.ents[ignore].sim) or E.current
  if not s then return nil end
  local from, to = { x = fx, y = fy, z = fz }, { x = tx, y = ty, z = tz }
  local ceil = s.ceiling_fn and s.ceiling_fn()
  if ceil and math.max(fz, tz) > ceil then
    s.trace_count = (s.trace_count or 0) + 1
    return 0, fx, fy, fz, 0, 0, -1, 0
  end
  if s.world_hit then
    local p = s.world_hit(from, to, {})
    if p then
      local d = math.sqrt((tx - fx) ^ 2 + (ty - fy) ^ 2 + (tz - fz) ^ 2)
      local h = math.sqrt((p.x - fx) ^ 2 + (p.y - fy) ^ 2 + (p.z - fz) ^ 2)
      return d > 0 and math.min(h / d, 0.999999) or 0, p.x, p.y, p.z, -1, 0, 0, 0
    end
  end
  return nil
end

local function vec(t) return t and { x = t.x, y = t.y, z = t.z } or nil end

-- entity events (script_api_entity.c and _combat.c). Arguments arrive converted: decl names,
-- entity ids, vectors as tables. Returns a type character and the value(s).
function E.event(id, name, ...)
  local s, r = S(id)
  local a = { ... }
  if not r then return nil end
  if name == "getLinearVelocity" then
    local v = r.vel or { x = 0, y = 0, z = 0 }
    return "v", v.x, v.y, v.z
  elseif name == "setLinearVelocity" then
    r.vel = vec(a[1])
  elseif name == "remove" then
    r.alive = false
    __eng_live(id, 0)
  elseif name == "damage" then
    local victim = r
    if s then s.damage_log[#s.damage_log + 1] = { t = s.t, victim = victim, decl = E.relname(a[1]), pos = vec(victim.pos) } end
  elseif name == "getJointHandle" then
    if s then s.__last_joint = a[1] end
    return "i", 1
  elseif name == "getJointPos" then
    local me = s and s.me
    local tag = s and s.__last_joint
    local p = (s and tag and s.tags[tag]) or { x = me.pos.x, y = me.pos.y, z = me.pos.z + 200 }
    return "v", p.x, p.y, p.z
  elseif name == "getJointAngle" then
    return "v", 0, s and s.me.yaw or 0, 0
  elseif name == "getViewAngles" then
    return "v", 0, r.yaw or 0, 0
  elseif name == "getViewPos" then
    return "v", r.pos.x, r.pos.y, r.pos.z
  end
  return nil
end

-- The mod-relative spelling of a decl name the product resolved to mods/<salt>/...
function E.relname(n)
  if type(n) ~= "string" then return n end
  return (n:gsub("^mods/[^/]+/", ""))
end

-- ------------------------------------------------------------------ AI engine --------------
local AWARE_LEVEL = { AIAWARE_UNAWARE = 0, AIAWARE_LOST = 1, AIAWARE_SUSPECTED = 2, AIAWARE_CONFIRMED = 3 }

function E.ai_enemy(id)
  local s = S(id)
  local t = s and A(s).enemy()
  return t and E.by_rec[t] or nil
end

function E.ai_awareness(id)
  local s = S(id)
  return AWARE_LEVEL[A(s).awareness()] or 0
end

function E.ai_move_status(id)
  local s = S(id)
  if (s.goal and s.t < s.goal.at) or s.turn then return 1 end   -- a turn on the spot is a move
  return 0
end

function E.ai_trigger(id)
  local s = S(id)
  return s.pulled_until and 1 or 0
end

-- The engine's fire control and aim focus as the product's seams read them (sh_script_ai_engine
-- fire_modes, focus_state, muzzle_test, clear_move, idle_turn_entry); the harness forwards them here.
-- The sim answers from its model of the engine (sim_adapter.lua header).
function E.ai_fire_modes(id)
  local s = S(id)
  return s.fire_mode or "AIFIREMODE_HOLDFIRE", "AIFIREMODE_HOLDFIRE"
end

function E.ai_focus_state(id)
  local s = S(id)
  local p = s:focus_point()
  return { focus_valid = s:focus_valid(), point = p, tracking = s.tracking, body_rotation = true, require_muzzle = true }
end

function E.ai_muzzle_test(id) return S(id):muzzle_on_target() and 1 or 0 end
function E.ai_clear_move(id) local s = S(id); s.goal, s.turn = nil, nil; return 1 end
function E.ai_idle_turn_entry(id) return S(id).turn_entry and 1 or 0 end

function E.ai_path(id, gx, gy, gz)
  local s = S(id)
  if not s.path_ok then return 2, 0 end
  return 0, math.sqrt((gx - s.me.pos.x) ^ 2 + (gy - s.me.pos.y) ^ 2)
end

function E.frame()
  local s = E.current
  return s and math.floor(s.t * 60 + 0.5) or 0
end

-- the catalogue events the AI calls run (script_api_ai.h SH_AI_EV_*), by name
function E.ai_event(id, name, ...)
  local s, r = S(id)
  local a = { ... }
  local sa = A(s)
  local web = s.web_prefix
  if name == "ssaction_MoveToPoint" then
    if a[4] == 1 then                 -- face(pos): a turn on the spot toward a[5]
      local d = a[5]
      sa.face(s.me, { pos = { x = s.me.pos.x + d.x, y = s.me.pos.y + d.y, z = s.me.pos.z } })
    else
      sa.move_to(s.me, a[1])
    end
  elseif name == "ssaction_Idle" then sa.stop(s.me)         -- the engine's idle (ai:hold, ai:stop)
  elseif name == "setFocus" then
    local _, t = S(a[1])
    if t then sa.focus(s.me, t) end                          -- the aim focus (ai:focus, ai:aim_at, ai:face(entity))
  elseif name == "clearAimFocus" then sa.focus(s.me, nil)
  elseif name == "setFireMode" then
    local modes = { [0] = "AIFIREMODE_HOLDFIRE", "AIFIREMODE_WEAPON_EXPLICIT_RELEASE", "AIFIREMODE_WEAPON",
                    "AIFIREMODE_FIREWHENREADY", "AIFIREMODE_SPRAYWHENREADY" }
    sa.fire_mode(s.me, modes[a[1]] or a[1])
  elseif name == "enableHeadTracking" then s.tracking = (a[1] == 1 or a[1] == true)
  elseif name == "setEnemy" then local _, t = S(a[1]); sa.set_enemy(s.me, t)
  elseif name == "isEntityVisible" then return sa.can_see() and 1 or 0
  elseif name == "hasAwarenessOfEnemy" then return s.has_enemy and 1 or 0
  elseif name == "pullTriggerRight" or name == "pullTriggerLeft" then sa.trigger(s.me, true)   -- the weaponSlot hand (SCF2)
  elseif name == "releaseTriggerRight" or name == "releaseTriggerLeft" then sa.trigger(s.me, false)
  elseif name == "equipInventoryItemByIndex" then sa.equip(s.me, a[1])
  elseif name == "setLaserState" then sa.laser(s.me, a[2], a[1] == 1)
  elseif name == "ae_setLaserState" then sa.laser_state(s.me, a[3], a[2] == 1)
  elseif name == "ae_setOverrideFocusTagName" then sa.focus_tag(s.me, a[3])
  elseif name == "ssaction_ChangeAnimState" then sa.animation_state(s.me, web .. a[2], nil)
  elseif name == "ssaction_ChangeAnimStateVia" then sa.animation_state(s.me, web .. a[2], web .. a[3])
  elseif name == "ssaction_ForceAnimState" then sa.force_animation(s.me, nil, web .. a[2])   -- the forced node plays as a clip
  end
  return 0
end

-- ------------------------------------------------------------------ combat engine ----------
function E.radius_damage(x, y, z, decl, inflictor, attacker)
  local s = E.current
  if s then s.explosions[#s.explosions + 1] = { t = s.t, pos = { x = x, y = y, z = z }, damage = E.relname(decl) } end
end

function E.explode(id) local _, r = S(id); if r then r.alive = false; __eng_live(id, 0) end end

-- 2016's painType_t (build 13954591; the product's script_combat_sigs.c table)
local PAIN_2016 = { PAIN_TWITCH = 1, PAIN_TWITCH_HEAVY = 2, PAIN_FALTER_LIGHT = 3, PAIN_INTERRUPT = 4, PAIN_STUN_LOOP = 5,
                    PAIN_FALTER = 6, PAIN_PUSHBACK = 7, PAIN_STUN = 8, PAIN_STAGGER = 9, PAIN_STAGGER_VULNERABLE = 10,
                    PAIN_KNOCKDOWN = 11 }
-- the reaction the engine plays now (idAI2 +0x5060): the pain chassis's while it holds the body, else none
function E.pain_reaction(id)
  local s = S(id)
  if s and s:busy() then return PAIN_2016[s.busy_kind] or 6 end
  return 0
end

-- ------------------------------------------------------------------ requested calls --------
-- Answered as the product would once it has them (work/TB1/api-requests.md).
function E.request(name, id, ...)
  local s, r = S(id)
  local a = { ... }
  local sa = s and A(s)
  if name == "weapon_ready" then return sa.weapon_ready()
  elseif name == "recoil" then sa.recoil(s.me, a[1])
  elseif name == "path_points" then
    if not s.path_ok then return nil end
    local _, pts = sa.path_length(s.me, { pos = a[1] })
    return pts
  elseif name == "aim_point" then sa.aim_point(s.me, a[1])
  elseif name == "pain_string" then s.pain_string = a[1]
  elseif name == "block_pain" then s.blocked = s.blocked or {}; s.blocked[a[1]] = s.t + (a[2] or 0)
  elseif name == "monster_type" then return r and r.monster_type or "AI_MONSTER_IMP"
  elseif name == "animation_fits" then return sa.animation_fits(s.me, s.web_prefix .. a[1])
  elseif name == "spline_clear" then return sa.spline_clear() and true or false
  elseif name == "firing_position" then
    local p = a[1] or {}
    local kind = p.kind == "any" and "new" or p.kind
    return sa.find_position(s.me, nil, kind)
  elseif name == "force_animation_via" then sa.force_animation(s.me, s.web_prefix .. a[1], s.web_prefix .. a[2])
  elseif name == "ground_below" then
    local q = a[1]
    return { x = q.x, y = q.y, z = 0 }
  end
  return nil
end

-- ------------------------------------------------------------------ animation layer --------
--- The TY5 ae_notify text of an Eternal frame row (nil for a row 2016 plays itself).
function E.notify_text(name, args)
  local function s(x) if x == nil then return "" end; return tostring(x) end
  if name == "ae_fSM_SetInterruptWindow" then return "fsm_interrupt_window:" .. s(args[1]) .. ":" .. s(args[2])
  elseif name == "ae_setBlackboardStringValue" then return "blackboard:" .. s(args[1]) .. "=" .. s(args[2])
  elseif name == "ae_removeBlackboardEntry" then return "blackboard_remove:" .. s(args[1])
  elseif name == "ae_endSplineTargetingSequence" then return "end_spline:" .. s(args[1])
  elseif name == "ae_setLaserState" then   -- the row requested of the animation layer (TB2)
    local on = args[1] == true or args[1] == 1
    return "laser_state:" .. s(args[2]) .. ":" .. (on and "1" or "0")
  elseif name == "ae_waveBlastTelegraph" then
    return "eternal:waveBlastTelegraph:" .. s(args[1]) .. ":" .. s(args[2]) .. ":" .. s(args[3])
  end
  return nil
end

--- The runtime's split of a notify text (script_runtime.c push_frame_args): the command (lower
-- case) and the pieces after it, numbers where they read as numbers.
function E.split_notify(text)
  local pieces, start = {}, 1
  while true do
    local i = text:find(":", start, true)
    if not i then pieces[#pieces + 1] = text:sub(start); break end
    pieces[#pieces + 1] = text:sub(start, i - 1)
    start = i + 1
  end
  local command = pieces[1]:lower()
  local args = {}
  for i = 2, #pieces do local p = pieces[i]; args[#args + 1] = (p ~= "" and tonumber(p)) or p end
  return command, args
end

E.UPM = UPM
return E
