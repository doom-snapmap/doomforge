-- Shared DOOM 3 enemy classes built on the Snapmap+ Enemy SDK archetypes.

local enemy = require("enemy")
local snapmap = require("enemy_snapmap")

local M = {}

M.ground = enemy.ground_class({
  repath = 0.2,
  turn_blend = 0.35,
})

M.flight = enemy.flight_class({
  repath = 0.2,
  fly_offset = 64,
  hover_band = 12,
  clearance = 16,
  fall_gravity = 1.0,
})

M.stationary = enemy.stationary_class({
  yaw_limit = 180,
  pitch_limit = 85,
  track_range = 1400,
  turn_blend = 0.45,
})

M.boss = enemy.boss_class({
  repath = 0.2,
  turn_blend = 0.35,
  phases = {
    { below = 0.65 },
    { below = 0.35 },
  },
})

function M.detonate_attack(damage_decl)
  return function(e, _target, _hit_index, state)
    if state.detonated then return end
    state.detonated = true
    weapon.explode(e:position(), damage_decl, nil, e)
    e:detonate()
  end
end

function M.kick(speed)
  return function(e, target)
    local v = target:position() - e:position()
    local horizontal = physics.vec3(v.x, v.y, 0)
    target:set_velocity(horizontal * (speed / math.max(1, horizontal:length())))
  end
end

local function steer_once(projectile_decl, speed, turn_rate)
  local rate = turn_rate or 0.35
  local spd = speed or 520
  return function(e, proj, decl, _origin, _dir, state)
    if decl ~= projectile_decl or not proj or not state or not state.target then return end
    local foe = state.target
    if not foe:alive() then return end
    local p = proj:position()
    local q = foe:position()
    if not p or not q then return end
    local lo, hi = foe:bounds()
    local tz = q.z + ((lo and hi) and ((lo.z + hi.z) * 0.5) or 42)
    local aim = physics.vec3(q.x - p.x, q.y - p.y, tz - p.z)
    local dist = aim:length()
    if dist < 1 then return end
    local want = aim * (spd / dist)
    local cur = proj:velocity() or want
    local next_v = cur * (1 - rate) + want * rate
    local nlen = next_v:length()
    if nlen > 1 then
      proj:set_velocity(next_v * (spd / nlen))
    end
  end
end

function M.guided_rocket(shot, speed, turn_rate)
  local guide = steer_once(shot, speed, turn_rate)
  return function(e, missile, decl, _, _, state)
    if decl ~= shot or not missile or not state then return end
    local deadline, target = now() + 3, state.target
    local function steer()
      if now() >= deadline or not missile:exists() or not e:alive()
          or not target or state.target ~= target or not target:alive() then return end
      guide(e, missile, shot, nil, nil, state)
      after(.075, steer)
    end
    steer()
  end
end

function M.client_voice(pain_sound, death_sound)
  if not pain_sound and not death_sound then return nil end
  local hooks = {}
  if pain_sound then
    function hooks.pain(e)
      e:play_sound(pain_sound, "voice")
    end
  end
  if death_sound then
    function hooks.death(e)
      e:play_sound(death_sound, "voice")
    end
  end
  return hooks
end

function M.xray(e)
  e:set_opacity(0.68)
end

function M.powered(_, _, state)
  return state.powered == true and now() < state.power_until
end

function M.exposed(_, _, state)
  return not M.powered(nil, nil, state)
end

function M.can_summon(e)
  return #enemy.helper_ids(e) == 0
end

-- Positional func/fx entities need an explicit end even when their owner dies.
local function flare(ref, p, duration)
  local effect = render.play_effect(ref, p)
  if effect then
    after(duration, function()
      if effect:exists() then render.stop_effect(effect) end
    end)
  end
end

function M.pound(damage, shot, joint, count)
  return function(e)
    local p = e:tag(joint) or e:position()
    weapon.radius_damage(p, damage, e)
    local center = p + physics.vec3(0, 0, 28)
    for i=1,count do
      local yaw = (i-1)*2*math.pi/count
      local ray = physics.vec3(math.cos(yaw), math.sin(yaw), 0)
      e:fire(shot, center, center + ray*1024)
    end
  end
end

