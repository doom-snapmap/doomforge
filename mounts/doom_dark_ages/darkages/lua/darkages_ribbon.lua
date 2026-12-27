-- Sample the source curve on the actor's current pose and draw it with the native ribbon emitter.
local M = {}
local min,max,floor=math.min,math.max,math.floor
local particle_knots
local spatial_strip
local serial=0

local function mix(a,b,t)
  return {a[1]+(b[1]-a[1])*t,a[2]+(b[2]-a[2])*t,a[3]+(b[3]-a[3])*t}
end

local function unit(x,y,z)
  local length=math.sqrt(x*x+y*y+z*z)
  if length<1e-10 then return 0,0,0 end
  return x/length,y/length,z/length
end

local function value(rows,t)
  for i=2,#rows do
    local a,b=rows[i-1],rows[i]
    if t<=b[1] then return a[2]+(b[2]-a[2])*max(0,(t-a[1])/(b[1]-a[1])) end
  end
  return rows[#rows][2]
end

local function sample(tags,t)
  local n=#tags-1
  local f=max(0,min(1,t))*n
  local i=min(n,1+floor(f))
  return mix(tags[i],tags[i+1],f-(i-1))
end

local function knot(tags,spec,t,radius)
  local p=sample(tags,t)
  local q=sample(tags,t+.01)
  local x,y,z=unit(q[1]-p[1],q[2]-p[2],q[3]-p[3])
  local bx,by,bz=unit(-z,z,x-y)
  local nx,ny,nz=by*z-bz*y,bz*x-bx*z,bx*y-by*x
  local angle=2*math.pi*(t*spec.turns+spec.phase)
  local a,b=radius*math.cos(angle),radius*math.sin(angle)
  return {p[1]+bx*a+nx*b,p[2]+by*a+ny*b,p[3]+bz*a+nz*b}
end

local function smooth(p,a,b,q,t)
  local v={}
  for c=1,3 do
    local p0,p1,p2,p3=p[c],a[c],b[c],q[c]
    v[c]=p1+.5*t*((p2-p0)+t*((2*p0-5*p1+4*p2-p3)+t*(3*p1-3*p2+p3-p0)))
  end
  return v
end

function M.sample(tags,s,elapsed)
  if elapsed<=0 or s.one_shot and elapsed>=s.life then return {} end
  local progress=s.reveal>0 and min(1,elapsed/s.reveal) or 1
  local n=s.knots>0 and s.knots or min(128,2+floor(s.rate*min(elapsed,s.life)))
  local turns={}
  for i=1,n do
    local t=(i-1)/(n-1)*progress
    local age=s.one_shot and min(1,elapsed/s.life) or min(1,elapsed/s.life,1-t)
    turns[i]=knot(tags,s,t,s.radius*value(s.radius_curve,age))
  end
  local result={turns[1]}
  local steps=s.smooth and max(1,s.subdivisions) or 1
  for i=1,#turns-1 do
    for j=1,steps do
      result[#result+1]=smooth(turns[max(1,i-1)],turns[i],turns[i+1],turns[min(n,i+2)],j/steps)
    end
  end
  return result
end

local function colour(s,t,fade)
  local rows=s.colours
  local rgb={1,1,1}
  local opacity=1
  if rows and #rows>0 then
    rgb=rows[#rows][2]
    opacity=rgb[4] or 1
    for i=2,#rows do
      local a,b=rows[i-1],rows[i]
      if t<=b[1] then
        local at=max(0,(t-a[1])/(b[1]-a[1]))
        rgb=mix(a[2],b[2],at)
        opacity=(1-at)*(a[2][4] or 1)+at*(b[2][4] or 1)
        break
      end
    end
  end
  local alpha=s.fade_in>0 and min(1,t/s.fade_in)^s.fade_power or 1
  if s.fade_out and s.fade_out>0 then alpha=alpha*min(1,(1-t)/s.fade_out) end
  return {rgb[1],rgb[2],rgb[3],min(1,max(0,fade*alpha*opacity))}
end

function M.close(paths)
  for _,stage in ipairs(paths) do
    for _,emitter in ipairs(stage.emitters) do emitter:remove() end
    stage.emitters={}
  end
end

function M.open(specs,start)
  serial=(serial+1)&0xffffffff
  local paths={}
  for _,s in ipairs(specs) do
    -- The build follows the authoring path. Lua spawn takes a name relative to the mod's entity namespace.
    local stage={spec=s,emitters={},name=assert(s.emitter:match("^entities/(.+)$"))}
    if s.kind=="particle_knots" then
      particle_knots=particle_knots or require("darkages_knots")
      stage.velocities=particle_knots.velocities(s,start)
    elseif s.kind=="spatial_strip" or s.kind=="spatial_model" then
      spatial_strip=spatial_strip or require("darkages_strip")
      stage.started=start
      stage.seed=(floor(start*1000)*31+serial*127+#paths)&0xffffffff
    end
    paths[#paths+1]=stage
  end
  return paths
end

function M.draw(paths,e,age,duration,lifetime,spawn_emitter)
  local tags={}
  local frames={}
  local count=0
  for _,stage in ipairs(paths) do
    local s=stage.spec
    local points={}
    local path,colour_age={},0
    if s.kind=="spatial_strip" or s.kind=="spatial_model" then
      local tag=s.tags[1]
      if not frames[tag] then
        local pose={e:tag_frame(tag)}
        if #pose~=4 then return false,"missing tag frame "..tag end
        for i,v in ipairs(pose) do pose[i]={v.x,v.y,v.z} end
        frames[tag]=pose
      end
      points=frames[tag]
    elseif not stage.velocities or particle_knots.visible(s,age) then
      for i,tag in ipairs(s.tags) do
        if not tags[tag] then
          local pos
          if tag=="" then pos=e:position() else pos=e:tag(tag) end
          if not pos then return false,"missing tag "..tag end
          tags[tag]={pos.x,pos.y,pos.z}
        end
        points[i]=tags[tag]
      end
      if stage.velocities then path,colour_age=particle_knots.sample(stage,points,age,smooth)
      else path,colour_age=M.sample(points,s,age),min(1,age/s.life) end
    end
    local fade=age<=duration and 1 or (lifetime-age)/max(.0001,lifetime-duration)
    if s.kind=="spatial_model" then
      local n=spatial_strip.draw_model(stage,points,age,fade,spawn_emitter)
      if not n then return false,"draw "..stage.name end
      count=count+n
      goto next_stage
    end
    if s.kind=="spatial_strip" then
      local n=spatial_strip.draw(stage,points,age,duration,fade,smooth,spawn_emitter)
      if not n then return false,"draw "..stage.name end
      count=count+n
      goto next_stage
    end
    local col=colour(s,colour_age,fade)
    local n=0
    -- Adjacent strips share the last point when the native 128-node pool is full.
    for first=1,#path-1,127 do
      n=n+1
      local emitter=stage.emitters[n]
      if not emitter then
        emitter=spawn_emitter(stage.name,path[first])
        if not emitter then return false,"spawn "..stage.name end
        stage.emitters[n]=emitter
      end
      local points={}
      for i=first,min(#path,first+127) do points[#points+1]=path[i] end
      if not emitter:draw_ribbon(points,col) then return false,"draw "..stage.name end
      count=count+#points
    end
    for i=#stage.emitters,n+1,-1 do stage.emitters[i]:remove();stage.emitters[i]=nil end
    ::next_stage::
  end
  return true,count
end

return M
