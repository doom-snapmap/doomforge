-- Evaluate an emitter-space strand at its current pose. The stock renderer draws its visible faces.
local M={}
local abs,cos,sin,pi=math.abs,math.cos,math.sin,math.pi
local min,max,floor=math.min,math.max,math.floor
local clamp=function(x) return min(1,max(0,x)) end
local easings={
  LINEAR=function(t) return t end, IN_QUAD=function(t) return t*t end, OUT_QUAD=function(t) return 1-(1-t)^2 end,
  IN_CUBIC=function(t) return t*t*t end, OUT_CUBIC=function(t) return 1-(1-t)^3 end,
  IN_SINE=function(t) return 1-cos(t*pi*.5) end, OUT_SINE=function(t) return sin(t*pi*.5) end,
  IN_EXPO=function(t) return t==0 and 0 or 2^(10*t-10) end,
  OUT_EXPO=function(t) return t==1 and 1 or 1-2^(-10*t) end,
}
local function curve(c,t,u,rand)
  local value=1
  for i=2,#c do
    local m=c[i]
    local clock=m[2]=="length" and u or t
    if m[1]=="ramp" then value=value*(m[3]+(m[4]-m[3])*easings[m[5]](clock))
    elseif m[1]=="random" then value=value*(m[2]+(m[3]-m[2])*rand)
    elseif m[1]=="remap" then value=m[2]+(m[3]-m[2])*value
    else
      if m[3]>0 then value=value*easings[m[5]](clamp(clock/m[3])) end
      if m[4]>0 then value=value*easings[m[6]](clamp((1-clock)/m[4])) end
    end
  end
  return c[1]*value
end
local function add(a,b,f) return {a[1]+b[1]*f,a[2]+b[2]*f,a[3]+b[3]*f} end
local function unit(a)
  local n=math.sqrt(a[1]^2+a[2]^2+a[3]^2)
  if n<1e-8 then return {0,0,0} end
  return {a[1]/n,a[2]/n,a[3]/n}
end
local function cross(a,b) return {a[2]*b[3]-a[3]*b[2],a[3]*b[1]-a[1]*b[3],a[1]*b[2]-a[2]*b[1]} end
local function dot(a,b) return a[1]*b[1]+a[2]*b[2]+a[3]*b[3] end
local function transformed(v,ops,t,u,rand,parametric)
  for _,op in ipairs(ops) do
    if op[1]=="offset" then
      for i=1,3 do v[i]=v[i]+curve(op[i+1],t,u,rand) end
    else
      for i=1,3 do
        local r=curve(op[i+1],t,u,rand)*pi/180
        if r~=0 then
          -- The simulation uses inverse yaw, pitch and roll for parametric positions.
          local axis=i
          if parametric then axis,r=4-i,-r end
          local a,b=axis%3+1,(axis+1)%3+1
          local x,y=v[a],v[b]
          v[a],v[b]=cos(r)*x-sin(r)*y,sin(r)*x+cos(r)*y
        end
      end
    end
  end
  return v
end
local function random(seed)
  local n=(seed+1)&0xffffffff
  n=(n~(n<<13))&0xffffffff; n=n~(n>>17); n=(n~(n<<5))&0xffffffff
  n=(n~61)~(n>>16); n=(n*9)&0xffffffff; n=n~(n>>4)
  n=(n*668265261)&0xffffffff
  return (n~(n>>15))/4294967296
end
local function hash(x,y)
  local n=10000*sin(17*x+.1*y)*(.1+abs(sin(13*y+x)))
  return n-floor(n)
end
local function noise(x,y)
  local ix,iy=floor(x),floor(y)
  local u,v=x-ix,y-iy
  u,v=u*u*(3-2*u),v*v*(3-2*v)
  local a,b=hash(ix,iy),hash(ix,iy+1)
  local lo=a+(hash(ix+1,iy)-a)*u
  local hi=b+(hash(ix+1,iy+1)-b)*u
  return 2*(lo+(hi-lo)*v)-1
end
local function displacement(n,t,u,born,clock,rand)
  local size=curve(n.amplitude,t,u,rand)*.5
  local x,y=curve(n.x,t,u,rand)*size,curve(n.y,t,u,rand)*size
  local f,p,l=10*n.frequency,curve(n.persistence,t,u,rand),curve(n.lacunarity,t,u,rand)
  local a,b=0,0
  local x0,x1=u+clock*n.length_rate,clock*n.noise_rate*.2
  for i=1,n.octaves do
    if x~=0 then a=a+x*noise((x0+born.x)*f,(x1+born.x)*f) end
    if y~=0 then b=b+y*noise((x0+born.y)*f,(x1+born.y)*f) end
    x,y,f=x*p,y*p,f*l
  end
  return a,b
end
local function world(s,origin,axes,local_pos)
  local out=origin
  for i=1,3 do out=add(out,axes[i],local_pos[i]*s.units+s.graph_offset[i]) end
  return out
