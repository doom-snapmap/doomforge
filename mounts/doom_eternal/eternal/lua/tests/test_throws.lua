-- Run from doomforge/eternal/lua with SNAPMAP_SDK_LUA set to the Enemy SDK.
package.path = "./?.lua;" .. assert(os.getenv("SNAPMAP_SDK_LUA")) .. "/?.lua;" .. package.path
local U = require("units").UNITS_PER_METRE
local classes = require("eternal_classes")
local T = require("eternal_throws")
local brain = require("enemy_brain")
local function pt(x,y,z) return {x=x*U,y=(y or 0)*U,z=(z or 0)*U} end
local actor, enemy, other = {pos=pt(0)}, {pos=pt(10)}, {pos=pt(.6)}
local now, blocked, backwards, hits = 0,false,false,0
local velocity, gravity, launches, turn, turns = nil,nil,0,nil,0
local spot = {node=pt(1)}
local loc = {
  has=function(_,mode) return mode=="perch" end, grounded=function() return true end,
  find_all=function() return {spot} end, reserve=function() return true end,
  at_node=function() return true end, spot_valid=function() return true end,
  facing_count=function() return 8 end, facing_index_of=function() return 2 end,
  mount=function(_,e,d,index) assert(e==actor and d==spot and index==2); return true end,
  release=function() end, facing=function() return 2 end,
}
local A = {
  enemy=function() return enemy end, position=function(e) return e.pos end,
  center=function(t) return pt(10,0,1) end, predict=function(t,dt) return pt(10,dt,0) end,
  alive=function(e) return not e.dead end, is_player=function(t) return t==enemy end,
  monster_type=function(t) if t==other then return "AI_MONSTER_GENERIC" end end,
  tag=function(e,name) assert(name=="hand"); return pt(0,0,1) end,
  distance=function() return 10*U end, angle_to=function() return 90 end,
  forward=function() return {x=backwards and -1 or 1,y=0,z=0} end,
  trace=function() return {hit=blocked} end,
  animation_fits=function(e,node) assert(node=="running");return true,1 end,
  nav_trace=function(e,p) return {reached=not blocked,position=pt(5)} end,
  launch=function(e,id,joint,v) velocity=v;launches=launches+1;return {} end,
  projectile_gravity=function(proj,g) gravity=g end,
  projectile_alive=function() return false end,
  current_animation=function() return "roll" end,
  entities_near=function(p,r) assert(p==actor.pos and r>=U);return {actor,other,enemy} end,
  bounds=function() return pt(-.3,-.3,0),pt(.3,.3,1.7) end,
  damage=function(t,decl) assert(t==other and decl=="push");hits=hits+1 end,
  face_body=function(e,p,f) turn=f;turns=turns+1 end,
}
local m = {mem={},adapter=A,random=function() return 1 end,uniform=function() return .1 end,now=function() return now end,note=function() end}
local ctx = {m=m,A=A,e=actor,inst={}}
local api = classes.build({
  attacks = require("eternal_attacks"), throw_runtime=T, locomotion=loc,
  throw_nodes={}, throw_tag="hand", lead_seconds=.5, min_throw_dot=.6,
  behavior={
    damageBehaviors={damageMitigationInfo={{name="boost",damageCollection="shots",damageScale=5}}},
    autoSphereModelTraces={{traceGroup="aura",webNode="roll",damageDecl="push"}},
    rageBehaviors={angryRageAfterMissingChance=30,staleAngryRageThreshold=5000},
  },
  position_awareness={infoSets={{idleAnim="old_idle",actionAnims={"old_throw","sidestep"}}}},
  reposition_nodes={old_throw="running",old_idle="idle"}, reposition_types={running="ANIMTYPE_THROW"},
  trace_spheres={aura={z=1.2,radius=.7}}, damage_collections={shots={burst=true}},
  animation_distances={finish=9},
  projectiles={normal={speed=25},heavy={speed=66,physicsProperties={noGravity=true}}},
})
local C,N,S = api.conditions,api.actions.snippets,api.actions.states
local query = {projectileDecl="normal",throwAnim="cast"}
backwards = true
assert(not C.Shared_CanThrowProjectile(ctx,query))
backwards,blocked = false,true
assert(not C.Shared_CanThrowProjectile(ctx,query))
blocked = false
assert(C.Shared_CanThrowProjectile(ctx,query))
brain.route_frame(api,A,m,actor,"eternal",{"launchItem","hand"},{})
assert(launches==1 and velocity.y>0 and velocity.z>0 and gravity>0)
local time = 10*U/velocity.x
assert(math.abs(velocity.z*time-.5*gravity*time*time)<1e-5)
blocked=true
brain.route_frame(api,A,m,actor,"eternal",{"launchItem","hand"},{})
assert(launches==1)
blocked=false
query.projectileDecl="heavy"
assert(C.Shared_CanThrowProjectile(ctx,query))
brain.route_frame(api,A,m,actor,"eternal",{"launchItem","hand"},{})
assert(launches==2 and velocity.y>0 and velocity.z==0 and gravity==0)
api.throw_tick(m,actor)
assert(C.IMPC_ShouldRage(ctx)=="TRANSCODE_OC_SHOULD_ANGRY_RAGE")
N.idAISnippet_Shared_SetThrowableProjectileDecl(ctx,{throwableProjectileDecl="normal"})
assert(C.Shared_Reposition(ctx,{commonParms={requiredAnimTypes="ANIMTYPE_THROW"}})=="TRANSCODE_PERFORM_ACTION")
assert(m.mem.__move_goal.pose=="running" and m.mem.__reposition_idle=="idle")
brain.route_frame(api,A,m,actor,"eternal",{"launchItem","hand"},{})
assert(launches==3 and gravity>0)
assert(C.Shared_MoveToNewPosition(ctx,{})=="TRANSCODE_SHOULD_MOVE")
assert(not C.IMPC_UseHangout(ctx))
m.mem.__hangout_spot.walking=true
assert(C.IMPC_UseHangout(ctx)=="TRANSCODE_OC_REACHED_ATTACK_POS")
S.idImpCombat_Hangout.enter(ctx)
assert(m.mem.hangoutIndex==2)
S.idImpCombat_Hangout.exit(ctx)
assert(not m.mem.__hangout_spot)
N.idAISnippet_Shared_MitigateDamage(ctx,{damageMitigationName="boost"})
assert(api.damage_scale(m,{damage="burst"})==1 and not api.damage_scale(m,{damage="other"}))
api.throw_tick(m,actor)
api.throw_tick(m,actor)
assert(hits==1)
N.idAISnippet_Shared_MitigateDamage(ctx,{damageMitigationName="boost",stop=true})
assert(api.damage_scale(m,{damage="burst"})==.2)
-- The actual SDK binding installs one function before spawn. A declaration has
-- the vulnerable peak; the function discounts it until movement enables it.
local cb
on={before_damage=function(key,handler) assert(key=="scale/actor"); cb=handler end}
local host={definition=function() return "actor" end,spawn_id=function() return 17 end}
local control={definition=function() return "other" end,spawn_id=function() return 23 end}
local brains={}
package.loaded.enemy={state=function(e) return e==host end}
api.bind_guard("actor",brains)
local function check_damage(t,expected)
  local peak=2.5
  assert(math.abs(peak*(cb(t,{damage="burst"}) or 1)-expected)<1e-7)
  assert(cb(t,{damage="ordinary"})==nil)