-- Only the artillery tracks its target. The pound uses the same projectile
-- and must keep its radial spread. Bound the flight even if a shot lodges.
function M.artillery(shot, speed)
  local guide = M.guided_rocket(shot, speed, .2)
  return function(e, target, _, state)
    local missile = e:fire(shot, "summon", target)
    guide(e, missile, shot, nil, nil, state)
  end
end

function M.meteors(shot)
  return function(e, target, index)
    local p = target:position()
    local yaw = index*2.4
    local distance = index == 1 and 0 or 92
    local goal = p + physics.vec3(distance*math.cos(yaw), distance*math.sin(yaw), 24)
    local origin = goal + physics.vec3(0, 0, 540)
    local hit = physics.trace(goal, origin, {ignore={e, target}, radius=18})
    if hit then origin = hit.pos - physics.vec3(0, 0, 24) end
    if origin.z > goal.z + 56 then
      local p = e:fire(shot, origin, goal)
      if p and p.set_gravity then p:set_gravity(133.33) end
    end
  end
end

function M.incinerate(damage, fire)
  return function(e, target)
    local p = target:position() + (target:velocity() or physics.vec3(0,0,0)) * .4
    local floor = physics.ground_below(p, {ignore={e,target}, raise=16, depth=128})
    if not floor then return end
    flare(fire, floor, .8)
    after(.4, function()
      if e:alive() then weapon.radius_damage(floor, damage, e) end
    end)
  end
end

function M.fire_line(damage, count, spacing, fire)
  return function(e, target)
    local p, q = e:position(), target:position()
    local delta = physics.vec3(q.x-p.x, q.y-p.y, 0)
    local step = delta * (spacing / math.max(1, delta:length()))
    local remaining = count
    local function advance()
      if not e:alive() then return end
      local origin = p + physics.vec3(0,0,64)
      if physics.trace(origin, origin+step, {ignore={e,target}, radius=8}) then return end
      local floor = physics.ground_below(origin+step, {ignore={e,target}, depth=512})
      if not floor then return end
      flare(fire, floor, 1.25)
      weapon.radius_damage(floor, damage, e)
      p, remaining = floor, remaining - 1
      if remaining > 0 then after(.075, advance) end
    end
    advance()
  end
end

-- Check the swept volume, the floor and the placement order before a sidestep.
-- Alternates RoE's normal-combat lateral evade animations with Helltime's fiery
-- portal teleport (helltime_teleport -> vanish -> arrival burst + helltime_teleport_end),
-- without applying a full-body highlight glow that would wash out the skin.
local function blink(e, target, state, spec)
  if state.teleporting then return end
  local p, q = e:position(), target:position()
  if not p or not q then return end
  local lo, hi = e:bounds()
  if not lo or not hi then return end
  local sm = snapmap.of(e)
  local side = state.side or 1
  local dx, dy = q.x-p.x, q.y-p.y
  local scale = 192 / math.max(1, math.sqrt(dx*dx+dy*dy))
  for _, sign in ipairs({side, -side}) do
    local goal = p + physics.vec3(-dy, dx, 0)*(sign*scale)
    if sm.behavior == "defend" and sm.home then goal = snapmap.clamp(goal, sm.home, snapmap.DEFEND_RADIUS) end
    goal = physics.ground_below(goal, {ignore=e, raise=16, depth=64})
    if goal and e:clear_walk_line(goal) and not physics.trace(p, goal,
        {ignore=e, mins=lo, maxs=hi, mask="MASK_DEMON"}) then
      e:stop()
      state.side = -sign
      local step_idx = (state.blink_step or 0) + 1
      state.blink_step = step_idx
      if spec.evade and (not spec.teleport or step_idx % 2 == 1) then
        local evade_anim = sign > 0 and "hands_combat/evade_left" or "hands_combat/evade_right"
        e:force_animation_via("hands_combat/idle", evade_anim, 0.06)
        local slide = physics.vec3(goal.x - p.x, goal.y - p.y, 0) * (1 / 0.36)
        e:set_velocity(slide)
      else
        state.teleporting = true
        if spec.blink_fx then flare(spec.blink_fx, p, 0.9) end
        if spec.teleport then
          e:force_animation("hands_combat/helltime_teleport", 0.05)
        end
        after(0.22, function()
          if not e:exists() or not e:alive() then
            state.teleporting = nil
            return
          end
          e:set_opacity(0)
          e:set_position(goal)
          after(0.18, function()
            state.teleporting = nil
            if not e:exists() then return end
            e:set_opacity(1)
            if not e:alive() then return end
            if spec.blink_fx then flare(spec.blink_fx, goal, 0.9) end
            if spec.teleport then
              e:force_animation_via("hands_combat/idle", "hands_combat/helltime_teleport_end", 0.05)
            end
          end)
        end)
      end
      return
    end
  end
