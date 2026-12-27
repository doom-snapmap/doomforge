-- Combatants whose animation launches an item by the hand joint. The source graph
-- chooses the projectile, action and timing. The host supplies the body and projectile.
local T = {}
local UPM = require("units").UNITS_PER_METRE

local function dist(a,b)
  return math.sqrt((a.x-b.x)^2 + (a.y-b.y)^2 + (a.z-b.z)^2)
end

local function chance(m, percent)
  return percent and percent > 0 and m:uniform() * 100 < percent
end

local function remap(behavior, projectile)
  for _, pair in ipairs((behavior.declRemaps or {}).projectileRemaps or {}) do
    if pair.sourceDecl == projectile then return pair.targetDecl end
  end
  return projectile
end

local function speed(info)
  local raw = info.speed
  return (type(raw) == "table" and raw.defaultValue or raw or 0) * UPM
end

-- Explicit shot rows supersede the weapon's overall random spread.
local function spread(m, speed_vector, row)
  local function radians(r)
    if not r then return 0 end
    local lo, hi = r.minRange, r.maxRange
    return math.rad(lo == hi and lo or (lo + (hi-lo)*m:uniform()))
  end
  local x,y,z = speed_vector.x,speed_vector.y,speed_vector.z
  local yaw = math.atan(y,x) + radians(row.spread_horizontal)
  local pitch = math.atan(z,math.sqrt(x*x+y*y)) + radians(row.spread_vertical)
  local v = math.sqrt(x*x+y*y+z*z)
  return {x=v*math.cos(yaw)*math.cos(pitch), y=v*math.sin(yaw)*math.cos(pitch), z=v*math.sin(pitch)}
end

-- Solve at the source speed. The direct and parabolic projectiles have different
-- physics, and an obstructed path at the release frame cancels the shot.
function T.solve(classes, A, e, t, from, to, info, gravity)
  local speed = speed(info)
  local d = dist(from, to)
  if speed <= 0 or d < 1 then return end
  if (info.physicsProperties or {}).noGravity then
    local tr = A.trace(from, to, {ignore=e})
    if tr and tr.hit and tr.entity ~= t then return end
    local k = speed / d
    return {x=(to.x-from.x)*k, y=(to.y-from.y)*k, z=(to.z-from.z)*k}, 0
  end
  local v = classes.throw_velocity(from, to, speed, gravity)
  if not v or classes.arc_clear(A, from, v, gravity, to, e) <= classes.THROW_CLEAR then return end
  return v, gravity
end

local function aim(m, e, from, t, info, delay)
  local A = m.adapter
  local p = A.position(t)
  local secs = (delay or 0) + dist(from, p) / speed(info)
  local lead = A.predict and A.predict(t, secs, from) or p
  local center = A.center and A.center(t) or p
  local weight = m.mem.__prediction_scale or 1
  return {x=center.x+(lead.x-p.x)*weight, y=center.y+(lead.y-p.y)*weight, z=center.z+(lead.z-p.z)*weight}
end

local function has_word(words, name)
  return name and (" "..(words or "").." "):find(" "..name.." ",1,true) ~= nil
end

