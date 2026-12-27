package.path="./?.lua;"..os.getenv("SNAPMAP_SDK_LUA").."/?.lua;"..package.path
local at,callbacks,cues=0,{},{}
local def="mods/proof001/actor"
function now() return at end
game={difficulty=function() return 1 end}
entity,render={},{}
function entity.all() return {} end
physics={noting=function() return false end}
local nearby={}
function physics.entities_near() return nearby end
on={enemy=function(name) assert(name==def);return on end}
local here = arg[0]:match("^(.*[/\\])") or ""
physics.vec3 = dofile(here .. "../../sim/mock_values.lua").vec
setmetatable(on, {__index=dofile(here .. "../../sim/mock_hooks.lua")({defs={}})})
for _,n in ipairs({"spawn","think","pain","death","remove","damage","hit","projectile"}) do
  on[n]=function(name,cb) assert(name==def);callbacks[n]=cb end
end
function on.frame_event(name,cue,fn) assert(name==def);cues[cue]=fn end
local task
function run(fn) assert(not task);task=coroutine.create(fn);assert(coroutine.resume(task)) end
function wait(t) assert(t==0);coroutine.yield() end
local data=require("combat_data")
local state=require("darkages_combat").bind(def,data,{graph=require("combat_fsm"),attacks=require("attack_graph")})
local function actor(x)
  local e={p={x=x,y=0,z=0},v={x=500,y=0,z=0},live=true,shots={},state={}}
  function e:enemy() return self.target end
  function e:data() return self.state end
  function e:bounds() return nil end
  function e:release() self.releases=(self.releases or 0)+1;return true end
  function e:reclaim() self.claims=(self.claims or 0)+1;return self.ready~=false end
  function e:alive() return self.live end
  function e:position() return self.p end
  function e:velocity() return self.v end
  function e:off_limits() return false end
  function e:is_on_ground() return true end
  function e:get(path)
    if path=="state" then return self.projectile_state end
    if path=="aiVolatile.playingSync" then return self.sync==true end
    if path=="actorVolatile.pain.painParms.mNextPainReaction" then return self.nextPain end
    if path=="actorVolatile.pain.painParms.mDamageParms.baseDamageDecl" then return self.painDamage end
    if path=="actorVolatile.pain.painParms.mInflictor" then return self.painInflictor end
  end
  function e:relations() return self.social or {} end
  function e:team() return "TEAM_NONE" end
  function e:disposition(other)
    for _,r in ipairs(self:relations()) do
      if r.entity == other then
        if r.emotion == "friendly" then return "friendly",false end
        return "hostile",true
      end
    end
  end
  function e:distance(t) return math.abs(self.p.x-t.p.x) end
  function e:view_angle_to(t) return 0 end
  function e:yaw() return 0 end
  function e:hold() return true end
  function e:focus(t) assert(t==self.target or t==nil);self.focuses=(self.focuses or 0)+1 end
  function e:face(t) assert(t==self.target);return true end
  function e:face_body(t) assert(t==self.target);return true end
  function e:force_animation_via(dest,via,blend)
    self.cast=via
    self.node=via
  end
  function e:force_animation(dest) self.node=dest;return true end
  function e:animation_state(dest) self.node=dest;return true end
  function e:animation_event() return false end
  function e:animation_finished() return false end
  function e:reset_motion_correction() self.resets=(self.resets or 0)+1;return true end
  function e:angle_to(t) return 0 end
  function e:health() return 100,100 end
  function e:twitch_response(rows)
    assert(type(rows) == "table" and #rows > 0)
    self.twitch_weights = rows
    return true
  end
  function e:wounds_open() return {} end
  function e:wound_disables_hit_group(wound, group)
    assert(type(wound) == "string" and type(group) == "string" and group ~= "")
    self.hit_groups = self.hit_groups or {}
    self.hit_groups[wound] = self.hit_groups[wound] or {}
    self.hit_groups[wound][group] = true
    return true
  end
  function e:wound_hides(wound, meshes)
    assert(type(wound) == "string" and type(meshes) == "table" and #meshes > 0)
    self.skin = self.skin or {}
    self.skin[wound] = meshes
    return true
  end
  function e:current_animation() return self.node or "hands_combat/idle" end
  function e:awareness(t) return self.aware or "confirmed" end
  function e:path_points(target,with_length)
    local to=target:position()
    return {to},with_length and math.abs(to.x-self.p.x) or nil
  end
  function e:clear_walk_line(t) assert(t==self.target);return not self.detour end
  function e:path_length(to) return math.abs(to.x-self.p.x) end
  function e:move_done() return false end
  function e:move_to_entity(t) assert(t==self.target);self.goal=t;return true end
  function e:pursue(t,opts) return self:move_to_entity(t,opts.radius,opts) end
  function e:move_to(pos) self.goal=pos;return true end
  function e:firing_position() return self.p end
  function e:set_enemy(t) self.target=t end
  function e:fx_condition() return true end
  function e:can_see(t) assert(t and t.p);return not self.blocked end
  function e:animation_fits(node,opts) assert(type(node)=="string");return opts.tests=="VALIDATE_ANIM_DELTA" end
  function e:is_player() return self.player end
  function e:monster_type() return not self.player and "monster" or nil end
  function e:native_follow_path() return self.following end
  function e:snapmap_order() return true,nil end
  function e:pain() return self.reaction end
  function e:remove() self.live=false end
  function e:explode() self.projectile_state="EXPLODED";return true end
  function e:set_position(pos) self.p=pos end
  function e:steer(to,speed) assert(speed>0);self.steered,self.speed=to,speed end
  function e:fire(ref,tag,t)
    assert(ref:match("^projectile/") and (tag=="throw_king" or tag=="throw_right" or type(tag)=="table" and tag.x) and t==self.target)
    local shot=actor(self.p.x)
    if type(tag)=="table" then shot.p=tag end
    self.shots[#self.shots+1]=shot
    return shot
  end
  return e
end
local owner,player,foreign=actor(0),actor(90),actor(70)
owner.target=player
player.player=true
owner.social={{emotion="hate",respect="peer",awareness="confirmed",entity=player}}
callbacks.spawn(owner)
if data.twitch_response and #data.twitch_response > 0 then assert(owner.twitch_weights == data.twitch_response) end
for wound, groups in pairs(data.wound_hit_groups or {}) do
  for _, group in ipairs(groups) do assert(owner.hit_groups[wound][group]) end
end
local machine=assert(state.machines[owner])
local ctx={e=owner,m=machine,A=machine.adapter}
local conditions=state.classes.conditions
local nearby_target={distanceRange={maxRange=80}}
machine.mem.__action_target=foreign
assert(conditions.idAICondition_Shared_DistanceToEnemy(ctx,nearby_target))
foreign.live=false
assert(not conditions.idAICondition_Shared_DistanceToEnemy(ctx,nearby_target))
assert(conditions.idAICondition_Shared_DistanceToEnemy(ctx,{distanceRange={minRange=81,maxRange=90}}))
foreign.live=true
machine.mem.__action_target=nil
state.classes.actions.snippets.idAISnippet_Shared_ResetDeltaCorrection(ctx,{})
assert(owner.resets==1)
assert(conditions.idAICondition_Shared_IsEnemyInRadiusOfRole(ctx,{checkedRoles={"ROLE_ASSAULT"}}))
assert(not conditions.idAICondition_Shared_IsEnemyInRadiusOfRole(ctx,{succeedIfNoGroup=false}))
machine.mem.comboStamina=100
assert(conditions.idAICondition_Shared_ISHKCmpComboStaminaFull(ctx))
machine.mem.comboStamina=99
assert(not conditions.idAICondition_Shared_ISHKCmpComboStaminaFull(ctx))
machine.mem.comboStamina=nil
local meter=machine.mem.daze
local first=meter.settings.meter.dazeMeterSegments[1]
local meter_lib=require("darkages_daze")
meter_lib.damage(meter,{amount=101,attacker=foreign},at)
assert(meter.value==0)
local probe=first.maxDamage*0.5
meter_lib.damage(meter,{amount=probe,attacker=player},at)
assert(math.abs(meter.value-probe)<0.001)
meter_lib.decay(meter,at+first.decayDelay/1000)
assert(math.abs(meter.value-probe)<0.001)
meter_lib.decay(meter,at+first.decayDelay/1000+0.1)
assert(math.abs(meter.value-math.max(0,probe+first.decayRate*0.1))<0.001)
local barrel="damage/mapobjects/explosive/propane_tank"
assert(meter_lib.damage(meter,{amount=1,damage=barrel,attacker=player},at+4)=="PAIN_DAZE")
assert(meter.value==0)
if arg[2]=="cursed" then
  local release
  for key, row in pairs(data.events) do
    if row.projectile=="projectile/ai/baron/cursed_fireball_grid_parent" and row.tag=="throw_right" then release=key;break end
  end
  cues.darkages(owner,{"fire",assert(release)})
  assert(#owner.shots==3)
  local parent,a,b=table.unpack(owner.shots)
  assert(a.p.y~=b.p.y)
  a:explode()
  at=at+.03
  assert(coroutine.resume(task) and coroutine.status(task)=="dead")
  assert(parent.projectile_state=="EXPLODED" and a:alive() and not b:alive())
  return
end
if arg[2]=="shield" then
  local cfg=assert(data.parry_feedback)
  local key,damage
  for k,d in pairs(data.parry_windows) do
    if data.parry.credits[d] then key,damage=k,d;break end
  end
  assert(key and damage)
  local applied,draws,timers=0,{},{}
  local socket={tag=function(self,name)
    if name==cfg.joints[1] then return {x=90,y=20,z=75},{x=0,y=1,z=0} end
  end}
  function entity.all() return {player,foreign} end
  function player:get(k) if k=="name" then return "p1" elseif k=="thirdPersonBody" then return socket end end
  function foreign:get(k) if k=="name" then return "p2" end end
  foreign.player=true
  local camera
  function player:run_event(event,kick)
    if event=="getViewPos" then return camera and {x=100,y=200,z=300} end
    assert(event=="getViewAngles" and kick)
    return camera
  end
  local valid=true
  function owner:damage(d,who)
    assert(who==player and d==damage)
    applied=applied+1
    return valid
  end
  function render.play_effect(ref,pos,dir)
    assert(ref==cfg.effect:match("^entities/(.+)$"))
    local h={pos=pos,dir=dir}
    draws[#draws+1]=h
    return h
  end
  function after(t,cb) assert(t==1.55);timers[#timers+1]=cb end
  function render.stop_effect(h) assert(not h.done);h.done=true end
  local function guard() cues.darkages(owner,{"guard",key}) end
  local function confirm(...) cues.equipment_parry(owner,{...}) end
  local function hit(who,decl,shot,n)
    callbacks.damage(owner,{attacker=who,damage=decl,inflictor=shot or who,amount=n or 1})
  end
  confirm("p1","shield")
  assert(applied==0 and #draws==0)
  guard();confirm("missing","shield");confirm("p1","shield","15","bad","0")
  assert(applied==0 and #draws==0)
  valid=false;confirm("p1","shield");assert(applied==1 and #draws==0)
  valid=true;confirm("p1","shield");confirm("p1","shield")
  hit(foreign,damage);hit(player,damage,foreign);hit(player,damage,nil,0);hit(player,"stock/pistol")
  assert(applied==2 and #draws==0)
  hit(player,damage);hit(player,damage)
  assert(#draws==1 and draws[1].pos[1]==90 and math.abs(draws[1].pos[2]-20-cfg.forward_offset)<.0001)
  assert(draws[1].dir.y==1 and not draws[1].done)
  guard();confirm("p1","shield");hit(player,damage)
  assert(#draws==1)
  at=at+.301
  guard();confirm("p1","spear");hit(player,damage)
  assert(#draws==1)
  guard();confirm("p1","shield","7","8","9","0","1","0");hit(player,damage)
  assert(#draws==2 and draws[2].pos[1]==7 and draws[2].pos[3]==9 and draws[2].dir[2]==1)
  camera={x=0,y=90,z=90}
  at=at+.301
  guard();confirm("p1","shield");hit(player,damage)
  local view=cfg.view_pose
  local p,d=draws[3].pos,draws[3].dir
  -- This view turns forward to +Y, left to +Z, and up to +X.
  local function near(a,b) return math.abs(a-b)<.0001 end
  assert(near(p.x,100+view.position[3]) and near(p.y,200+view.position[1]) and near(p.z,300+view.position[2]))
  assert(near(d.x,view.forward[3]) and near(d.y,view.forward[1]) and near(d.z,view.forward[2]))
  at=at+.301
  camera={pitch=90,yaw=0,roll=0}
  guard();confirm("p1","shield");hit(player,damage)
  p,d=draws[4].pos,draws[4].dir
  assert(near(p.x,100+view.position[3]) and near(p.y,200+view.position[2]) and near(p.z,300-view.position[1]))
  assert(near(d.x,view.forward[3]) and near(d.y,view.forward[2]) and near(d.z,-view.forward[1]))
  at=at+.301
  guard();confirm("p1","shield","11","12","13","0","0","1");hit(player,damage)
  assert(draws[5].pos[1]==11 and draws[5].pos[2]==12 and draws[5].dir[3]==1)
  for _,cb in ipairs(timers) do cb() end
  for _,draw in ipairs(draws) do assert(draw.done) end
  return
end
if arg[2]=="full" then
  local parry=assert(machine.mem.parry)
  local swipe,leap
  for key,damage in pairs(data.parry_windows) do
    if damage=="damage/ai/baron/melee_parried" then swipe=key end
    if damage=="damage/ai/baron/leap_swing_parried" then leap=key end
  end
  assert(swipe and leap)
  function entity.all() return {player,foreign} end
  function player:get(k) return k=="name" and "test_owner" or nil end
  local contacts=0
  function owner:damage(d,p) assert(p==player and d==data.parry_windows[swipe]);contacts=contacts+1;return true end
  cues.darkages(owner,{"guard",swipe})
  cues.equipment_parry(owner,{"no_such_player","shield"})
  cues.equipment_parry(owner,{"test_owner","unknown"})
  assert(contacts==0)
  cues.equipment_parry(owner,{"test_owner","spear"})
  cues.equipment_parry(owner,{"test_owner","spear"})
  assert(contacts==1 and parry.landed)
  cues.darkages(owner,{"guard_end",swipe})
  callbacks.damage(owner,{amount=1,damage=data.parry_windows[swipe],attacker=player,inflictor=player})
  assert(parry.value==500 and not parry.landed)
  parry.value=0
  local function returned(key,source)
    callbacks.damage(owner,{amount=1,damage="mods/shield01/"..data.parry_windows[key],attacker=source,inflictor=source})
  end
  returned(swipe,player)
  assert(parry.value==0)
  cues.darkages(owner,{"guard",swipe})
  returned(swipe,foreign)
  assert(parry.value==0 and parry.window)
  cues.darkages(owner,{"guard_end",swipe})
  returned(swipe,player)
  assert(parry.value==0 and not parry.window)
  for n=1,3 do
    cues.darkages(owner,{"guard",swipe})
    returned(swipe,player);returned(swipe,player)
    assert(parry.value==250*(n%3))
    at=at+.4
  end
  assert(machine.mem.pendingReaction.kind=="PAIN_FALTER")
  machine.mem.pendingReaction=nil
  cues.darkages(owner,{"guard",leap})
  owner.node="interrupt"
  returned(leap,player)
  assert(not machine.mem.pendingReaction)
  cues.darkages(owner,{"guard",leap})
  returned(leap,player)
  assert(machine.mem.pendingReaction.kind=="PAIN_FALTER")
  machine.mem.pendingReaction=nil
  local ball="mods/shield01/damage/ai/baron/projectile_reflected"
  local function volley(projectile)
    callbacks.damage(owner,{amount=1,damage=ball,attacker=player,inflictor=projectile})
  end
  volley(player); assert(parry.value==0)
  local one,two={},{}
  volley(one);volley(one)
  assert(parry.value==400 and not machine.mem.pendingReaction)
  callbacks.pain(owner,"PAIN_FALTER",ball,player)
  assert(machine.mem.pain_type==1)
  at=at+.5
  callbacks.pain(owner,"PAIN_STUN",ball,player)
  assert(machine.mem.pain_type==0)
  at=at+3
  volley(two)
  assert(parry.value==400 and not machine.mem.pendingReaction)
  volley({})
  assert(parry.value==0 and machine.mem.pendingReaction.kind=="PAIN_FALTER")
  machine.mem.pendingReaction=nil
  callbacks.damage(owner,{amount=1,damage="mods/acolyte1/damage/ai/acolyte/fireball_reflected",
                           attacker=player,inflictor={}})
  assert(parry.value==500)
  meter.value=0
  owner.node=nil
  local throw=state.classes.actions.states.idShared_ThrowProjectile
  local previous_social=owner.social
  owner.social={}
  for _,selection in ipairs({{"hands_throw/overhand","release",49},
                            {"hands_throw/throw_2","fire",2.3975}}) do
    local node=data.web.."/"..selection[1]
    local alternatives=assert(data.throw_gates[node],node)
    local key,gate=next(alternatives)
    assert(gate.kind==selection[2] and math.abs(gate.frame-selection[3])<.01)
    machine.mem.__throw={anim=node,target=player}
    throw.enter(ctx,{})
    function owner:animation_finished() return true end
    assert(not throw.finished(ctx,{}))
    cues.darkages(owner,{"release_wait","another_clip"})
    assert(not throw.finished(ctx,{}))
    cues.darkages(owner,{(gate.kind=="fire" and "fire:" or "release_wait:")..key})
    assert(throw.finished(ctx,{}))
    throw.exit(ctx,{})
    assert(not machine.mem.throwGate)
  end
  owner.social=previous_social
  machine.mem.__throw=nil
  function owner:animation_finished() return false end
  owner.nextPain="PAIN_STAGGER_VULNERABLE"
  owner.painDamage="mods/control0/rocket"
  owner.painInflictor=foreign
  callbacks.damage(owner,{amount=first.maxDamage,damage=owner.painDamage,inflictor=foreign,attacker=player})
  assert(machine.mem.pendingReaction and not meter.untilTime)
  at=at+.01;callbacks.think(owner,.01)
  assert(not machine.mem.pendingReaction and not meter.untilTime)
  for _,grounded in ipairs({true,false}) do
    owner.p.z=16.25
    function owner:is_on_ground() return grounded end
    local expected=grounded and "stagger/hands_front_into" or "stagger/from_leap"
    callbacks.damage(owner,{amount=first.maxDamage,damage=barrel,attacker=player})
    callbacks.think(owner,.01)
    assert(machine.mem.pendingReaction and not meter.untilTime)
    at=at+.01;callbacks.think(owner,.01)
    assert(owner.cast==expected and meter.untilTime==at+3)
    local extend=meter.settings.extend
    meter.settings.extend=0
    assert(meter_lib.begin(owner,meter,{meter.route},at+.1,0) and meter.untilTime==at+3)
    meter.settings.extend=extend
    owner.node=meter.route.loop
    at=at+2.99;callbacks.think(owner,.03)
    assert(owner.node==meter.route.loop)
    at=at+.02;callbacks.think(owner,.03)
    assert(owner.cast=="stagger/out_stagger" and meter.leaving)
    for _,node in ipairs({meter.route.loop,meter.route.exit}) do
      owner.node=node
      callbacks.think(owner,.03)
      assert(meter.untilTime)
    end
    owner.node=meter.idle
    callbacks.think(owner,.03)
    assert(not meter.untilTime)
  end
  callbacks.remove(owner)
  return
end
if arg[2]=="ledge" then
  math.randomseed(1)
  player.p={x=1800,y=0,z=200}
  owner.social[1].emotion="destroy_at_all_costs"
  owner.target=player
  local grounded=true
  local pending=false
  local route=1800
  function player:get(k) if k=="physicsObj.current.groundPlane" then return grounded end end
  local polls,consume=0,false
  function owner:path_points(_,with_length)
    assert(with_length)
    polls=polls+1
    if pending or consume and polls%2==1 then return nil,"searching" end
    return {self.p,{x=1800,y=0,z=0}},route
  end
  local filter=conditions.Shared_TargetDistanceFilter
  local policy={maxVerticalDiffBetweenGoalOriginAndTarget=3,pathLengthRange={minRange=0}}
  assert(filter(ctx,policy)=="TRANSCODE_MOVE_UNREACHABLE")
  pending=true;assert(filter(ctx,policy)=="TRANSCODE_DEFERRED");pending=false
  grounded=false;assert(filter(ctx,policy)=="TRANSCODE_YES");grounded=true
  player.p.z=150;assert(filter(ctx,policy)=="TRANSCODE_YES");player.p.z=200
  assert(filter(ctx,{distanceRatioCutoff=2})=="TRANSCODE_YES")
  route=3700;assert(filter(ctx,{distanceRatioCutoff=2})=="TRANSCODE_NO");route=1800
  -- A cold route defers the unreachable child until a subsequent think delivers its endpoint.
  pending=true
  local before=polls
  while polls==before do
    at=at+.03
    assert(at<2,"the ordinary FSM never requested its route")
    callbacks.think(owner,.03)
  end
  assert(not owner.cast or not owner.cast:match("^hands_throw/"))
  pending=false
  consume=true  -- The flat and ledge controls alternate a search with each completed route.
  local visited={}
  for i=1,360 do
    at=at+.03
    callbacks.think(owner,.03)
    for _,n in ipairs(machine:active()) do visited[n]=true end
    if owner.cast and owner.cast:match("^hands_throw/") then break end
  end
  local all={};for n in pairs(visited) do all[#all+1]=n end;table.sort(all)
  assert(visited["baron_combat/baron_ranged_unreachable_child"] and owner.cast and owner.cast:match("^hands_throw/"),table.concat(all,"/").." via "..tostring(owner.cast))
  callbacks.remove(owner)
  return
end
if arg[2]=="pursuit" then
  math.randomseed(1)
  local distance=assert(tonumber(arg[3]))
  player.p.x=distance
  owner.target=nil
  local moves,submitted=0,nil
  function owner:hold() self.goal=nil;return true end
  -- The native move status can still describe the preceding route when a new move is submitted.
  function owner:move_done() return submitted==at end
  function owner:move_to_entity(t,r)
    assert(t==player and math.abs(r-236.22047)<.01)
    self.goal=t
    submitted=at
    moves=moves+1
    return true
  end
  owner.ready=false
  for i=1,7 do at=at+.03;callbacks.think(owner,.03) end
  assert(owner.target==player and machine.claiming and not machine.root and not owner.cast and moves==0)
  owner.ready=true
  for i=1,30 do
    at=at+.03
    callbacks.think(owner,.03)
    if moves>0 then assert(machine.mem.__action_target==player and owner.goal==player) end
  end
  assert(owner.claims==8 and not machine.claiming)
  if distance==200 then
    assert(moves==0 and owner.cast and owner.cast:match("^hands_melee/"))
  else
    assert(moves==1 and owner.goal==player)
    local obsolete=conditions.Shared_ActionTargetObsolete
    machine.mem.__pending_target=foreign
    machine.mem.__potential_targets={foreign,player}
    assert(obsolete(ctx)=="TRANSCODE_NO")
    machine.mem.__potential_targets={}
    assert(obsolete(ctx)=="TRANSCODE_NO")
    machine.mem.__potential_targets={foreign}
    assert(obsolete(ctx)=="TRANSCODE_YES")
  end
  callbacks.remove(owner)
  return
end
if arg[2]=="detour" then
  math.randomseed(1)
  player.p.x=583
  owner.v.x,player.v.x=0,0
  local pendingAt,answeredAt
  local shared=false
  function owner:path_points(target,with_length)
    assert(with_length and target==player)
    if answeredAt==at then
      shared=true
    elseif not pendingAt or pendingAt==at then
      pendingAt=at
      return nil,"searching"
    else
      pendingAt,answeredAt=nil,at
    end
    -- Both filters see the detour. Only the first one limits the route to twice the direct distance.
    return {self.p,target:position()},2000
  end
  for i=1,360 do
    at=at+.03
    callbacks.think(owner,.03)
    if owner.goal==player then break end
  end
  assert(shared and owner.goal==player,"the unrestricted pursuit link could not use the completed route")
  callbacks.remove(owner)
  return
end
if arg[2]=="flank" then
  math.randomseed(1)
  player.p.x=assert(tonumber(arg[3]))
  owner.v.x,player.v.x=0,0
  local yaw=assert(tonumber(arg[4]))
  local startYaw=yaw
  local holds,turns,ranged=0,0,0
  function owner:yaw() return yaw end
  function owner:angle_to(t) assert(t==player);return -yaw end
  function owner:move_done() return true end
  function owner:hold() holds=holds+1;self.goal=nil;return true end
  function owner:face_body(t,factor,angle)
    assert(t==player)
    factor,angle=factor or .1,angle or 0
    if math.abs(yaw)>=angle then
      local rad=math.rad(yaw)
      yaw=math.deg(math.atan((1-factor)*math.sin(rad),(1-factor)*math.cos(rad)+factor))
      turns=turns+1
    end
    return true
  end
  local snippets=machine.act.snippets
  local work=snippets.idAISnippet_Shared_ForceFaceEnemy
  snippets.idAISnippet_Shared_ForceFaceEnemy=function(c,p)
    local goal,clip,count=owner.goal,owner.node,holds
    work(c,p)
    assert(owner.goal==goal and owner.node==clip and holds==count,"body facing replaced a move or clip")
    if c.state.name=="b_ranged_idle" then ranged=ranged+1 end
  end
  for i=1,60 do
    at=at+.03
    callbacks.think(owner,.03)
    if owner.cast and owner.cast:match("^hands_melee/") then break end
  end
  assert(ranged>0 and turns>0 and math.abs(yaw)<math.abs(startYaw),"ranged-idle Work never turned the body")
  assert(owner.cast and owner.cast:match("^hands_melee/"),"stationary flank never entered a melee attack")
  callbacks.remove(owner)
  return
end
if arg[2]=="facing" then
  local states=require("combat_fsm").fsms.baron_combat_wander.states
  local commands={}
  function owner:hold() commands[#commands+1]="hold";return true end
  function owner:move_done() return true end
  function owner:angle_to() return 90 end
  function owner:animation_state(dest,via)
    self.node=via or dest
    commands[#commands+1]=self.node
    return true
  end
  local function enter(row)
    machine.update=function() state.classes.actions.states[row.class].enter(ctx,row.params) end
    at=at+.03
    callbacks.think(owner,.03)
  end
  enter(states.baron_wander_taunt)
  assert(commands[#commands]=="hands_combat/roar","a later body command replaced the taunt")
  commands={}
  owner.node="hands_throw/righthand"
  enter(states.baron_wander_faceenemy)
  assert(#commands==0,"turn interrupted an attack clip")
  owner.node="hands_combat/idle"
  enter(states.baron_wander_faceenemy)
  assert(#commands==1 and commands[1]=="hold","the authored turn did not claim the idle body")
  callbacks.remove(owner)
  return
end
if arg[2]=="control" then
  local placement=require("enemy_snapmap")
  local reclaim=placement.reclaim
  placement.reclaim=nil
  local legacy=setmetatable({}, {__index=function() error("unknown entity method") end})
  assert(machine.adapter.reclaim(legacy))
  placement.reclaim=reclaim
  local faceBody=placement.face_body
  placement.face_body=nil
  local looked
  function legacy:face(t) looked=t end
  machine.mem.__action_target=foreign
  machine.act.snippets.idAISnippet_Shared_ForceFaceEnemy({e=legacy,m=machine,A=ctx.A},{})
  assert(looked==foreign)
  machine.mem.__action_target=nil
  placement.face_body=faceBody
  owner.target=player
  owner.social={{emotion="friendly",respect="peer",awareness="confirmed",entity=player}}
  for i=1,30 do at=at+.03;callbacks.think(owner,.03) end
  assert(owner.releases==1 and not owner.claims and machine.released and not machine.root and not owner.goal)
  foreign.p.x=tonumber(arg[3]) or 130
  owner.social={{emotion="friendly",respect="peer",awareness="confirmed",entity=player},
                {emotion="hate",respect="peer",awareness="confirmed",entity=foreign}}
  owner.ready=false
  callbacks.think(owner,.03)
  assert(machine.claiming and not owner.goal and not owner.cast)
  owner.social[2].emotion="friendly"
  callbacks.think(owner,.03)
  assert(machine.released and not machine.claiming and owner.releases==2)
  owner.social[2].emotion="hate"
  owner.ready=true
  for i=1,120 do at=at+.03;callbacks.think(owner,.03) end
  assert(owner.target==foreign and (owner.cast or owner.goal),table.concat(machine:active(),"/"))
  assert(not machine.released)
  owner.aware="lost"
  callbacks.think(owner,.03)
  assert(not machine.released and machine.mem.focus==foreign)
  owner.aware=nil
  local record=require("enemy_snapmap").of(owner)
  local home,focuses=record.home,owner.focuses
  record.order={kind="position",pos=foreign.p}
  owner.following=true
  callbacks.think(owner,.03)
  assert(not machine.root and not machine.mem.focus)
  owner.p={x=800,y=0,z=0}
  callbacks.think(owner,.03)
  assert(not machine.root and owner.focuses==focuses)
  owner.following,owner.ready=false,false
  callbacks.think(owner,.03)
  assert(machine.claiming and not machine.root and not machine.mem.focus)
  owner.ready=true
  callbacks.think(owner,.03)
  assert(record.home==home and not record.order and machine.root)
  assert(machine.mem.focus==foreign and owner.focuses>focuses)
  owner.social[2].emotion="friendly"
  callbacks.think(owner,.03)
  assert(machine.released and not machine.root and not machine.mem.focus)
  local released=owner.releases
  local home=record.home
  owner.following=true
  callbacks.think(owner,.03)
  owner.p={x=1600,y=0,z=0}
  callbacks.think(owner,.03)
  owner.following=false
  callbacks.think(owner,.03)
  assert(machine.released and owner.releases==released and not machine.root and record.home==home)
  local reads=0
  function owner:snapmap_order() reads=reads+1 end
  for i=1,8 do
    owner.p={x=1600+i*40,y=0,z=0}
    callbacks.think(owner,.03)
  end
  -- Poll for position and entity orders even while searching. The C++ path
  -- check already caches an empty read for this frame.
  assert(record.home==home and reads==8)
  owner.p={x=3000,y=0,z=0}
  callbacks.think(owner,.03)
  assert(machine.released and record.home==owner.p and reads==9)
  owner.p={x=4000,y=0,z=0}
  owner.social[2].emotion="hate"
  callbacks.think(owner,.03)
  assert(machine.mem.focus==foreign and record.home.x==4000)
  callbacks.remove(owner)
  return
end
local picked
for _,g in ipairs(require("attack_graph").edit.subGraphs) do
  for _,n in ipairs(g.params.nodes or {}) do
    for _,a in ipairs(n.params.attackList or {}) do
      if g.params.name=="combo_1" and n.params.name=="first_right" and a.attackName=="150_right" then
        picked={attack=a,node=n.params.name,viaNode=a.viaNode,destNode=a.destNode}
      end
    end
  end
end
assert(picked and state.valid(owner,picked.viaNode,picked.attack))
owner.blocked=true
assert(not state.valid(owner,picked.viaNode,picked.attack))
owner.blocked=nil
machine.mem.__current_attack=picked
machine.adapter.attack_started(owner,picked)
assert(machine.mem.comboStamina==15)
local threshold={requiredDamages={{secondsInPast=6,damageTotal=50,totalHits=2}}}
local C=state.classes.conditions
nearby={foreign};foreign.target=player
assert(not C.idAICondition_Shared_TargetFilter_IdealRole(ctx,{filters="I_AM_CLOSEST"}))
foreign.target=nil
assert(C.idAICondition_Shared_TargetFilter_IdealRole(ctx,{filters="I_AM_CLOSEST"}))
nearby={}
callbacks.hit(owner,player,{attacker=foreign,amount=100})
assert(C.Shared_LastAttackHit(ctx)=="TRANSCODE_NO")
callbacks.hit(owner,player,{attacker=owner,amount=24.75})
assert(C.Shared_LastAttackHit(ctx)=="TRANSCODE_YES" and not C.idAICondition_Shared_DamagedTarget(ctx,threshold))
callbacks.hit(owner,foreign,{attacker=owner,amount=90})
callbacks.hit(owner,player,{attacker=owner,amount=25.25})
assert(C.idAICondition_Shared_DamagedTarget(ctx,threshold))
at=6.1
assert(not C.idAICondition_Shared_DamagedTarget(ctx,threshold))
machine.mem.throw_king_random_index=0
cues.darkages(owner,{"fire",arg[1]})
assert(#owner.shots==6 and machine.blackboard.kingProjectile==owner.shots[1])
local parent=owner.shots[1]
at=at+0.03
assert(coroutine.resume(task))
assert(owner.shots[2].steered)
local flight=require("darkages_grid")
do
  local calls=0
  local launched={}
  local shooter={fire=function() return launched end}
  local grid=flight.new({shots={a="shot",b="quiet"},projectile_data={fire_sounds={a="muzzle"}}},function() return at end)
  launched.play_sound=function(entity,cue) assert(entity==launched and cue=="muzzle");calls=calls+1 end
  assert(grid.fire(shooter,"a",{},player)==launched and calls==1)
  assert(grid.fire(shooter,"b",{},player)==launched and calls==1)
  shooter.fire=function() return nil end
  assert(grid.fire(shooter,"a",{},player)==nil and calls==1)
end
local speed_curve=data.projectile_data.curves["ai/baron/fireball_speed"]
local units=require("units").UNITS_PER_METRE
assert(math.abs(parent.speed/units-flight.physical(speed_curve,.03))<1e-6)
local turn_curve=data.projectile_data.curves["ai/baron/king_fireball_turn_speed"]
assert(flight.physical(turn_curve,0)>flight.physical(turn_curve,40))
local original={x=20,y=0,z=0}
for _,dest in ipairs({{x=0,y=1,z=0},{x=-1,y=0,z=0}}) do
  local turned=flight.toward(original,dest,math.rad(11))
  assert(math.abs(turned.x-20*math.cos(math.rad(11)))<1e-7)
  assert(math.abs(turned.x^2+turned.y^2+turned.z^2-400)<1e-7)
end
owner.following=true
cues.darkages(owner,{"fire",arg[1]})
assert(#owner.shots==6)
owner.following=false
owner.sync=true
cues.darkages(owner,{"fire",arg[1]})
assert(#owner.shots==6)
owner.sync=false
owner.reaction="PAIN_HEAVY"
cues.darkages(owner,{"fire",arg[1]})
assert(#owner.shots==6)
parent.live=false;at=at+0.03
assert(coroutine.resume(task) and coroutine.status(task)=="dead" and not owner.shots[2].live)
owner.reaction=nil
callbacks.remove(owner)
callbacks.spawn(owner)
machine=state.machines[owner]
owner.social={{emotion="hate",respect="peer",awareness="confirmed",entity=player}}
local seen={}
function physics.noting() return true end
function physics.note(msg) seen[#seen+1]=msg end
for i=1,120 do
  at=at+0.03
  callbacks.think(owner,0.03)
end
assert(machine.root and machine.root.state)
assert(owner.cast and owner.cast:match("^hands_melee/"),table.concat(seen,"\n"))
callbacks.death(owner)
assert(not state.machines[owner])
cues.darkages(owner,{"fire",arg[1]})
assert(#owner.shots==6)
