local pack,sdk,entry,module,parent=table.unpack(arg,1,5)
package.path=pack.."/scripts/lib/?.lua;"..sdk.."/?.lua;"..package.path
local registered,removing={},{}
on={enemy=function(def)
  local handlers=registered[def] or {}
  registered[def]=handlers
  return setmetatable({}, {__index=function(_,event)
    return function(key,name,callback)
      assert(key==def)
      if event=="frame_event" then
        handlers[event]=handlers[event] or {}
        handlers[event][name]=assert(callback)
      else
        handlers[event]=assert(name)
      end
    end
  end})
end}
local here = arg[0]:match("^(.*[/\\])") or ""
setmetatable(on, {__index=dofile(here .. "../../sim/mock_hooks.lua")({defs={}})})
entity = {all=function() return {} end}
function on.remove(def,callback)
  removing[def]=removing[def] or {}
  table.insert(removing[def],callback)
end
local clock,timers=0,{}
function now() return clock end
function after(delay,callback)
  local timer={delay=delay,run=callback,cancel=function(self) self.cancelled=true end}
  timers[#timers+1]=timer
  return timer
end
render={play_effect=function() return false end}
physics={noting=function() return false end}
game={difficulty=function() return 1 end}
local function play_sound(_,cue)
  assert(cue:match("play_ai_tad_lost_soul_slayer_charge$") or cue:match("stop_ai_tad_lost_soul_slayer_charge$"))
  return true
end
local runtime=require("darkages_combat")
local bind=runtime.bind
local host,A,attacks
runtime.bind=function(def,data,options)
  A=require("adapter_product").new({web_prefix=data.web.."/",force_blend_frames=data.blend})
  options.adapter=A
  attacks=options.attacks
  host=bind(def,data,options)
  return host
end
dofile(pack.."/scripts/"..entry..".lua")
runtime.bind=bind
local data=require(module)
assert(registered[parent].think and registered[parent].frame_event)
local count=0
for actor,path in pairs(data.summons.entities) do
  local child_def=assert(path:match("^entities/(.+)$"))
  local child=registered[child_def]
  assert(child.spawn and child.think and child.remove and child.death)
  assert(removing[child_def] and #removing[child_def]==1)
  local profile=assert(data.summons.profiles[actor])
  local cues=0
  for key,actions in pairs(profile.effect_cues) do
    if actions[1].field=="scale" then
      clock,timers=0,{}
      local events={}
      local soul={play_sound=play_sound,alive=function() return true end,current_animation=function() return "despawn" end}
      function soul:run_event(...) if (...) ~= "isHidden" then events[#events+1]={...} end end
      child.spawn(soul)
      child.frame_event.darkages(soul,{"effect",key})
      assert(#events==1 and events[1][1]=="lerpRenderScale" and events[1][2]==1)
      assert(#timers==1 and timers[1].delay==.075)
      clock=.075; timers[1].run()
      assert(#events==3 and events[3][2]==.5 and events[3][3]==.5 and events[3][4]==1 and events[3][5]==75)
      child.remove(soul); removing[child_def][1](soul)
      cues=cues+1
    end
  end
  assert(cues==1)
  assert(io.open(pack.."/"..path..".decl","rb")):close()
  count=count+1
end
assert(count==2)
assert(next(data.events) and next(data.shots))
for _, ev in pairs(data.events) do
  assert(data.shots[ev.projectile])
end
local by_action={}
for key,event in pairs(data.summons.events) do
  assert(not event.actor or data.summons.entities[event.actor])
  by_action[event.action]=key
end

clock=0
local owner={alive=function() return true end, pain=function() end, get=function() end,
             native_follow_path=function() return false end}
local spawned={}
function owner:summon(def,tag,bound)
  local soul={play_sound=play_sound,tag=tag,bound=bound,alive=function() return true end}
  function soul:stop() assert(self.bound) end
  function soul:release_summon() assert(self.bound); self.bound=false; return true end
  assert(registered[def]).spawn(soul)
  spawned[#spawned+1]=soul
  return soul
end
local function cue(action)
  registered[parent].frame_event.darkages(owner,{"summon",assert(by_action[action])})
end
registered[parent].spawn(owner)
cue("orbit"); cue("orbit"); assert(#spawned==#data.summons.tags)
cue("hold"); local held=spawned[#spawned]; assert(held.bound)
cue("throw"); assert(not held.bound)
cue("spit"); assert(#spawned==#data.summons.tags+2 and not spawned[#spawned].bound)

local enemy={position=function() return {x=2000,y=0,z=0} end}
function owner:position() return {x=0,y=0,z=0} end
function owner:axis() return {forward={x=1,y=0,z=0},left={x=0,y=1,z=0},up={x=0,y=0,z=1}} end
local values, blocked = {}, {}
function owner:get(key) return values[key] end
function owner:set(key,v) values[key]=v end
local visible = true
function A.enemy() return enemy end
function A.alive(e) return e==enemy end
function A.can_see() return visible end
function A.random(n) return n end
function A.anim_variable(e,k,v) values[k]=v end
function A.predict(e,seconds) assert(seconds>1); return e:position() end
local classes, m = host.classes, assert(host.machines[owner])
local ctx={e=owner,m=m,A=A}
local conditions=classes.conditions
do
  local special={}
  for _,g in ipairs(attacks.edit.subGraphs) do
    if g.params.name=="special" then
      for _,n in ipairs(g.params.nodes) do special[n.params.name]=n.params.attackList[1] end
    end
  end
  local clipped, tested=true, nil
  function enemy:off_limits() return false end
  function owner:enemy() return enemy end
  function owner:animation_fits(node,opts)
    local test,variant=opts.tests,opts.side
    assert(variant==0 and node:find("evade_left",1,true))
    tested=test
    return test=="" or not clipped
  end
  local other=m.check_conditions
  m.check_conditions=function() return true end
  local evade,avoid=special.evades,special.avoidance
  assert(evade.viaNode==avoid.viaNode)
  assert(not host.valid(owner,evade.viaNode,evade) and tested=="TF_FLIGHT_LINE")
  assert(host.valid(owner,avoid.viaNode,avoid) and tested=="")
  m.mem.attackFlags="AIATTACKFLAG_ANIM_DELTA"
  assert(not host.valid(owner,avoid.viaNode,avoid) and tested=="TF_FLIGHT_LINE")
  m.mem.attackFlags=nil
  clipped=false
  assert(host.valid(owner,evade.viaNode,evade) and tested=="TF_FLIGHT_LINE")
  m.check_conditions=other
end
local focus = {x=3,y=5,z=91}
function owner:tag(name) assert(name=="focus_look"); return focus end
function enemy:bounds() return {x=-8,y=-10,z=0},{x=12,y=16,z=80} end
local obstruction
function physics.trace(from,to,opts)
  local radius,ignore=opts.radius,opts.ignore
  assert(from==focus and to.x==2002 and to.y==3 and to.z==40 and ignore==owner)
  assert(math.abs(radius-.48*require("units").UNITS_PER_METRE)<.0001)
  return obstruction
end
local sight=conditions.idAICondition_Shared_EnemyIsVisibleWithRadius
assert(sight(ctx))
obstruction={fraction=.7,entity=enemy}; assert(sight(ctx))
obstruction={fraction=.25}; assert(not sight(ctx))
focus=nil; assert(not sight(ctx))
local has=conditions.idAICondition_Shared_PainElemental_HasRushLostSoul
local rush=conditions.idAICondition_Shared_PainElemental_IsRushingLostSoul
assert(has(ctx) and not rush(ctx))
cue("rush_finished")
assert(not has(ctx) and rush(ctx))
for i=1,#data.summons.tags do spawned[i].alive=function() return false end end
assert(not rush(ctx))
function A.monster_type() return "AI_MONSTER_CACODEMON" end
function A.forward() return {x=1,y=0,z=0} end
function A.other_ais() return {{pos={x=1,y=4,z=0}},{pos={x=1,y=-8,z=0}},{pos={x=0,y=-1,z=999}}} end
local side=conditions.idAICondition_Shared_AIInRangeOnLeftSide
local neighbors={monsterType="AI_MONSTER_CACODEMON AI_MONSTER_PAIN_ELEMENTAL",radius=8}
assert(side(ctx,neighbors))
neighbors.useRight=true; assert(not side(ctx,neighbors))
neighbors.monsterType="AI_MONSTER_IMP"; assert(not side(ctx,neighbors))
local node=data.web.."/hands_ranged/throw_lostsoul"
local rows=assert(data.components.throw_variants[node])
assert(#rows==2 and rows[1].tag=="throw_lostsoul" and rows[2].tag=="throw_lostsoul_left")
local projectile=assert(next(data.components.linear_throws))
assert(data.shots[projectile])
local p={throwAnim=node,projectileDecl=projectile,launchDelayInSeconds=1}
function physics.trace(from,to,opts)
  local radius,e=opts.radius,opts.ignore
  assert(e==owner and radius>15 and radius<16)
  if blocked[from.y<0 and 0 or 1] then return {fraction=.5} end
end
local C,N=classes.conditions,classes.actions.snippets
assert(C.Shared_CanThrowProjectile(ctx,p)=="TRANSCODE_OC_THROW_PROJECTILE")
N.idAISnippet_Shared_SetScalarToProjectileIndex(ctx,{scalarName="select01"})
assert(values.select01==0)
blocked[0]=true
N.idAISnippet_Shared_UpdateTrajectories(ctx,{})
N.idAISnippet_Shared_SetScalarToProjectileIndex(ctx,{scalarName="select01"})
assert(values.select01==1)
blocked[1]=true; assert(not C.Shared_CanThrowProjectile(ctx,p))
visible=false; blocked={}; assert(not C.Shared_CanThrowProjectile(ctx,p))
local prefix="aiVolatile.difficultyInfo.smoothedPrediction"
values[prefix.."Lerp"]=3
N.idAISnippet_Shared_SelectNewPredictionOffset(ctx,{})
assert(values[prefix.."Delta_last"]==3)
assert(math.abs(values[prefix.."Delta_next"]+162.073491)<.00001)
local rolls = {8193,16385}
A.random=function() return table.remove(rolls,1) end
values[prefix.."Lerp"]=-20
N.idAISnippet_Shared_SelectNewPredictionOffset(ctx,{})
assert(values[prefix.."Delta_last"]==-20 and #rolls==0)
local half_bin = data.components.prediction.ranges[1].range*(12+16384/32767)/20
assert(math.abs(values[prefix.."Delta_next"]-half_bin)<.00001)