-- Eternal 25216728 FUN_140a030a0 checks either the current target or the
-- potential target list. In the list case downstream selection sees only matches.
local function filter(ctx, p, target)
  local A, mem = ctx.A, ctx.m.mem
  local function matches(t)
    if not t or not A.alive(t) then return false end
    local player = A.is_player and A.is_player(t)
    if (p.excludePlayer and player) or (p.requirePlayer and not player) then return false end
    local ty = not player and A.monster_type and A.monster_type(t)
    if p.requiredTypes and not has_word(p.requiredTypes, ty) then return false end
    return not has_word(p.excludeTypes, ty)
  end
  if p.checkCurrentTarget ~= false then return matches(target(ctx)) end
  local keep = {}
  for _, t in ipairs(mem.__potential_targets or {}) do
    if matches(t) then keep[#keep+1] = t end
  end
  if #keep == 0 then return false end
  mem.__potential_targets = keep
  return true
end

local function forward_point(A,e,d)
  local p, f = A.position(e), A.forward(e)
  return {x=p.x+f.x*d, y=p.y+f.y*d, z=p.z}
end

function T.install(api, classes, target, dot, min_dot, request, choose_hangout)
  local direct = classes.direct
  local C, N, S, cfg = api.conditions, api.actions.snippets, api.actions.states, api.cfg
  local b = cfg.behavior or {}
  local paths = cfg.throw_nodes
  local rage = b.rageBehaviors or {}
  local function projectile(decl) return remap(b, decl) end
  local function cast(ctx, th, tag, delay)
    local A, e, t, info = ctx.A, ctx.e, th.target, cfg.projectiles[th.projectile]
    if not info or not t or not A.alive(t) or dot(ctx,t) < min_dot() then return end
    local from = A.tag(e, tag or cfg.throw_tag)
    if not from then return end
    local to = aim(ctx.m, e, from, t, info, delay)
    local vel, g = T.solve(classes, A, e, t, from, to, info, cfg.gravity)
    if not vel then return end
    th.to = to
    return vel, g
  end

  C.Shared_CanThrowProjectile = function(ctx,p)
    local t = target(ctx)
    local decl = projectile(p.projectileDecl or ctx.m.mem.__throwable)
    if not decl or not t or not ctx.A.alive(t) then return false end
    local count = (cfg.throw_variants or {})[p.throwAnim] or 1
    local index = (p.randomIndexName and count > 1) and math.floor(ctx.m:uniform()*count) or 0
    local th = {projectile=decl, anim=p.throwAnim, target=t, index=index}
    local delay = p.launchDelayInSeconds
    if type(delay) == "table" then delay = delay.value end
    if not cast(ctx,th,nil,delay) then return false end
    if p.randomIndexName then ctx.m.mem[p.randomIndexName] = index end
    ctx.m.mem.__throw = th
    return "TRANSCODE_OC_THROW_PROJECTILE"
  end
  N.idAISnippet_Shared_SetThrowableProjectileDecl = function(ctx,p)
    ctx.m.mem.__throwable = projectile(p.throwableProjectileDecl)
  end
  N.idAISnippet_Shared_SetScalarToProjectileIndex = function(ctx,p)
    local th = ctx.m.mem.__throw
    if th and p.scalarName then
      ctx.m.mem[p.scalarName] = th.index
      if ctx.A.anim_variable then ctx.A.anim_variable(ctx.e,p.scalarName,th.index) end
    end
  end
  N.idAISnippet_Shared_SelectNewPredictionOffset = function(ctx,p)
    local prediction = b.predictionBehaviors or {}
    local lerp = prediction.lerpRateInSeconds or {}
    local m = ctx.m
    m.mem.__prediction_started = m.now()
    m.mem.__prediction_duration = lerp.minRange or 0
    m.mem.__prediction_scale = 0
  end
  N.idAISnippet_Shared_UpdateTrajectories = function(ctx,p)
    local th = ctx.m.mem.__throw
    if not th then return end
    th.via = p.viaAnim
    if cast(ctx,th) then
      if ctx.A.aim_point then ctx.A.aim_point(ctx.e,th.to) end
    elseif ctx.inst then ctx.inst.enter_failed = true end
  end
  local function launch(m,e,tag)
    local A, mem = m.adapter, m.mem
    local th = mem.__throw
    if not th and mem.__throwable then
      th = {projectile=mem.__throwable, target=A.enemy(e), index=0}
    end
    if not th or not A.launch then return end
    local vel, g = cast({m=m, e=e, A=A}, th, tag)
    if not vel then return end
    local function fire(velocity)
      local proj = A.launch(e,th.projectile,tag,velocity)
      if not proj then return end
      if A.projectile_gravity then A.projectile_gravity(proj,g) end
      mem.__last_cast = {projectile=proj, target=th.target, time=m.now()}
      m:note("L", ("release %s from %s"):format(th.projectile, tag))
      return proj
    end
    for _,row in ipairs(b.extraProjectileInfos or {}) do
      if row.projectileDecl == th.projectile and row.explicitShots then
        local first
        for _,shot in ipairs(row.explicitShots) do
          local proj = fire(spread(m,vel,shot))
          first = first or proj
        end
        return first
      end
    end
    return fire(vel)
  end
  local previous = api.combat_frame
  api.combat_frame = function(m,e,name,args)
    if name == "ae_launchItem" then launch(m,e,args[1] or cfg.throw_tag); return true end
    if name == "ae_updateTrajectories" then
      N.idAISnippet_Shared_UpdateTrajectories({m=m,e=e,A=m.adapter},{})
      return true
    end
    return previous and previous(m,e,name,args)
  end

  N.idAISnippet_Shared_SelectFromPotentialTargets = function(ctx)
    local rules = require("enemy_target")
    local eligible, kept = {}, {}
    for _,t in ipairs(ctx.m.mem.__potential_targets or {}) do eligible[t] = true end
    for _,row in ipairs(rules.relations(ctx.A,ctx.e,rules.COMBAT)) do
      if eligible[row.entity] then kept[#kept+1] = row end
    end
    local pick = rules.pick(kept)
    if pick then
      ctx.m.mem.__action_target = pick
      ctx.A.set_enemy(ctx.e,pick)
    end
  end
  C.Shared_MonsterTypeFilter = function(ctx,p)
    return filter(ctx,p,target) and "TRANSCODE_YES" or "TRANSCODE_NO"
  end
  C.Shared_EnterFailed = function(ctx) return ctx.inst.enter_failed == true end
  N.idAISnippet_SanityCheck_ModelVisibility = function(ctx)
    -- FUN_1407caae0 is a diagnostic guarded by a debug CVar.
    if not ctx.A.position(ctx.e) then ctx.m:note("sanity","missing model position") end
  end
  S.idImpCombat_Default = {enter=function(ctx)
    ctx.m.mem.__throw = nil
    local t = target(ctx)
    if t then ctx.A.focus(ctx.e,t) end
  end}
  -- Both vtables use 140a1caa0, which calls IsAtHangoutPoint (1407c96f0).
  C.IMPC_UseHangout = C.ATRON_UseHangout
  S.idImpCombat_Hangout = S.idArachnotronCombat_Hangout
  S.idHangout_Default = {enter=function(ctx)
    ctx.inst.enter_failed = not ctx.m.mem.__hangout_spot
  end}
  C.HANG_Idle = function() return true end
  C.HANG_NoCover = function(ctx)
    local sp = ctx.m.mem.__hangout_spot
    return ctx.inst.enter_failed or not sp or not cfg.locomotion:spot_valid(ctx.e,sp.dest)
  end
  S.idHangout_Idle = {enter=function(ctx)
    local m = ctx.m
    if not m.mem.__hangout_spot then ctx.inst.enter_failed = true; return end
    N.idAISnippet_HANG_SelectTurnIndex(ctx,{})
    request(ctx,paths.hangout_idle,nil,true)
  end}
  local move = C.Shared_MoveToNewPosition
  local function seek(ctx,p,ordinary,code)
    local mem = ctx.m.mem
    if not mem.__hangout_spot and p.hangoutSelection ~= "HANGOUTSELECT_NO_HANGOUTS" and
       (p.commonParms or {}).hangoutSelection ~= "HANGOUTSELECT_NO_HANGOUTS" then
      local spot = choose_hangout(ctx)
      if spot then
        mem.__hangout_spot = {dest=spot,walking=false}
        mem.__move_goal = spot.node
        return code
      end
    end
    return ordinary(ctx,p)
  end
  C.Shared_MoveToNewPosition = function(ctx,p) return seek(ctx,p,move,"TRANSCODE_SHOULD_MOVE") end
  local repos = C.Shared_Reposition
  C.Shared_Reposition = function(ctx,p)
    local moving_throw = has_word((p.commonParms or {}).requiredAnimTypes,"ANIMTYPE_THROW")
    if moving_throw then
      local mem = ctx.m.mem
      if not mem.__throwable or not cast(ctx,{projectile=mem.__throwable, target=target(ctx)}) then return false end
    end
    local choice
    if moving_throw then choice = repos(ctx,p) else choice = seek(ctx,p,repos,"TRANSCODE_PERFORM_ACTION") end
    if choice == "TRANSCODE_PERFORM_ACTION" and moving_throw then
      local mem = ctx.m.mem
      mem.__throw = {projectile=mem.__throwable, target=target(ctx), index=0}
    end
    return choice
  end

  -- IMPC_ShouldRage 140a22ac0. Taunt outranks anger, both share a cooldown.
  C.IMPC_ShouldRage = function(ctx)
    local m, t = ctx.m, target(ctx)
    if not t or dot(ctx,t) < .707 or m.now() < (m.mem.__next_rage or 0) then return false end
    if m.now() < (m.mem.__taunt_until or 0) then return "TRANSCODE_OC_SHOULD_TAUNT_RAGE" end
    if m.now() < (m.mem.__angry_until or 0) then return "TRANSCODE_OC_SHOULD_ANGRY_RAGE" end
    return false
  end
  S.idOpenCombat_Rage = {enter=function(ctx)
    local m, mem = ctx.m, ctx.m.mem
    local lo, hi = rage.minRageInterval or 0, rage.maxRageInterval or 0
    local node = m.now() < (mem.__taunt_until or 0) and paths.taunt or paths.angry
    mem.__angry_until, mem.__taunt_until = nil,nil
    mem.__next_rage = m.now() + (lo + m:uniform() * (hi-lo)) / 1000
    request(ctx,cfg.attack_dest,node,true)
  end, finished=function(ctx) return ctx.A.animation_finished(ctx.e) end}


  -- 140880950 clears the category mask the enter snippet enabled.
  N.idAISnippet_Shared_RemoveDeltaCorrectionCategory = function(ctx,p)
    local cats = ctx.m.mem.__delta_categories or {}
    for key in (p.deltaCorrectionCategory or ""):gmatch("%S+") do cats[key] = nil end
  end
  C.idAICondition_Shared_NavClear = function(ctx,p)
    local delta = (cfg.animation_distances or {})[p.testAnim]
    if not delta then return false end
    return direct(ctx,forward_point(ctx.A,ctx.e,delta*UPM))
  end

  -- 140883170 checks the exit clip's forward travel against the floor and
  -- pushes the end point clear of the wall. Movement remains the clip's delta.
  N.idAISnippet_StoneImp_SetImmolateStopDestination = function(ctx,p)
    local A,e = ctx.A,ctx.e
    local distance = (cfg.animation_distances or {})[p.immolateOutAnim]
    if not distance then return end
    local dest = forward_point(A,e,distance*UPM)
    local clear, stop = direct(ctx,dest)
    if not clear and stop then
      dest = forward_point(A,e,math.max(0,dist(A.position(e),stop)-(p.overrideWallPushDist or 0)*UPM))
    end
    ctx.m.mem.__stop_at = dest
    if A.aim_point then A.aim_point(e,dest) end
  end
  -- 1408837b0 timestamps course corrections. The animation web's looping
  -- DELTA_FULL_GRAVITY clip advances the demon, so steering changes yaw alone.
  N.idAISnippet_StoneImp_UpdateImmolatorTrajectory = function(ctx,p)
    local m,A,e,t = ctx.m,ctx.A,ctx.e,target(ctx)
    if not t or not A.alive(t) then return end
    local key, now = p.timestampMemKey, m.now()
    local previous_time, interval = m.mem[key], p.updateIntervalMS / 1000
    if previous_time and now - previous_time < interval then return end
    m.mem[key] = now
    local seconds = previous_time and (now-previous_time) or interval
    local point = A.predict and A.predict(t, cfg.lead_seconds, A.position(e)) or A.position(t)
    local angle = math.max(.001, math.abs(A.angle_to(e,t)))
    local fraction = math.min(1, p.rotationRateMax * seconds / angle)
    if A.face_body then A.face_body(e,point,fraction,0) else A.focus(e,t) end
  end
  local mitigation = {}
  for _, row in ipairs((b.damageBehaviors or {}).damageMitigationInfo or {}) do
    if row.damageScale then mitigation[row.name] = row end
  end
  local prior_mitigation = N.idAISnippet_Shared_MitigateDamage
  N.idAISnippet_Shared_MitigateDamage = function(ctx,p)
    local row = mitigation[p.damageMitigationName]
    if not row then return prior_mitigation(ctx,p) end
    local mem = ctx.m.mem
    if p.stop then mem.__scale,mem.__contacts = nil,nil else mem.__scale = row end
  end
  if next(mitigation) then
    local prior_guard = api.bind_guard
    function api.bind_guard(def, brains)
      if prior_guard then prior_guard(def,brains) end
      on.before_damage("scale/"..def, function(e,hit)
        local active = brains[e]
        local bound = active and active.id == e:spawn_id() and require("enemy").state(e)
        if bound then return api.damage_scale(active.m,hit) end
        if e:definition() == def then return api.damage_scale(nil,hit) end
      end)
    end
    local prior_interrupt = api.guard_interrupt
    function api.guard_interrupt(m)
      m.mem.__scale, m.mem.__contacts = nil,nil
      if prior_interrupt then prior_interrupt(m) end
    end
    function api.damage_scale(m,hit)
      if not hit then return end
      local decl = hit.damage_decl or hit.damage
      for _,row in pairs(mitigation) do
        local names = cfg.damage_collections[row.damageCollection] or {}
        if names[decl] then
          local active = m and m.mem.__scale == row
          -- The damage declaration carries the peak value for a vulnerability.
          -- Remove it before combat and outside the snippet's active window.
          if row.damageScale > 1 then return active and 1 or 1 / row.damageScale end
          if active then return row.damageScale end
        end
      end
    end
  end
  -- physics.entities_near checks origins. A grounded actor's origin can be a full
  -- torso below this sphere. Test the local clip box for the actual overlap.
  local function overlaps(A,actor,center,radius)
    local q = A.position(actor)
    if not A.bounds then return dist(q,center) <= radius end
    local lo,hi = A.bounds(actor)
    if not lo or not hi then return dist(q,center) <= radius end
    local function gap(d,min,max) return math.max(min-d,0,d-max) end
    local x,y,z = gap(center.x-q.x,lo.x,hi.x),gap(center.y-q.y,lo.y,hi.y),gap(center.z-q.z,lo.z,hi.z)
    return x*x+y*y+z*z <= radius*radius
  end
  local function contacts(m,e)
    local A,mem = m.adapter,m.mem
    if not mem.__scale or not A.entities_near then return end
    for _,row in ipairs(b.autoSphereModelTraces or {}) do
      local sphere = cfg.trace_spheres[row.traceGroup]
      if sphere and A.current_animation(e) == row.webNode then
        local p = A.position(e)
        local center = {x=p.x,y=p.y,z=p.z+sphere.z*UPM}
        local inside = {}
        local radius = sphere.radius*UPM
        for _,actor in ipairs(A.entities_near(p,math.abs(sphere.z)*UPM+radius) or {}) do
          if actor ~= e and A.alive(actor) and A.monster_type and A.monster_type(actor)
             and overlaps(A,actor,center,radius) then
            inside[actor] = true
            if not (mem.__contacts or {})[actor] then A.damage(actor,row.damageDecl,e,center) end
          end
        end
        mem.__contacts = inside
      end
    end
  end

  function api.throw_tick(m,e)
    contacts(m,e)
    local A, mem, now = m.adapter, m.mem, m.now()
    if mem.__prediction_started then
      local d = mem.__prediction_duration
      mem.__prediction_scale = d > 0 and math.min(1,(now-mem.__prediction_started)/d) or 1
    end
    local last = mem.__last_cast
    if last and A.projectile_alive and not A.projectile_alive(last.projectile) then
      mem.__last_cast = nil
      if last.hit and not A.alive(last.target) and chance(m,rage.tauntRageAfterKillingEnemyChance) then
        mem.__taunt_until = now + (rage.staleTauntRageThreshold or 4000)/1000
      elseif not last.hit and chance(m,rage.angryRageAfterMissingChance) then
        mem.__angry_until = now + (rage.staleAngryRageThreshold or 0)/1000
      end
    end
  end
end

return T