end
check_damage(host,.5)
assert(cb(control,{damage="burst"})==nil)
brains[host]={m=m,id=17}
check_damage(host,.5)
N.idAISnippet_Shared_MitigateDamage(ctx,{damageMitigationName="boost"})
check_damage(host,2.5)
api.guard_interrupt(m)
check_damage(host,.5)
N.idAISnippet_Shared_MitigateDamage(ctx,{damageMitigationName="boost"})
N.idAISnippet_Shared_MitigateDamage(ctx,{damageMitigationName="boost",stop=true})
check_damage(host,.5)
local steer={timestampMemKey="previous",rotationRateMax=120,updateIntervalMS=300}
N.idAISnippet_StoneImp_UpdateImmolatorTrajectory(ctx,steer)
now=.2
N.idAISnippet_StoneImp_UpdateImmolatorTrajectory(ctx,steer)
assert(turns==1 and math.abs(turn-.4)<1e-5)
now=.31
N.idAISnippet_StoneImp_UpdateImmolatorTrajectory(ctx,steer)
assert(turns==2)
blocked=true
assert(not C.idAICondition_Shared_NavClear(ctx,{testAnim="finish"}))
N.idAISnippet_StoneImp_SetImmolateStopDestination(ctx,{immolateOutAnim="finish",overrideWallPushDist=2})
assert(math.abs(m.mem.__stop_at.x-3*U)<1e-5)
print("trajectory, release, rage, perch, mitigation, overlap and steering checks passed")
