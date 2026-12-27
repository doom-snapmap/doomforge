-- A grid retains its native parent and independently colliding projectile children.
local M = {}
local units = require("units").UNITS_PER_METRE

local function curve(tab,t)
  if not tab or #tab.knots==0 then return nil end
  local a=tab.knots[1]
  for i=2,#tab.knots do
    local b=tab.knots[i]
    if t<=b[1] then
      local part=b[1]==a[1] and 1 or math.max(0,(t-a[1])/(b[1]-a[1]))
      return tab.lo+(tab.hi-tab.lo)*(a[2]+(b[2]-a[2])*part)
    end
    a=b
  end
  return tab.lo+(tab.hi-tab.lo)*a[2]
end
M.curve=curve

local function physical(tab,x)
  if not tab or tab.right<=tab.left then return nil end
  return curve(tab,math.max(0,math.min(1,(x-tab.left)/(tab.right-tab.left))))
end

local function length(v)
  return math.sqrt(v.x*v.x+v.y*v.y+v.z*v.z)
end

local function toward(v,delta,step)
  local a,b=length(v),length(delta)
  if a==0 or b==0 or step<=0 then return v end
  local x,y,z=v.x/a,v.y/a,v.z/a
  local tx,ty,tz=delta.x/b,delta.y/b,delta.z/b
  local dot=math.max(-1,math.min(1,x*tx+y*ty+z*tz))
  local angle=math.acos(dot)
  if step>=angle then return {x=tx*a,y=ty*a,z=tz*a} end
  local px,py,pz=tx-dot*x,ty-dot*y,tz-dot*z
  local n=math.sqrt(px*px+py*py+pz*pz)
  if n<1e-7 then
    if math.abs(z)<.9 then px,py,pz=-y,x,0 else px,py,pz=0,-z,y end
    n=math.sqrt(px*px+py*py+pz*pz)
  end
  local c,s=math.cos(step)*a,math.sin(step)*a/n
  return {x=x*c+px*s,y=y*c+py*s,z=z*c+pz*s}
end
M.physical,M.toward=physical,toward

local function transform(cell,shapes,age,curves)
  local w,h,z,rotation,ang=1,1,0,0,0
  for _,shape in ipairs(shapes or {}) do
    local elapsed=age*1000-(shape.delay or 0)
    local value=shape.constantValue or 0
    if shape.type=="GRIDSPACE_FLOAT_TYPE_TABLE" then
      local t=(shape.duration and shape.duration>0) and math.max(0,elapsed)/shape.duration or 0
      value=curve(curves[shape.table],shape.loopTable and t%1 or math.min(t,1))
      if not value then return nil end
    end
    if shape.category=="GRIDSPACE_FLOAT_CATEGORT_GRID_SCALE_WIDTH" then w=value
    elseif shape.category=="GRIDSPACE_FLOAT_CATEGORT_GRID_SCALE_HEIGHT" then h=value
    elseif shape.category=="GRIDSPACE_FLOAT_CATEGORY_GRID_ROTATION_Z"
        or shape.category=="GRIDSPACE_FLOAT_CATEGORY_GRID_ROTATION_X" then rotation=math.rad(value)
    elseif shape.category=="GRIDSPACE_FLOAT_CATEGORY_Z_OFFSET" then z=value
    elseif shape.category=="GRIDSPACE_FLOAT_CATEGORY_INITIAL_ANGULAR_OFFSET" then
      ang=value
      if shape.randomValueInRange and shape.randomValueInRange.maxRange then
        local lo,hi=shape.randomValueInRange.minRange or 0,shape.randomValueInRange.maxRange
        if hi>lo then ang=lo+(hi-lo)*math.random() elseif lo>0 then ang=lo end
      end
    else return nil end
  end
  local x,y=cell.x*w,cell.y*h
  return (x*math.cos(rotation)-y*math.sin(rotation))*units,(x*math.sin(rotation)+y*math.cos(rotation)+z)*units,ang
