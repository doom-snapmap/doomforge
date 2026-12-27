local file=arg[1]
local root=arg[0]:gsub("[/\\]tests[/\\][^/\\]+$", "")
package.path=root.."/lua/?.lua;"..package.path
local programs=dofile(file)
local render=require("darkages_ribbon")
local strip=require("darkages_strip")
local pos={x=0,y=0,z=0}
local e={}
function e:tag_frame(tag)
  local n=tag:match("^rush_lostsoul_(%d)_Zup$") or tag:match("^rush_lostsoul_(%d)$")
  assert(tag=="fx_mouth" or n)
  return {x=pos.x+100*(tonumber(n) or 0),y=pos.y,z=pos.z},{x=1,y=0,z=0},{x=0,y=1,z=0},{x=0,y=0,z=1}
end
function e:tag(tag)
  local offsets={fx_mouth={0,0,0},left={1,0,0},top={0,1,0}}
  local v=assert(offsets[tag])
  return {x=pos.x+v[1],y=pos.y+v[2],z=pos.z+v[3]}
end
local drawn,live,total,faces={},{},0,0
local function spawn(name,where)
  local h={}
  local portal=name~="strip"
  local rows=(name=="eye_shape_portal_ribbon" or name=="arc_flash") and 4 or (portal and 1 or 8)
  local cols=name=="arc_flash" and 4 or (name=="back_flash_glow" and 1 or 8)
  live[h]=true
  function h:draw_ribbon_strip(knots,v,opts)
    local sample,view_offset=opts.flipbook,opts.view_offset
    assert(live[self] and (portal and #knots==57 or not portal and (#knots==9 or #knots==13)))
    if name=="back_flash_glow" or name=="eye_shape_portal_ribbon" then
      local metres=name=="back_flash_glow" and .1 or .075
      assert(view_offset and math.abs(view_offset.distance-metres/.01905)<1e-5 and #view_offset.origin==3)
    else assert(view_offset==nil) end
    assert(math.min(v[1],v[2])>=0 and math.max(v[1],v[2])<=1 and math.abs(math.abs(v[2]-v[1])-1/rows)<1e-8)
    assert(math.abs(math.abs(knots[#knots][3]-knots[1][3])-1/cols)<1e-8)
    if cols*rows>1 then
      assert(sample and sample[1]>=0 and sample[1]<cols*rows and sample[2]>=0 and sample[2]<1)
      assert(math.abs(math.min(v[1],v[2])-math.floor(sample[1]/cols)/rows)<1e-8)
    else assert(sample==nil) end
    for _,k in ipairs(knots) do
      for side=1,2 do for _,x in ipairs(k[side]) do assert(x==x and math.abs(x)<2e4) end end
      for _,x in ipairs(k[4]) do assert(x>=0 and x<=1) end
    end
    drawn[#drawn+1]=knots
    return true
  end
  function h:remove() assert(live[self]);live[self]=nil end
  return h
end
local function draw(active,age,duration)
  drawn={}
  assert(render.draw(active,e,age,duration,duration+.15,spawn))
  faces=faces+#drawn
  return drawn
end
local names={"barrage_flaming_mouth","large_roar_flames","idle_roar_flames","spit_soul_flaming_mouth","large_roar_flames_burst"}
local windows={9,2.5,2.5,2.75,1.75}
do
  local s={}
  for k,v in pairs(programs[names[1]][1]) do s[k]=v end
  s.pre={{"offset",{1},{2},{3}}}
  s.post={{"rotation",{90},{90},{90}}}
  s.offsets,s.velocity,s.graph_offset={},{{0},{0},{0}},{0,0,0}
  s.units,s.diameter,s.noise,s.camera_offset=1,{0},nil,nil
  local frame={{0,0,0},{1,0,0},{0,1,0},{0,0,1}}
  local mesh=strip.surface(s,0,strip.birth(s,0,0,1),frame,1,function(_,b) return b end)
  local point=mesh[1].knots[1][1]
  assert(math.abs(point[1]+3)<1e-8 and math.abs(point[2]-2)<1e-8 and math.abs(point[3]-1)<1e-8)
end
for i,name in ipairs(names) do
  local specs=assert(programs[name])
  local active=render.open(specs,13.375)
  assert(#draw(active,0,windows[i])==0)
  local first=draw(active,.1,windows[i])
  assert(#first==4)
  pos.x=25
  local moved=draw(active,.1,windows[i])
  for k,p in ipairs(first) do
    for j,node in ipairs(p) do
      assert(math.abs(node[1][1]+25-moved[k][j][1][1])<1e-7)
      assert(math.abs(node[2][2]-moved[k][j][2][2])<1e-7)
    end
  end
  pos.x=0
  for _,s in ipairs(specs) do
    local phases={}
    for seed=1,256 do phases[strip.birth(s,0,0,seed).frame]=true end
    local unique=0;for _ in pairs(phases) do unique=unique+1 end
    assert(unique>55)
  end
  for frame=1,math.ceil((windows[i]+.15)*30) do draw(active,frame/30,windows[i]);total=total+1 end
  render.close(active)
  assert(next(live)==nil)
end
local portal=render.open(programs.portal,0)
assert(#draw(portal,.24,1)==0)
assert(#draw(portal,.26,1)==5)
local ten=draw(portal,.35,1)
assert(#ten==10)
for _,knots in ipairs(ten) do
  local mid=knots[29]
  assert(math.abs(mid[1][2]-mid[2][2])>1 and math.abs(mid[1][3]-mid[2][3])<1e-5)
end
assert(#draw(portal,.90,1)==0 and next(live)==nil)
render.close(portal)
local arc=render.open(programs.arc,0)
do
  local spec=programs.arc[1]
  assert(spec.single_cycle and spec.frame_blending)
  local born=strip.birth(spec,0,0,17)
  local tags={{0,0,0},{1,0,0},{0,1,0},{0,0,1}}
  local function linear(_,a,b,_,t)
    return {a[1]+t*(b[1]-a[1]),a[2]+t*(b[2]-a[2]),a[3]+t*(b[3]-a[3])}
  end
  for _,travel in ipairs({0,.5,3.75,14.5,15,15.5,15.99}) do
    local face=strip.surface(spec,spec.life*travel/16,born,tags,1,linear)[1]
    local source=math.min(travel,15)
    assert(face.sample[1]==(born.frame+math.floor(source))%16 and math.abs(face.sample[2]-source%1)<1e-8)
  end
end
assert(#draw(arc,.14,1)==0)
local flashes=draw(arc,.25,1)
assert(#flashes==5)
for _,knots in ipairs(flashes) do
  local mid=knots[29]
  assert(math.abs(mid[1][3]-mid[2][3])>1 and math.abs(mid[1][1]-mid[2][1])<1e-5)
  assert(mid[4][4]>0 and knots[1][4][4]==0 and knots[#knots][4][4]==0)
end
assert(#draw(arc,.38,1)==0 and next(live)==nil)
render.close(arc)
function native(k) return k end
function decl(kind,k) assert(kind=="renderParm");return k end
local models={}
local function spawn_model(name,origin)
  local h={name=name,origin=origin}
  models[h]=true
  function h:run_event(key,...)
    assert(models[self])
    if key=="setRenderParm" then
      local k,x,y,z,w=...
      self[k]={x,y,z,w}
    elseif key=="lerpRenderScale" then
      self.scale={...}
      for i=1,3 do assert(self.scale[i]>=.01) end
    elseif key=="setOrigin" then self.origin=...
    elseif key=="setAngles" then self.angles=...
    else error(key) end
  end
  function h:remove() assert(models[self]);models[self]=nil end
  return h
end
local active=render.open(programs.models,0)
local function mesh_count(t)
  assert(render.draw(active,e,t,1,1,spawn_model))
  local count=0
  for h in pairs(models) do
    count=count+1
    assert(h.smatrix and h.tmatrix and h.color2 and h.angles)
    assert(math.abs(h.angles.pitch-90)<1e-5)
    assert(math.abs(h.smatrix[1])==1/8)
    assert(math.abs(h.tmatrix[2])==(h.name=="portal_tunnel_mesh_opening" and 1/4 or 1/8))
  end
  return count
end
assert(mesh_count(.23)==0 and mesh_count(.28)==5 and mesh_count(.33)==10)
for h in pairs(models) do assert(h.scale[3] > h.scale[1]) end
assert(mesh_count(.6)==10)
for h in pairs(models) do
  local expected=h.name=="portal_tunnel_mesh_opening" and {2,1,2.5} or {1.5,.9,2.5}
  local ratio=h.scale[3]/expected[3]
  for i=1,3 do assert(math.abs(h.scale[i]-expected[i]*ratio)<1e-5) end
end
assert(mesh_count(.95)==0)
render.close(active)
print(("Verified %d attack frames, %d strip draws and end-of-effect cleanup"):format(total,faces))
