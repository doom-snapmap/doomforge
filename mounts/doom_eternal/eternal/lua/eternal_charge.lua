-- Eternal 25216728, FUN_140a2c630 and FUN_140a2ca70. This is the class action, including
-- the strike / rebound child. Timers, tokens, entry and exit FX and the
-- ChargeEnd delay remain in the source graph. All damage is native.
local M = {}
local U = require("units").UNITS_PER_METRE

function M.configure(cfg, spec)
  cfg.charge_web = spec.adapter.web_prefix
  local damage = require(spec.classes.charge).edit.damageBehaviors
  -- The wall branch sends 0x10 (PAIN_STAGGER). The separate 0x11
  -- vulnerability timer governs the glory-kill reaction.
  cfg.stun_seconds = damage.staggerLength * 0.001
end

local function direction(a,b)
  local x, y = b.x-a.x, b.y-a.y
  local d = math.sqrt(x*x+y*y)
  if d == 0 then return 0,0,0 end
  return x/d, y/d, d
end

local function dist(a,b)
  local _,_,d = direction(a,b)
  return d
end

-- FUN_140a2ed20 rejects only the six blocking types. Never reject the
-- target itself. The perpendicular distance is measured in the XY plane.
local blockers = {
  AI_MONSTER_PINKY=true, AI_MONSTER_MANCUBUS=true, AI_MONSTER_SPIRIT=true,
  AI_MONSTER_BARON=true, AI_MONSTER_ARMORED_BARON=true, AI_MONSTER_GLADIATOR=true,
}
local function blocked(A,e,t,a,b)
  local x,y,d = direction(a,b)
  local dz = b.z-a.z
  local dd = d*d+dz*dz
  for _,o in ipairs(A.entities_near(a,math.sqrt(dd)) or {}) do
    if o ~= e and o ~= t and A.alive(o) and not A.is_player(o) and blockers[A.monster_type(o)] then
      local p = A.position(o)
      local u,v,w = p.x-a.x,p.y-a.y,p.z-a.z
      if u*u+v*v+w*w < dd and (x*u+y*v)*d + dz*w >= 0 and math.abs(y*u-x*v) <= 3.81*U then
        return true
      end
    end
  end
  return false
end

-- FUN_140a2ca70. Once committed, retarget to the projection on a
-- clamped heading. Inside three metres, keep the old heading.
local function aim(p,s,a,b,forward)
  local x,y,d = direction(a,b)
  if d == 0 then return end
  local fx,fy = forward.x,forward.y
  local dot = x*fx+y*fy
  if not s.committed then
    if d < (p.arrivalTolerance or 9)*U and dot > (p.minArrivalDotToEnemy or 0.8) then
      s.committed = true
    elseif s.aim and dist(b,s.aim) <= (p.retargetTolerance or 0.1)*U then
      return
    end
    return b
  end
  if dot <= 0 or dist(b,s.aim) <= (p.retargetTolerance or 0.1)*U then return end
  local arc = math.rad(math.max(0,d/U - (p.noTurnDistanceDuringArrival or 3))
                       * (p.maxDegreesPerMeterDuringArrival or 2))
  if math.acos(math.min(1,dot)) < arc then return b end
  if fx*y-fy*x < 0 then arc=-arc end
  local c,r = math.cos(arc),math.sin(arc)
  local vx,vy = fx*c-fy*r,fx*r+fy*c
  local along = d*(vx*x+vy*y)
  if along > 0.1*U then return {x=a.x+along*vx,y=a.y+along*vy,z=a.z} end
end

local function steer(ctx,p,s,a,b,forward)
  local A,e = ctx.A,ctx.e
  local at = aim(p,s,a,b,forward)
  if not at then return end
  local x,y = direction(a,at)
  local extra = (p.overshootDistance or 2.4384)*U
  local goal = {x=at.x+extra*x,y=at.y+extra*y,z=at.z}
  if A.nav_trace then
    local hit = A.nav_trace(e,goal)
    if hit and not hit.reached and hit.position then goal = hit.position end
  end
  s.aim = at
  if s.goal and dist(goal,s.goal) < 0.01*U then return end
  s.goal = goal
  ctx.m.mem.__motion,ctx.m.mem.__move_dest = "move",goal
  A.aim_point(e,goal)
  A.move_to(e,goal,{run=true},0.1*U)
end

