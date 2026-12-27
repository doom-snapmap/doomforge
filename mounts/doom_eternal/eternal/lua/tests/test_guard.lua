local here = arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or "."
package.path = here .. "/../../doom2016/lua/?.lua;" .. assert(os.getenv("SNAPMAP_SDK_LUA")) .. "/?.lua;" .. package.path
local guard, summon = require("eternal_guard"), require("eternal_summon")
local now, hits, pains, attached = 0, 0, 0, 0
local api = {
  conditions = {
    Shared_CanUse=function(ctx) return ctx.m.io_keys.mode==2 and ctx.m.io_keys.keep==1 end,
    Shared_ShouldDeflectProjectile=function(_,p) return p.ignoreAnimation and p.characterBounds=="body" end,
  }, actions = {states={}, snippets={}},
  cfg = {
    draw_shots={left_hand={tag="left_hand_muzzle",projectile="test/shell",spread=12}},
    shields = {
      front={tag="front",category="DEFLECT",size={x=1,y=2,z=3},offset={},impact="impact",
             ignore={bypass=true},
             impacts={{projectileDecl="base/bullet",fxEntDef="spark"},
                      {projectileDecl="base/plasma",fxEntDef="arc"}}},
      side={tag="side",category="SHIELD",size={x=1,y=1,z=3},offset={}},
    },
    deflect_sets={base=true}, fsm_event_seconds=0.1,
    counters={test_hit={totalDamageNeeded=100,bucketType="PAIN_FALTER",reentry=1,waits={PAIN_PUSHBACK=2}}},
    mitigation={special="source_only"},
    summon={definition="ai/test/child",tag="origin"},
  },
}
local function entity(id)
  return {
    id=id, spawn_id=function(e) return e.id end, alive=function(e) return not e.dead end,
    set_enemy=function(e,t) e.target=t end, remove=function(e) e.dead=true end,
  }
end
local owner, target, child, effect = entity(1), entity(2)
function owner:tag_frame()
  return {x=60,y=0,z=-50}, {x=1,y=0,z=0}, {x=0,y=1,z=0}, {x=0,y=0,z=1}
end
local A = {
  enemy=function() return target end,
  generation=owner.spawn_id, tag_frame=owner.tag_frame,
  position=function(e) return {x=e==target and 200 or 0,y=0,z=0} end,
  forward=function() return {x=1,y=0,z=0} end,
  tag=function() return {x=30,y=0,z=0} end,
  alive=owner.alive, engine_pain=function() return false end,
  sound=function(e,n) assert(e==owner and n=="impact"); hits=hits+1 end,
  play_effect=function(name,pos) assert(pos.x==30); effect=name end,
  wound_pain=function(e,code,n)
    assert(e==owner and code=="PAIN_FALTER" and n==100)
    pains=pains+1
    return true
  end,
}
local m = {mem={},features={},now=function() return now end,adapter=A,
           timer_set=function(self,key) self.timer=key end}
local ctx = {m=m,e=owner,A=A}
guard.install(api,function() return target end)
do
  local unit = require("units").UNITS_PER_METRE
  local classes = require("eternal_classes")
  local checked = false
  local adapter = {
    position = function() return {x=0,y=0,z=0} end,
    incoming_projectiles = function(actor, box)
      assert(actor == owner and box.x == unit and box.y == 2*unit and box.z == 3*unit)
      checked = true
      return {}
    end,
  }
  local probe = {A=adapter, m=m, e=owner}
  local cfg = {combat_library=guard, behavior={dodging={namedBounds={
    {name="evade",bounds={x=1,y=2,z=3}},
  }}}}
  local function query()
    return classes.build(cfg).conditions.idAICondition_Shared_HasAvoidEntity(probe,{})
  end
  assert(not query() and checked)
  cfg.behavior, checked = nil, false
  assert(not query() and not checked)