end

local function power(e, state, cycle, enabled)
  state.powered = enabled
  if cycle.electric then
    e:glow(.12,.52,1,enabled and cycle.active or .3,enabled and .15 or .03)
  else
    e:set_render_parm("color2", enabled and {4,.8,.2,1} or {.2,.15,.12,1})
  end
  state.transition = enabled and cycle.enter or cycle.leave
end

local function movement(e, target, action)
  local attack = action.attack
  if not attack.speed or action.impulse or action.hits > 0 then return end
  action.impulse = true
  local p, q = e:position(), target:position()
  local z = attack.kind == "dive" and q.z-p.z or 0
  local delta = physics.vec3(q.x-p.x,q.y-p.y,z)
  local distance = delta:length()
  if distance < 1 then return end
  local v = delta*(attack.speed/distance)
  if attack.height then v = v + physics.vec3(0,0,math.sqrt(2*1066*attack.height)) end
  e:set_velocity(v)
end

function M.visible(_, _, state)
  return not state.hidden_until
end

local function reveal(e, state, phase)
  state.hidden_until = nil
  e:set_opacity(1)
  if phase.snd_fade_in and e:alive() then e:play_sound(phase.snd_fade_in, "voice") end
end

local function shift(e, target, state, phase, t)
  local distance = e:distance(target)
  if state.hidden_until then
    if distance < phase.near or t >= state.hidden_until then reveal(e, state, phase) end
  elseif distance > phase.far and t >= (state.next_fade or 0) then
    local function delay(band) return band[1] + math.random() * (band[2]-band[1]) end
    local duration = delay(phase.duration)
    local deadline = t + duration
    state.hidden_until, state.next_fade = deadline, deadline + delay(phase.rest)
    if phase.snd_fade_out then e:play_sound(phase.snd_fade_out, "voice") end
    e:set_opacity(0)
    -- The target may die or disappear while the Wraith is on its way.
    after(duration, function()
      if e:exists() and state.hidden_until == deadline then reveal(e, state, phase) end
    end)
  end
end

local function encounter(spec)
  return function(e, _, target, state)
    local t, action = now(), state.fighter.action
    if state.released then return end
    if spec.phase_shift and not action then shift(e, target, state, spec.phase_shift, t) end
    if spec.cycle then
      local cycle = spec.cycle
      state.start = state.start or t
      local elapsed = (t-state.start) % (cycle.active+cycle.rest)
      local enabled = elapsed < cycle.active
      state.power_until = t + cycle.active - elapsed
      if state.powered ~= enabled then power(e, state, cycle, enabled) end
      if state.transition and not action then
        e:force_animation_via("hands_combat/idle", "hands_combat/" .. state.transition, 0.05)
        state.transition = nil
      end
    end
    if spec.blink_delay then
      state.next_blink = state.next_blink or t + spec.blink_delay
      if t >= state.next_blink and not action and not state.teleporting and e:can_see(target) then
        blink(e, target, state, spec)
        state.next_blink = t + spec.blink_delay
      end
    end
    if spec.flame and t >= (state.next_glow or 0) then
      e:glow(1,.38,.08,.5,.45)
      flare(spec.flame, e:tag("head") or e:position(), .45)
      state.next_glow = t + .35
    end
    if action then movement(e, target, action) end
  end
end

function M.define(kind, spec)
  local base = assert(M[kind], "Unknown DOOM 3 enemy base class: " .. tostring(kind))
  if spec then
    spec.combat_think = encounter(spec)
    if spec.phase_shift or spec.blink_delay then
      spec.death = function(e, _, state)
        if spec.phase_shift and state.hidden_until then reveal(e, state, spec.phase_shift) end
        if state.teleporting then
          state.teleporting = nil
          e:set_opacity(1)
        end
      end
    end
  end
  return base:extend(spec or {})
end

return M
