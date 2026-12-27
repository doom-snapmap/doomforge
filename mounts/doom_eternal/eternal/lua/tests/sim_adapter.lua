-- sim_adapter.lua: a simulated world behind the adapter table A, for offline tests of the FSM
-- evaluator, the Eternal class functions and the attack mechanics. Nothing here is engine
-- behaviour; it is a scripted stand-in: the test sets distances, angles, visibility, health and
-- which queries succeed, and the sim answers A's calls, plays "animations" for fixed durations
-- (paused while the engine's pain clip plays), completes moves, and delivers the md6 frame events
-- the brain listens to (interrupt windows, painString, the seeker telegraph, the end of rain
-- targeting).
--
-- The engine's fire control and body turn are modelled here as the engine does them (R-M5-fire-aim-
-- turn), and the brain only orders them through A:
--   fire     a firing fire mode (FIREWHENREADY, SPRAYWHENREADY) pulls the trigger by itself when the
--            weapon is ready (the repull wait since the last burst is over), the enemy is in sight and
--            the gate passes: a valid aim focus (A.focus, A.aim_point) and the muzzle test (the focus
--            within the aim tracker's yaw reach). The trigger is held for the burst of the weapon
--            decl's timings (sim.burst) and released, then the repull wait (sim.repull) runs; while
--            it is held a shot launches every sim.interval when the muzzle test passes (sim.shots).
--            An explicit pull (A.trigger) is the engine's pullTrigger event: no gate, the same burst.
--            Nothing fires without a focus.
--   hold     A.stop and A.face end the move (sim.goal) and stand the demon (sim.holding); a held
--            demon whose focus is beyond the aim tracker's yaw limit (sim.yaw_limit, 70 degrees) is
--            turned toward it by the engine in sim.face_time seconds, with no move pending (sim.turn
--            is a script-ordered move and stays nil). sim.turn_entry = false: the decl has no
--            turnParms entry and the engine never turns the body.

local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre (doomforge/units.py)
local Sim = {}
Sim.__index = Sim

function Sim.new(o)
  o = o or {}
  local s = setmetatable({
    t = o.t0 or 100,            -- game time: the map has been running (unset timers count from 0)
    seed = o.seed or 1,
    me = { name = "tyrant", pos = { x = 0, y = 0, z = 0 }, yaw = 0, alive = true, health = 10000 },
    enemy_ent = { name = "player", pos = { x = 0, y = 0, z = 0 }, yaw = 180, alive = true, vel = { x = 0, y = 0, z = 0 } },
    has_enemy = false, visible = true, aware = "AIAWARE_CONFIRMED",
    -- query answers (tests change these)
    rain_valid = 2,             -- clear rain spline candidates (of 2: shallow, normal)
    seeker_spline = true, path_ok = true, evade_valid = {}, others = nil,
    superior = false, new_position = false, role = "ROLE_NONE",
    world_hit = nil,            -- function(from, to, opts) -> hit point or nil (world geometry)
    others = {},                -- other entities near the Tyrant (for beam and wave victims)
    -- timings (seconds)
    anim_len = o.anim_len or {}, default_via_len = 1.0, default_dest_len = 0.5, move_time = 1.5,
    face_time = 0.3,
    burst = { 0.300, 0.600 }, repull = { 1.300, 2.000 },   -- weapon/ai/tyrant/rocket_base (ms / 1000)
    interval = 0.075,           -- rocket_base firingInterval
    yaw_limit = 70,             -- the aim tracker's yaw reach (stock aim_default), degrees each side
    focus = nil, focus_fixed = false, holding = false, turn_entry = true, body_turn = nil,
    shots = {}, muzzle_ok = nil, tracking = true,
    -- frame events by animWeb node: { { at = seconds, name = md6 command, args = {...} } }
    frame_rows = o.frame_rows or {},
    on_frame = nil,             -- function(name, args) set by the test world
    wounds = o.wounds or {},
    loc_damage = {},
    log = {}, anim = nil, goal = nil, pulled_until = nil, released_at = -100, equipped = {}, lasers = {},
    trigger_pulls = {}, damage_log = {}, fx_log = {}, explosions = {}, tags = {},
    busy_until = -1, busy_kind = nil,
    watchdog = {},              -- animation requests made while a move or turn was underway (TY11)
  }, Sim)
  s.rng_state = s.seed
  s.me.state = {}
  function s.me:data() return self.state end
  function s.me:snapmap_order() return nil, nil end
  function s.me:position() return self.pos end
  return s
end

-- deterministic generator (tests reproduce exactly)
function Sim:random(n)
  self.rng_state = (self.rng_state * 1103515245 + 12345) % 2147483648
  return (self.rng_state % n) + 1
end

function Sim:note(kind, ...)
  self.log[#self.log + 1] = { t = self.t, kind = kind, args = { ... } }
end

--- Put the enemy at `m` metres, `ang` degrees left of the Tyrant's facing, `z` metres up.
function Sim:place(m, ang, z)
  self.has_enemy = true
  local r = math.rad(self.me.yaw + (ang or 0))
  self.enemy_ent.pos = { x = self.me.pos.x + math.cos(r) * m * UPM, y = self.me.pos.y + math.sin(r) * m * UPM,
                         z = self.me.pos.z + (z or 0) * UPM }
  self.enemy_ent.alive = true
end

function Sim:frame_events()
  local a = self.anim
  if not a then return end
  -- a request without a via node plays the animWeb's transition clip into the destination
  local key = a.via or (self.transitions or {})[a.dest or ""] or ""
  for _, row in ipairs(self.frame_rows[key] or {}) do
    if not a.fired[row] and self.t >= a.start + row.at then
      a.fired[row] = true
      self:note("frame", a.via, row.name, table.unpack(row.args or {}))
      if self.on_frame then self.on_frame(row.name, row.args or {}) end
    end
  end
end

function Sim:tick(dt)
  self.t = self.t + dt
  if self.anim and self:busy() then          -- the engine's pain clip holds the state's animation
    self.anim.start = self.anim.start + dt
    self.anim.reach = self.anim.reach + dt
  end
  if self.pulled_until and self.t >= self.pulled_until then
    self:release()
  end
  if self.turn and self.t >= self.turn.at then
    self.me.yaw = self.turn.yaw
    self.turn = nil
  end
  self:engine_turn()
  self:engine_fire()
  self:frame_events()
end

-- ---- the engine's aim focus, fire control and idle turn (see the header) ----
function Sim:focus_point()
  local f = self.focus
  if f == nil then return nil end
  return f.pos or f
end

function Sim:focus_valid()
  return self.tracking and self:focus_point() ~= nil and (self.focus_fixed or self.focus.alive ~= false)
end

--- Degrees from the body's facing to the focus point (nil without one).
function Sim:focus_bearing()
  local p = self:focus_point()
  if not p then return nil end
  local yaw = math.deg(math.atan(p.y - self.me.pos.y, p.x - self.me.pos.x))
  return (yaw - self.me.yaw + 180) % 360 - 180
end

--- The engine's muzzle test: a valid focus and the barrel on it (the aim tracker reaches the focus
-- inside its yaw limit). sim.muzzle_ok = false/true overrides the geometry for a case.
function Sim:muzzle_on_target()
  if not self:focus_valid() then return false end
  if self.muzzle_ok ~= nil then return self.muzzle_ok end
  return math.abs(self:focus_bearing()) <= self.yaw_limit
end

function Sim:pull()
  if self.pulled_until then return end
  local b = self.burst[1] + (self.burst[2] - self.burst[1]) * ((self:random(1000) - 1) / 999)
  self.pulled_until = self.t + b
  self.repull_need = self.repull[1] + (self.repull[2] - self.repull[1]) * ((self:random(1000) - 1) / 999)
  self.trigger_pulls[#self.trigger_pulls + 1] = self.t
  self.next_shot = self.t
  self:note("trigger_pull", b)
end

function Sim:release()
  if not self.pulled_until then return end
  self.pulled_until = nil
  self.released_at = self.t
  self:note("trigger_release")
end

function Sim:weapon_ready()
  return self.t - self.released_at >= (self.repull_need or 0)
end

--- The engine's think of the fire control: the auto modes pull when the gate passes; a held
-- trigger launches a shot each interval while the muzzle test passes. Nothing here is the brain's.
function Sim:engine_fire()
  local mode = self.fire_mode
  if not self.pulled_until and (mode == "AIFIREMODE_FIREWHENREADY" or mode == "AIFIREMODE_SPRAYWHENREADY")
     and self.me.alive and self.has_enemy and self.visible and self:weapon_ready() and self:muzzle_on_target() then
    self:pull()
  end
  if self.pulled_until and self.next_shot then
    while self.next_shot <= self.t and self.next_shot < self.pulled_until do
      if self:muzzle_on_target() then
        self.shots[#self.shots + 1] = self.next_shot
        self:note("shot")
      end
      self.next_shot = self.next_shot + self.interval
    end
  end
end

--- The engine's idle turn in place: a held demon (no move pending) whose focus is outside the aim
-- tracker's yaw limit is turned toward it by the engine, in face_time seconds.
function Sim:engine_turn()
  local bt = self.body_turn
  if bt then
    if self.t >= bt.at then self.me.yaw = bt.yaw; self.body_turn = nil end
    return
  end
  if not (self.holding and self.turn_entry and self:focus_valid()) then return end
  if self.goal and self.t < self.goal.at then return end
  local b = self:focus_bearing()
  if math.abs(b) > self.yaw_limit then
    self.body_turn = { at = self.t + self.face_time, yaw = self.me.yaw + b }
    self:note("body_turn", b)
  end
end

local function d2(a, b) return math.sqrt((a.x - b.x) ^ 2 + (a.y - b.y) ^ 2) end
local function d3(a, b) return math.sqrt((a.x - b.x) ^ 2 + (a.y - b.y) ^ 2 + (a.z - b.z) ^ 2) end

--- The adapter table A for this world.
function Sim:adapter()
  local s = self
  local A = {}
  A.now = function() return s.t end
  A.random = function(n) return s:random(n) end
  A.enemy = function() return s.has_enemy and s.enemy_ent or nil end
  A.alive = function(t) return t ~= nil and t.alive end
  A.position = function(t) return t.pos end
  A.distance = function(e, t) return d3(s.me.pos, t.pos) end
  A.flat_distance = function(e, t) return d2(s.me.pos, t.pos) end
  A.flat_distance_to = function(e, p) return d2(s.me.pos, p) end
  A.height_delta = function(e, t) return t.pos.z - s.me.pos.z end
  A.angle_to = function(e, t)
    local q = t.pos or t -- SDK accepts an entity or a world position.
    local yaw = math.deg(math.atan(q.y - s.me.pos.y, q.x - s.me.pos.x))
    return (yaw - s.me.yaw + 180) % 360 - 180
  end
  A.face_body = function(e, t, fraction, min_angle)
    local delta = A.angle_to(e, t)
    if math.abs(delta) >= (min_angle or 0) then
      e.yaw = (e.yaw + delta * (fraction or 1)) % 360
    end
    return true
  end
  A.target_aim_angle = function(t, e)
    local yaw = math.deg(math.atan(s.me.pos.y - t.pos.y, s.me.pos.x - t.pos.x))
    return (yaw - t.yaw + 180) % 360 - 180
  end
  A.can_see = function() return s.visible end
  A.awareness = function() return s.has_enemy and s.aware or "AIAWARE_UNAWARE" end
  -- the engine's social relations (Snapmap+'s ai:relations): the enemy the world placed is hated (s.enemy_emotion,
  -- default "destroy") at the world's awareness; each other entity answers its own `emotion` (none: no relation).
  A.relations = function()
    local word = function(a) return ((a or "AIAWARE_UNAWARE"):gsub("^AIAWARE_", "")):lower() end
    local out = {}
    if s.has_enemy then
      out[1] = { entity = s.enemy_ent, respect = "minion", emotion = s.enemy_emotion or "destroy", awareness = word(s.aware) }
    end
    for _, o in ipairs(s.others or {}) do
      if o.emotion then
        out[#out + 1] = { entity = o, respect = o.respect or "minion", emotion = o.emotion, awareness = word(o.aware or s.aware),
                          unlimited = o.unlimited }
      end
    end
    return out
  end
  A.off_limits = function() return false end
  A.is_player = function(t) return t ~= nil and t.monster_type == nil end   -- the simulated enemy is the player
  A.monster_type = function(t) return t and t.monster_type end
  A.encounter_role = function() return s.role end
  A.predict = function(t, secs)
    return { x = t.pos.x + t.vel.x * secs, y = t.pos.y + t.vel.y * secs, z = t.pos.z + t.vel.z * secs }
  end
  A.entities_near = function(pos, r)
    local out = {}
    local all = { s.enemy_ent }
    for _, o in ipairs(s.others) do all[#all + 1] = o end
    all[#all + 1] = s.me
    for _, o in ipairs(all) do if o.alive and d3(o.pos, pos) <= r then out[#out + 1] = o end end
    return out
  end
  A.wound_active = function(e, wound) return s:wound_open(wound) end
  A.path_length = function(e, t)
    if not s.path_ok then return nil end
    return d2(s.me.pos, t.pos), { { x = s.me.pos.x, y = s.me.pos.y, z = 0 }, { x = t.pos.x, y = t.pos.y, z = 0 } }
  end
  A.find_position = function(e, t, kind)
    if kind == "superior" and s.superior then return { x = 1, y = 1, z = 0 } end
    if kind == "new" and s.new_position then return { x = 2, y = 2, z = 0 } end
    if kind == "reposition" and s.reposition then return { x = 3, y = 3, z = 0 } end
    return nil
  end
  A.nav_area = function(_,p) return p.z == 0 and {number=1} or nil end
  A.nav_trace = function(_,p) return {reached=s.path_ok,position=p} end
  A.place = function(e,pos,angles)
    e.pos = {x=pos.x,y=pos.y,z=pos.z}
    if angles then e.yaw = angles.yaw end
  end
  A.ground_below = function(p) return { x = p.x, y = p.y, z = 0 } end
  A.nav_floor = function(_, p) return A.ground_below(p) end
  A.nav_trace = function(_, to)
    return {reached=s.path_ok, fraction=s.path_ok and 1 or 0, position=to}
  end
  A.nav_recover = function(e) return A.ground_below(A.position(e)) end
  -- traces: rain spline candidates are clear while their candidate index <= rain_valid
  A.trace = function(from, to, opts)
    opts = opts or {}
    if opts.kind == "spline" then
      local blocked = (opts.candidate or 1) > s.rain_valid
      s.trace_count = (s.trace_count or 0) + 1
      return { hit = blocked, position = blocked and from or to, world = blocked }
    end
    if s.world_hit then
      local p = s.world_hit(from, to, opts)
      if p then return { hit = true, position = p, world = true } end
    end
    -- the floor (z = 0) stops a trace straight down
    if from.x == to.x and from.y == to.y and from.z > 0 and to.z <= 0 then
      return { hit = true, position = { x = to.x, y = to.y, z = 0 }, world = true }
    end
    return { hit = false, position = to }
  end
  A.spline_clear = function() return s.seeker_spline end
  -- true and the clip that lands (s.fit_index, else the node's first: 0), or the test's answer for the node
  A.animation_fits = function(e, via)
    local v = s.evade_valid[via]
    if v == nil then v = true end
    if v == true then return true, s.fit_index or 0 end
    return v
  end
  -- the anim web's variables the brain set by name (Snapmap+ ai:anim_variable)
  s.anim_vars = {}
  A.anim_variable = function(e, name, value) s.anim_vars[name] = value; s:note("anim_variable", name, value); return true end
  A.attack_valid = function() return true end
  -- the other AIs of the map as the position queries read them (adapter_product A.other_ais): s.others, a list
  -- of { entity, pos, monster_type, enemy_pos, radius, intent }
  A.other_ais = function() return s.others or {} end
  A.body_radius = function() return s.my_radius or 0 end
  A.intent_of = function() return s.my_intent end
  A.publish_intent = function(_, kind, radius) s.my_intent = kind and { kind = kind, radius = radius } or nil end
  -- the move watchdog (TY11): 2016 cancels a move or turn whose animation is held off locomotion;
  -- every animation request while one is underway is recorded, and the cases fail on any
  local function underway() return (s.goal ~= nil and s.t < s.goal.at) or s.turn ~= nil end
  s.motion_underway = underway
  local function play(dest, via, forced)
    if underway() then
      s.watchdog[#s.watchdog + 1] = { t = s.t, dest = dest, via = via, forced = forced,
                                      motion = s.turn and "turn" or "move" }
      s:note("watchdog", dest, via, forced)
    end
    s.body_turn, s.holding = nil, false        -- a script's animation request ends the engine's idle (and its turn)
    local len_via = via and (s.anim_len[via] or s.default_via_len) or 0
    local len_dest = dest and (via and 0 or (s.anim_len[dest] or s.default_dest_len)) or 0
    s.anim = { dest = dest, via = via, start = s.t, reach = s.t + len_via + len_dest, fired = {}, forced = forced }
    s:note("anim", dest, via)
    s:frame_events()
  end
  A.animation_state = function(e, dest, via) play(dest, via, false) end
  A.force_animation = function(e, dest, via) play(dest, via, true) end
  A.animation_finished = function(e, ev)
    if not s.anim then return true end
    local at = s.anim.reach
    if ev == "AWCMD_EVENT_VIA_BLEND_OUT_START" then at = at - 0.1 end
    return s.t >= at
  end
  A.current_animation = function() return s.anim and (s.t >= s.anim.reach and s.anim.dest or s.anim.via or s.anim.dest) end
  A.animation_reached = function(e, dest)
    return s.anim ~= nil and s.anim.dest ~= nil and (dest == nil or s.anim.dest == dest) and s.t >= s.anim.reach
  end
  A.tag = function(e, name)
    local p = s.tags[name] or { x = s.me.pos.x, y = s.me.pos.y, z = s.me.pos.z + 200 }
    local r = math.rad(s.me.yaw)
    return p, { x = math.cos(r), y = math.sin(r), z = 0 }
  end
  A.generation = function(e) return e.spawn_generation or e end
  A.forward = function(e)
    local r = math.rad(e.yaw)
    return {x=math.cos(r),y=math.sin(r),z=0}
  end
  A.tag_frame = function(e,name)
    local p,f = A.tag(e,name)
    return p,f,{x=-f.y,y=f.x,z=0},{x=0,y=0,z=1}
  end
  A.incoming_projectiles = function() return s.incoming or {} end
  A.move_to = function(e, pos) s.goal = { at = s.t + s.move_time }; s.holding = false; s:note("move_to") end
  A.move_to_entity = function(e, t) s.goal = { at = s.t + s.move_time }; s.holding = false; s:note("move_to_entity") end
  -- ai:hold: the engine ends the pending move and stands the demon with the idle turn type; its own
  -- turn in place toward the focus runs from engine_turn
  A.stop = function() s.goal = nil; s.turn = nil; s.holding = true; s.face_target = nil; s:note("stop") end
  A.move_done = function() return (s.goal == nil or s.t >= s.goal.at) and s.turn == nil end
  -- a turn on the spot: the aim focus on the target and a hold; the engine turns the body. Answers
  -- whether the engine can (a turnParms entry for the idle turn type).
  A.face = function(e, t)
    local p = t.pos or t
    local yaw = math.deg(math.atan(p.y - s.me.pos.y, p.x - s.me.pos.x))
    s:note("face", (yaw - s.me.yaw + 180) % 360 - 180)
    s.focus, s.focus_fixed = t, (t.pos == nil)
    s.goal, s.turn, s.holding, s.face_target = nil, nil, true, t
    if s.instant_face then s.me.yaw = yaw end
    return s.turn_entry
  end
  A.turn_done = function()
    local t = s.face_target
    if not t then return true end
    local p = t.pos or t
    local yaw = math.deg(math.atan(p.y - s.me.pos.y, p.x - s.me.pos.x))
    return math.abs((yaw - s.me.yaw + 180) % 360 - 180) <= 10
  end
  A.focus = function(e, t) s.focus, s.focus_fixed = t, false; s:note("focus") end
  A.aim_point = function(e, p) s.focus, s.focus_fixed = p, true; s.aim = p end
  A.set_enemy = function(e, t) if t ~= nil then s.focus, s.focus_fixed = t, false end end
  A.focus_tag = function() end
  -- an explicit pull or release: the engine's pullTrigger and releaseTrigger events
  A.trigger = function(e, on) if on then s:pull() else s:release() end end
  A.trigger_pulled = function() return s.pulled_until ~= nil end
  A.weapon_ready = function() return s:weapon_ready() end
  A.fire_mode = function(e, m) if m ~= nil and m ~= "AIFIREMODE_DEFAULT" then s.fire_mode = m end end
  -- once a think: the focus follows the enemy (enemy_weapon.tick); nothing else is the brain's
  A.fire_tick = function(e)
    if s.has_enemy and not s.focus_fixed and s.focus ~= s.enemy_ent then s.focus = s.enemy_ent end
  end
  A.equip = function(e, i) s.equipped[#s.equipped + 1] = i; s:note("equip", i) end
  A.recoil = function(e, a) s.recoil = a end
  local laser_active = {}
  A.laser = function(e, tag, on)
    s.lasers[tag] = on
    laser_active[tag] = nil
    if on then laser_active[tag] = false end
    s:note("laser", tag, on)
  end
  A.laser_state = function(e, tag, on)
    if s.lasers[tag] then laser_active[tag] = on end
    s:note("laser_state", tag, on)
  end
  A.laser_active = function(e, tag) return laser_active[tag] end
  A.bounds_query = function() end
  A.targeting_sequence = function(e, op, name) s:note("targeting", op, name) end
  A.attack_started = function(e, at) s:note("attack", at.subgraph, at.name, at.viaNode) end
  A.projectile_position = function(p) return p.pos end
  A.projectile_alive = function(p) return p.alive end
  A.steer_projectile = function(p, point)
    local d = { x = point.x - p.pos.x, y = point.y - p.pos.y, z = point.z - p.pos.z }
    local l = math.sqrt(d.x * d.x + d.y * d.y + d.z * d.z)
    if l > 1e-6 then p.vel = { x = d.x / l * p.speed, y = d.y / l * p.speed, z = d.z / l * p.speed } end
  end
  A.damage = function(victim, decl, attacker, pos)
    s.damage_log[#s.damage_log + 1] = { t = s.t, victim = victim, decl = decl, pos = pos }
  end
  A.explode = function(pos, damage, explosion)
    local h = explosion and { name = "explosion:" .. explosion, pos = pos, t = s.t, events = {} } or nil
    s.explosions[#s.explosions + 1] = { t = s.t, pos = pos, damage = damage, fx = h }
    return h
  end
  A.play_effect = function(name, pos, dir) local h = { name = name, pos = pos, dir = dir, t = s.t, events = {} }; s.fx_log[#s.fx_log + 1] = h; return h end
  A.move_effect = function(h, pos, dir) h.pos = pos; h.dir = dir or h.dir end
  A.stop_effect = function(h) h.stopped = true; h.stopped_at = s.t end
  A.halt_effect = function(h, condition) h.halted = h.halted or {}; h.halted[#h.halted + 1] = { condition, #h.events }; return true end
  A.effect_event = function(h, condition) h.events[#h.events + 1] = condition; return true end
  -- the demon's own fx conditions (FXConditions) and the hand-back to the engine (the search, enemy_brain)
  s.fx_conditions = {}
  A.fx_condition = function(e, condition, on) s.fx_conditions[#s.fx_conditions + 1] = { condition, on, s.t }; return true end
  s.released = 0
  A.release = function() s.released = s.released + 1; return true end
  A.reclaim = function() end
  -- the engine's path to a point: straight-line length inside the sim's world (nil beyond s.path_limit)
  A.path_to = function(e, p)
    local a = s.me.pos
    local d = math.sqrt((a.x - p.x) ^ 2 + (a.y - p.y) ^ 2)
    if s.path_limit and d > s.path_limit then return nil end
    return d
  end
  A.sound = function(ent, event) ent.sound = event; return true end
  A.pain_anim = function(e, node) s.pain_anim = node; s:note("pain_anim", node) end
  -- the engine plays a pain that takes the body (the pain chassis holds it for the clip's length)
  A.engine_pain = function(e) return s:busy() end
  return A
end

--- A projectile flying with its own velocity (sim stand-in for the engine's).
function Sim.projectile(origin, dir, speed)
  local p = { pos = { x = origin.x, y = origin.y, z = origin.z }, speed = speed, alive = true,
              vel = { x = dir.x * speed, y = dir.y * speed, z = dir.z * speed } }
  return p
end

function Sim.move_projectile(p, dt)
  p.pos = { x = p.pos.x + p.vel.x * dt, y = p.pos.y + p.vel.y * dt, z = p.pos.z + p.vel.z * dt }
end

--- The simulated engine's gore wound: open once its group took the threshold, on a living demon only with
--- WOUND_FLAGS_ALLOW_WHEN_ALIVE (the engine's alive gate). The brain reads it as it reads the engine's (e:wounds_open).
function Sim:wound_open(wound)
  local w = self.wounds[wound]
  return w ~= nil and (w.alive or not self.me.alive) and (self.loc_damage[w.group] or 0) >= w.damage
end

--- Damage to the Tyrant: location bookkeeping (weak points), health, death.
function Sim:damage(amount, location)
  if location then self.loc_damage[location] = (self.loc_damage[location] or 0) + amount end
  self.me.health = self.me.health - amount
  if self.me.health <= 0 then self.me.alive = false end
end

function Sim:busy()
  return self.t < self.busy_until
end

return Sim
