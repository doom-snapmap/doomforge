-- Active trigger windows, attack hand selection, source gait and recovery.
package.path = "./?.lua;" .. assert(os.getenv("SNAPMAP_SDK_LUA")) .. "/?.lua;" .. package.path
local U = require("units").UNITS_PER_METRE
local chain = require("eternal_chain")
local classes = require("eternal_classes")
local function pt(x,y,z) return {x=x*U, y=(y or 0)*U, z=(z or 0)*U} end
local e, foe = {pos=pt(0)}, {pos=pt(10)}
local body, pain, held, angle, nav, route = 0,false,"right_attack",0,true,10
local effects, removed, hurt, blasts, ribbons, aim, wall = {},0,0,0,0,0,nil
local data = {
  whipGeneralInfo={leftWhipJoints={"base_l","left"},rightWhipJoints={"base_r","right"}},
  whipRibbonList={"chain","glow"}, directStrikeInfo={directStrikeDamage="ground"},
  directStrikeImpactEffectTable="pierce", lashImpactEffectTable="arc",
}
package.loaded.source = {edit=data}
local spec = {
  classes={component="source"},
  chain={event="ae_chain",keyframe="ae_cache",snippet="stop",hooks={AI_HAND_LEFT="l", AI_HAND_RIGHT="r"},
         contact_tag="contact",glow_on="up",glow_off="down",attack_scalars={clear="index"}},
}
local cfg = {
  combat_library=chain, behavior={dodging={namedBounds={{name="near",bounds={x=2,y=2,z=2}}}}},
  waveblast={edit={waveAttacks_new={{
    name="lash", speed=30, lifetime=2, startOffset=1.25, wavefrontDamage="lash_hit",
    wavefrontWidth=1.25, wavefrontHeight=1.5, explodeDist=0, explodeEmitter="burst",
    wavefrontDamageEmitter="hit", wavefrontDamageEmitterOffset=3,
    emitterData={leadEmitter="lead",emitter="warn",density=2},
  }}}},
}
chain.configure(cfg, spec, data)
local api=classes.build(cfg)
local function hit(name, pos)
  effects[name] = (effects[name] or 0) + 1
  return {name=name, p=pos}
