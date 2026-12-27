-- The player's equipment supplies a landed return hit. The defender owns the meter.
local M = {}

function M.new(bucket, data, windows)
  if not bucket or not data or not next(data.credits or {}) then return end
  return {bucket=bucket, data=data, windows=windows, value=0, projectiles=setmetatable({}, {__mode="k"})}
end

function M.open(state, key, node)
  if state and state.windows[key] then
    state.landed=nil
    state.window={key=key, damage=state.windows[key], node=node}
  end
end

function M.close(state, key)
  if state and state.window and (not key or key==state.window.key) then state.window=nil end
end

local function vector(args,i)
  local v={}
  for j=0,2 do
    local n=tonumber(args[i+j])
    if not n or math.abs(n)>=math.huge or n~=n then return end
    v[j+1]=n
  end
  return v
end

function M.confirm(state, e, args)
  local playerName,equipment=args[1],args[2]
  local w=state and state.window
  if not w or w.submitted or w.node~=e:current_animation() or type(playerName)~="string" then return end
  if equipment~="shield" and equipment~="spear" then return end
  local pos,dir
  if #args~=2 then
    if #args~=5 and #args~=8 then return end
    pos=vector(args,3)
    dir=#args==8 and vector(args,6) or nil
    if not pos or (#args==8 and not dir) then return end
  end
  for _,defender in ipairs(entity.all()) do
    if defender:is_player() and defender:alive() and defender:get("name")==playerName then
      w.submitted=true
      state.landed={damage=w.damage,defender=defender,equipment=equipment,position=pos,direction=dir}
      if not e:damage(w.damage,defender) then
        state.landed=nil
        w.submitted=nil
      end
      return
    end
  end
end

local function view_contact(defender,pose)
  local eye=defender:run_event("getViewPos")
  local angles=defender:run_event("getViewAngles",true)
  if not eye or not angles then return end
  local pitch=math.rad(angles.pitch or angles.x or angles[1])
  local yaw=math.rad(angles.yaw or angles.y or angles[2])
  local roll=math.rad(angles.roll or angles.z or angles[3])
  local cp,sp,cy,sy,cr,sr=math.cos(pitch),math.sin(pitch),math.cos(yaw),math.sin(yaw),math.cos(roll),math.sin(roll)
  local function rotate(v)
    local x,y,z=v[1],v[2],v[3]
    local side,height=cr*y-sr*z,sr*y+cr*z
    local front=cp*x+sp*height
    return {x=cy*front-sy*side,y=sy*front+cy*side,z=cp*height-sp*x}
  end
  local p=rotate(pose.position)
  return {x=(eye.x or eye[1])+p.x,y=(eye.y or eye[2])+p.y,z=(eye.z or eye[3])+p.z},rotate(pose.forward)
end

function M.feedback(spec)
  if not spec then return end
  local last=setmetatable({}, {__mode="k"})
  local ref=assert(spec.effect:match("^entities/(.+)$"))
  return function(landed,now)
    local defender=landed.defender
    if last[defender] and now-last[defender]<spec.cooldown then return end
    local pos,dir=landed.position,landed.direction
    if not pos then
      local body=defender:get("thirdPersonBody") or defender
      pos,dir=body:tag(spec.tag)
      if not pos and spec.view_pose then pos,dir=view_contact(defender,spec.view_pose) end
      if not pos then
        for _,joint in ipairs(spec.joints) do
          pos,dir=body:tag(joint)
          if pos and dir then
            pos={pos.x+dir.x*spec.forward_offset,pos.y+dir.y*spec.forward_offset,pos.z+dir.z*spec.forward_offset}
            break
          end
        end
      end
    end
    if not pos then return false end
    local handle=render.play_effect(ref,pos,dir)
    if not handle then return false end
    last[defender]=now
    after(spec.lifetime,function() render.stop_effect(handle) end)
    return true
  end
end

function M.damage(state, e, hit, now)
  if not state or not hit.attacker or not hit.attacker:is_player() or not hit.amount or hit.amount<=0 then return end
  local name=(hit.damage or ""):gsub("^mods/[^/]+/","")
  local credit=state.data.credits[name]
  if not credit then return end
  local points,shield=credit.parryMeterValue,nil
  if state.data.reflected_damage[name] then
    local shot=hit.inflictor
    if not shot or shot==hit.attacker or state.projectiles[shot] then return end
    state.projectiles[shot]=true
  else
    local landed=state.landed
    local w=state.window
    if landed then
      if landed.defender~=hit.attacker or landed.damage~=name or (hit.inflictor and hit.inflictor~=hit.attacker) then return end
      if landed.equipment=="spear" then points=credit.spearParryMeterValue or points end
      if landed.equipment=="shield" then shield=landed end
      state.landed=nil
    elseif not w or w.damage~=name or e:current_animation()~=w.node then return end
    state.window=nil
  end
  local b=state.bucket
  if state.last then
    local elapsed=math.max(0,now-state.last-(b.decayDelay or 0)/1000)
    state.value=math.max(0,state.value+(b.decayRate or 0)*elapsed)
  end
  state.last=now
  local total=math.min(b.maxValue,state.value+points)
  local full=total>=b.maxValue
  state.value=full and 0 or total
  return full and "PAIN_FALTER" or nil, total, shield
end

return M
