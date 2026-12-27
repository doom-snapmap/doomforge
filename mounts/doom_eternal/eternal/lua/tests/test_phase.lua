-- Run in doomforge/eternal/lua with SNAPMAP_SDK_LUA set.
package.path = "./?.lua;" .. assert(os.getenv("SNAPMAP_SDK_LUA")) .. "/?.lua;" .. package.path
local U = require("units").UNITS_PER_METRE
local phase = require("eternal_phase")
local function point(x,y) return {x=x*U,y=(y or 0)*U,z=0} end
local enemy,actor = {pos=point(12)}, {pos=point(0)}
local now,invalid,blocked,behind,done,away = 0,false,false,false,false,false
local shots,fx,clips = {},{},{}
local A = {
  position=function(e) return e.pos end, alive=function(t) return not t.dead end,
  body_radius=function() return U*.35 end, center=function(t) return t.pos end,
  enemy=function() return enemy end, distance=function(e,t) return math.abs(e.pos.x-t.pos.x) end,
  angle_to=function() return behind and 180 or 0 end,
  forward=function() return {x=behind and -1 or 1,y=0,z=0} end,
  nav_area=function(e,p) return not invalid and p.z==0 end,
  nav_trace=function(e,p) return {reached=not blocked,position=p} end,
  path_to=function(e,p) if not blocked then return math.abs(e.pos.x-p.x) end end,
  ground_below=function(p) return {x=p.x,y=p.y,z=0} end,
  predict=function(t,sec) return t.pos end, trace=function() return {hit=blocked} end,
  phase_shift=function(e,value) away=value end,
  find_position=function() return point(-24) end,
  place=function(e,p) e.pos=p end, focus=function(e,t) assert(t==enemy) end,
  animation_reached=function() return done end, animation_finished=function() return done end,
  force_animation=function(e,d,v) table.insert(clips,{dest=d,via=v}) end,
  play_effect=function(name,p) fx={name=name,at=p}; return fx end,
  move_effect=function(h,p) h.at=p end, stop_effect=function(h) h.stopped=true end,
  tag=function(e,key) assert(key=="hand"); return e.pos end,
  launch=function(e,k,j,v) shots[#shots+1]=v; return {} end,
  projectile_gravity=function(_,g) assert(g==0) end,
}
local m={adapter=A,mem={},uniform=function() return .5 end,now=function() return now end,note=function() end}
local ctx={m=m,e=actor,A=A,inst={}}
local explicit = {}
for _,a in ipairs({0,15,-15}) do
  table.insert(explicit,{spread_horizontal={minRange=a,maxRange=a},spread_vertical={minRange=0,maxRange=0}})
end
local paths = {
  {startTransitionAnim="into",moveCycleAnim="loop",stopTransitionAnim="out",
   moveDestinationFXEntity="tell",moveDestinationFXEntityRemoveDelayMS=500},
  {startTransitionAnim="away",moveCycleAnim="run",stopTransitionAnim="back",
   defaultMoveDuration={value=.5},moveAIAlongPath=true},
}
local api=require("eternal_classes").build({
  throw_runtime=phase,phase={fakePathData=paths},throw_nodes={},throw_tag="hand",attack_dest="idle",
  behavior={extraProjectileInfos={{projectileDecl="multi",explicitShots=explicit}}},
  projectiles={multi={speed={defaultValue=76},physicsProperties={noGravity=true}}},
  cover={safe={minDistanceFromCurrent=6,minDistanceFromEnemy=15*U,maxDistanceFromEnemy=60*U}},
})
local C,N,S=api.conditions,api.actions.snippets,api.actions.states
local query={projectileDecl="multi"}
behind=true
assert(not C.Shared_CanThrowProjectile(ctx,query))
behind=false
assert(C.Shared_CanThrowProjectile(ctx,query) and #shots==0)
blocked=true
api.combat_frame(m,actor,"ae_launchItem",{"hand"})
assert(#shots==0)
blocked=false
api.combat_frame(m,actor,"ae_launchItem",{"hand"})
assert(#shots==3)
for i,v in ipairs(shots) do
  assert(math.abs(math.sqrt(v.x*v.x+v.y*v.y)/U-76)<1e-7)
  assert(math.abs(math.deg(math.atan(v.y,v.x))-explicit[i].spread_horizontal.minRange)<1e-7)
end
local p={maxArrivalAngleOffset={value=120},maxAngleBias=.375,arrivalTargetRelative=true,
         splineMoveTime={value=.5},goalUpdatePathFraction=.25,enemyPosPredictTime={value=.1},
         pathKeyMemoryString="path_data_index"}
local state=S.idOpenCombat_TeleportAttack
api.throw_tick(m,actor,.01)
invalid=true
assert(not C.OC_ShouldTeleportAttack(ctx,p))
invalid,blocked=false,true
assert(not C.OC_ShouldTeleportAttack(ctx,p))
blocked=false
local function enter()
  done=false
  assert(C.OC_ShouldTeleportAttack(ctx,p)=="TRANSCODE_PERFORM_ACTION")
  state.enter(ctx,p)
  assert(fx.name=="tell" and not away and clips[#clips].via=="into")
  api.combat_frame(m,actor,"ae_phaseShift",{"1","0"})
  done=true
  state.update(ctx,p)
  assert(away and not state.finished(ctx,p))
end
enter()
api.guard_interrupt(m)
assert(not away and fx.stopped and actor.pos.x==0)
enter()
blocked,now=true,.6
state.update(ctx,p)
assert(not away and fx.stopped and actor.pos.x==0)
blocked=false
enter()
now=.7
enemy.pos=point(11)
state.update(ctx,p)
assert(math.abs(fx.at.x/U-12)<1e-7)
now=.95
enemy.pos=point(8)
state.update(ctx,p)
assert(math.abs(fx.at.x/U-12)<1e-7 and actor.pos.x==0)
now=1.11
state.update(ctx,p)
assert(actor.pos.x==fx.at.x and clips[#clips].via=="out")
api.combat_frame(m,actor,"ae_phaseShift",{"0","0"})
now=1.7
state.update(ctx,p)
assert(not away and fx.stopped and state.finished(ctx,p))
local probe={m=m,e=actor,A=A,inst={probe=true}}
assert(C.idAICondition_Score_Cover_WithDecl(probe,{positioningDecl="safe"}))
m.mem.__move_goal=point(2)
N.idAISnippet_Shared_ClearMoveDestination(ctx,{})
assert(not m.mem.__move_goal and m.mem.__phase_cover.x==point(-24).x)
N.idAISnippet_Shared_SetFakePathDataIndex(ctx,{index=1})
local retreat=S.idShared_RepositionMajor
retreat.enter(ctx,{moveFlags="MOVEFL_FAKE_PATH"})
assert(not m.mem.__phase_cover and clips[#clips].via=="away")
retreat.update(ctx,{})
now=1.95
retreat.update(ctx,{})
assert(away and math.abs(actor.pos.x/U+6)<1e-7)
now=2.22
retreat.update(ctx,{})
assert(math.abs(actor.pos.x/U+24)<1e-7 and clips[#clips].via=="back")
retreat.exit(ctx,{})
assert(not away)
actor.pos={x=5,y=0,z=400}
assert(C.Shared_ReturnToAAS(ctx)=="TRANSCODE_PERFORM_ACTION")
S.idShared_ReturnToAAS.enter(ctx)
assert(actor.pos.z==0 and not C.Shared_ReturnToAAS(ctx))
print("phase paths and hand spread passed")