end
local function tangent(points,i)
  return unit(add(points[min(#points,i+1)],points[max(1,i-1)],-1))
end
local function points(s,elapsed,born,smooth)
  local age,t=elapsed/s.life,{}
  for k=1,s.knots do
    local u=(k-1)/(s.knots-1)
    local v=transformed({0,0,0},s.pre,age,u,born.rand,true)
    for i=1,3 do v[i]=v[i]+elapsed*curve(s.velocity[i],age,u,born.rand) end
    v=transformed(v,s.post,age,u,born.rand,true)
    for _,p in ipairs(s.offsets) do for i=1,3 do v[i]=v[i]+curve(p[i],age,u,born.rand) end end
    t[k]=v
  end
  local p={t[1]}
  for i=1,#t-1 do for j=1,s.subdivisions do
    p[#p+1]=smooth(t[max(1,i-1)],t[i],t[i+1],t[min(#t,i+2)],j/s.subdivisions)
  end end
  if not s.noise then return p,p end
  local displaced={}
  for i,point in ipairs(p) do
    local u=(i-1)/(#p-1)
    local dir=tangent(p,i)
    local y={0,1,0}
    if abs(dot(dir,y))>=.9999 then y={1,0,0} end
    local first=unit(add(y,dir,-dot(y,dir)))
    local dx,dy=displacement(s.noise,age,u,born,born.clock+elapsed,born.rand)
    displaced[i]=add(add(point,first,dx),cross(first,dir),dy)
  end
  return p,displaced
end
function M.surface(s,elapsed,born,tags,fade,smooth)
  local age=elapsed/s.life
  local p,centres=points(s,elapsed,born,smooth)
  local axes={tags[2],tags[3],tags[4]}
  local cols,rows,rate=table.unpack(s.atlas)
  local travel=elapsed*rate
  if s.single_cycle then travel=min(travel,cols*rows-1) end
  local frame=(born.frame+floor(travel))%(cols*rows)
  local sample=s.frame_blending and {frame,travel-floor(travel)} or nil
  local rings,us,colours,widths={},{},{},{}
  local view_offset
  if s.camera_distance then
    local pivot={}
    for i=1,3 do
      pivot[i]=elapsed*curve(s.velocity[i],age,0,born.rand)
      for _,offset in ipairs(s.offsets) do pivot[i]=pivot[i]+curve(offset[i],age,0,born.rand) end
    end
    view_offset={origin=world(s,tags[1],axes,pivot),distance=s.camera_distance}
  end
  local chord=unit(add(p[#p],p[1],-1))
  local direction={dot(axes[1],s.direction),dot(axes[2],s.direction),dot(axes[3],s.direction)}
  local chord_first=unit(cross(chord,direction))
  local rotation={{"rotation",table.unpack(s.euler)}}
  for i,centre in ipairs(centres) do
    local u=(i-1)/(#centres-1)
    local dir=tangent(p,i)
    local displaced=tangent(centres,i)
    local align=dot(dir,displaced)>0 and 1 or -1
    dir=unit(add({dir[1]*.8,dir[2]*.8,dir[3]*.8},displaced,.2*align))
    local first,second=chord_first
    if s.orientation=="EMITTER" then
      first=transformed({1,0,0},rotation,age,u,born.rand)
      second=transformed({0,0,1},rotation,age,u,born.rand)
    else
      second=unit(cross(first,dir))
    end
    local angle=curve(s.rotation,age,u,born.rand)*pi/180
    local radius=curve(s.diameter,age,u,born.rand)*.5
    widths[i]=2*radius
    local ring={}
    for edge=0,(s.polygon and s.faces or 2*s.faces-1) do
      local a=angle+(s.polygon and 2*pi*edge/s.sides or pi*(floor(edge/2)/s.sides+edge%2))
      local v=add(add(centre,first,radius*cos(a)),second,radius*sin(a))
      ring[edge+1]=world(s,tags[1],axes,v)
    end
    rings[i]=ring
    local flip_u=(not not born.flip) ~= (not not s.reverse_u)
    us[i]=((frame%cols)+(flip_u and 1-u or u))/cols
    local glow=curve(s.emissive,age,u,born.rand)/s.gain
    colours[i]={clamp(s.tint[1]*glow),clamp(s.tint[2]*glow),clamp(s.tint[3]*glow),clamp(curve(s.opacity,age,u,born.rand)*fade*s.tint[4])}
  end
  local faces={}
  for face=1,s.faces do
    local strip={}
    local left=s.polygon and face or 2*face-1
    for i,ring in ipairs(rings) do strip[i]={ring[left],ring[left+1],us[i],colours[i],width=widths[i]} end
    local lo=s.polygon and (face-1)/s.faces or 0
    local hi=s.polygon and face/s.faces or 1
    if born.flip_v then lo,hi=1-lo,1-hi end
    faces[face]={knots=strip,v={(floor(frame/cols)+lo)/rows,(floor(frame/cols)+hi)/rows},sample=sample,view_offset=view_offset}
  end
  return faces
end
function M.birth(s,index,time,seed)
  seed=(seed+index*977)&0xffffffff
  return {clock=time, rand=random(seed+2),
          x=s.noise and 3600*random(seed)*max(abs(s.noise.length_rate),1),
          y=s.noise and 3600*random(seed+1)*max(abs(s.noise.noise_rate),1),
          frame=s.random_frame and floor(random(seed+3)*s.atlas[1]*s.atlas[2]) or 0,
          flip=s.flip_u and random(seed+4)<.5, flip_v=s.flip_v and random(seed+5)<.5}
end
local render_parms={}
local function render_parm(name)
  if not render_parms[name] then render_parms[name]=decl("renderParm",native(name)) end
  return render_parms[name]
end
local function model_pose(s,pose,t,born)
  local angles={{"rotation",table.unpack(s.euler)}}
  local function axis(v)
    v=transformed(v,angles,t,0,born.rand)
    return add(add(add({0,0,0},pose[2],v[1]),pose[3],v[2]),pose[4],v[3])
  end
  local x,y,z=axis({1,0,0}),axis({0,1,0}),axis({0,0,1})
  local origin=pose[1]
  for i=1,3 do origin=add(origin,pose[i+1],s.offset[i]+s.graph_offset[i]) end
  local horizontal=math.sqrt(x[1]^2+x[2]^2)
  local pitch=math.atan(-x[3],horizontal)
  local yaw=horizontal>1e-7 and math.atan(x[2],x[1]) or math.atan(-y[1],y[2])
  local roll=horizontal>1e-7 and math.atan(y[3],z[3]) or 0
  return origin,{pitch=pitch*180/pi,yaw=yaw*180/pi,roll=roll*180/pi}
end
function M.draw_model(stage,pose,elapsed,fade,spawn)
  local s=stage.spec
  local t=(elapsed-s.delay)/s.life
  local handle=stage.emitters[1]
  local born=stage.birth
  if not born then
    born=M.birth(s,0,stage.started+s.delay,stage.seed)
    stage.birth=born
  end
  local dimensions={}
  local visible=t>0 and t<1
  if visible then
    for i=1,3 do
      dimensions[i]=curve(s.dimensions[i],t,0,born.rand)*s.scale
      if dimensions[i]<.01 then visible=false end
    end
  end
  if not visible then
    if handle then handle:remove();stage.emitters[1]=nil;stage.last_frame=nil;stage.last_size=nil end
    return 0
  end
  local origin,angles=model_pose(s,pose,t,born)
  if not handle then
    handle=spawn(stage.name,origin)
    if not handle then return false end
    stage.emitters[1]=handle
  else
    handle:run_event("setOrigin",origin)
  end
  handle:run_event("setAngles",angles)
  local last=stage.last_size
  if not last or last[1]~=dimensions[1] or last[2]~=dimensions[2] or last[3]~=dimensions[3] then
    handle:run_event("lerpRenderScale",dimensions[1],dimensions[2],dimensions[3],0,0,0)
    stage.last_size=dimensions
  end
  local cols,rows,rate=table.unpack(s.atlas)
  local frame=(born.frame+floor(t*s.life*rate))%(cols*rows)
  if stage.last_frame~=frame then
    local x,y=frame%cols,floor(frame/cols)
    handle:run_event("setRenderParm",render_parm("smatrix"),(born.flip and -1 or 1)/cols,0,0,(x+(born.flip and 1 or 0))/cols)
    handle:run_event("setRenderParm",render_parm("tmatrix"),0,(born.flip_v and -1 or 1)/rows,0,(y+(born.flip_v and 1 or 0))/rows)
    stage.last_frame=frame
  end
  local a=curve(s.opacity,t,0,born.rand)*fade*s.tint[4]
  if stage.last_alpha~=a or not last then
    handle:run_event("setRenderParm",render_parm("color2"),s.tint[1]*s.gain,s.tint[2]*s.gain,s.tint[3]*s.gain,a)
    stage.last_alpha=a
  end
  return 1
end
function M.draw(stage,tags,elapsed,window,fade,smooth,spawn)
  local s=stage.spec
  local t=elapsed-s.delay
  local count=s.birth=="RATE" and floor(s.amount*s.emission+.5) or floor(s.amount+.5)
  local slots,n=stage.emitters,0
  if t>=0 and count>0 then
    local last=floor(min(t,window)/s.emission)
    if s.cycles>0 then last=min(last,s.cycles-1) end
    for cycle=max(0,floor((t-s.life)/s.emission)),last do
      for i=0,count-1 do
        local offset=cycle*s.emission+(s.birth=="INSTANT" and 0 or i*s.emission/count)
        local age=t-offset
        if age>0 and age<s.life and offset<window then
          local seed=M.birth(s,cycle*count+i,stage.started+s.delay+offset,stage.seed)
          for _,face in ipairs(M.surface(s,age,seed,tags,fade,smooth)) do
            n=n+1
            if not slots[n] then slots[n]=spawn(stage.name,face.knots[1][1]) end
            if not slots[n] or not slots[n]:draw_ribbon_strip(face.knots,face.v,{flipbook=face.sample,view_offset=face.view_offset}) then return false end
          end
        end
      end
    end
  end
  for i=#slots,n+1,-1 do slots[i]:remove();slots[i]=nil end
  return n
end
return M