end
do
  local adapter = {enemy=A.enemy,forward=A.forward,position=A.position}
  local shot, distance
  function adapter.tag(_, tag)
    return {x=tag=="left_hand_muzzle" and 100 or 50,y=0,z=100}
  end
  function adapter.position(e) return {x=e==target and distance or 0,y=0,z=0} end
  function owner:fire(projectile, origin, victim, spread)
    assert(projectile=="test/shell" and victim==target and spread==12)
    shot=origin.x
  end
  for _, pair in ipairs({{180,100},{75,50},{40,0}}) do
    distance, shot = pair[1], nil
    api.hand_shot({adapter=adapter},owner,"left_hand")
    assert(shot==pair[2])
  end
  owner.fire=nil
end
local N, C = api.actions.snippets, api.conditions
local events = {}
function m:remember(name,data) events[name]={data=data} end
function m:consume(name) events[name]=nil end
function m:event_since(name,seconds)
  assert(seconds==0.1)
  return events[name]~=nil, events[name]
end
local prior = {keep=1,mode=0}
m.io_keys=prior
local set_mode={class="idAISnippet_Shared_SetIOKey",params={keyName="mode",keyValue=2}}
ctx.state={params={onEnterSnippets={set_mode}}}
assert(C.Shared_CanUse(ctx) and m.io_keys==prior and prior.mode==0)
set_mode.params.keyValue=1
assert(not C.Shared_CanUse(ctx) and m.io_keys==prior and prior.mode==0)
local fire={damage="weapon/super_shotgun",attacker=target,inflictor={definition=function() return "bypass" end}}
assert(guard.guard(m,owner,fire,api.cfg)==nil and not events.gunfire)
fire.inflictor=nil
assert(guard.guard(m,owner,fire,api.cfg)==nil and events.fsm_event.data.code=="TRANSCODE_GUNFIRE")
local query={setName="base",hitscan=true}
ctx.probe=true
assert(C.Shared_ShouldDeflectProjectile(ctx,query)=="TRANSCODE_YES" and events.gunfire)
ctx.probe=false
assert(C.Shared_ShouldDeflectProjectile(ctx,query)=="TRANSCODE_YES" and not events.gunfire)
assert(not C.Shared_ShouldDeflectProjectile(ctx,query))
assert(C.Shared_ShouldDeflectProjectile(ctx,{setName="base",characterBounds="body"}))
local front = {shieldName="front"}
N.idAISnippet_Shared_EnableShield(ctx,front)
assert(guard.guard(m,owner,{direction={x=1,y=0}})==nil)
assert(guard.guard(m,owner,{direction={x=-1,y=0,z=-4}})==nil)
assert(guard.guard(m,owner,{direction={x=-1,y=4,z=0}})==nil)
assert(guard.guard(m,owner,{direction={x=-1,y=0},projectile_decl="bypass"})==nil)
assert(guard.guard(m,owner,{direction={x=-1,y=0}})==false)
assert(hits==1 and guard.damaged(m,front) and not guard.damaged(m,{shieldName="side"}))
assert(effect=="spark")
assert(guard.guard(m,owner,{damage_decl="damage/plasma_rifle",attacker=target})==false and effect=="arc")
now=1
assert(not guard.damaged(m,front))
assert(guard.damaged(m,{shieldName="front",secondsInPast={value=2}}))
api.combat_frame(m,owner,"ae_hideShieldAttachment",{""})
assert(C.idAICondition_Shared_ShieldActive(ctx,front))
local hit={damage_decl="test_hit",amount=50,attacker=target}
api.combat_frame(m,owner,"ae_featureCategory",{"DEFLECT","SUPPRESS"})
api.damage(m,owner,hit)
api.damage(m,owner,hit)
assert(pains==0 and guard.guard(m,owner,hit)==nil)
api.combat_frame(m,owner,"ae_featureCategory",{"DEFLECT","SUPPRESS","counter"})
api.damage(m,owner,hit)
assert(pains==0)
api.damage(m,owner,hit)
api.damage(m,owner,hit)
assert(pains==1)
local heavy = {damage_collection="test_hit",amount=100}
for _, previous in ipairs({"PAIN_PUSHBACK", "PAIN_FALTER"}) do
  api.combat_frame(m,owner,"ae_featureCategory",{"DEFLECT","UNSUPPRESS","counter"})
  api.combat_frame(m,owner,"ae_featureCategory",{"DEFLECT","SUPPRESS","counter"})
  m.pain_history={{reaction=previous,t=now-0.5}}
  api.damage(m,owner,heavy)
  assert(pains==1)
