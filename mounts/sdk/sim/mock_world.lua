-- mock_world.lua: deterministic DOOM 2016 Engine-Parity Simulator for Tier 1 offline verification.
-- Runs the REAL snapmap-plus/src/sdk/lua/*.lua modules and any emitted enemy mod's scripts/
-- inside standalone lua54 against a faithful mock of DOOM 2016's entity/AI/SnapMap runtime.
--
-- Usage:
--   lua54 mock_world.lua --sdk <snapmap_sdk_lua> [--mod <mod_folder>] [--extra <dir>]... [--mode sdk|mod]
--                        [--expect-enemy]

local function parse_args(argv)
  local cfg = { extra = {}, entries = {}, rooms = {}, ai = {}, mode = "sdk" }
  local i = 1
  while i <= #argv do
    local a = argv[i]
    if a == "--sdk" then cfg.sdk = argv[i + 1]; i = i + 2
    elseif a == "--plan" then cfg.plan = argv[i + 1]; i = i + 2
    elseif a == "--ai" then cfg.ai[argv[i + 1]] = true; cfg.expect_enemy = true; i = i + 2
    elseif a == "--mod" then cfg.mod = argv[i + 1]; cfg.mode = "mod"; i = i + 2
    elseif a == "--room" then
      cfg.rooms[#cfg.rooms+1] = { key=argv[i+1], bounds=argv[i+2], path=argv[i+3] }
      i = i + 4
    elseif a == "--entry" then cfg.entries[#cfg.entries + 1] = argv[i + 1]; i = i + 2
    elseif a == "--extra" then cfg.extra[#cfg.extra + 1] = argv[i + 1]; i = i + 2
    elseif a == "--mode" then cfg.mode = argv[i + 1]; i = i + 2
    elseif a == "--def" then cfg.def = argv[i + 1]; i = i + 2
    elseif a == "--expect-enemy" then cfg.expect_enemy = true; i = i + 1
    else i = i + 1 end
  end
  return cfg
end

local here = arg[0]:match("^(.*[/\\])") or ""
local values = dofile(here .. "mock_values.lua")
local hooks = dofile(here .. "mock_hooks.lua")
local vec = values.vec
local CFG = parse_args(arg)
local ROOTS = {}
if CFG.mod then
  ROOTS[#ROOTS + 1] = CFG.mod .. "/scripts/lib"
end
for _, d in ipairs(CFG.extra) do ROOTS[#ROOTS + 1] = d end
if CFG.sdk then ROOTS[#ROOTS + 1] = CFG.sdk end

local loaded, intercept = {}, nil
local orig_require = require
function require(name)
  if package.loaded[name] ~= nil then return package.loaded[name] end
  local rel = name:gsub("%.", "/") .. ".lua"
  for _, root in ipairs(ROOTS) do
    local path = root .. "/" .. rel
    local f = io.open(path, "rb")
    if f then
      local src = f:read("a")
      f:close()
      local chunk, err = load(src, "@" .. path, "t", _ENV)
      if not chunk then error(err) end
      local mod = chunk(name, path)
      loaded[name] = true
      if intercept and name == "enemy" then intercept(mod) end
      package.loaded[name] = mod == nil and true or mod
      return package.loaded[name]
    end
  end
  return orig_require(name)
end

-- Minimal JSON encoder for structured simulator reports
local function jesc(s)
  return (tostring(s):gsub('\\', '\\\\'):gsub('"', '\\"'):gsub('\n', '\\n'):gsub('\r', '\\r'):gsub('\t', '\\t'))
end
local function jenc(v)
  local tv = type(v)
  if v == nil then return "null" end
  if tv == "boolean" then return v and "true" or "false" end
  if tv == "number" then
    if v ~= v or v == math.huge or v == -math.huge then return "null" end
    return ("%.6g"):format(v)
  end
  if tv == "string" then return '"' .. jesc(v) .. '"' end
  if tv == "table" then
    local n = #v
    local arr = n > 0
    if arr then
      for k in pairs(v) do
        if type(k) ~= "number" or k < 1 or k > n or k % 1 ~= 0 then arr = false; break end
      end
    end
    if arr then
      local out = {}
      for i = 1, n do out[i] = jenc(v[i]) end
      return "[" .. table.concat(out, ",") .. "]"
    end
    local keys = {}
    for k in pairs(v) do keys[#keys + 1] = tostring(k) end
    table.sort(keys)
    local out = {}
    for i = 1, #keys do out[i] = '"' .. jesc(keys[i]) .. '":' .. jenc(v[keys[i]]) end
    return "{" .. table.concat(out, ",") .. "}"
  end
  return '"' .. jesc(tostring(v)) .. '"'
end

-- Deterministic Mock DOOM 2016 World
local World = {}
function World.new()
  local W = {
    t = 0.0, dt = 0, frame = 0,
    ents = {},
    defs = {},
    timers = {},
    logs = {},
    errors = {},
    anim_changes = {},
    moves = {},
    fx_calls = {},
    sound_calls = {},
    projectiles = {},
    pain_requests = {},
    los_blocked = false,
  }

  local function vsub(a, b) return { x = a.x - b.x, y = a.y - b.y, z = (a.z or 0) - (b.z or 0) } end
  local function vlen(a) return math.sqrt(a.x * a.x + a.y * a.y + (a.z or 0) * (a.z or 0)) end

  function W:new_entity(spec)
    spec = spec or {}
    local e = {
      _id = #self.ents + 1,
      _def = spec.def or "ai/test/mock",
      _class = spec.class or "idAI2",
      _pos = { x = (spec.pos and spec.pos.x) or 0, y = (spec.pos and spec.pos.y) or 0, z = (spec.pos and spec.pos.z) or 0 },
      _yaw = spec.yaw or 0,
      _alive = spec.alive ~= false,
      _is_player = spec.is_player == true,
      _team = spec.team or (spec.is_player and "TEAM_ONE" or "TEAM_TWO"),
      _monster_type = spec.monster_type,
      _enemy = nil,
      _anim = spec.anim or "idle",
      _anim_t = 0,
      _move_goal = nil,
      _move_done = true,
      _held = false,
      _pain_blocked = false,
      _fields = spec.fields or {},
      _relations = spec.relations or {},
      _order = nil,
      _on_ground = spec.on_ground ~= false,
      _hp = spec.hp or 1000,
      _max_hp = spec.max_hp or 1000,
      _tags = spec.tags or {},
      state = {},
    }

    function e:spawn_id() if not self._removed then return self._id, not self._is_player end end
    function e:sh_props() return self._props or {} end
    function e:stagger_policy() return self._fraction, self._stagger end
    function e:combat_mods()
      if self._global then return self._direct * self._global, self._global, self._forced end
    end
    function e:position() return vec(self._pos) end
    function e:eye_position() return vec(self._eye or self._pos) end
    function e:surfaces()
      return {{index=0,name="mesh",material="body",visible=not self._surfaces or self._surfaces[0]~=false}}
    end
    function e:set_surface_visible(surface, visible)
      self._surfaces = self._surfaces or {}
      self._surfaces[surface] = visible
      return true
    end
    function e:break_constraint(name)
      self._broken = self._broken or {}
      self._broken[name] = true
      return true
    end
    function e:data() return self.state end
    function e:exists() return not self._removed end
    function e:set_position(p)
      self._position_writes = (self._position_writes or 0)+1
      self._pos = vec(p)
      return true
    end
    function e:set_opacity(value) self._opacity = math.max(0, math.min(1, value)); return true end
    function e:set_render_parm(key, value)
      self._parms = self._parms or {}
      self._parms[key] = value
      return true
    end
    function e:set_yaw(y) self._yaw = y; return true end
    function e:angles() return values.angles(0,self._yaw,0) end
    function e:view_angles() return self:angles() end
    function e:glow(r,g,b,duration,strength) self._glow = {r,g,b,duration,strength}; return true end
    function e:team() return self._team end
    function e:set_team(team) self._team = team; return true end
    function e:disposition(other)
      for _,r in ipairs(self._relations) do
        if r.entity == other then return r.emotion == "hate" and "hostile" or "friendly", r.emotion == "hate" end
      end
      local hostile = self._team ~= other._team
      return hostile and "hostile" or "friendly",hostile
    end
    function e:is_hostile_to(other) return self:disposition(other) == "hostile" end
    function e:damage_hit(opts)
      if not self._alive then return false end
      local factor = opts.attacker and opts.attacker:combat_mods() or 1
      local hit = {attacker=opts.attacker, inflictor=opts.inflictor, direction=opts.dir,
                   damage=opts.damage, scale=(opts.scale or 1)*factor,
                   amount=opts.amount or (W.damage_amounts or {})[opts.damage] or 1}
      if W:dispatch("before_damage",nil,nil,self,hit) == false then return false end
      local victim = hit.target or self
      victim._last_hit = opts
      local old = victim._hp
      victim._hp = math.max(0, old - hit.amount*hit.scale)
      victim._alive = victim._hp > 0
      hit.dealt,hit.health,hit.killed = old-victim._hp,victim._hp,not victim._alive
      W:dispatch("after_damage",nil,nil,victim,hit)
      return victim._hp < old
    end
    function e:damage(decl,attacker,from)
      return self:damage_hit({damage=decl,attacker=attacker,from=from})
    end
    function e:emp_stun(on) self._stun = on ~= false; return true end
    function e:set_burn(on) self._burn = on ~= false; return true end
    function e:set_gravity(g) self._gravity = g; return true end
    function e:gravity() return self._gravity end
    function e:bind_pose(program,others) self._pose={program,others}; return true end
    function e:unbind_pose() self._pose=nil; return true end
    function e:is_pose_bound() return self._pose ~= nil end
    function e:fire_output(pin,activator) self._output={pin,activator}; return true end
    function e:place(p, ang)
      if p then self._pos = { x = p.x, y = p.y, z = p.z or 0 } end
      if ang and ang.yaw then self._yaw = ang.yaw end
      return true
    end
    function e:yaw() return self._yaw end
    function e:axis()
      local f,right,up = values.angle_vectors(self:view_angles())
      return {forward=f, left=-right, up=up}
    end
    function e:distance(other)
      if not other then return math.huge end
      return vlen(vsub(self._pos, other:position()))
    end
    function e:alive() return self._alive end
    function e:definition() return self._def end
    function e:class() return self._class end
    function e:is_player() return self._is_player end
    function e:monster_type() return self._monster_type end
    function e:health() return self._hp end
    function e:max_health() return self._max_hp end
    function e:is_on_ground() return self._on_ground end
    function e:get(path) return self._fields[path] end
    function e:set(path, val) self._fields[path] = val; return true end
    function e:enemy() return self._enemy end
    function e:set_enemy(t) self._enemy = t; return true end
    function e:relations() return self._relations end
    function e:aware() return self._enemy ~= nil end
    function e:awareness() return self._enemy and "confirmed" or "unaware" end
    function e:hasAwarenessOfEnemy() return self._enemy ~= nil end
    function e:can_see(other)
      if W.los_blocked or not other or not other:alive() then return false end
      return true
    end
    function e:can_see_from(from, to) return not W.los_blocked and to ~= nil end
    function e:velocity() return vec(self._velocity or {}) end
    function e:set_velocity(v) self._velocity = vec(v); return true end
    function e:incoming_projectiles() return {} end
    function e:clear_walk_line(other) return not W.los_blocked and other ~= nil end
    function e:can_reach(other) return other ~= nil end
    function e:nav_area(p)
      p = p or self:position()
      if p.z == 0 then return {number=1, center=vec({x=0,y=0,z=0})} end
    end
    function e:nav_trace(to, opts)
      if not to then return nil end
      local from = opts and opts.from and vec(opts.from) or self:position()
      local goal = type(to.position) == "function" and to:position() or vec(to)
      if not goal then return nil end
      -- This world has one floor area. Match the obstruction halfway along the
      -- segment used by physics.trace, with the SDK's unobstructed result shape.
      local blocked = W.los_blocked and (from.x ~= goal.x or from.y ~= goal.y)
      local fraction = blocked and 0.5 or 1
      return {reached=not blocked, fraction=fraction, area=1,
              position=from + (goal-from)*fraction}
    end
    function e:path_length(p)
      if not p then return math.huge end
      local tp = type(p.position) == "function" and p:position() or p
      return vlen(vsub(self._pos, tp))
    end
    function e:path_points(p)
      if not p then return nil end
      local tp = type(p.position) == "function" and p:position() or p
      return { self:position(), tp }, vlen(vsub(self._pos, tp))
    end
    function e:move_to(pos, tolerance, flags)
      self._move_goal = pos
      self._move_done = false
      W.moves[#W.moves + 1] = { t = W.t, id = self._id, kind = "move_to", pos = pos }
      return true
    end
    function e:move_to_entity(t, radius, flags, arrival)
      if t then self._move_goal = t:position() end
      self._move_done = false
      W.moves[#W.moves + 1] = { t = W.t, id = self._id, kind = "move_to_entity", pos = self._move_goal }
      return true
    end
    function e:pursue(t, opts) return self:move_to_entity(t, opts and opts.radius, opts) end
    function e:move_done() return self._move_done end
    function e:stop() self._move_goal = nil; self._move_done = true; return true end
    function e:hold(mode) self._held = mode or true; return true end
    function e:held() return self._item end
    function e:release(search) self._search = search; self._held = false; return true end
    function e:reclaim() self._reclaims = (self._reclaims or 0) + 1; self._search = false; return true end
    function e:native_follow_path() return self._path end
    function e:snapmap_order()
      local o = self._order
      self._order = nil
      return true,o
    end
    function e:face_body(t, factor, min_angle)
      if factor ~= nil then
        assert(type(factor) == "number" and factor >= 0 and factor <= 1,
          "\"face_body\" needs the blend fraction between 0 and 1")
      end
      if min_angle ~= nil then
        assert(type(min_angle) == "number", "\"face_body\" needs the minimum angle in degrees")
      end
      self._turns = (self._turns or 0) + 1
      if t then
        local tp = type(t.position) == "function" and t:position() or t
        local d = vsub(tp, self._pos)
        if d.x ~= 0 or d.y ~= 0 then self._yaw = math.deg(math.atan(d.y, d.x)) end
      end
      return true
    end
    function e:face(t) return self:face_body(t) end
    function e:turn_done() return true end
    function e:body_rotation() return true end
    function e:tracking() return true end
    function e:focus(target) self._focus = target; return true end
    function e:focus_tag() return true end
    function e:aim_at() return true end
    function e:aim_point() return self._enemy and self._enemy:position() or self._pos end
    function e:angle_to(t)
      if not t then return 0 end
      local tp = type(t.position) == "function" and t:position() or t
      local a = self:axis()
      local d = vsub(tp, self._pos)
      return math.deg(math.atan(d.x * a.left.x + d.y * a.left.y, d.x * a.forward.x + d.y * a.forward.y))
    end
    function e:view_angle_to(t) return self:angle_to(t) end
    function e:current_animation() return self._anim end
    function e:force_animation(dest, blend)
      self._anim = dest
      self._anim_t = W.t
      W.anim_changes[#W.anim_changes + 1] = { t = W.t, id = self._id, dest = dest }
      return true
    end
    function e:force_animation_via(dest, via, blend)
      self._anim = via or dest
      self._anim_next = dest
      self._anim_t = W.t
      W.anim_changes[#W.anim_changes + 1] = { t = W.t, id = self._id, via = via, dest = dest }
      return true
    end
    function e:animation_state(dest, via)
      if via then return self:force_animation_via(dest, via) end
      return self:force_animation(dest)
    end
    function e:animation_event(ev)
      local elapsed = W.t - (self._anim_t or 0)
      if self._anim_next and elapsed >= 0.2 then
        self._anim = self._anim_next
        self._anim_next = nil
      end
      if ev == "DEST_REACHED" or ev == "ANIM_COMPLETE" then
        return elapsed >= 0.25
      end
      return false
    end
    function e:anim_variable() return true end
    function e:animation_fits(node,opts) return true, (opts and opts.side) or 0 end
    function e:block_pain(v) self._pain_blocked = v == true; return true end
    function e:request_pain(kind)
      W.pain_requests[#W.pain_requests + 1] = { t = W.t, id = self._id, kind = kind }
      return true
    end
    function e:pain_string() return self._fields["actorVolatile.pain.painParms.mNextPainReaction"] or "PAIN_NONE" end
    function e:pain()
      local p = self._fields["actorVolatile.pain.painParms.mNextPainReaction"]
      if not p or p == "PAIN_NONE" then return nil end
      return p
    end
    function e:twitch_response() return true end
    function e:ragdoll_gravity() return true end
    function e:sync_partner() return self._sync_partner or (self._fields["aiVolatile.playingSync"] and self or nil) end
    function e:configure_charge() return true end
    function e:charge_destination() return self._enemy and self._enemy:position() or self._pos end
    function e:flight_traversal() return false end
    function e:flight_traversals_ahead() return 0 end
    function e:bounds() return { x = -32, y = -32, z = 0 }, { x = 32, y = 32, z = 96 } end
    function e:laser() return true end
    function e:laser_add() return true end
    function e:laser_remove() return true end
    function e:laser_state() return true end
    function e:laser_sweep() return true end
    function e:posed_legs() return true end
    function e:fk_reference_pose() return nil end
    function e:rear_footsteps() return true end
    function e:recoil() return true end
    function e:trigger() return true end
    function e:hide() self._hidden = true; return true end
    function e:show() self._hidden = false; return true end
    function e:run_event(name, ...)
      if name == "isHidden" then return self._hidden and 1 or 0 end
      return true
    end
    function e:post_event(name, ...) return true end
    function e:start_fx(cond) W.fx_calls[#W.fx_calls + 1] = { t = W.t, op = "start", cond = cond }; return true end
    function e:stop_fx(cond) W.fx_calls[#W.fx_calls + 1] = { t = W.t, op = "stop", cond = cond }; return true end
    function e:play_sound(s) W.sound_calls[#W.sound_calls + 1] = { t = W.t, sound = s }; return true end
    function e:tag(name)
      local tp = self._tags[name]
      if tp then return tp, self:axis().forward end
      return self:position(), self:axis().forward
    end
    function e:tag_frame(name)
      local pos, axis = self._tags[name], self:axis()
      if not pos then return nil end
      return pos, axis.forward, axis.left, axis.up
    end
    function e:bind_to_tag(master, tag)
      if not master._tags[tag] then return false end
      self._parent, self._bound_tag = master, tag
      return true
    end
    function e:fire(decl, origin, dir)
      W.projectiles[#W.projectiles + 1] = { t = W.t, decl = decl, origin = origin, dir = dir }
      local p = W:new_entity({class="idProjectile",def=decl,pos=type(origin)=="table" and origin or self._pos})
      p._owner = self
      return p
    end
    function e:launch(decl,origin,velocity)
      local p = self:fire(decl,origin,velocity)
      p:set_velocity(velocity)
      return p
    end
    function e:owner() return self._owner end
    function e:net_var(key) return (self._vars or {})[key] end
    function e:set_net_var(key,value) return W:set_entity_var(self,key,value) end
    function e:equip(item) self._item = item; return true,"right" end
    function e:fire_mode() return "AIFIREMODE_FIREWHENREADY" end
    function e:pull_trigger() return true end
    function e:release_trigger() return true end
    function e:weapon_ready() return true end
    function e:weapon_use() return true end
    function e:trigger_pulled() return false end
    function e:muzzle_on_target() return true end
    function e:wound_hides() return true end
    function e:wound_disables_hit_group() return true end
    function e:wound_damage_counts() return true end
    function e:wound_effect() return true end
    function e:wounds_open() return {} end
    function e:wound_open() return false end
    function e:eternal_interrupts() return true end
    function e:reset_motion_correction() return true end
    function e:spline_clear() return true end
    function e:flight_enabled(enabled)
      if enabled ~= nil then self._flight = enabled end
      if self._flight ~= nil then return self._flight end
      return self._fields["aiConstants.movement.defaultMovementMode"] == "AIMOVEMODE_AIR"
    end
    function e:flight_area() return 1 end
    function e:flight_bank() return 0.0 end
    function e:level_flight() return true end
    function e:find_position(p) return p or self:position() end
    function e:firing_position(t) return self:position() end
    function e:off_limits() return false end
    function e:detonate()
      self._detonations = (self._detonations or 0) + 1
      return true
    end
    function e:summon(def, tag, bound)
      local pos = self._tags[tag]
      if not pos then return nil, "missing summon tag" end
      local helper = W:new_entity({def=def, pos=pos, team=self:team()})
      if bound then helper._parent = self end
      self._child = helper
      W:call("spawn",helper)
      return helper
    end
    function e:remove()
      if self._removed then return true end
      self._removed = true; self._alive = false
      if W.dispatch then W:dispatch("entity_removed", nil, nil, self) end
      return true
    end
    function e:radius_damage() return true end

    self.ents[#self.ents + 1] = e
    if self.register then self:register(e,spec) end
    if self.dispatch then self:dispatch("entity_created", nil, nil, e) end
    return e
  end

  function W:install_globals()
    for name in pairs(loaded) do package.loaded[name] = nil end
    loaded = {}
    local self_w = self
    _G.on = hooks(self)
    -- Standalone fixture constructors. Product scripts construct vectors with physics.vec3.
    _G.Vec3, _G.Angles, _G.usercmd = values.vec, values.angles, values.usercmd
    _G.weapon, _G.entity, _G.player, _G.render = {}, {}, {}, {}
    _G.physics = {vec3=vec, angle_vectors=values.angle_vectors, to_angles=values.to_angles,
                  MASK_DEMON=0x00123095, MASK_SOLID=0x00100001, MASK_ALL=0xffffffff,
                  CONTENTS_PLAYER=0x00008000}
    _G.game = {difficulty=function() return 2 end, frame_time=function() return self_w.dt end}
    function game.frame() return self_w.frame end
    function game.real_time() return self_w.t end
    function game.is_paused() return self_w.paused == true end
    function game.set_paused(value) self_w.paused = value; return true end
    function game.time_scale() return self_w.scale or 1 end
    function game.set_time_scale(value) self_w.scale = value; return true end
    function game.state() return self_w.state end
    function game.set_state(value) self_w.state = value; return true end
    local scores = {}
    function game.team_score(team) return scores[team] or 0 end
    function game.set_team_score(team,score) scores[team] = score; return true end
    function game.add_team_score(team,delta) return game.set_team_score(team,game.team_score(team)+delta) end
    _G.ai = {destructible=function(def,spec) self_w.destructibles[def]=spec; return true end}
    self_w.destructibles = {}
    _G.anim = {pose_program=function(...) return {...} end}
    local bots = {}
    _G.bot = {}
    function bot.add(def)
      local ply = self_w:new_entity({def=def or "bot",class="idPlayer",is_player=true})
      local client = #player.all()-1
      bots[client] = ply
      return true,client
    end
    function bot.remove(client)
      for index,ply in pairs(bots) do
        if client == nil or client == index or client == ply then
          bots[index] = nil
          return ply:remove()
        end
      end
      return false
    end
    _G.audio, _G.ui, _G.hud, _G.draw3d, _G.snapmap, _G.events = {}, {}, {}, {}, {}, {}
    -- No engine event metadata is loaded in the headless world.
    function events.info(name) return nil end
    _G.enum = function(name)
      local result = {}
      if name == "contentMask_t" then
        for k,v in pairs(physics) do if k:match("^MASK_") then result[k]=v end end
      end
      return result
    end
    _G.native = function(name) return name end
    -- Like decl():name(), the single-mod world uses unqualified names.
    function ui.hud_material(name) return decl("material",name):name() end
    _G.text = function(key) return key end
    _G.platform = function() return {renderer="mock",language="english"} end
    local function scope(limit)
      local data = {}
      return {
        get=function(_,k,default) if data[k] == nil then return default end; return data[k] end,
        set=function(_,k,v) data[k] = v; return true end,
        remove=function(_,k) local found = data[k] ~= nil; data[k] = nil; return found end,
        keys=function() local keys={}; for k in pairs(data) do keys[#keys+1]=k end; table.sort(keys); return keys end,
        usage=function() return #jenc(data),limit end,
      }
    end
    _G.store = {mod=scope(262144),map=scope(65536),player=scope(65536)}
    local function bindings()
      local data = {}
      return {get=function(k) return data[k] end, set=function(k,v) data[k]=v; return true end}
    end
    _G.console, _G.vars, _G.fsm = bindings(),bindings(),{}
    for _,kind in ipairs({"state","transition","condition","snippet"}) do fsm[kind]=bindings().set end
    local commands = {}
    function console.command(name,fn) commands[name]=fn; return true end
    function console.variable(name,value)
      if console.get(name) == nil then console.set(name,value) end
      return true
    end
    function console.run(line)
      local cmd,args = line:match("^(%S+)%s*(.*)")
      if not commands[cmd] then return false end
      commands[cmd](args)
      return true
    end
    function vars.fire(name,activator) self_w:dispatch("signal",name,nil,nil,activator); return true end
    ui.is_paused = game.is_paused
    function snapmap.node(name) return {name=name,fire=function() return true end} end
    local hidden = {}
    function ui.hide_widget(name,value) hidden[name]=value~=false; return true end
    function ui.measure_text(text,opts)
      local scale = opts and opts.scale or 1
      return #text*8*scale,16*scale
    end
    local function draw(...) self_w.draws[#self_w.draws+1] = {...}; return true end
    self_w.draws = {}
    for name in ("rect outline bar image image_rot line circle arc text movie"):gmatch("%S+") do hud[name]=draw end
    hud.width,hud.height = 1280,720
    draw3d.line,draw3d.box,draw3d.sphere,draw3d.arrow = draw,draw,draw,draw
    render.draw_beam,render.project_decal = draw,draw
    self_w.weapon_spread_responses = {}
    weapon.set_weapon_spread_response = function(weapon, span, ticks, rate, threshold)
      assert(type(weapon) == "string" and type(span) == "number" and span >= 0)
      assert(math.type(ticks) == "integer" and ticks >= 0)
      assert((rate == nil and threshold == nil) or (type(rate) == "number" and rate >= 0
              and type(threshold) == "number" and threshold >= 0))
      self_w.weapon_spread_responses[weapon] = {span = span, ticks = ticks, rate = rate, threshold = threshold}
      return true
    end
    self_w.first_person_weapon_tracers = {}
    weapon.set_first_person_weapon_tracers = function(weapon, visible)
      assert(type(weapon) == "string" and #weapon > 0 and type(visible) == "boolean")
      self_w.first_person_weapon_tracers[weapon] = visible
      return true
    end
    function weapon.weapon_spread_response(name) return self_w.weapon_spread_responses[name] end
    function weapon.first_person_weapon_tracers(name) return self_w.first_person_weapon_tracers[name] ~= false end
    _G.now = function() return self_w.t end
    _G.clock = now
    function entity.all(opts)
      if type(opts) == "string" then opts = {class=opts} end
      opts = opts or {}
      local out = {}
      for _,e in ipairs(self_w.ents) do
        local kind = e:class():sub(3):lower():gsub("%d+$","")
        if e:exists() and (not opts.def or opts.def == e:definition())
            and (not opts.class or opts.class == e:class() or opts.class == kind or opts.class == "entity")
            and (not opts.tag or e._tags[opts.tag]) then out[#out+1]=e end
      end
      return out
    end
    function player.all(opts)
      local out = {}
      for _,e in ipairs(self_w.ents) do
        if e._is_player and e:exists() then
          if not opts or opts.alive == nil or opts.alive == e:alive() then out[#out+1] = e end
          if opts and opts.local_only then break end
        end
      end
      return out
    end
    function player.local_player() return player.all({local_only=true})[1] end
    -- The simulator runs a solo host. A remote send succeeds without wire traffic.
    local listeners = {}
    local host = {
      index=function() return -1 end, is_host=function() return true end, player=player.local_player,
      name=function() return "local" end, ping=function() return 0 end,
      slot=function() return 0 end, team=function() return nil end, voice_state=function() return nil end,
    }
    local function watch(registry, key, handler)
      assert(type(key) == "string" and #key > 0 and #key <= 64)
      assert(type(handler) == "function")
      local hook = { handler = handler }
      function hook:remove() local ok = self.handler ~= nil; self.handler = nil; return ok end
      registry[key] = registry[key] or {}
      table.insert(registry[key], hook)
      return hook
    end
    local function set_var(values, registry, key, value, ...)
      if values[key] ~= value then
        values[key] = value
        for _,hook in ipairs(registry[key] or {}) do
          if hook.handler then hook.handler(...) end
        end
      end
      return true
    end
    local shared, watchers = {}, {}
    function on.net_var(e,key,handler)
      e._var_hooks = e._var_hooks or {}
      return watch(e._var_hooks,key,handler)
    end
    function self_w:set_entity_var(e,key,value)
      e._vars = e._vars or {}
      return set_var(e._vars,e._var_hooks or {},key,value,e,value,key)
    end
    _G.net = {
      is_admin = function() return true end,
      peer = function(idx) if idx == -1 then return host end end,
      peers = function() return {host} end,
      peer_count = function() return 1 end,
      var = function(key) return shared[key] end,
      set_var = function(key,val) return set_var(shared,watchers,key,val,val,key) end,
      on_var = function(key,handler) return watch(watchers,key,handler) end,
      realm = function() return "server" end,
      is_host = function() return true end,
      is_client = function() return self_w.client == true end,
      is_multiplayer = function() return false end,
      local_peer = function() return -1 end,
      player_peer = function(ply)
        if ply and ply == player.local_player() then return -1 end
        return nil
      end,
      on = function(channel,handler) return watch(listeners,channel,handler) end,
      send = function(target, channel, ...)
        if type(channel) ~= "string" or #channel == 0 or #channel > 64 then return false end
        if type(target) == "table" then
          target = target == host and -1 or net.player_peer(target)
          if target == nil then return false end
        end
        if target == "local" or target == "all" or target == -1 then
          for _, hook in ipairs(listeners[channel] or {}) do
            if hook.handler then
              local args = table.pack(...)
              args[args.n+1] = channel
              hook.handler(-1,table.unpack(args,1,args.n+1))
            end
          end
          return true
        end
        return target == nil or target == "remote" or
               (math.type(target) == "integer" and target >= 0 and target <= 15)
      end,
    }
    function net.send_all(channel,...) return net.send("all",channel,...) end
    function net.send_host(channel,...) return net.send("local",channel,...) end
    function net.show_message(_,msg) self_w.logs[#self_w.logs+1]=msg; return true end
    local function timer(delay,fn,repeat_delay)
      local tm = {at=self_w.t+delay,fn=fn,interval=repeat_delay}
      function tm:active() return self.fn ~= nil end
      function tm:cancel() local active=self:active(); self.fn=nil; return active end
      table.insert(self_w.timers,tm)
      return tm
    end
    _G.after = function(delay,fn) return timer(delay,fn) end
    _G.every = function(delay,fn) return timer(delay,fn,delay) end
    _G.owns = function() end
    _G.uses = function() end
    _G.warn = function(msg) table.insert(self_w.logs,tostring(msg)) end
    local function point(p) return p._pos and p:position() or vec(p) end
    function physics.trace(a,b,opts)
      assert(opts == nil or type(opts) == "table", "trace needs options")
      if not self_w.los_blocked then return nil end
      local mid = (point(a)+point(b)) * 0.5
      return {fraction=0.5, position=mid, pos=mid, point=mid, normal=vec(0,0,1)}
    end
    function physics.ground_below(p) p=point(p); return vec(p.x,p.y,0) end
    function physics.mask(name)
      if math.type(name) == "integer" then return name end
      assert(type(physics[name]) == "number", "unknown mask")
      return physics[name]
    end
    function physics.is_on_ground(e) return e:is_on_ground() end
    function physics.entities_near(center,radius)
      local p,out = point(center),{}
      for _,e in ipairs(entity.all()) do
        if p:distance(e._pos) <= radius then table.insert(out,e) end
      end
      table.sort(out,function(a,b) return p:distance(a._pos) < p:distance(b._pos) end)
      return out
    end
    function physics.box_contains(lo,hi,p)
      return p.x>=lo.x and p.x<=hi.x and p.y>=lo.y and p.y<=hi.y and p.z>=lo.z and p.z<=hi.z
    end
    function physics.boxes_intersect(a,b,c,d)
      return a.x<=d.x and b.x>=c.x and a.y<=d.y and b.y>=c.y and a.z<=d.z and b.z>=c.z
    end
    function physics.overlap_box(center,half,opts)
      opts = opts or {}
      local p,out,skip = point(center),{},{}
      local ignore = opts.ignore or (center._pos and center) or {}
      if ignore._pos then skip[ignore]=true else for _,e in ipairs(ignore) do skip[e]=true end end
      for _,e in ipairs(entity.all()) do
        local d = e:position()-p
        local lo,hi = e:bounds()
        if not skip[e] and physics.boxes_intersect(d+lo,d+hi,-vec(half),half) then
          table.insert(out,e)
          if #out >= (opts.max_results or 256) then break end
        end
      end
      return out
    end
    function physics.noting() return false end
    function physics.note(msg) if physics.noting() then table.insert(self_w.logs,msg) end end
    _G.decl = function(typ,name)
      return {type=function() return typ end,name=function() return name end}
    end
    function entity.spawn(def,pos,yaw,opts)
      if type(yaw) == "table" then opts,yaw = yaw,nil end
      opts = opts or {}
      if opts.angles then yaw = vec(opts.angles).y else yaw = opts.yaw or yaw end
      local e = self_w:new_entity({class="idEntity",def=def,pos=vec(pos),yaw=yaw,fields=opts.args})
      self_w:call("spawn",e)
      return e
    end
    function render.play_effect(target,where,direction,opts)
      if type(target) == "table" then return target:start_fx(where) end
      table.insert(self_w.fx_calls,{t=self_w.t,op="play_effect",name=target})
      local effect = self_w:new_entity({class="idEntityFx",def=target,pos=point(where)})
      effect._owner = (opts or type(direction)=="table" and direction or {}).owner
      return effect
    end
    function render.stop_effect(e,condition)
      if condition then return e:stop_fx(condition) end
      table.insert(self_w.fx_calls,{t=self_w.t,op="stop_effect"})
      return e:remove()
    end
    function render.move_effect(e,pos) return e:set_position(pos) end
    function render.end_effects_at_once(effect)
      self_w.immediate_fx = self_w.immediate_fx or {}
      self_w.immediate_fx[effect or "*"] = true
      return true
    end
    function weapon.radius_damage(pos,damage,attacker)
      table.insert(self_w.fx_calls,{t=self_w.t,op="radius_damage",pos=pos,damage=damage,attacker=attacker})
      return true
    end
    function weapon.explode(pos,damage,effect,attacker)
      weapon.radius_damage(pos,damage,attacker)
      if effect then return render.play_effect(effect,pos,{owner=attacker}) end
    end
    -- Simulation helpers for fixtures. Emitted scripts must use the product spellings.
    entity.players,entity.local_player,entity.near = player.all,player.local_player,physics.entities_near
    entity.damage = function(e,...) return e:damage(...) end
    entity.damage_hit = function(e,opts) return e:damage_hit(opts) end
    entity.explode = weapon.explode
    function audio.play_at(shader,pos)
      local handle = {playing=true,pos=vec(pos)}
      function handle:stop() self.playing=false; return true end
      function handle:is_playing() return self.playing end
      function handle:position() return self.pos end
      function handle:is_audible() return self.playing end
      function handle:volume() return self.db or 0 end
      function handle:pitch() return self.rate or 1 end
      function handle:set_volume(db) self.db=db; return true end
      function handle:set_pitch(rate) self.rate=rate; return true end
      function handle:set_position(p) self.pos=vec(p); return true end
      table.insert(self_w.sound_calls,{t=self_w.t,sound=shader})
      return handle
    end
    local voices = {}
    local function voice(name,opts)
      local id = #voices+1
      voices[id] = {name=name,options=opts}
      table.insert(self_w.sound_calls,{t=self_w.t,sound=name,voice=id})
      return true,id
    end
    audio.play_speech,audio.speak,audio.post_event = voice,voice,voice
    function audio.is_voice_playing(id) return not not voices[id] end
    function audio.stop_voice(id)
      if not voices[id] then return false end
      voices[id] = false
      return true
    end
  end

  function W:step(dt, actors)
    self.frame = self.frame + 1
    self.t,self.dt = self.t + dt,dt
    local pending = self.timers
    self.timers = {}
    for _,tm in ipairs(pending) do
      if tm.fn and self.t >= tm.at then
        local ok,err = pcall(tm.fn)
        if not ok then self.errors[#self.errors+1] = {t=self.t,event="timer",err=tostring(err)} end
        if ok and tm.interval then tm.at = self.t + tm.interval else tm.fn=nil end
      end
      if tm.fn then table.insert(self.timers,tm) end
    end
    for _, e in ipairs(actors or {}) do
      if e._alive then
        -- advance via -> dest anim after 0.35s so clips complete deterministically
        if e._anim_next and (self.t - e._anim_t) >= 0.35 then
          e._anim = e._anim_next
          e._anim_next = nil
        end
        -- step toward move goal at 240 u/s
        if e._move_goal and not e._held then
          local d = vsub(e._move_goal, e._pos)
          if not e:flight_enabled() then d.z = 0 end
          local dist = vlen(d)
          local step_d = 240 * dt
          if dist <= math.max(step_d, 16) then
            e._pos.x, e._pos.y = e._move_goal.x, e._move_goal.y
            e._pos.z = e._pos.z + d.z
            e._move_done = true
          else
            e._pos.x = e._pos.x + (d.x / dist) * step_d
            e._pos.y = e._pos.y + (d.y / dist) * step_d
            e._pos.z = e._pos.z + (d.z / dist) * step_d
          end
        end
        self:call("think", e, dt)
      end
    end
  end

  return W
end

-- Each co-op peer loads its own copy of these closures into a private Lua environment.
if ... == "world_factory" then return World end
local exercise = dofile(here .. "enemy_contract.lua")

-- Built-in Scenario 1: Shared Enemy SDK Contract Suite (enemy_status, enemy_archetype, enemy_target, enemy_snapmap, enemy_probe JSONL)
local function run_sdk_contract()
  local W = World.new()
  W:install_globals()
  local status = require("enemy_status")
  local arch = require("enemy_archetype")
  local social = require("enemy_target")
  local snapmap = require("enemy_snapmap")
  local probe = require("enemy_probe")

  local checks = {}
  local function chk(name, cond, detail)
    checks[#checks + 1] = { name = name, ok = cond == true, detail = detail }
  end

  local A = {
    now = function() return W.t end,
    position = function(e) return e:position() end,
    forward = function(e) return e:axis().forward end,
    alive = function(e) return e:alive() end,
    enemy = function(e) return e:enemy() end,
    set_enemy = function(e, t) return e:set_enemy(t) end,
    relations = function(e) return e:relations() end,
    distance = function(e, other) return e:distance(other) end,
    can_see = function(e, other) return e:can_see(other) end,
    engine_pain = function(e) return e._engine_pain == true end,
    move_to = function(e, p) return e:move_to(p) end,
    move_to_entity = function(e, t) return e:move_to_entity(t) end,
    stop = function(e) return e:stop() end,
  }
  snapmap.install(A)

  -- 1. enemy_status: native_control, reserved reactions, electricity/freeze/stun timers, cooldowns
  local d1 = W:new_entity({ def = "ai/test/status", pos = { x = 0, y = 0, z = 0 } })
  chk("status_initial_can_attack", status.can_attack(A, d1))
  chk("status_reserved_stagger", status.is_reserved_native("PAIN_STAGGER_VULNERABLE"))
  chk("status_not_reserved_twitch", not status.is_reserved_native("PAIN_TWITCH"))
  status.apply(d1, "electricity", 2.0, W.t)
  chk("status_electricity_blocks_attack", not status.can_attack(A, d1))
  W.t = 2.5
  chk("status_electricity_expires", status.can_attack(A, d1))
  d1._engine_pain = true
  chk("status_native_pain_blocks_attack", not status.can_attack(A, d1))
  d1._engine_pain = false
  d1._fields["aiVolatile.playingSync"] = true
  chk("status_sync_blocks_attack", not status.can_attack(A, d1))
  d1._fields["aiVolatile.playingSync"] = false
  status.set_cooldown(d1, "falter", 3.0, W.t)
  chk("status_cooldown_active", status.on_cooldown(d1, "falter", W.t + 1.0))
  chk("status_cooldown_expired", not status.on_cooldown(d1, "falter", W.t + 3.5))

  -- 2. enemy_archetype: ambush_stationary (hidden -> emerging -> active -> retracting -> hidden)
  local phases = {}
  local ctrl = arch.ambush_stationary(A, {
    emerge_radius = 300, retract_radius = 600, retract_delay = 2.0,
    emerge_duration = 0.5, retract_duration = 0.5,
    hidden_anim = "hidden_idle", entrance_anim = "emerge", idle_anim = "combat_idle", exit_anim = "retract",
    on_phase = function(_, a, b) phases[#phases + 1] = a .. "->" .. b end,
  })
  local tent = W:new_entity({ def = "ai/test/tentacle", pos = { x = 0, y = 0, z = 0 } })
  local p1 = W:new_entity({ def = "player", class = "idPlayer", is_player = true, pos = { x = 800, y = 0, z = 0 } })
  ctrl:spawn(tent)
  chk("ambush_starts_hidden", ctrl:is_hidden(tent))
  ctrl:tick(tent, p1)
  chk("ambush_stays_hidden_when_far", ctrl:is_hidden(tent))
  p1:place({ x = 200, y = 0, z = 0 })
  ctrl:tick(tent, p1)
  chk("ambush_emerges_when_close", ctrl:state(tent).phase == "emerging")
  W.t = W.t + 0.6
  ctrl:tick(tent, p1)
  chk("ambush_reaches_active", ctrl:is_active(tent))
  p1:place({ x = 900, y = 0, z = 0 })
  ctrl:tick(tent, p1)
  W.t = W.t + 2.5
  ctrl:tick(tent, p1)
  chk("ambush_retracts_after_delay", ctrl:state(tent).phase == "retracting")
  W.t = W.t + 0.6
  ctrl:tick(tent, p1)
  chk("ambush_returns_hidden", ctrl:is_hidden(tent))

  -- 3. Co-op / bot / multi-demon social targeting (enemy_target + enemy_snapmap)
  local p2 = W:new_entity({ def = "player2", class = "idPlayer", is_player = true, pos = { x = 150, y = 0, z = 0 } })
  local bot = W:new_entity({ def = "bot", class = "idAI2", pos = { x = 400, y = 0, z = 0 } })
  local d2 = W:new_entity({ def = "ai/test/coop", pos = { x = 0, y = 0, z = 0 } })
  d2._relations = {
    { entity = p1, respect = "peer", emotion = "hate", awareness = "confirmed", distance = 900 },
    { entity = p2, respect = "peer", emotion = "hate", awareness = "confirmed", distance = 150 },
    { entity = bot, respect = "peer", emotion = "neutral", awareness = "confirmed", distance = 400 },
  }
  local picked = snapmap.acquire(A, d2)
  chk("coop_picks_nearest_hostile", picked == p2)
  -- Move p1 closer than p2 by > 128u -> switches target deterministically
  p1:place({ x = 100, y = 0, z = 0 })
  p2:place({ x = 350, y = 0, z = 0 })
  d2._relations[1].distance = 100
  d2._relations[2].distance = 350
  local switched = snapmap.acquire(A, d2)
  chk("coop_switches_to_closer_hostile", switched == p1)

  -- 4. SnapMap defend clamping & Follow order override
  local placed = W:new_entity({
    def = "placeable", class = "idPlaceableSnapAIEncounter",
    fields = {
      entity = d2, spawnBehavior = "SNAP_AI_SPAWN_BEHAVIOR_DEFEND",
      staggerEnabled = false, onlyDieFromGK = true,
      ["encounterMods.healthMod"] = 1.5, ["encounterMods.damageMod"] = 2.0,
    },
  })
  local _ = placed
  local pol = status.policy(d2)
  chk("snapmap_policy_gk_only", pol.glory_kill_only == true and pol.stagger_enabled == false)
  A.move_to(d2, { x = 1000, y = 0, z = 0 })
  chk("snapmap_defend_clamps_512", d2._move_goal and math.abs(d2._move_goal.x - 512) < 1e-3)

  -- 5. enemy_probe JSONL structured output
  local captured = {}
  local wrapped = probe.wrap_json({
    spawn = function() end, think = function() end, damage = function() end,
    pain = function() end, death = function() end, projectile = function() end, frame = function() end,
  }, { every = 0.0, print = function(line) captured[#captured + 1] = line end })
  wrapped.spawn(d1)
  wrapped.think(d1, 0.05)
  wrapped.pain(d1, "PAIN_STAGGER_VULNERABLE", 500, p1)
  wrapped.death(d1)
  chk("probe_json_emits_4_records", #captured == 4 and captured[1]:find("^PROBE_JSON ") ~= nil)

  -- A plain class must pass the same matrix even without a pack on disk.
  local world = World.new()
  world:install_globals()
  local enemy = require("enemy")
  local matrix = {}
  local spec = {frame_events = {"extra", "extra", "blackboard"},
                frame = function(e) e._frames = (e._frames or 0) + 1 end}
  enemy.class(spec):bind("test/actor")
  local ok, err = pcall(exercise, world, enemy, "test/actor", spec, matrix)
  for _, name in ipairs(matrix) do chk(name, true) end
  if not ok then chk("actor matrix", false, tostring(err)) end
  local parents = dofile(here .. "archetype_contract.lua")
  local tested, failure = pcall(parents, world, enemy, chk)
  if not tested then chk("archetype matrix", false, tostring(failure)) end
  for _, failure in ipairs(world.errors) do chk(failure.event, false, failure.err) end

  local passed = 0
  for _, c in ipairs(checks) do if c.ok then passed = passed + 1 end end
  return {
    suite = "sdk_contract",
    ok = passed == #checks,
    passed = passed,
    total = #checks,
    checks = checks,
    ambush_phases = phases,
  }
end

-- Built-in Scenario 2: Emitted Mod Headless Parity Suite (loads all top-level scripts/*.lua!)
local function run_mod_parity(mod_dir, entries, target_def, expect_enemy, client)
  local W = World.new()
  W.client = client
  W:install_globals()
  local specs = {}
  intercept = function(sdk)
    local bind = sdk.bind
    sdk.bind = function(def, spec)
      local copy = {}
      for key, value in pairs(spec or {}) do copy[key] = value end
      specs[def] = copy
      if not client then
        local frame = copy.frame
        copy.frame = function(e, ...)
          e._frames = (e._frames or 0) + 1
          if frame then return frame(e, ...) end
        end
      end
      return bind(def, copy)
    end
  end
  local list = (#entries > 0) and entries or { mod_dir .. "/scripts/main.lua" }
  local load_errors = {}
  local loaded_files = {}
  for _, entry_path in ipairs(list) do
    local f = io.open(entry_path, "rb")
    if not f then
      load_errors[#load_errors + 1] = { file = entry_path, err = "missing file" }
    else
      local src = f:read("a")
      f:close()
      local chunk, lerr = load(src, "@" .. entry_path, "t")
      if not chunk then
        load_errors[#load_errors + 1] = { file = entry_path, err = "compile error: " .. tostring(lerr) }
      else
        local ok_run, rerr = pcall(chunk)
        if not ok_run then
          load_errors[#load_errors + 1] = { file = entry_path, err = "load error: " .. tostring(rerr) }
        else
          loaded_files[#loaded_files + 1] = entry_path
        end
      end
    end
  end
  intercept = nil
  local sdk = package.loaded.enemy
  if #load_errors > 0 then
    return { suite = "mod_parity", ok = false, loaded = #loaded_files, load_errors = load_errors }
  end

  local defs = {}
  local function failure(msg) return {suite="mod_parity", ok=false, error=msg} end
  for d, count in pairs(W.brains) do
    if client then return failure("client registered on.enemy for " .. d) end
    if not specs[d] or count ~= 1 then return failure("expected one enemy.bind for " .. d) end
    defs[#defs + 1] = d
  end
  for d, count in pairs(W.thinkers) do
    if specs[d] or CFG.ai[d] then
      local expected = 1
      if client then expected = specs[d] and specs[d].client and specs[d].client.think and 1 or 0 end
      if count ~= expected then return failure("unexpected thinker for " .. d) end
    end
  end
  if client then return {ok=true, loaded=#loaded_files, server_brains=0} end
  if #defs > 0 then
    for d in pairs(CFG.ai) do
      if not specs[d] or not W.brains[d] then return failure("unbound AI entityDef " .. d) end
    end
  end
  if target_def and not specs[target_def] then return failure("unbound target " .. target_def) end
  table.sort(defs)
  local pick_def = target_def or defs[1]
  if not pick_def then
    if expect_enemy then
      return { suite = "mod_parity", ok = false, error = "mod registered zero entityDefs" }
    end
    -- the folder carries no AI entity and its scripts bind none: the mod has no enemy, and its scripts loading
    -- with no error is all this suite has to say of it
    return { suite = "mod_parity", ok = true, no_enemy = true, loaded = #loaded_files }
  end

  -- Probe actual bindings in a fresh encounter. The large actor's
  -- origin is already in firing range while its collision box touches.
  local function combat_checks(def, checks)
    local spec = specs[def]
    local arch = spec.archetype
    local rows = spec.attacks or (arch and arch.spec and arch.spec.attacks)
    if not rows then return end
    local summon, ranged, contact
    for _, a in ipairs(rows) do
      if a.kind=="summon" then summon=a end
      if a.kind=="projectile" or a.kind=="custom" then ranged=true end
      if a.kind=="melee" and (a.hull or spec.rotate_attacks) and not a.when and not a.phase and (a.min_range or 0)==0 then contact=a end
    end
    local function check(name, ok)
      assert(ok, def .. ": " .. name)
      checks[#checks+1]=name
    end
    local function trial(distance)
      local e = W:new_entity({def=def,team="TEAM_TWO",hp=1500,max_hp=1500})
      local foe = W:new_entity({def="player",class="idPlayer",is_player=true,team="TEAM_ONE",
                                pos={x=distance,y=0,z=0},hp=1500,max_hp=1500})
      e._relations={{entity=foe,respect="peer",emotion="hate",awareness="confirmed",distance=distance}}
      W:call("spawn",e)
      return e,foe
    end
    if contact and ranged and not spec.death_damage then
      local e = trial(160)
      function e:bounds() return physics.vec3(-128,-100,0),physics.vec3(128,100,200) end
      W:step(.05,{e})
      local fighter = sdk.state(e).fighter
      check("hull melee priority",fighter.action and fighter.action.attack.kind=="melee")
      e._alive=false
      W:call("death", e)
      check("fatal interrupt",not fighter.action and (not spec.death_anim or e._anim==spec.death_anim))
      W:call("remove", e)
    end
    if spec.rotate_attacks then
      local e = trial(400)
      local fighter = sdk.state(e).fighter
      for _=1,60 do
        W:step(.05,{e})
        if fighter.action then break end
      end
      check("active before death",fighter.action)
      e._alive=false
      W:call("death",e)
      check("death cancels action",not fighter.action and (not spec.death_anim or e._anim==spec.death_anim))
      W:call("remove",e)
    end
    if summon and (summon.priority or spec.rotate_attacks) and summon.tag and not summon.phase then
      local e, foe = trial(600)
      local flying = specs[summon.decl].archetype.kind=="flight"
      e._tags[summon.tag] = physics.vec3(-650,0,flying and 220 or 0)
      for _=1,120 do
        W:step(.05,{e})
        if e._child then break end
      end
      local h = e._child
      check("summon seed",h and h:enemy()==foe and #h._relations==0)
      W:step(.05,{h})
      check("summon first think",sdk.state(h).target==foe and h._move_goal)
      for _=1,8 do W:step(.05,{h}) end
      check("summon pursuit",h:position().x > -650 and (not flying or h:position().z < 220))
      for _=1,180 do
        W:step(.05,{h})
        if foe._last_hit then break end
      end
      check("summon contact",foe._last_hit and foe._last_hit.attacker==h)
      foe:set_team(h:team())
      W:step(.05,{h})
      check("summon releases friendly",sdk.state(h).target~=foe)
      W:call("remove",e)
      W:call("remove",h)
    end
    if arch and arch.kind == "stationary" then
      local e = W:new_entity({def=def,team="TEAM_TWO",pos={x=0,y=0,z=0.25},hp=500,max_hp=500})
      e._relations = {}
      W:call("spawn",e)
      W:step(.05,{e})
      check("stationary idle park",(e._reclaims or 0)>=1 and (e._position_writes or 0)==0 and not e._move_goal)
      W:call("remove",e)
    end
  end

  local results = {}
  local defs_to_test = target_def and { target_def } or defs
  for _, def in ipairs(defs_to_test) do
    W.errors = {}
    W.anim_changes = {}
    W.moves = {}
    W.projectiles = {}
    W.pain_requests = {}
    W.fx_calls = {}
    W.los_blocked = false

    local arch = specs[def].archetype
    local air = arch and arch.kind == "flight" and (specs[def].attacks or (arch.spec and arch.spec.attacks))
    local demon = W:new_entity({ def = def, pos = { x = 0, y = 0, z = 0 }, monster_type = "AI_MONSTER_SUPERHEAVY",
      fields = air and {["aiConstants.movement.defaultMovementMode"]="AIMOVEMODE_AIR"} or {} })
    local p1 = W:new_entity({ def = "player1", class = "idPlayer", is_player = true, pos = { x = 600, y = 0, z = 0 } })
    local p2 = W:new_entity({ def = "player2", class = "idPlayer", is_player = true, pos = { x = 1200, y = 0, z = 0 } })
    demon._relations = {
      { entity = p1, respect = "peer", emotion = "hate", awareness = "confirmed", distance = 600 },
      { entity = p2, respect = "peer", emotion = "hate", awareness = "confirmed", distance = 1200 },
    }
    demon:set_enemy(p1)

    W:call("spawn", demon)
    -- Phase 1: Far -> Mid -> Melee sweep (3.0s at 20 Hz)
    for i = 1, 20 do W:step(0.05, { demon }) end
    p1:place({ x = 280, y = 0, z = 0 })
    demon._relations[1].distance = 280
    for i = 1, 20 do W:step(0.05, { demon }) end
    p1:place({ x = 100, y = 0, z = 0 })
    demon._relations[1].distance = 100
    for i = 1, 20 do W:step(0.05, { demon }) end
    -- Phase 2: Co-op target switch (p2 moves closer)
    p2:place({ x = 90, y = 0, z = 0 })
    p1:place({ x = 900, y = 0, z = 0 })
    demon._relations[1].distance = 900
    demon._relations[2].distance = 90
    for i = 1, 15 do W:step(0.05, { demon }) end
    -- Phase 3: LOS occlusion + recovery
    W.los_blocked = true
    for i = 1, 10 do W:step(0.05, { demon }) end
    W.los_blocked = false
    for i = 1, 10 do W:step(0.05, { demon }) end
    -- Phase 4: Damage + Pain + Stagger + Death + Remove interrupts
    W:call("damage", demon, { amount = 150, damage = "damage/player/har", attacker = p2, inflictor = p2 })
    W:call("pain", demon, "PAIN_TWITCH", 150, p2)
    for i = 1, 6 do W:step(0.05, { demon }) end
    W:call("pain", demon, "PAIN_STAGGER_VULNERABLE", 500, p2)
    for i = 1, 6 do W:step(0.05, { demon }) end
    demon._alive = false
    W:call("death", demon)
    W:call("remove", demon)

    local matrix = {}
    local ok, err = pcall(combat_checks, def, matrix)
    if ok then ok, err = pcall(exercise, W, sdk, def, specs[def], matrix) end
    if not ok then W.errors[#W.errors+1] = {event="contract", err=tostring(err)} end
    results[#results + 1] = {
      matrix = matrix, def = def,
      ok = #W.errors == 0,
      errors = W.errors,
      anim_changes = #W.anim_changes,
      moves = #W.moves,
      projectiles = #W.projectiles,
      fx_calls = #W.fx_calls,
      pain_requests = #W.pain_requests,
      final_enemy_switched = (demon:enemy() == p2),
    }
  end

  local all_ok = true
  for _, r in ipairs(results) do if not r.ok then all_ok = false end end
  return {
    suite = "mod_parity",
    ok = all_ok,
    defs = defs,
    results = results,
  }
end

local out = { mode = CFG.mode }
if CFG.mode == "coop" then
  local ok,result = pcall(dofile(here.."coop_contract.lua"),CFG,here)
  out.coop = ok and result or {ok=false,error=tostring(result)}
  out.ok = out.coop.ok
elseif CFG.mode == "world" then
  out.sdk = run_sdk_contract()
  local ok,result = pcall(dofile(here.."world_contract.lua"),World,CFG,vec)
  out.mod = ok and result or {ok=false,error=tostring(result)}
  out.ok = out.sdk.ok and out.mod.ok
elseif CFG.mode == "mod" then
  out.sdk = run_sdk_contract()
  out.mod = run_mod_parity(CFG.mod, CFG.entries, CFG.def, CFG.expect_enemy)
  if CFG.expect_enemy or out.mod.defs then
    out.client = run_mod_parity(CFG.mod, CFG.entries, CFG.def, CFG.expect_enemy, true)
  end
  out.ok = out.sdk.ok and out.mod.ok and (not out.client or out.client.ok)
else
  out.sdk = run_sdk_contract()
  out.ok = out.sdk.ok
end

print("SIM_RESULT " .. jenc(out))
os.exit(out.ok and 0 or 1)