end
local A = {
  enemy=function() return foe end,
  alive=function(t) return t and not t.dead end,
  position=function(o) return o.pos end,
  current_animation=function() return held end,
  distance=function() return 10*U end,
  target_aim_angle=function() return angle end,
  tag=function(_,name) if name ~= "missing" then return pt(.5) end end,
  nav_floor=function(_,p) return nav and pt(0) or nil end,
  nav_recover=function(_,limit,height)
    assert(math.abs(limit/U-19.5072)<1e-5 and math.abs(height/U-3.81)<1e-5)
    return pt(1)
  end,
  move_to=function(_,p) e.goal=p end, move_done=function() return false end, stop=function() end,
  engine_pain=function() return pain end,
  animation_finished=function() return false end,
  angle_to=function() return body end,
  focus=function() aim=aim+1 end,
  ground_below=function(p) return {x=p.x,y=p.y,z=0} end,
  play_effect=hit, move_effect=function(h,p) h.p=p end,
  stop_effect=function() removed=removed+1 end,
  anim_variable=function(_,key,value) assert(key=="index"); e.index=value end,
  damage=function(victim,name) assert(victim==foe and name=="lash_hit"); hurt=hurt+1 end,
  explode=function(_,name,_,owner) assert(name=="ground" and owner==e); blasts=blasts+1 end,
  entities_near=function(p,r)
    if math.abs(foe.pos.x-p.x)<=r then return {foe} end
    return {}
  end,
  trace=function(a,b)
    if wall and a.x<wall and b.x>=wall then return {hit=true, world=true, position={x=wall,y=0,z=a.z}} end
    if a.z>0 and b.z<0 then return {hit=true, world=true, position={x=a.x,y=a.y,z=0}} end
    return {hit=false}
  end,
  path_length=function()
    if route then return route*U,{pt(2),pt(10)} end
    return nil,nil,"searching"
  end,
  nav_trace=function(_,to,from) return {reached=nav,position=to} end,
  animation_fits=function(_,node,tests)
    assert(tests:match("TF_EYE_VISIBILITY") and not tests:match("TF_NAV_PATH"))
    return true,1
  end,
}
function e:tag(name) return A.tag(self,name) end
function e:draw_ribbon(points, opts)
  assert(#points == 2 and (opts.decl=="glow" or opts.decl=="chain"))
  ribbons=ribbons+1
end
local now = 0
local m={mem={}, adapter=A, now=function() return now end}
local ctx={m=m, e=e, A=A, pipe={}, inst={}}
local C,N,S=api.conditions,api.actions.snippets,api.actions.states
local function frame(name,...) api.frame_event(m,e,name,{...}) end
local function whip(event,hand) frame(spec.chain.event, "WHIP_EVENT_"..event, hand or "AI_HAND_RIGHT") end
local function tele(h) frame("ae_waveBlastTelegraph","lash","0",h or "r") end
local function step() now=now+.01; api.aftermath(m,e,.01) end
local function cast() whip("LASH_START"); tele(); return m.attack_rt.seeker end

frame("ae_setContextFlags","AICONTEXT_SLITHER","1")
assert(C.idAICondition_Shared_HasContextFlags(ctx,{contextFlags="AICONTEXT_SLITHER"}))
frame("ae_clearContextFlags","AICONTEXT_SLITHER")
assert(not C.idAICondition_Shared_HasContextFlags(ctx,{contextFlags="AICONTEXT_SLITHER"}))
assert(cfg.attack_source(ctx,{sourceNodes={"right_attack"}}))
assert(not cfg.attack_source(ctx,{sourceNodes={"left_attack"}}))
cfg.attack_select(ctx,{viaNode="clear",attack={animIndex=3}}); assert(e.index==3)
cfg.attack_select(ctx,{viaNode="clear",attack={}}); assert(e.index==0)
local test={testTypes="TF_NAV_PATH TF_EYE_VISIBILITY", useActionTargetInsteadOfAnimDisplacement=true,
  testOptions="TF_NAV_PATH_LENGTH TF_NO_TRAVERSALS_ON_PATH",maxPathLength=1.5, randomize=false}
route=nil; assert(C.Shared_AnimationValid(ctx,test)=="TRANSCODE_DEFERRED")
route=15.1; assert(C.Shared_AnimationValid(ctx,test)=="TRANSCODE_NO")
route=15; assert(C.Shared_AnimationValid(ctx,test)=="TRANSCODE_YES")
nav=false; assert(C.Shared_AnimationValid(ctx,test)=="TRANSCODE_NO")
assert(C.Shared_ReturnToAAS(ctx,{})=="TRANSCODE_PERFORM_ACTION")
S.idShared_ReturnToAAS.enter(ctx); assert(e.goal.x==U)
nav=true; assert(not C.Shared_ReturnToAAS(ctx,{}))
e.pos=pt(0,0,.61); assert(C.Shared_ReturnToAAS(ctx,{})=="TRANSCODE_PERFORM_ACTION")
e.pos=pt(0)
m.mem.__motion, m.mem.__move_previous, m.mem.__move_distance="move",pt(0),2*U
assert(C.idAICondition_Shared_DistanceTraveledThisMove(ctx,{distRange={minRange=2,maxRange=2}}))
assert(not C.idAICondition_Shared_DistanceTraveledThisMove(ctx,{distRange={minRange=2.1}}))
angle=4; assert(C.idAICondition_Shared_AimedAt(ctx,{behaviorBoundsName="near"}))
angle=12; assert(not C.idAICondition_Shared_AimedAt(ctx,{behaviorBoundsName="near"}))
local caps={require="RANGE_LONG DPS_HIGH",exclude="DPS_MID HIGH_SPREAD"}
function foe:active_weapon() return "weapon/heavy_assault_rifle" end
assert(C.idAICondition_Shared_TargetOffensiveCapabilities(ctx,caps))
function foe:active_weapon() return "weapon/combat_shotgun" end
assert(not C.idAICondition_Shared_TargetOffensiveCapabilities(ctx,caps))

tele(); assert(not m.attack_rt)
whip("LASH_START"); tele("l"); assert(not m.attack_rt)
body=20; tele(); assert(aim==1 and not m.attack_rt)
body=0; api.combat_tick(m,e); assert(#m.attack_rt.waves==1 and ribbons==2)
tele(); frame("ae_waveBlast"); assert(#m.attack_rt.waves==1 and effects["fx/summoned/arc"]==1)
local first=m.attack_rt.seeker
assert(first.P.speed==30*U and first.P.start_offset==1.25*U)
assert(math.abs(first.P.body_spacing/U-1.2192)<1e-6)
for i=1,52 do step() end
assert(hurt==1 and first.done and effects.lead==1 and effects.warn>=5 and effects.burst==1 and effects.hit==1)
assert(first.P.hit_offset==3*U)
wall=1*U
local stop=cast()
step(); assert(stop.reason=="lead_collision" and hurt==1 and stop.lead.x==wall)
wall=nil
local live=cast()
step(); assert(live.lead_fx)
pain=true; api.combat_tick(m,e)
assert(live.reason=="interrupted" and #m.attack_rt.waves==0 and removed>=2)
pain=false
local lost=cast(); foe.dead=true; step(); assert(lost.reason=="target_lost"); foe.dead=false
body=25; cast(); frame("ae_waveBlast"); body=0; api.combat_tick(m,e); assert(#m.attack_rt.waves==0)
whip("DIRECTSTRIKE_START","AI_HAND_DUAL")
frame("ae_cache","a","b","left","right")
whip("DIRECTSTRIKE_DAMAGE"); whip("DIRECTSTRIKE_DAMAGE"); assert(blasts==1)
N.stop(ctx,{eventType="WHIP_EVENT_GENERIC_ACTION_END",handIndex="AI_HAND_DUAL"})
local client=chain.attach({},spec).client
ribbons=0
client.frame(e,"eternal",{"chain","WHIP_EVENT_LASH_START","AI_HAND_LEFT"})
client.think(e); assert(ribbons==2)
client.frame(e,"eternal",{"chain","WHIP_EVENT_LASH_END","AI_HAND_LEFT"})
client.think(e); client.remove(e); assert(ribbons==2 and hurt==1 and blasts==1)

local wave = cfg.waveblast.edit.waveAttacks_new[1]
wave.seekTargetRate = {value=20}
wave.waveDataDifficultyOverrides = {
  {overrideSpeed=22.5, overrideSeekTargetRate={value=18}},
  {difficulty="DIFFICULTY_HARD"},
}
for level=0,4 do
  m.opts = {difficulty=level}
  local p = cast().P
  assert(p.speed == (level < 2 and 22.5 or 30)*U)
  assert(p.seek_rate == (level < 2 and 18 or 20))
  api.combat_interrupt(m,e)
end
assert(wave.speed == 30 and wave.seekTargetRate.value == 20)