function M.install(api,target)
  local cfg,C,S = api.cfg,api.conditions,api.actions.states
  local web = cfg.charge_web
  S.idOpenCombat_Default = S.idOpenCombat_AttackIdle
  S.idShared_Idle = S.idOpenCombat_AttackIdle
  S.idMancubusCombat_MoveTowardEnemy = S.idShared_MoveTowardEnemy
  C.idAICondition_Shared_IsSpectre = function()
    return cfg.behavior and cfg.behavior.isSpectre == true
  end
  C.OC_AttackIdle = function(ctx) return target(ctx) ~= nil end
  C.OC_EnemyVisible = function(ctx)
    local t = target(ctx)
    return t ~= nil and ctx.A.can_see(ctx.e,t)
  end
  C.OC_EnemyNotVisible = function(ctx)
    local m = ctx.m
    if C.OC_EnemyVisible(ctx) then m.mem.last_seen = m.now(); return false end
    m.mem.last_seen = m.mem.last_seen or m.now()
    return m.now()-m.mem.last_seen > (m.mem.__motion and 0.75 or 1)
  end
  C.ZC_EndZombieCombat = function(ctx) return ctx.m:time_in_state(ctx.inst) > 1 end
  C.Shared_StateDurationExpired = function(ctx,p)
    return ctx.m:time_in_state(ctx.inst) >= p.stateDurationInSeconds
  end

  -- FUN_140a2eac0. The package uses the source actor at unit scale.
  C.PinkyCombat_CanCharge = function(ctx)
    local A,e,t = ctx.A,ctx.e,target(ctx)
    if not t then return false end
    local a,b = A.position(e),A.position(t)
    if dist(a,b)^2 + (b.z-a.z)^2 < (6.6675*U)^2 then return false end
    if blocked(A,e,t,a,b) or not A.path_to(e,b) then return false end
    return "TRANSCODE_PERFORM_ACTION"
  end

  local function play(ctx,s,via,dest)
    ctx.A.stop(ctx.e)
    ctx.m.mem.__motion,ctx.m.mem.__move_dest = nil,nil
    s.dest = dest or cfg.attack_dest
    ctx.A.force_animation(ctx.e,s.dest,web..via)
  end
  local function advance(ctx,p)
    local m,A,e = ctx.m,ctx.A,ctx.e
    local s = m.mem.charge
    local now = m.now()
    if s.dest then
      if s.until_time then
        if now >= s.until_time then
          s.until_time = nil
          play(ctx,s,"stagger/out_stagger")
        end
      elseif A.animation_reached(e,s.dest) or A.animation_finished(e) then
        s.done = true
      end
      return
    end
    if s.done then return end
    local t = s.target
    if not t or not A.alive(t) or A.generation(t) ~= s.id then s.done=true; return end
    local a,b,f = A.position(e),A.position(t),A.forward(e)
    if not f then s.done=true; return end
    if now >= s.check then
      s.check = now+0.5
      if blocked(A,e,t,a,b) then play(ctx,s,"hands_melee/charge_obstacle"); return end
    end
    if s.goal and A.trace_demon then
      local from = {x=a.x,y=a.y,z=a.z+1.524*U}
      local d = (p.traceDistance or 0.6096)*U
      local to = {x=from.x+d*f.x,y=from.y+d*f.y,z=from.z+d*f.z}
      local tr = A.trace_demon(from,to,{size=0.1524*U,ignore=e,include_players=true})
      if tr and tr.entity == t then
        play(ctx,s,"hands_melee/charge_bite")
        return
      end
      if tr and not tr.entity and tr.normal and tr.normal.z < 0.7071067 then
        if dist(a,s.origin) >= (p.minDistanceForWallHitStun or 5)*U then
          s.until_time = now+cfg.stun_seconds
          play(ctx,s,"stagger/hands_moving_front_pushback_into",web.."stagger/loop_stagger")
        else
          play(ctx,s,"hands_melee/charge_obstacle")
        end
        return
      end
    end
    if s.goal and A.move_done(e) then play(ctx,s,"hands_melee/charge_miss"); return end
    steer(ctx,p,s,a,b,f)
    if not s.goal then s.done=true end
  end
  S.idPinkyCombat_Charge = {
    enter = function(ctx,p)
      local A,t = ctx.A,target(ctx)
      ctx.m.mem.charge = {target=t,id=t and A.generation(t),origin=A.position(ctx.e),check=ctx.m.now()+0.5}
      advance(ctx,p)
    end,
    update = advance,
    finished = function(ctx) return ctx.m.mem.charge.done end,
    exit = function(ctx)
      ctx.A.stop(ctx.e)
      ctx.m.mem.__motion,ctx.m.mem.__move_dest,ctx.m.mem.charge = nil,nil,nil
    end,
  }
end
return M
