local root = arg[0]:match("^(.*)[/\\]tests[/\\]")
local fx=dofile(root .. "/lua/darkages_fx.lua")
package.path=root.."/lua/?.lua;"..package.path
local now,timers,played,stopped,wounded=0,{},{},{},false
local e={anim="swing"}
function e:current_animation() return self.anim end
function e:alive() return true end
local env={now=function() return now end,hostile=function(_,x) return x=="enemy" end,
  wound=function(_,w) return w=="arm" and wounded end,
  play=function(_,s) played[#played+1]=s;return true end,
  stop=function(_,s) stopped[#stopped+1]=s end}
function env.after(delay,fn)
  local t={at=now+delay,run=fn,cancel=function(self) self.run=nil end}
  timers[#timers+1]=t
  return t
end
local function advance(time)
  now=time
  for _,t in ipairs(timers) do
    if t.at<=now and t.run then local run=t.run;t.run=nil;run() end
  end
end
local guard={{pain={types={PAIN_FALTER_LIGHT=.5},acceptAnyGreaterThan=true,onlyFromEnemies=true},equals=false},
             {wounds={"arm"},equals=false}}
local d=fx.new({begin={{op="start",slot="glow",delay=.3,lifetime=.65,guard=guard}},
                finish={{op="stop",slot="glow",delay=0,guard={}}}},env)
fx.pain(d,e,"PAIN_STUN","friend")
assert(fx.dispatch(d,e,"begin"))
advance(.29);assert(#played==0)
advance(.3);assert(#played==1)
fx.dispatch(d,e,"finish");assert(#stopped==1)
fx.pain(d,e,"PAIN_PUSHBACK","enemy")
fx.dispatch(d,e,"begin");advance(.7);assert(#played==1)
advance(.81)
wounded=true;fx.dispatch(d,e,"begin");advance(1.2);assert(#played==1)
wounded=false;fx.dispatch(d,e,"begin");advance(1.5);assert(#played==1)
d=fx.new(d.cues,env)
fx.dispatch(d,e,"begin")
e.anim="pain";fx.check_animation(d,e);advance(1.9);assert(#played==1)
e.anim="attack";fx.dispatch(d,e,"begin");advance(2.3);assert(#played==2)
fx.interrupt(d,e);advance(3);assert(#stopped==2 and next(d.active)==nil)

local poses={{0,0,0},{1,1,0},{2,2,1},{3,2,2},{4,1,3}}
local tag_reads,draws,removed,notes=0,{},0,{}
env.note=function(kind,text) notes[#notes+1]=kind.." "..text end
function e:tag(n)
  tag_reads=tag_reads+1
  local p=poses[tonumber(n)]
  return {x=p[1],y=p[2],z=p[3]}
end
function e:position() error("the source curve attaches to the arm tags") end
env.spawn=function(name,world)
  assert(name=="trail" and world[1] and world[2] and world[3])
  local at=world
  return {draw_ribbon=function(_,points,col)
    assert(#points>=2 and #points<=128 and col[4]>=0 and col[4]<=1)
    if #draws==0 then
      for axis=1,3 do assert(at[axis]==points[1][axis]) end
    end
    draws[#draws+1]=points
    return true
  end,remove=function() removed=removed+1 end}
end
local spec={tags={"1","2","3","4","5"},knots=15,rate=0,subdivisions=9,smooth=true,
  reveal=.25,life=.35,one_shot=true,radius=.4,radius_curve={{0,1},{1,1}},
  colours={},turns=1.7,phase=-.05,emitter="entities/trail",fade_in=.2,fade_power=3}
d=fx.new({begin={{op="start",slot="ribbon_demo",delay=0,lifetime=.9,duration=.75,paths={spec},guard={}}}},env)
fx.dispatch(d,e,"begin")
assert(#draws==0 and #notes==1 and notes[1]=="start ribbon_demo")
advance(3.25);fx.check_animation(d,e)
assert(#draws==1 and #draws[1]==127)
assert(#notes==2 and notes[2]=="draw ribbon_demo 127 points")
local middle=draws[1][64]
poses[3][2]=5
advance(3.27);fx.check_animation(d,e)
assert(#draws==2 and draws[2][64][2]-middle[2]>2 and tag_reads==15 and #notes==2)
e.anim="death";fx.check_animation(d,e)
assert(removed==1 and not next(d.active))
advance(4);assert(removed==1)

local hand={x=312,y=-431,z=78}
local root_pos={x=10,y=14,z=32}
local tag_reads, stopped_handle, handle=0, nil, {}
function e:tag(name) assert(name=="hand"); tag_reads=tag_reads+1; return hand end
function e:position() return root_pos end
env.play=function(ref,p)
  assert(ref=="presentation/impact" and p[1]==312 and p[2]==-431 and p[3]==19)
  return handle
end
env.stop=function(obj) stopped_handle=obj end
d=fx.new({impact={{op="world",effect="entities/presentation/impact",guard={},lifetime=2,
   position={{tag="hand",axis="x",offset=0},{tag="hand",axis="y",offset=0},{axis="z",offset=-13}}}}},env)
fx.dispatch(d,e,"impact")
assert(tag_reads==1 and next(d.active)==nil)
hand.x=0
fx.interrupt(d,e)
advance(5.9); assert(not stopped_handle)
advance(6); assert(stopped_handle==handle)

-- Two particle strands share the source tag but have independent emitter-space launches.
local ribbon=require("darkages_ribbon")
local hand_tags={{10,20,30},{12,20,30},{10,22,30}}
local hand_actor={tag=function(_,name)
  local p=hand_tags[tonumber(name)]
  return {x=p[1],y=p[2],z=p[3]}
end}
local batch={}
for i=1,2 do
  batch[i]={kind="particle_knots",tags={"1","2","3"},offset={0,0,1},emitter="entities/trail",
            knots=4,strands=2,strand=i-1,subdivisions=6,smooth=true,life=.3,reveal=3,speed=12,
            colours={{.6,{.1,1,.08}},{1,{.48,1,.13}}},fade_in=.2,fade_out=.2,fade_power=1}
end
local paths=ribbon.open(batch,0)
local knots,channels,gone={},{},0
local function spawn_knots()
  return {draw_ribbon=function(_,points,col)
    knots[#knots+1]=points
    channels[#channels+1]=col
    return true
  end,remove=function() gone=gone+1 end}
end
assert(select(2,ribbon.draw(paths,hand_actor,.15,.5,.65,spawn_knots))==14)
for i,p in ipairs(knots) do
  local vel=paths[i].velocities[1]
  assert(#p==7 and math.abs(p[1][1]-10-vel[1]*.15)<1e-6 and math.abs(p[1][3]-31-vel[3]*.15)<1e-6)
  assert(math.abs(p[7][1]-10)<1e-6 and math.abs(p[7][3]-31)<1e-6)
  assert(channels[i][2]==1 and channels[i][4]==1)
end
assert(math.abs(knots[1][1][2]-knots[2][1][2])>1e-4)
hand_tags={{10,20,30},{10,22,30},{10,20,32}}
assert(select(2,ribbon.draw(paths,hand_actor,.15,.5,.65,spawn_knots))==14)
assert(math.abs(knots[3][7][1]-11)<1e-6)
assert(math.abs(knots[3][1][2]-20-paths[1].velocities[1][1]*.15)<1e-6)
assert(select(2,ribbon.draw(paths,hand_actor,.32,.5,.65,spawn_knots))==0 and gone==2)
-- A longer owner can reach the second activation independently at one second.
assert(select(2,ribbon.draw(paths,hand_actor,1.02,4,4,spawn_knots))==26 and #knots[5]==13)
assert(channels[5][4]>.32 and channels[5][4]<.35)
ribbon.close(paths);assert(gone==4)

local spawned,removed={},{}
local attached_env={now=function() return 0 end,
  after=function(_,cb) return {cancel=function() end,callback=cb} end,
  play=function(effect,owner,tag)
    assert(effect=="tell" and owner==e)
    local handle={tag=tag}
    spawned[#spawned+1]=handle
    return handle
  end,
  stop=function(handle) removed[handle]=true end}
local attached=fx.new({begin={{op="start",slot="attached_test",guard={},delay=0,lifetime=1,
  attached={effect="entities/tell",tags={"left","right"}}}}},attached_env)
fx.dispatch(attached,e,"begin")
assert(#spawned==2 and spawned[1].tag=="left" and spawned[2].tag=="right")
fx.interrupt(attached,e);assert(removed[spawned[1]] and removed[spawned[2]])
