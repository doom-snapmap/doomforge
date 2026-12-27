-- A thrown actor stays attached until its release frame. Spit actors launch immediately.
local M = {}
local units = require("units").UNITS_PER_METRE
local effects = require("darkages_fx")

local function sub(a, b) return {x=a.x-b.x, y=a.y-b.y, z=a.z-b.z} end
local function dot(a, b) return a.x*b.x + a.y*b.y + a.z*b.z end
local function length(a) return math.sqrt(dot(a, a)) end
local function scale(a, n) return {x=a.x*n, y=a.y*n, z=a.z*n} end

local function formation(owner, child, radius)
  local p, axis, q = owner:position(), owner:axis(), child:position()
  if not p or not q or not axis then return end
  local delta = sub(q, p)
  local size = length(delta)
  if size > 0 and size < radius then delta = scale(delta, radius/size) end
  return {dot(delta, axis.forward), dot(delta, axis.left), dot(delta, axis.up)}
end

local function follow(child, s)
  local owner = s.owner
  if not owner:alive() then return end
  local p, axis = owner:position(), owner:axis()
  if not p or not axis then return end
  local goal = {}
  for _, n in ipairs({"x", "y", "z"}) do
    goal[n] = p[n] + axis.forward[n]*s.offset[1] + axis.left[n]*s.offset[2] + axis.up[n]*s.offset[3]
  end
  if not s.goal or length(sub(goal,s.goal)) > s.profile.follow_radius then
    if child:move_to(goal, s.profile.follow_radius) then s.goal = goal end
  end
end

local function release_charge(child, s)
  if s.charging then return end
  local target = s.owner and s.owner:alive() and s.owner.enemy and s.owner:enemy()
  if target and require("enemy_target").hostile(child, target) then child:set_enemy(target) end
  local c = s.profile.flight[s.mode].charge
  local settings = {
    maxSpeed=c.maxSpeed*units, acceleration=c.acceleration*units,
    arrivalRadius=c.arrivalRadius*units, explosionRadius=c.explosionRadius*units,
    trackingDuration=c.trackingDuration, facingBasedTrackingDelay=c.facingBasedTrackingDelay,
    maxStuckTime=c.maxStuckTime, trackingAngle=c.trackingAngle
  }
  if child:configure_charge(settings) and child:release() then
    s.charging = true
    effects.dispatch(s.actor_fx, child, s.mode)
  end
end

local registered, children = {}, setmetatable({}, {__mode="k"})

-- One definition may be referenced by both a standalone tile and summoners.
local function bind_actor(def, profile, environment, mode)
  if registered[def] then return end
  local sdk = require("enemy")
  local model
  local function clear(child)
    local s = children[child]
    if s then
      effects.interrupt(s.fx,child)
      effects.interrupt(s.actor_fx,child)
      children[child] = nil
    end
  end
  sdk.class({
    helper = true, frame_events = {"darkages"},
    native_search = function(child)
      local s = children[child]
      return s and s.mode ~= "bound" and s.mode ~= "follow" and not s.owner
    end,
    bind = function()
      registered[def] = true
      if environment and environment.model_program then
        model = environment.model_program.bind(def, environment.now, environment.after, profile.effect_cues)
      end
    end,
    spawn = function(child)
      local s = children[child] or {profile=profile, mode=mode}
      children[child] = s
      s.fx = effects.new(s.profile.effect_cues, environment, model)
      s.actor_fx = effects.new(s.profile.effect_cues, environment, model, true)
      effects.dispatch(s.actor_fx, child, "spawn")
    end,
    think = function(child, dt, state)
      local s = children[child]
      if not s or state.claiming then return end
      if state.released then s.charging = nil; return end
      effects.check_animation(s.fx, child)
      effects.check_animation(s.actor_fx, child)
      if s.mode == "follow" then follow(child, s)
      elseif s.mode ~= "bound" and (state.target or s.owner) then release_charge(child, s) end
    end,
    suspend = function(child)
      local s = children[child]
      if s then s.goal, s.charging = nil, nil end
    end,
    frame = function(child, channel, args)
      if channel ~= "darkages" then return end
      local cue=args[1]=="effect" and args[2] or args[1] and args[1]:match("^effect:(.+)$")
      if cue and children[child] then effects.dispatch(children[child].fx,child,cue) end
    end,
    pain = function(child,kind,damage,attacker)
      if children[child] then effects.pain(children[child].fx,child,kind,attacker) end
    end,
    death = function(child,hit)
      local s = children[child]
      if s then
        effects.interrupt(s.actor_fx, child)
        effects.dispatch(s.actor_fx, child, "death", hit and hit.origin)
      end
      clear(child)
    end,
    remove = clear,
  }):bind(def)
