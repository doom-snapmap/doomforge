-- Position and projectile queries used by the guard and the summoned AI.
-- Explicit offsets are in metres along the actor's forward, left and up axes.
local fsm = require("fsm")
local U = require("units").UNITS_PER_METRE
local M = {}

local function generate(ctx, points, face)
  local A, e, mem = ctx.A, ctx.e, ctx.m.mem
  local p, f = A.position(e), A.forward(e)
  mem.__positions = {}
  if not p or not f then return false end
  if face then
    local t = A.position(face)
    if t then
      local x, y = t.x-p.x, t.y-p.y
      local length = math.sqrt(x*x + y*y)
      if length > 0 then f = {x=x/length, y=y/length} end
    end
  end
  for _, offset in ipairs(points or {}) do
    local x, y = (offset.x or 0)*U, (offset.y or 0)*U
    mem.__positions[#mem.__positions+1] = {
      x = p.x + x*f.x - y*f.y, y = p.y + x*f.y + y*f.x, z = p.z + (offset.z or 0)*U }
  end
  return #mem.__positions > 0
end

local function filter(ctx, valid)
  local points = ctx.m.mem.__positions or {}
  for i = #points, 1, -1 do
    if not valid(points[i]) then table.remove(points, i) end
  end
  return #points > 0
end

local function select_goal(ctx, p)
  local points = ctx.m.mem.__positions or {}
  if #points == 0 then return false end
  local point = points[ctx.m.random(#points)]
  ctx.m.mem.__move_goal = point
  if p.positionKeyName then ctx.m.blackboard[p.positionKeyName] = point end
  return true
end

local function navigable(ctx)
  return filter(ctx, function(point) return ctx.A.path_to(ctx.e, point) ~= nil end)
end

local function within_angle(x, y, f, angle)
  if not angle then return true end
  if not f then return false end
  local len = math.sqrt((x*x+y*y)*(f.x*f.x+f.y*f.y))
  return len > 0 and x*f.x + y*f.y >= len * math.cos(math.rad(fsm.val(angle, 180)))
end

local function projectile_type(entity)
  local name = entity:definition() or ""
  if name:find("rocket",1,true) then return "ROCKET_STRAIGHT" end
  if name:find("sticky",1,true) then return "STICKY_BOMB" end
  if name:find("grenade",1,true) then return "GRENADE" end
end

function M.install(api, target)
  local cfg, C, N = api.cfg, api.conditions, api.actions.snippets
  function cfg.variations_fit(ctx, p, band)
    local t = target(ctx)
    if not t then return false end
    local origin = ctx.A.position(t)
    if not origin then return false end
    -- A pose probe must not overwrite an active path query's candidate list.
    local previous = ctx.m.mem.__positions
    generate(ctx, p.endpointVariations, p.faceActionTarget and t)
    local points = ctx.m.mem.__positions
    ctx.m.mem.__positions = previous
    for _, point in ipairs(points) do
      local d = math.sqrt((point.x-origin.x)^2 + (point.y-origin.y)^2 + (point.z-origin.z)^2)
      if d >= (band.minDistanceFromEnemy or 0) and d <= (band.maxDistanceFromEnemy or math.huge) then
        return true
      end
    end
    return false
  end
  C.Shared_HasBlackboardEntry = function(ctx,p) return ctx.m.blackboard[p.entryName] ~= nil end
  C.idAICondition_Shared_SpawnedByPlayer = function(ctx)
    local owner = require("eternal_summon").owner(ctx.e)
    return owner ~= nil and ctx.A.is_player(owner)
  end
  C.idAICondition_Generate_Positions_Explicit = function(ctx,p)
    return generate(ctx,p.explicitPoints_modelSpace)
  end
  C.idAICondition_Filter_Positions_Nav = navigable
  C.idAICondition_Score_Positions_Random = select_goal
  C.idAICondition_Generate_Animations = function(ctx,p)
    if not generate(ctx, p.endpointVariations, p.faceActionTarget and target(ctx)) then return false end
    local points = ctx.m.mem.__positions
    if p.useVariationsOnly == false then points[#points+1] = ctx.A.position(ctx.e) end
    if p.randomize then
      for i = #points, 2, -1 do
        local j = ctx.m.random(i)
        points[i], points[j] = points[j], points[i]
      end
    end
    return not p.navigateToStartpoints or navigable(ctx)
  end
  C.idAICondition_Filter_PosePosition_EnemyDistance = function(ctx,p)
    local t = target(ctx)
    local point = t and ctx.A.position(t)
    if not point then return false end
    local r = p.validDistanceRange or {}
    local d = ctx.A.distance(ctx.e,t)/U
    return filter(ctx,function(v)
      local dist = math.sqrt((point.x-v.x)^2 + (point.y-v.y)^2 + (point.z-v.z)^2)/U
      return (dist >= (r.minRange or 0) and dist <= (r.maxRange or math.huge))
          or (p.allowInvalid_closer and dist < d)
    end)
  end
  -- The machine runs requiredConditions before the transition's own test.
  C.Shared_AnimQueries = function(ctx,p)
    if (fsm.has_flag(p.testTypes,"TF_NAV_PATH") or fsm.has_flag(p.testTypes,"TF_NAV_ENDPOINT"))
        and not navigable(ctx) then return false end
    return select_goal(ctx,p)
  end
  C.idAICondition_Shared_EnemyMinAttackWait = function(ctx,p)
    local last = ctx.m.mem.__attack_started
    return not last or ctx.m.now()-last >= fsm.val(p.secondsRequired,0)
  end
  C.idAICondition_Shared_HasAvoidEntity = function(ctx,p)
    local A, e, mem = ctx.A, ctx.e, ctx.m.mem
    local b, pos = cfg.bounds.evade, A.position(e)
    if not b or not pos then return false end
    local r = p.distanceRange or {}
    for _, hit in ipairs(A.incoming_projectiles(e, {x=b.x*U,y=b.y*U,z=b.z*U})) do
      local shot = hit.projectile
      local loc, kind = A.position(shot), projectile_type(shot)
      if loc and (not p.validTypes or fsm.has_flag(p.validTypes,kind))
          and (not mem.__ignored_shots or mem.__ignored_shots[shot] ~= shot:spawn_id()) then
        local d = A.distance(e,shot)/U
        local x,y = loc.x-pos.x, loc.y-pos.y
        if d >= (r.minRange or 0) and d <= (r.maxRange or math.huge)
            and within_angle(x,y,A.forward(e),p.fovHalfAngle)
            and within_angle(-x,-y,shot:velocity(),p.velocityFovHalfAngle) then
          mem.__incoming = hit
          return true
        end
      end
    end
    return false
  end
  N.idAISnippet_Shared_RemoveProjectilesFromTrackedLists = function(ctx,p)
    local mem = ctx.m.mem
    local shot = mem.__incoming and mem.__incoming.projectile
    if shot and (not p.validTypes or fsm.has_flag(p.validTypes,projectile_type(shot))) then
      mem.__ignored_shots = mem.__ignored_shots or setmetatable({}, {__mode="k"})
      mem.__ignored_shots[shot], mem.__incoming = shot:spawn_id(), nil
    end
  end
end

return M