end
now=now+1
api.combat_frame(m,owner,"ae_featureCategory",{"DEFLECT","UNSUPPRESS","counter"})
api.combat_frame(m,owner,"ae_featureCategory",{"DEFLECT","SUPPRESS","counter"})
api.damage(m,owner,heavy)
assert(pains==2)
api.combat_frame(m,owner,"ae_featureCategory",{"DEFLECT","UNSUPPRESS","counter"})
assert(guard.guard(m,owner,hit)==false)
api.combat_frame(m,owner,"ae_featureCategory",{"DEFLECT","SUPPRESS","counter"})
api.guard_interrupt(m)
assert(guard.guard(m,owner,hit)==false)
N.idAISnippet_Shared_DisableShield(ctx,front)
assert(guard.guard(m,owner,hit)==nil)
N.idAISnippet_Shared_MitigateDamage(ctx,{damageMitigationName="special"})
local special = {damage_decl="source_only",attacker=target}
assert(guard.guard(m,owner,special)==false and guard.guard(m,owner,hit)==nil)
target.id=3
assert(guard.guard(m,owner,special)==nil)
N.idAISnippet_Shared_MitigateDamage(ctx,{damageMitigationName="special",usePotentialTargets=true})
assert(guard.guard(m,owner,special)==false)
N.idAISnippet_Shared_MitigateDamage(ctx,{damageMitigationName="special",stop=true})
assert(guard.guard(m,owner,special)==nil)

function owner:summon(def,tag,bind,axis)
  assert(def=="ai/test/child" and tag=="origin" and not bind and not axis)
  child=entity(10)
  return child
