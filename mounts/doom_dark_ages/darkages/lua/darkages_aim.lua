local units = require("units").UNITS_PER_METRE
local M = {}

local function at_difficulty(rows, difficulty)
  local selected
  for _, row in ipairs(rows or {}) do
    if row.difficulty <= difficulty and (not selected or row.difficulty >= selected.difficulty) then selected=row end
  end
  return selected
end

local function direction(axis, v)
  local result = {}
  for _, k in ipairs({"x","y","z"}) do
    result[k] = axis.forward[k]*v[1]+axis.left[k]*v[2]+axis.up[k]*v[3]
  end
  return result
end

local function distance(a, b)
  return ((a.x-b.x)^2+(a.y-b.y)^2+(a.z-b.z)^2)^.5
end

function M.bind(classes, A, data, target)
  local N, C = classes.actions.snippets, classes.conditions
  if data.prediction then
    N.idAISnippet_Shared_SelectNewPredictionOffset = function(ctx,p)
      local d = ctx.m.opts.difficulty
      local distribution = at_difficulty(data.prediction.tables[p.tableName or "default"], d)
      local limits = at_difficulty(data.prediction.ranges, d)
      local k = 1-2*(A.random(32768)-1)/32767
      local offset = k
      if distribution then
        local i = 1
        while i < 20 and distribution.cumulative[i] <= math.abs(k) do i=i+1 end
        local jitter = i<20 and (A.random(32768)-1)/32767 or 0
        offset = (k<0 and -1 or 1)*(i-1+jitter)/20
      end
      local path = "aiVolatile.difficultyInfo.smoothedPrediction"
      local current = ctx.e:get(path.."Lerp")
      if current ~= nil then
        ctx.e:set(path.."Delta_last",current)
        ctx.e:set(path.."Delta_next",offset*(limits and limits.range or .01905*units))
      end
    end
  end
  if not data.throw_variants then return end
  local inherited = C.Shared_CanThrowProjectile
  local function choice(ctx,t,anim,projectile,delay)
    local rows, shot = data.throw_variants[anim], data.linear_throws[projectile]
    if not rows or not shot then return end
    local p, axis, q = ctx.e:position(), ctx.e:axis(), t:position()
    if not p or not axis or not q then return end
    for _,row in ipairs(rows) do
      local from = direction(axis,row.position)
      from.x, from.y, from.z = from.x+p.x, from.y+p.y, from.z+p.z
      local time = delay+distance(from,q)/(shot.speed*units)
      local to = A.predict(t,time,from)
      if to then
        local length = distance(from,to)
        local f = direction(axis,row.forward)
        local dot = f.x*(to.x-from.x)+f.y*(to.y-from.y)+f.z*(to.z-from.z)
        if length>0 and length <= shot.range*units and dot >= shot.dot*length then
          local hit = physics.trace(from,to,{radius=shot.radius*units,ignore=ctx.e})
          if not hit or hit.entity==t then
            return {projectile=projectile,anim=anim,target=t,to=to,index=row.index,delay=delay}
          end
        end
      end
    end
  end
  C.Shared_CanThrowProjectile = function(ctx,p)
    if not data.throw_variants[p.throwAnim] or not data.linear_throws[p.projectileDecl] then
      return inherited(ctx,p)
    end
    local t = target(ctx)
    if not t or not A.alive(t) or not A.can_see(ctx.e,t) then return false end
    local throw = choice(ctx,t,p.throwAnim,p.projectileDecl,p.launchDelayInSeconds or 0)
    if not throw then return false end
    ctx.m.mem.__throw = throw
    return "TRANSCODE_OC_THROW_PROJECTILE"
  end
  local update = N.idAISnippet_Shared_UpdateTrajectories
  N.idAISnippet_Shared_UpdateTrajectories = function(ctx,p)
    local throw = ctx.m.mem.__throw
    if not throw or throw.index==nil then
      if update then return update(ctx,p) end
      return
    end
    local t = target(ctx)
    if t and A.alive(t) then
      local selected = choice(ctx,t,p.viaAnim or throw.anim,throw.projectile,throw.delay)
      if selected then ctx.m.mem.__throw = selected end
    end
  end
  N.idAISnippet_Shared_SetScalarToProjectileIndex = function(ctx,p)
    local throw = ctx.m.mem.__throw
    if throw and throw.index~=nil and A.alive(throw.target) then A.anim_variable(ctx.e,p.scalarName,throw.index) end
  end
end

return M
