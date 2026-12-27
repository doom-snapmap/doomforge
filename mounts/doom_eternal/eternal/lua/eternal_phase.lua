-- Clip phase windows own the actor's presentation on both peers. Restore
-- the visible mesh set that preceded the window, so missing limbs stay gone.
local Throws = require("eternal_throws")
local Phase = {}
local hidden = {}
local key = "phase_shift"
local function present(e, away)
  local record = hidden[e]
  local generation = net.is_client() and e or e:spawn_id()
  if record and record.id ~= generation then hidden[e],record = nil,nil end
  if not generation or away == (record ~= nil) then return end
  if away then
    local items = {}
    for _, surface in ipairs(e:surfaces() or {}) do
      if surface.visible and e:set_surface_visible(surface.index,false) then
        items[#items+1] = surface.index
      end
    end
    hidden[e] = {id=generation, items=items}
  else
    for _, index in ipairs(record.items) do e:set_surface_visible(index,true) end
    hidden[e] = nil
  end
end

function Phase.watch(def)
  if not net.is_client() then return end
  on.tick("phase/"..def, function()
    for _,e in ipairs(entity.all({def=def})) do
      present(e,e:alive() and e:net_var(key)==true)
    end
    for e,record in pairs(hidden) do
      if not e:alive() or record.id ~= e then present(e,false) end
    end
  end)
end

local UPM = require("units").UNITS_PER_METRE

local function flat(a,b)
  return math.sqrt((a.x-b.x)^2+(a.y-b.y)^2)
end

-- Test the point again on arrival. A prior path query does not reserve it.
local function clear(A,e,goal,route)
  if not goal or not A.nav_area(e,goal) then return false end
  if route then
    local length = A.path_to(e,goal)
    if not length or length == math.huge then return false end
  end
  if A.trace_demon then
    local r = A.body_radius(e)
    if r and r>0 then
      local lo,hi = A.bounds(e)
      local foot = {x=goal.x,y=goal.y,z=goal.z+r+1}
      local head = {x=goal.x,y=goal.y,z=goal.z+math.max(r+1,hi.z-lo.z-r)}
      if A.trace_demon(foot,head,{ignore=e,size=r}) then return false end
    end
  end
  return true
end

local function shift(m,e,away)
  if away == (m.mem.__away ~= nil) then return end
  m.mem.__away = away and e or nil
  if m.adapter.phase_shift then m.adapter.phase_shift(e,away)
  elseif e.surfaces then Phase.set(e,away) end
end

-- OC_ShouldTeleportAttack (25216728, 140a2b720) selects a usable path and
-- stores it for the attack. Sample the target-relative fan on the host AAS.
local function landing(ctx,t,p,angle)
  local A,e = ctx.A,ctx.e
  local src = A.position(e)
  local at = p.enemyPosPredictTime and A.predict(t,p.enemyPosPredictTime.value,src) or A.position(t)
  local f = p.arrivalTargetRelative and A.forward(t)
  local axis = f and math.atan(f.y,f.x) or math.atan(src.y-at.y,src.x-at.x)
  local radius = math.max(UPM,(A.body_radius(e) or 0)+(A.body_radius(t) or 0)+1)
  local bound = math.rad(p.maxArrivalAngleOffset.value)
  if not angle then
    local r = ctx.m:uniform()*2-1
    angle = bound*r*(1-(p.maxAngleBias or 0)*(1-math.abs(r)))
  end
  for _,offset in ipairs({angle,-angle,0,bound,-bound}) do
    local point = A.ground_below({x=at.x+radius*math.cos(axis+offset),
                                  y=at.y+radius*math.sin(axis+offset),z=at.z+UPM})
    if clear(A,e,point,true) then return point,offset end
  end
end

local function cancel(m)
  local mem,A = m.mem,m.adapter
  local phase = mem.__phase
  if phase and phase.tell then A.stop_effect(phase.tell) end
  if mem.__away then shift(m,mem.__away,false) end
  mem.__phase,mem.__phase_index = nil,nil
end

local function cover(ctx,t,params)
  local A,e = ctx.A,ctx.e
  local source,at = A.position(e),A.position(t)
  local function valid(goal)
    if not goal or flat(goal,source) < (params.minDistanceFromCurrent or 0)*UPM then return end
    local d = flat(at,goal)
    if d < params.minDistanceFromEnemy or d > params.maxDistanceFromEnemy then return end
    if not clear(A,e,goal,true) then return end
    if params.idealVisibility == 0 then
      local tr = A.trace({x=goal.x,y=goal.y,z=goal.z+UPM},A.center(t),{ignore=e})
      if not tr or not tr.hit or tr.entity == t then return end
    end
    return goal
  end
  local goal = valid(A.find_position(e,t,"new",params))
  if goal then return goal end
  local yaw = math.atan(source.y-at.y,source.x-at.x)
  for _,radius in ipairs({params.minOptimalDistanceFromEnemy,params.minDistanceFromEnemy}) do
    for _,offset in ipairs({0,math.pi/4,-math.pi/4,math.pi/2,-math.pi/2}) do
      local pos = A.ground_below({x=at.x+math.cos(yaw+offset)*radius,
                                  y=at.y+math.sin(yaw+offset)*radius,z=at.z+UPM})
      goal = valid(pos)
      if goal then return goal end
    end
  end
end

function Phase.install(api,classes,target,dot,min_dot,request,choose_hangout)
  Throws.install(api,classes,target,dot,min_dot,request,choose_hangout)
  local C,N,S,cfg = api.conditions,api.actions.snippets,api.actions.states,api.cfg
  if cfg.status then cfg.status.install(api) end
  local paths = cfg.phase.fakePathData
  local rage,damage = cfg.behavior.rageBehaviors or {},api.damage
  C.OC_ShouldRage = C.IMPC_ShouldRage
  function api.damage(m,e,hit)
    if damage then damage(m,e,hit) end
    if (hit.amount or 0) > 0 and rage.angryRageAfterHurtChance
       and m:uniform()*100 < rage.angryRageAfterHurtChance then
      m.mem.__angry_until = m.now() + rage.staleAngryRageThreshold/1000
    end
  end
  local previous = api.combat_frame
  function api.combat_frame(m,e,name,args)
    if name == "ae_phaseShift" then
      shift(m,e,tonumber(args[1]) == 1)
      return true
    end
    return previous(m,e,name,args)
  end
  N.idAISnippet_Shared_PhaseShift = function(ctx,p) shift(ctx.m,ctx.e,p.enable == true) end
  N.idAISnippet_Shared_SetFakePathDataIndex = function(ctx,p)
    if paths[p.index+1] then ctx.m.mem.__phase_index = p.index+1 end
  end
  C.OC_ShouldTeleportAttack = function(ctx,p)
    local t = target(ctx)
    if not t or not ctx.A.alive(t) then return false end
    local goal,angle = landing(ctx,t,p)
    if not goal then return false end
    ctx.m.mem[p.pathKeyMemoryString] = {goal=goal,angle=angle,duration=p.splineMoveTime.value}
    return "TRANSCODE_PERFORM_ACTION"
  end
  local function begin(ctx,row,plan)
    local A,e,m = ctx.A,ctx.e,ctx.m
    if not plan or not clear(A,e,plan.goal,true) then return end
    local phase = {row=row,stage="depart",target=target(ctx),duration=plan.duration or row.defaultMoveDuration.value,
                   goal=plan.goal,angle=plan.angle,origin=A.position(e)}
    m.mem.__phase = phase
    if row.moveDestinationFXEntity then phase.tell = A.play_effect(row.moveDestinationFXEntity,plan.goal) end
    request(ctx,row.moveCycleAnim,row.startTransitionAnim,true)
  end
  local function update(ctx,p)
    local A,e,m = ctx.A,ctx.e,ctx.m
    local s = m.mem.__phase
    if not s then return end
    local t,row,now = s.target,s.row,m.now()
    if not t or not A.alive(t) then cancel(m); return end
    if s.stage == "depart" then
      if not A.animation_reached(e,row.moveCycleAnim) and not A.animation_finished(e) then return end
      shift(m,e,true)
      s.stage,s.start = "move",now
    end
    if s.stage == "move" then
      local f = math.min(1,(now-s.start)/s.duration)
      if p.goalUpdatePathFraction and f <= p.goalUpdatePathFraction then
        local pt,theta = landing(ctx,t,p,s.angle)
        if pt then
          s.goal,s.angle = pt,theta
          if s.tell then A.move_effect(s.tell,pt) end
        end
      end
      if row.moveAIAlongPath and f < 1 then
        local a,b = s.origin,s.goal
        local point = {x=a.x+f*(b.x-a.x),y=a.y+f*(b.y-a.y),z=a.z+f*(b.z-a.z)}
        local tr = A.nav_trace(e,point)
        if tr and tr.reached and clear(A,e,tr.position,false) then A.place(e,tr.position) end
      end
      if f < 1 then return end
      if not clear(A,e,s.goal,true) then cancel(m); request(ctx,cfg.attack_dest,nil,true); return end
      local at = A.position(t)
      local yaw = math.deg(math.atan(at.y-s.goal.y,at.x-s.goal.x))
      A.place(e,s.goal,{pitch=0,yaw=yaw,roll=0})
      A.focus(e,t)
      s.stage,s.arrived = "arrive",now
      request(ctx,cfg.attack_dest,row.stopTransitionAnim,true)
    elseif s.stage == "arrive" then
      if s.tell and now-s.arrived >= row.moveDestinationFXEntityRemoveDelayMS/1000 then
        A.stop_effect(s.tell)
        s.tell = nil
      end
      if A.animation_reached(e,cfg.attack_dest) or A.animation_finished(e) then cancel(m) end
    end
  end
  local function done(ctx) return ctx.m.mem.__phase == nil end
  S.idOpenCombat_TeleportAttack = {
    enter = function(ctx,p)
      local plan = ctx.m.mem[p.pathKeyMemoryString]
      ctx.m.mem[p.pathKeyMemoryString] = nil
      begin(ctx,paths[1],plan)
    end,
    update=update, finished=done, exit=function(ctx) cancel(ctx.m) end,
  }

  C.idAICondition_Generate_Cover = function(ctx) return target(ctx) ~= nil end
  C.idAICondition_Score_Cover_WithDecl = function(ctx,p)
    local params = cfg.cover[p.positioningDecl]
    local goal = params and cover(ctx,target(ctx),params)
    -- A CanUse probe scores the cover before the child FSM starts. The
    -- idle wait passes it through FLAG_PIPE_IO_FULL but clears the motor's
    -- destination. Keep these distinct and revalidate the point on enter.
    ctx.m.mem.__phase_cover = goal
    return goal ~= nil
  end
  local reposition = S.idShared_RepositionMajor
  S.idShared_RepositionMajor = {
    enter = function(ctx,p)
      local mem = ctx.m.mem
      local row = paths[mem.__phase_index]
      if not row or not (p.moveFlags or ""):find("MOVEFL_FAKE_PATH",1,true) then
        return reposition.enter(ctx,p)
      end
      ctx.inst.phase_move = true
      begin(ctx,row,{goal=mem.__phase_cover})
      mem.__phase_cover,mem.__phase_index = nil,nil
    end,
    update=update,
    finished=function(ctx,p)
      if ctx.inst.phase_move then return done(ctx) end
      return reposition.finished(ctx,p)
    end,
    exit=function(ctx,p)
      if ctx.inst.phase_move then ctx.inst.phase_move = nil; cancel(ctx.m) end
      reposition.exit(ctx,p)
    end,
  }

  -- Keep the last safe point for Shared_ReturnToAAS. A ground trace alone
  -- accepts surfaces outside demon navigation, so validate the destination too.
  C.Shared_ReturnToAAS = function(ctx)
    local A,e = ctx.A,ctx.e
    if A.nav_area(e,A.position(e)) then return false end
    local p = A.ground_below(A.position(e))
    if not clear(A,e,p,false) then p = ctx.m.mem.__last_nav end
    if not clear(A,e,p,false) then return false end
    ctx.m.mem.__return_nav = p
    return "TRANSCODE_PERFORM_ACTION"
  end
  S.idShared_ReturnToAAS = {
    enter=function(ctx)
      local mem = ctx.m.mem
      if clear(ctx.A,ctx.e,mem.__return_nav,false) then ctx.A.place(ctx.e,mem.__return_nav) end
      mem.__return_nav = nil
    end,
    finished=function() return true end,
  }
  local tick,interrupt = api.throw_tick,api.guard_interrupt
  function api.throw_tick(m,e,dt)
    local A = m.adapter
    if not m.mem.__phase then
      local p = A.position(e)
      if p and A.nav_area(e,p) then m.mem.__last_nav = p end
    end
    tick(m,e,dt)
  end
  function api.guard_interrupt(m,reaction)
    cancel(m)
    if interrupt then interrupt(m,reaction) end
  end
end

function Phase.set(e,away)
  present(e,away)
  e:set_net_var(key,away)
end

return Phase