end

function M.bind(data, environment)
  local direct = {}
  for _, event in pairs(data.events) do
    if event.action == "spit" then direct[event.actor] = "spit" end
  end
  for actor, path in pairs(data.entities) do
    bind_actor(assert(path:match("^entities/(.+)$")), data.profiles[actor], environment, direct[actor] or "rush")
  end
  return children
end

function M.bind_standalone(def, profile, environment)
  bind_actor(def, profile, environment, "rush")
end

function M.new(data, children)
  local sdk = require("enemy")
  local slots, rushing, held = {}, {}, nil
  local reported = {}

  local function alive(child)
    return child and child:alive()
  end

  local function clear_hand()
    if alive(held) and not sdk.phase.busy(held) then held:remove() end
    held = nil
  end

  local function count()
    local n = 0
    for i = 1, #data.tags do
      if alive(slots[i]) then n = n + 1 else slots[i] = nil end
    end
    return n
  end

  local function is_rushing()
    local active=false
    for child in pairs(rushing) do
      if alive(child) then active=true else rushing[child]=nil end
    end
    return active
  end

  local function spawn(owner, actor, tag, bound, axis)
    local child, why = owner:summon(assert(data.entities[actor]:match("^entities/(.+)$")), tag, bound, axis ~= false)
    if child then
      local s = children[child] or {}
      s.owner, s.profile, s.mode = owner, data.profiles[actor], bound and "bound" or "spit"
      children[child] = s
      if bound then sdk.own(owner, child); child:stop() end
    elseif why and not reported[why] then
      reported[why] = true
      warn("Could not summon "..actor.." at "..tag..". "..why)
    end
    return child
  end

  local function event(owner, row)
    if row.action == "orbit" then
      for i, tag in ipairs(data.tags) do
        if not alive(slots[i]) then
          slots[i] = spawn(owner, row.actor, tag, true)
          if not slots[i] then return end
        end
      end
    elseif row.action == "spawn_finished" then
      for i = 1, #data.tags do
        local child = slots[i]
        local s = child and children[child]
        if s and s.mode == "bound" and alive(child) then
          local offset = formation(owner, child, data.parent_radius + s.profile.radius + .2*units)
          if offset and child:release_summon() then s.mode, s.offset = "follow", offset end
        end
      end
    elseif row.action == "hold" then
      clear_hand()
      held = spawn(owner, row.actor, row.tag, true, row.tag_axis)
    elseif row.action == "throw" then
      if alive(held) and held:release_summon() then
        sdk.disown(owner, held)
        children[held].mode = "throw"
        held = nil
      end
    elseif row.action == "spit" then
      spawn(owner, row.actor, row.tag, false)
    elseif row.action == "rush_finished" then
      for i = 1, #data.tags do
        local child = slots[i]
        local s = child and children[child]
        if s and alive(child) and (s.mode ~= "bound" or child:release_summon()) then
          sdk.disown(owner, child)
          s.mode = "rush"
          rushing[child] = true
          slots[i] = nil
        end
      end
    end
  end

  local function close()
    clear_hand()
    for i = 1, #data.tags do
      if alive(slots[i]) and not sdk.phase.busy(slots[i]) then slots[i]:remove() end
      slots[i] = nil
    end
  end

  return {event = event, count = count, is_rushing = is_rushing, drop = clear_hand, close = close}
end

return M
