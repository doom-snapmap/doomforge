-- Flight decisions read the native controller and the actor's own attack selection.
local M = {}
local units = require("units").UNITS_PER_METRE
local combat = require("eternal_classes")

local function distance(a, b)
  return ((a.x-b.x)^2 + (a.y-b.y)^2 + (a.z-b.z)^2)^.5
end

local function hover(target, offset)
  local p = target and target:position()
  if p then return {x=p.x, y=p.y, z=p.z+offset*units} end
end

function M.bind(classes, A, offsets, bank_scalars)
  local C, N = classes.conditions, classes.actions.snippets
  local target = combat.target
  local function yes(test) return test and "TRANSCODE_YES" or false end
  C.idAICondition_Shared_TimersRequired = function(ctx,p)
    return ctx.m:timers_ok(p.timers_required)
  end
  C.idAICondition_Shared_HasActionTarget = function(ctx,p)
    local t = target(ctx)
    return t ~= nil and A.alive(t)
  end
  C.idAICondition_Shared_FlyingOnTraversal = function(ctx)
    return ctx.e:flight_traversal() == true
  end
  local approach = classes.actions.states.idShared_MoveTowardEnemy
  approach.finished = function(ctx)
    local done, failed = ctx.e:move_done()
    if failed and not ctx.inst.approachFailed then
      ctx.inst.approachFailed = true
      ctx.m.mem.approachFailedAt = ctx.m.now()
    end
    return done
  end
  local enter_approach = approach.enter
  approach.enter = function(ctx,p)
    ctx.inst.approachFailed = nil
    return enter_approach(ctx,p)
  end
  C.Shared_ShouldMoveTowardEnemy = function(ctx,p)
    local failed_at = ctx.m.mem.approachFailedAt
    if failed_at and ctx.m.now()-failed_at < .99996 then return false end
    local t = target(ctx)
    if not t or ctx.e:get("aiEditable.movement.turretMode") then return false end
    local role = A.encounter_role(ctx.e)
    if role == "ROLE_DEFEND" or role == "ROLE_DEFEND_ZONE" then return false end
    local pos, dest = ctx.e:position(), t:position()
    if not pos or not dest then return false end
    local range = (p.range or 9.7536)*units
    local height = (p.heightTolerance or 2.4384)*units
    if math.abs(pos.z-dest.z) <= height and (pos.x-dest.x)^2+(pos.y-dest.y)^2 < range^2 then
      range = range + (A.body_radius(ctx.e) or 0) + (A.body_radius(t) or 0)
      if distance(pos,dest) < range then return false end
    end
    return "TRANSCODE_SHOULD_MOVE_TOWARD_ENEMY"
  end
  C.Shared_CanFlyToEnemy = function(ctx,p)
    local dest = hover(target(ctx), offsets.flightParms)
    local pos = ctx.e:position()
    return yes(pos and dest and distance(pos,dest) >= (p.minDistanceToEnemy or 0)*units)
  end
  C.idAICondition_Shared_FlightIsTargetOnNav = function(ctx,p)
    local dest = hover(target(ctx), p.useFastFlightParams and offsets.fastFlightParms or offsets.flightParms)
    return dest ~= nil and ctx.e:flight_area(dest, (p.searchRadius or 2)*units) ~= nil
  end
  C.idAICondition_Shared_EnemyIsVisibleWithRadius = function(ctx)
    local t = target(ctx)
    if not t then return false end
    local from, pos = ctx.e:tag("focus_look"), t:position()
    local mins, maxs = t:bounds()
    if not from or not pos or not mins or not maxs then return false end
    local to = {x=pos.x+(mins.x+maxs.x)*.5, y=pos.y+(mins.y+maxs.y)*.5, z=pos.z+(mins.z+maxs.z)*.5}
    -- The flight component tests its shared 0.48 m half-extent shape from focus_look.
    local hit = physics.trace(from,to,{radius=.48*units,ignore=ctx.e})
    return hit == nil or hit.entity == t
  end
  local function since_seen(ctx,t)
    local mem, now = ctx.m.mem,ctx.m.now()
    if mem.flightSightTarget ~= t then
      mem.flightSightTarget, mem.flightLastSeen, mem.flightSample = t, nil, nil
    end
    if mem.flightSample ~= now then
      mem.flightSample = now
      if A.can_see(ctx.e,t) then mem.flightLastSeen = now end
    end
    return mem.flightLastSeen and now-mem.flightLastSeen or math.huge
  end
  C.idAICondition_Shared_TargetFilter_Visibility = function(ctx,p)
    local t = target(ctx)
    return t and since_seen(ctx,t) <= (p.secondsInPast or 0)
  end
  C.OC_EnemyNotVisible = function(ctx)
    local t, velocity = target(ctx),ctx.e:velocity()
    if not t or not velocity then return false end
    local moving=velocity.x^2+velocity.y^2+velocity.z^2 > (.01905*units)^2
    return yes(since_seen(ctx,t) > (moving and .75 or 1))
  end
  N.idAISnippet_Shared_SelectAndPerformTurn = function(ctx,p)
    local t=target(ctx)
    if t then
      if p.turnState then A.animation_state(ctx.e,p.turnState) end
      A.face_body(ctx.e,t)
    end
  end
  N.idAISnippet_Shared_SetFlightComponentThink = function(ctx,p)
    ctx.e:flight_enabled(p.enable ~= false)
  end
  N.idAISnippet_Shared_SetFlightLevelOut = function(ctx,p)
    ctx.m.mem.flightLevelUntil = ctx.m.now()+(p.duration or 0)/1000
  end
  N.idAISnippet_Shared_FlightMoveYawAngleEnable = function(ctx,p)
    ctx.m.mem.flightMoveYawAngle = (not p) or (p.enable ~= false)
  end
  local choose = C.Shared_ShouldAttack
  C.Shared_ShouldAttack = function(ctx,p)
    local decision = choose(ctx,p)
    if decision and ctx.m.mem.__pending_attack then
      ctx.m.blackboard.attack_selection = ctx.m.mem.__pending_attack
    end
    return decision
  end
  C.Shared_AttackNameSelected = function(ctx,p)
    local pick = ctx.m.blackboard.attack_selection
    return yes(pick and pick.name == p.attackName)
  end
  N.idAISnippet_Shared_SetNextAttackSelection = function(ctx)
    local choice = ctx.m.blackboard.attack_selection
    if choice then ctx.m.mem.__pending_attack = choice end
  end
  N.idAISnippet_Shared_SetOptionalPainString = function(ctx,p)
    ctx.m.mem.painString = p.painString or ""
  end
  N.idAISnippet_Shared_UpdateTrajectories = function(ctx,p)
    local throw = ctx.m.mem.__throw
    if throw and target(ctx) then
      if p.viaAnim then throw.anim = p.viaAnim end
      combat.update_throw(ctx.m, ctx.e)
    end
  end
  return function(m,e)
    if bank_scalars then
      local bank = e:flight_bank()
      if bank ~= nil then
        for _, name in ipairs(bank_scalars) do
          local value = math.max(0, name == "flightRollLeft" and bank or -bank)
          if value ~= m.mem[name] and e:anim_variable(name, value) then m.mem[name] = value end
        end
      end
    end
    local until_time = m.mem.flightLevelUntil
    if until_time then
      if m.now() < until_time then e:level_flight()
      else m.mem.flightLevelUntil = nil end
    end
  end
end

return M
