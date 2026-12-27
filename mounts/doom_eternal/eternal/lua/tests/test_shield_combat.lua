local here = arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or "."
package.path = here .. "/../../doom2016/lua/?.lua;" .. (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path
local combat, guard = require("eternal_shield_combat"), require("eternal_guard")
local U = require("units").UNITS_PER_METRE
local clock = 0
now = function() return clock end
local actor, target = {alive=true}, {}
local F,L,Z = {x=1,y=0,z=0},{x=0,y=1,z=0},{x=0,y=0,z=1}
local origin = {x=0,y=0,z=0}
local front = {x=-1,y=0,z=0}
function actor:yaw() return 0 end
local active, broken, blasts, pain, overload_fx = nil,0,0,0,0
entity = {}
function entity.spawn(name)
  local prop = {}
  function prop:spawn_id() return 1 end
  function prop:remove() assert(active == name); active = nil end
  function prop:bind_to_tag(e,tag,orient)
    assert(e==actor and tag=="shield" and orient and not active)
    active = name
    return true
  end
  return prop
end
weapon = {}
function weapon.radius_damage(p,decl,source)
  assert(decl=="overload" and p==origin and source==target)
  blasts=blasts+1
  actor.alive=actor.survives
end
package.loaded.test_shield = {edit={
  clipModelInfo={size={x=.2,y=1,z=2},offset={z=-1}}, startingHealth=1200,
  damageScales={{damageCollection="weapon_plasmagun",damageScale=3,explode=true}},
  passthroughPains={{damageDeclCollection="player_power_direct",memoryKeyName="break_shield"}},
  disableFromEMP=true,
}}
package.loaded.test_graph = {edit={}}
package.loaded.test_armor = {edit={
  hitGroups = {"head"},
  damageScales = {{declCollection="weapon_plasmagun"},{declCollection="weapon_chaingun"},
                  {declCollection="weapon_heavycannon",scale=.25},{declCollection="player_power_direct"}},
  damageDeclsOnlyScaleIfOnlyArmorHit={"weapon_chaingun"},
  damageDeclsOnlyScaleIfArmorClosestToDamageOrigin={"special"},
  splashDamageDecls={"player/plasma_burst"},
}}
function actor:joints() return {{index=3,name="headpart"},{index=4,name="neck"}} end
package.loaded.power = {edit={damageDecls={"damage/player/melee_d5_blood_punch"}}}
package.loaded.position = {edit={childCollections={"weapon_chaingun"}}}
local spec = {shield_collections={player_power_direct="power",use_player="position"}, damagestates="test_graph", behavior="test_graph", shield_attachments={plate=true},
              shield_models={plate="test_shield"}}
local function setup(riot)
  local cfg = {role_scale=1, overload_fx='FX_CINEMATIC_10'}
  local component = {shieldDefinitions={{
      shieldDecl="plate", takesDamage=not riot, shieldExplodeDamage="overload",
      shieldColorTable={{value=.2},{value=.5},{}},
  }}}
  if riot then
    component.damageBlockOverrides={{blockHalfAngleDegrees=45,blockType="MELEE"},
       {damageDecls="use_player",blockHalfAngleDegrees=90,useAttackerPosition=true},{blockHalfAngleDegrees=90}}
  end
  spec.armor = riot and "test_armor" or nil
  spec.armor_joints = {head = "headpart"}
  combat.configure(cfg,spec,component)
  local api = {cfg=cfg,conditions={},actions={snippets={},states={idShared_Animation={}}}}
  combat.install(api,function() return target end)
  local A = {
    generation=function() return 1 end, alive=function() return actor.alive end,
    engine_pain=function() return false end,
    tag=function() return origin end, tag_frame=function() return {x=20,y=0,z=0},F,L,Z end,
    forward=function() return F end, position=function(e) return e==target and front or origin end,
    enemy=function() return target end, distance=function() return 12*U end,
    wound_pain=function(_,reaction) assert(reaction=="PAIN_INTERRUPT"); pain=pain+1 end,
    fx_condition=function(_,event)
      if event=="FX_SHIELD_BREAK" then broken=broken+1
      elseif event=="FX_CINEMATIC_10" then overload_fx=overload_fx+1
      else assert(event=="FX_SHIELD_ACTIVATE") end
    end,
  }
  local m={mem={},features={},now=now,adapter=A}
  local ctx={m=m,A=A,e=actor}
  local function frame(name,arg)
    assert(api.combat_frame(m,actor,name,{arg,""}))
  end
  local function hit(amount,damage,dir)
    return guard.guard(m,actor,{direction=dir or front,attacker=target,damage=damage,
      scale=.5,parms={get=function(_,key) assert(key=="maxDamage"); return amount*2 end}},cfg)
  end
  return api,ctx,frame,hit,guard.state(m)
end

local api,ctx,frame,hit,s=setup(false)
local C=api.conditions
assert(hit(2000)==nil)
frame("ae_showShieldAttachment","0")
assert(active=="plate" and s.hp==1200)
assert(hit(3000,nil,F)==nil and s.hp==1200)
assert(guard.guard(ctx.m,actor,{point={x=0,y=80,z=0},direction=front,amount=1200},api.cfg)==nil)
assert(s.hp==1200)
for _,reaction in ipairs({"PAIN_TWITCH","PAIN_TWITCH_HEAVY","PAIN_NONE"}) do
  api.guard_interrupt(ctx.m,reaction)
  assert(active=="plate")
end
assert(hit(600)==false and s.hp==600 and active=="plate_tier_1")
assert(C.OC_ShouldShieldCharge(ctx,{})=="TRANSCODE_PERFORM_ACTION")
assert(C.OC_ShouldHunkerDown(ctx,{})=="TRANSCODE_ACTION_FINISHED")
frame("ae_showShieldAttachment","0")
assert(s.hp==600)
assert(hit(400)==false and s.hp==200 and active=="plate_tier_0")
assert(C.OC_ShouldHunkerDown(ctx,{})=="TRANSCODE_PERFORM_ACTION")
frame("ae_rechargeShield","0.1")
assert(s.hp==320 and active=="plate_tier_1" and broken==0 and pain==0)
frame("ae_showShieldAttachment","1")
assert(s.hp==1200 and active=="plate")
assert(hit(399,"player/plasma_rifle")==false and s.hp==3)
assert(hit(1,"player/plasma_rifle")==false and not active and broken==1 and blasts==1 and pain==0)
assert(overload_fx==1 and hit(1)==nil)
actor.alive=true
frame("ae_showShieldAttachment","0")
assert(s.hp==5 and active=="plate_tier_0")
frame("ae_showShieldAttachment","1")
assert(hit(1200)==false and broken==2 and blasts==1 and pain==1)
frame("ae_showShieldAttachment","1")
assert(hit(1,"player/emp")==false and broken==3 and blasts==1 and pain==2)
assert(overload_fx==1)
api,ctx,frame,hit,s=setup(true)
frame("ae_showShieldAttachment","1")
assert(active=="plate" and not s.hp)
assert(hit(9999,"player/plasma_rifle")==false and active and not s.hp)
assert(hit(9999,"player/rocket",F)==nil)
assert(hit(9999,"melee",{x=-.5,y=.866,z=0})==nil)
assert(hit(9999,"melee")==false and active and broken==3 and blasts==1)
assert(hit(100,"player/bfg_direct")==false and active and broken==3 and not ctx.m.mem.break_shield)
assert(hit(100,"damage/firearm/chaingun")==nil and active)
assert(hit(100,"damage/player/melee_d5_blood_punch")==false and ctx.m.mem.break_shield and broken==4 and pain==3)
frame("ae_showShieldAttachment","1")
api.guard_interrupt(ctx.m)
assert(hit(100)==nil and not active)
-- A direct projectile can reach the helmet from behind the shield or after
-- a forced break. The source filters a head hit independently of the shield.
local function located(damage,body,class)
  return guard.guard(ctx.m,actor,{attacker=target,damage=damage,location=body,direction=F,
                                 damage_collection=class},api.cfg)
end
assert(located("player/plasma_rifle",-4)==false)
assert(located("player/plasma_rifle",-5)==nil)
assert(located("player/plasma_rifle",0)==nil)
assert(located("player/plasma_rifle",nil)==nil)
assert(located("player/plasma_burst",-4)==nil)
assert(located("player/chaingun",-4)==nil)
assert(located("damage/ai/soldier/chaingun",-4)==nil)
assert(located("damage/player/melee_d5_blood_punch",-4)==false)
assert(located("damage/zion/firearm/sp/heavy_rifle",-4)==.25)
frame("ae_showShieldAttachment","1")
assert(located("player/plasma_rifle",-4)==false and active)
assert(located("player/plasma_rifle",-5)==nil and active)
api.guard_interrupt(ctx.m)
actor.survives=true
api,ctx,frame,hit,s=setup(false)
frame("ae_showShieldAttachment","1")
assert(hit(400,"player/plasma_rifle")==false and not active and blasts==2 and pain==4)

-- A charged mode can be queued during equip. It is not issued while
-- the muzzle or readiness test is unknown, and never survives hold fire.
local A = require("adapter_product").new({strict_muzzle=true, strict_automatic = true,web_prefix="test/"})
local e={state={}}
function e:data() return self.state end
function e:trigger_pulled() return self.held==true end
function e:muzzle_on_target(test) assert(test=="firing"); return self.aimed end
function e:weapon_ready() return self.ready end
function e:fire_mode(mode) self.mode=mode end
function e:release_trigger() self.held=false end
function e:focus() end
function e:pain() end
function e:enemy() return target end
local manual = "AIFIREMODE_HOLDFIRE"
for _, mode in ipairs({"AIFIREMODE_SPRAYWHENREADY","AIFIREMODE_FIREWHENREADY"}) do
  e.ready,e.aimed=true,nil
  A.fire_mode(e,mode)
  assert(e.mode==manual and A.waiting_first_burst(e))
  e.aimed,e.ready=true,false
  A.fire_tick(e)
  assert(e.mode==manual)
  e.ready=true
  A.fire_tick(e)
  assert(e.mode==mode)
  e.held,e.ready=true,false
  A.fire_tick(e)
  assert(e.mode==mode and not A.waiting_first_burst(e))
  e.aimed=false
  A.fire_tick(e)
  assert(e.mode==manual and not e.held)
  A.fire_mode(e,"AIFIREMODE_HOLDFIRE")
  e.ready,e.aimed=true,true
  A.fire_tick(e)
  assert(e.mode==manual)
end


-- A directly triggered clip also drops to hold when aim slips, even
-- before an eventual release command at the end of the animation.
function e:pull_trigger(check) assert(check==false); self.held=true end
e.ready,e.aimed=true,true
A.trigger(e,true)
assert(e.held and e.mode=="AIFIREMODE_WEAPON")
e.aimed=nil
A.fire_tick(e)
assert(not e.held and e.mode==manual)