end
package.loaded.enemy={own=function(o,c,t)
  assert(o==owner and c==child and t==target)
  attached=attached+1
  return true
end}
api.combat_frame(m,owner,"ae_spawnSomething",{})
assert(summon.alive(m) and child.target==target and summon.owner(child)==owner)
assert(m.timer=="spawned_something")
api.combat_frame(m,owner,"ae_spawnSomething",{})
assert(attached==1)
owner.id=7
assert(summon.owner(child)==nil)
child.id=11
assert(not summon.alive(m) and summon.owner(child)==nil)
api.combat_frame(m,owner,"ae_spawnSomething",{})
assert(attached==2)
child.dead=true
assert(not summon.alive(m))
package.loaded.enemy.own=function() return false end
api.combat_frame(m,owner,"ae_spawnSomething",{})
assert(child.dead and not summon.alive(m))
local captured = {}
A.sound = function(e, name) assert(e == owner); captured.sound = name end
api.combat_frame(m,owner,"ae_soundTagTracking",{"call","sound"})
assert(captured.sound == "call")
api.cfg.death_effects = {
  breakConstraintsOnDeath = {{breakDelayMS=250, constraintName="ragdoll_Root_to_ragdoll_Hinge"}},
  hideMeshesOnDeath = {{hideDelayMS=3600, meshName="card"}},
  hideEquipSlotItemsOnDeath = {{hideDelayMS=250, equipSlot="EQUIP_LEFT_HAND", drop=true},
                               {hideDelayMS=250, equipSlot="EQUIP_HOLSTER_HIP_LEFT", drop=true}},
}
local jobs = {}
after = function(delay, fn) jobs[#jobs+1]={delay,fn} end
function owner:break_constraint(name) captured.constraint = name; return name == "hinge" end
function owner:set_surface_visible(name, visible) captured[name] = visible end
function owner:run_event(name, slot) captured[slot or name] = (captured[slot or name] or 0)+1 end
api.combat_stop(m,owner,"removed")
assert(#jobs==0)
api.combat_stop(m,owner,"death")
assert(#jobs==4)
for _,job in ipairs(jobs) do if job[1]==.25 then job[2]() end end
assert(captured.constraint=="hinge" and captured.left_hand==1 and captured.holster_hip_left==1)
assert(captured.dropWeapons==1 and captured.card==nil)
for _,job in ipairs(jobs) do if job[1]==3.6 then job[2]() end end
assert(captured.card==false)
owner.id=owner.id+1
for _,job in ipairs(jobs) do job[2]() end
assert(captured.left_hand==1 and captured.holster_hip_left==1)

-- The emitted script registers exactly one set of arrival/impact effects. The helper's
-- automatic FX_NONE loop stays on its own entity and never needs a second start.
do
  local hits, shown, retired, cleanup = {}, {}, {}, {}
  local def = "ai/test/child"
  local profile = {definition=def,spawn="arrival",shots={
    shotgun="single",double_barrel="double",heavy_cannon="rifle",gauss_rifle="gauss"}}
  local point, normal = {x=1,y=2,z=3}, {x=0,y=0,z=1}
  local actor = {definition=function() return def end}
  on = {after_damage=function(key,fn) hits[key]=fn end}
  net = {is_client=function() return true end}
  summon.effects(profile)
  assert(not next(hits))
  net.is_client=function() return false end
  summon.effects(profile)
  after = function(_,fn) cleanup[#cleanup+1]=fn end
  render = {
    play_effect=function(name,where,direction)
      assert(where==point and (name=="arrival" or direction==normal))
      local h = {name=name,id=#shown+1,spawn_id=function(self) return self.id end,
                 exists=function(self) return self.id~=nil end}
      shown[#shown+1]=h
      return h
    end,
    stop_effect=function(h) retired[#retired+1]=h.name end,
  }
  package.loaded.enemy_brain={new=function()
    return {classes={cfg={sound_hooks={}}},spawn=function() return "ready" end,
            A={play_effect=render.play_effect, position=function() return point end}}
  end}
  package.loaded.enemy.bind=function(_,brain) return brain end
  local bound=summon.bind(def,{})
  assert(bound.spawn(actor)=="ready" and #shown==1 and shown[1].name=="arrival")
  local contact = hits["summon_impact/"..def]
  local hit={point=point,normal=normal,damage="damage/player/coop/loadout/heavy_assault_rifle_mp_base",killed=true}
  contact({definition=function() return "other" end},hit)
  contact(actor,{damage=hit.damage})
  contact(actor,{point=point,damage="combat_shotgun_mp_pop_rockets_splash"})
  assert(#shown==1)
  contact(actor,hit)
  assert(shown[2].name=="rifle")
  hit.damage="super_shotgun_mp_base"
  contact(actor,hit)
  hit.damage="combat_shotgun_mp_base"
  contact(actor,hit)
  hit.damage="gauss_rifle_mp_base"
  contact(actor,hit)
  assert(#shown==5 and shown[3].name=="double" and shown[4].name=="single" and shown[5].name=="gauss")
  shown[1].id=9
  shown[2].id=nil
  for _,fn in ipairs(cleanup) do fn() end
  assert(table.concat(retired,",")=="double,single,gauss")
end

local trace = require("fsm").new({fsms={}, links={}, fsm_order={}}, {}, {}, {now=m.now})
local inst = {def={name="test"}, state={params={priority="essential",updateFrequency="every"}}}
local link = {name="go",params={priority="background",updateFrequency="every"}}
trace:record("enter",inst,nil,"idle",link)
trace:record("link",inst,"idle","shoot",link)
assert(trace.path[1].priority=="essential" and trace.path[2].priority=="background")
assert(trace.path[1].updateFrequency=="every" and trace.path[2].updateFrequency=="every")
print("guard, counter, interrupt, summon and generation checks passed")
