package.path = arg[1].."/?.lua;"..arg[2].."/?.lua;"..arg[3].."/?.lua;"..package.path
local summon = require("darkages_summons")
local callbacks = {}
on = {enemy=function(def)
  callbacks[def] = {}
  local handlers = {}
  for _, event in ipairs({"spawn","think","death","remove","damage","pain","frame_event"}) do
    handlers[event] = function(_, fn, handler) callbacks[def][event] = handler or fn end
  end
  return handlers
end}
local here = arg[0]:match("^(.*[/\\])") or ""
physics = {vec3=dofile(here.."../../sim/mock_values.lua").vec}
setmetatable(on,{__index=dofile(here.."../../sim/mock_hooks.lua")({defs={}})})
entity = {all=function() return {} end}
function now() return 0 end
local blocked = false
local zero = {x=0,y=0,z=0}
local target = {alive=function() return true end, off_limits=function() return false end,
                bounds=function() return zero,zero end,
                position=function() return {x=800,y=0,z=100} end}
function target:is_player() return true end
function target:team() return "TEAM_ONE" end
local launched = {}
local function owner()
  local who = {alive=function() return true end, position=function() return zero end,
               enemy=function() return target end,
               axis=function() return {forward={x=1,y=0,z=0},left={x=0,y=1,z=0},up={x=0,y=0,z=1}} end}
  function who:spawn_id() return 12345,true end
  function who:is_player() return false end
  function who:summon(def, tag, bound, axis)
    local c = {def=def, tag=tag, bound=bound, tagAxis=axis, p={x=10,y=0,z=100}, releases=0}
    c.id = #launched+1
    function c:spawn_id() return self.id,true end
    function c:is_player() return false end
    function c:team() return "TEAM_TWO" end
    function c:relations() return {{entity=target,respect="peer",emotion="hate",awareness="confirmed"}} end
    function c:disposition() return "hostile",true end
    function c:distance() return 800 end
    function c:alive() return not self.removed end
    function c:remove() self.removed=true; callbacks[self.def].remove(self) end
    function c:release_summon()
      assert(self.bound)
      self.bound=false; self.releases=self.releases+1
      return true
    end
    function c:enemy() return target end
    function c:set_enemy(e) self.assigned_enemy=e end
    function c:position() return {x=self.p.x,y=self.p.y,z=self.p.z} end
    function c:stop() self.stopped=true end
    function c:move_to(pos) self.goal=pos; self.pointOrders=(self.pointOrders or 0)+1; return not self.routeRejected end
    function c:configure_charge(settings) self.config=settings; return not self.refused end
    function c:release() self.handoffs=(self.handoffs or 0)+1; return true end
    callbacks[def].spawn(c)
    launched[#launched+1]=c
    return c
  end
  return who
end
local route={animation="hands_combat/sprint",approach={arrival=.9,tracking=.3,requiresClearRoute=true},spline_stuck=.15,charge={
  maxSpeed=35,acceleration=38.1,trackingDuration=.8,trackingAngle=5,facingBasedTrackingDelay=.05,maxStuckTime=.1,
  flightThink=false,levelOutSeconds=.35,arrivalRadius=.9525,explosionRadius=1.905}}
local spitRoute={animation=route.animation,approach={arrival=.9,tracking=0},spline_stuck=.15,charge=route.charge}
local profile={radius=30,follow_radius=10,charge_offset=zero,flight={spit=spitRoute,rush=route,throw=route}}
local spec={tags={"ring0","ring1","ring2","ring3","ring4"}, entities={soul="entities/summons/soul",spit="entities/summons/spit"},
            profiles={soul=profile,spit=profile},parent_radius=100}
local a,b=owner(),owner()
spec.events={{action="spit",actor="spit"}}
local pool=summon.bind(spec)
local s,other=summon.new(spec,pool),summon.new(spec,pool)
local warnings = {}
warn = function(message) warnings[#warnings+1] = message end
local unavailable = {summon=function() return nil, "No current attachment pose." end}
other.event(unavailable,{action="orbit",actor="soul"})
other.event(unavailable,{action="orbit",actor="soul"})
assert(#warnings==1 and warnings[1]:find("ring0",1,true) and warnings[1]:find("attachment pose",1,true))
s.event(a,{action="orbit",actor="soul"})
assert(s.count()==5 and #launched==5 and other.count()==0)
s.event(a,{action="orbit",actor="soul"}); assert(#launched==5)
launched[2]:remove(); assert(s.count()==4)
s.event(a,{action="orbit",actor="soul"}); assert(#launched==6 and launched[6].tag=="ring1")
s.event(a,{action="spawn_finished"}); assert(launched[6].releases==1)
callbacks["summons/soul"].think(launched[6],.016); assert(launched[6].goal and not launched[6].v)
s.event(a,{action="rush_finished"}); assert(s.count()==0 and launched[6].releases==1)
local rush = launched[6]
callbacks[rush.def].think(rush,.016)
assert(rush.handoffs==1 and rush.config.trackingDuration==.8)
local units=require("units").UNITS_PER_METRE
assert(rush.config.maxSpeed==35*units and rush.config.explosionRadius==1.905*units)
callbacks[rush.def].think(rush,.016); assert(rush.handoffs==1)
other.event(b,{action="spit",actor="spit",tag="mouth"})
local spit=launched[#launched]; assert(spit.def=="summons/spit" and not spit.bound)
spit.refused=true; callbacks[spit.def].think(spit,.016); assert(not spit.handoffs)
spit.refused=false; callbacks[spit.def].think(spit,.016); assert(spit.handoffs==1)
s.event(a,{action="hold",actor="soul",tag="left",tag_axis=false})
local held=launched[#launched]; assert(held.bound and not held.tagAxis and s.count()==0)
s.event(a,{action="throw",tag="right"}); assert(held.releases==1)
s.event(a,{action="throw",tag="left"}); assert(held.releases==1)
s.event(a,{action="hold",actor="soul",tag="hand",tag_axis=true})
local dropped=launched[#launched]; s.drop(); assert(dropped.removed)
s.event(a,{action="orbit",actor="soul"}); s.close()
assert(s.count()==0 and not held.removed and not spit.removed and not launched[6].removed)
local independent=a:summon("summons/spit","mouth",false)
callbacks["summons/spit"].think(independent,.016)
assert(independent.handoffs==1 and not independent.stopped)
callbacks[held.def].think(held,.016); assert(held.handoffs==1 and held.assigned_enemy==target)
assert(rush.assigned_enemy==target and spit.assigned_enemy==target)
assert(held.stopped and not spit.stopped and rush.stopped)

local native = require("eternal_classes")
local classes = native.build({})
local foe = {position=function() return {x=40,y=0,z=0} end, alive=function() return true end}
local flyer = {position=function() return zero end, enemy=function() return foe end}
function flyer:flight_enabled(value) self.flight=value end
function flyer:flight_traversal() return self.traversal end
function flyer:flight_area(dest, radius)
  self.dest, self.search_radius = dest, radius
  return self.on_nav and dest or nil
end
local A = {enemy=function(e) return e:enemy() end, alive=function(e) return e:alive() end}
local step_flight=require("darkages_flight").bind(classes,A,{flightParms=4,fastFlightParms=2})
local C, N=classes.conditions,classes.actions.snippets
local m={mem={},blackboard={}}
local ctx={e=flyer,A=A,m=m}
assert(C.Shared_CanFlyToEnemy(ctx,{minDistanceToEnemy=3}) and not C.Shared_CanFlyToEnemy(ctx,{minDistanceToEnemy=5}))
flyer.on_nav=true
assert(C.idAICondition_Shared_FlightIsTargetOnNav(ctx,{useFastFlightParams=true}))
assert(math.abs(flyer.dest.z-2*require("units").UNITS_PER_METRE)<.001)
assert(flyer.search_radius==2*require("units").UNITS_PER_METRE)
assert(C.idAICondition_Shared_FlightIsTargetOnNav(ctx,{searchRadius=0}) and flyer.search_radius==0)
flyer.on_nav=false
assert(not C.idAICondition_Shared_FlightIsTargetOnNav(ctx,{searchRadius=.5}))
assert(flyer.search_radius==.5*require("units").UNITS_PER_METRE)
N.idAISnippet_Shared_SetFlightComponentThink(ctx,{enable=false}); assert(flyer.flight==false)
N.idAISnippet_Shared_SetFlightComponentThink(ctx,{}); assert(flyer.flight==true)
flyer.traversal=true; assert(C.idAICondition_Shared_FlyingOnTraversal(ctx,{}))
local selected={name="rush"}
m.blackboard.attack_selection=selected
N.idAISnippet_Shared_SetNextAttackSelection(ctx,{})
assert(m.mem.__pending_attack==selected and C.Shared_AttackNameSelected(ctx,{attackName="rush"}))

local metres=require("units").UNITS_PER_METRE
local tick, dest, role=0,{x=10*metres,y=0,z=0},"ROLE_NONE"
function foe:position() return dest end
function flyer:get(path) assert(path=="aiEditable.movement.turretMode"); return self.turret end
function flyer:move_done() return true, true end
A.body_radius=function() return 0 end
A.encounter_role=function() return role end
m.now=function() return tick end
ctx.inst={}
local should_approach=C.Shared_ShouldMoveTowardEnemy
assert(should_approach(ctx,{})=="TRANSCODE_SHOULD_MOVE_TOWARD_ENEMY")
assert(not should_approach(ctx,{range=18,heightTolerance=18}))
dest.z=19*metres
assert(should_approach(ctx,{range=18,heightTolerance=18}))
role="ROLE_DEFEND_ZONE"; assert(not should_approach(ctx,{}))
role="ROLE_CHARGE"; assert(should_approach(ctx,{}))
flyer.turret=true; assert(not should_approach(ctx,{})); flyer.turret=false
assert(classes.actions.states.idShared_MoveTowardEnemy.finished(ctx))
tick=.75; assert(not should_approach(ctx,{}))
assert(classes.actions.states.idShared_MoveTowardEnemy.finished(ctx))
tick=1; assert(should_approach(ctx,{}))
function flyer:level_flight() self.steps=(self.steps or 0)+1 end
N.idAISnippet_Shared_SetFlightLevelOut(ctx,{duration=350})
step_flight(m,flyer)
tick=1.34; step_flight(m,flyer)
tick=1.36; step_flight(m,flyer)
assert(flyer.steps==2 and m.mem.flightLevelUntil==nil)
-- A child keeps its owned FX across animation changes. Its world sound outlives the child.
do
  local fx=require("darkages_fx")
  local owner={alive=function() return true end,position=function() return {x=1,y=2,z=3} end,
               current_animation=function() error("entity-lifetime FX consulted the current clip") end}
  local starts,stops,timers,sounds={},{},{},{}
  local speaker={run_event=function(self,key) assert(key=="on" and not self.started);self.started=true end,
                 remove=function(self) assert(self.started);self.gone=true end}
  local env={now=function() return 5 end,
             play=function(who,slot)
               if who=="effects/burst" then assert(slot[1]==1 and slot[2]==2 and slot[3]==3);return {} end
               assert(who==owner);starts[#starts+1]=slot;return true
             end,
             stop=function(who,slot) assert(who==owner);stops[#stops+1]=slot end,
             after=function(seconds,fn) timers[#timers+1]=fn;return {cancel=function() end} end,
             sound=function(who,name,channel) assert(who==owner and not channel);sounds[#sounds+1]=name end,
             spawn=function(def,pos) assert(def=="effects/voice" and pos.z==3);return speaker end}
  local start={{op="start",slot="FX_CINEMATIC_1",delay=0,lifetime=20,guard={}},
               {op="sound",sound="sounds/charge",guard={}}}
  local cues={spawn=start,rush=start,death={{op="sound",sound="sounds/stop_charge",guard={}},
                                            {op="world",effect="entities/effects/burst",lifetime=1,guard={},
                                             position={{axis="x",offset=0},{axis="y",offset=0},{axis="z",offset=0}}},
                                            {op="world_sound",effect="entities/effects/voice",guard={}}}}
  local state=fx.new(cues,env,nil,true)
  assert(fx.dispatch(state,owner,"spawn"))
  fx.check_animation(state,owner)
  assert(#starts==1 and #stops==0)
  assert(fx.dispatch(state,owner,"rush"))
  assert(#starts==2 and #stops==1)
  fx.interrupt(state,owner)
  owner.position=function() error("read the removed child") end
  owner.definition=function() return nil end
  assert(fx.dispatch(state,owner,"death",{x=1,y=2,z=3}) and #stops==2)
  assert(table.concat(sounds,",")=="charge,charge" and speaker.gone)
  owner.definition=function() return "test/child" end
  local hosted=fx.new({death={cues.death[1]}},env,nil,true)
  assert(fx.dispatch(hosted,owner,"death"))
  assert(sounds[3]=="stop_charge")
end