end

local function point(origin,right,up,x,y)
  return {x=origin.x+right.x*x+up.x*y,y=origin.y+right.y*x+up.y*y,z=origin.z+right.z*x+up.z*y}
end

local function basis(delta)
  local xy=math.sqrt(delta.x^2+delta.y^2)
  local norm=math.sqrt(xy^2+delta.z^2)
  if norm==0 then return nil end
  local right=xy>0 and {x=-delta.y/xy,y=delta.x/xy,z=0} or {x=1,y=0,z=0}
  return right,{x=-delta.z*right.y/norm,y=delta.z*right.x/norm,z=(delta.x*right.y-delta.y*right.x)/norm}
end

function M.new(data,clock)
  local live,running={},false
  local values=data.projectile_data
  local function fire(owner,source,origin,target)
    local shot=owner:fire(data.shots[source],origin,target)
    -- Scripted projectiles start their own flight loop. The firing cue belongs to the launch.
    local cue=values.fire_sounds and values.fire_sounds[source]
    if shot and cue then shot:play_sound(cue) end
    return shot
  end
  local function tick(tr,dt)
    local parent=tr.parent
    local p=parent:position()
    if tr.linked_explosions then
      local exploded=parent:get("state")=="EXPLODED"
      for i=#tr.children,1,-1 do
        local c=tr.children[i]
        if c.explode_parent and c.shot:get("state")=="EXPLODED" then
          if not exploded and parent:alive() then exploded=parent:explode() end
          -- Leave the impact effect on its original projectile until native removal.
          table.remove(tr.children,i)
        end
      end
      if exploded then
        for _,c in ipairs(tr.children) do if c.shot:alive() then c.shot:remove() end end
        return false
      end
    end
    if p and (tr.flight.removeAfterDistance or tr.seek) then
      local last=tr.last
      tr.distance=tr.distance+math.sqrt((p.x-last.x)^2+(p.y-last.y)^2+(p.z-last.z)^2)
      tr.last=p
      if tr.flight.removeAfterDistance and tr.distance>=tr.flight.removeAfterDistance*units then parent:remove();p=nil end
    end
    if not p or not parent:alive() or (parent.get and parent:get("state") == "EXPLODED") then
      for _,c in ipairs(tr.children) do if c.shot:alive() then c.shot:remove() end end
      return false
    end
    local v=parent:velocity()
    if not v then return false end
    local age=clock()-tr.start
    local speed=length(v)
    local next_speed
    if tr.speed_table then
      local value=physical(tr.speed_table,age)
      if value then next_speed=value*units end
    elseif tr.flight.acceleration then
      next_speed=speed+tr.flight.acceleration*units*dt
    end
    if tr.seek and tr.target:alive() then
      local s=tr.seek
      if s.maxSeekTime and age*1000>=s.maxSeekTime then
        if s.maxSeekTimeBehavior=="MSTB_EXPLODE" then
          parent:explode()
          for _,c in ipairs(tr.children) do if c.shot:alive() then c.shot:remove() end end
          return false
        end
        tr.seek=nil
      end
    end
    if tr.seek and not tr.seek_disabled and tr.target:alive() then
      local s=tr.seek
      local t=tr.target:position()
      if t then
        local delta={x=t.x-p.x,y=t.y-p.y,z=t.z-p.z}
        local dist_m=length(delta)/units
        if s.explodeRange and dist_m<=s.explodeRange then
          parent:explode()
          for _,c in ipairs(tr.children) do if c.shot:alive() then c.shot:remove() end end
          return false
        end
        local delay_ms=type(s.delayTime)=="table" and (s.delayTime.minRange or 0) or (s.delayTime or 0)
        local delay_m=type(s.delayRequiredTravelDistance)=="table" and (s.delayRequiredTravelDistance.minRange or 0) or (s.delayRequiredTravelDistance or 0)
        if age*1000>=delay_ms and tr.distance/units>=delay_m then
          if s.disableSeekDistance and dist_m<=s.disableSeekDistance then
            tr.seek_disabled=true
          else
            local rate
            if s.curve_only then
              local input=dist_m
              if s.turnSpeedCurveType=="TURN_SPEED_CURVE_TYPE_DIST_TRAVELED" then input=tr.distance/units
              elseif s.turnSpeedCurveType=="TURN_SPEED_CURVE_TYPE_TIME_SINCE_SEEK_START" then input=age end
              rate=physical(values.curves[s.turnSpeedCurve],input)
            elseif s.useDefaultTurnSpeed then
              rate=s.defaultTurnSpeed or 90
            end
            if rate and rate>0 then
              local step=math.rad(rate)*dt
              if s.maxTotalTurnAngle then
                local rem=math.rad(s.maxTotalTurnAngle)-(tr.turned or 0)
                if rem<=0 then tr.seek_disabled=true; step=0 else step=math.min(step,rem) end
              end
              if step>0 then
                local nv=toward(v,delta,step)
                local a,b=length(v),length(nv)
                if a>0 and b>0 then
                  local dot=math.max(-1,math.min(1,(v.x*nv.x+v.y*nv.y+v.z*nv.z)/(a*b)))
                  tr.turned=(tr.turned or 0)+math.acos(dot)
                end
                v=nv
                next_speed=next_speed or speed
              end
            end
          end
        end
      end
    end
    if next_speed and next_speed>0 and speed>0 then
      if tr.flight.speed_limit then next_speed=math.min(next_speed,tr.flight.speed_limit*units) end
      local scale=next_speed/speed
      v={x=v.x*scale,y=v.y*scale,z=v.z*scale}
      parent:steer({x=p.x+v.x,y=p.y+v.y,z=p.z+v.z},next_speed)
    end
    if not tr.pattern then return true end
    local right,up=tr.right,tr.up
    if not tr.pattern.alignToParentLaunchAxis then right,up=basis(v) end
    if not right then return true end
    local center={x=p.x+v.x*dt,y=p.y+v.y*dt,z=p.z+v.z*dt}
    if tr.pending and #tr.pending>0 then
      for i=#tr.pending,1,-1 do
        local pend=tr.pending[i]
        if age*1000>=pend.delay_ms then
          table.remove(tr.pending,i)
          local x,y=transform(pend,pend.shapes,age,values.curves)
          if x and tr.owner:alive() then
            pend.shot=fire(tr.owner,pend.decl,point(center,right,up,x,y),tr.target)
            if pend.shot then
              if pend.explode_parent then tr.linked_explosions=true end
              if tr.on_child then tr.on_child(pend.shot) end
              tr.children[#tr.children+1]=pend
              if tr.recurse then tr.recurse(tr.owner,tr.target,pend.decl,pend.shot,tr.on_child) end
            end
          end
        end
      end
    end
    for i=#tr.children,1,-1 do
      local c=tr.children[i]
      local at=c.shot:position()
      if not at or not c.shot:alive() then table.remove(tr.children,i)
      else
        local x,y=transform(c,c.shapes,age+dt,values.curves)
        if x then
          local q=point(center,right,up,x,y)
          local dx,dy,dz=q.x-at.x,q.y-at.y,q.z-at.z
          local speed=math.sqrt(dx*dx+dy*dy+dz*dz)/dt
          if speed>0 then c.shot:steer(q,speed) end
        end
      end
    end
    return #tr.children>0 or (tr.pending and #tr.pending>0)
  end
  local function drive()
    if running then return end
    running=true
    run(function()
      local last=clock()
      while #live>0 do
        wait(0)
        local at=clock()
        local dt=at-last
        if dt>0 then
          for i=#live,1,-1 do if not tick(live[i],dt) then table.remove(live,i) end end
          last=at
        end
      end
      running=false
    end)
  end
  local function spread_aim(origin,v,right,up,cx,cy,ang_deg)
    local spd=length(v)
    if spd<=0 then return nil end
    local fwd={x=v.x/spd,y=v.y/spd,z=v.z/spd}
    local rad=math.sqrt(cx*cx+cy*cy)
    local dir=fwd
    if rad>0 and ang_deg and ang_deg~=0 then
      local a=math.rad(ang_deg)
      local ca,sa=math.cos(a),math.sin(a)
      local rx,ry=cx/rad,cy/rad
      dir={
        x=fwd.x*ca+(right.x*rx+up.x*ry)*sa,
        y=fwd.y*ca+(right.y*rx+up.y*ry)*sa,
        z=fwd.z*ca+(right.z*rx+up.z*ry)*sa,
      }
    end
    local reach=1000
    return {x=origin.x+dir.x*reach,y=origin.y+dir.y*reach,z=origin.z+dir.z*reach}
  end
  local launch
  launch=function(e,target,source,parent,on_child)
    local desc=values.grids and values.grids[source]
    local flight=(values.flights or {})[source] or {}
    local speed_table=values.curves[flight.acceleration_curve]
    local seek=flight.seek and (flight.seek.curve_only or flight.seek.useDefaultTurnSpeed) and target and flight.seek
    if not parent or not (desc or speed_table or seek or flight.acceleration or flight.removeAfterDistance) then return end
    local p,v=parent:position(),parent:velocity()
    local right,up
    if v then right,up=basis(v) end
    if not right or not p then return end
    local tr={owner=e,parent=parent,start=clock(),right=right,up=up,pattern=desc,flight=flight,last=p,distance=0,
              children={},pending={},speed_table=speed_table,seek=seek,target=target,on_child=on_child,recurse=launch}
    for _,name in ipairs(desc and desc.gridSpaceDecls or {}) do
      local pattern=desc.patterns[name]
      if pattern then
        for _,cell in ipairs(pattern.gridData or {}) do
          for _,row in ipairs(desc.gridSpaceAttributeTable or {}) do
            local ref=data.shots[row.projectileDecl]
            if ref and (cell.cellData or 0)==(row.gridSpaceValue or 0) then
              local c={x=(cell.column or 0)-(pattern.width-1)/2,y=(cell.row or 0)-(pattern.height-1)/2,
                       shapes=row.behaviors,decl=row.projectileDecl,explode_parent=row.explodeParentOnMyExplosion}
              local x,y,ang=transform(c,c.shapes,0,values.curves)
              if x then
                local spawn_only=(row.flags=="GRIDSPACE_FLAGS_SPAWNONGRID")
                local delay_ms=row.delay and (row.delay.minRange or 0) or 0
                if spawn_only then
                  local orig=point(p,right,up,x,y)
                  local aim=spread_aim(orig,v,right,up,c.x,c.y,ang) or target
                  local child=fire(e,row.projectileDecl,orig,aim)
                  if child then
                    if on_child then on_child(child) end
                    launch(e,target,row.projectileDecl,child,on_child)
                  end
                elseif delay_ms>0 then
                  c.delay_ms=delay_ms
                  tr.pending[#tr.pending+1]=c
                else
                  c.shot=fire(e,row.projectileDecl,point(p,right,up,x,y),target)
                  if c.shot then
                    if c.explode_parent then tr.linked_explosions=true end
                    if on_child then on_child(c.shot) end
                    tr.children[#tr.children+1]=c
                    launch(e,target,row.projectileDecl,c.shot,on_child)
                  end
                end
              end
            end
          end
        end
      end
    end
    if desc and desc.hideParentProjectile and #tr.children==0 and #tr.pending==0 then
      if parent:alive() then parent:remove() end
      return
    end
    if #tr.children>0 or #tr.pending>0 or speed_table or seek or flight.acceleration or flight.removeAfterDistance then
      live[#live+1]=tr;drive()
    end
  end
  return {fire=fire,launch=launch}
end

return M
