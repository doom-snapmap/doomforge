-- Run in doomforge/eternal/lua. The embedded records exercise the same public
-- after-damage and lifecycle hooks as a loaded package, without game assets.
package.path = "../../demons/eternal-cursed-prowler/lua/?.lua;./?.lua;" ..
               assert(os.getenv("SNAPMAP_SDK_LUA")) .. "/?.lua;" .. package.path
local data = "ai/demon/prowler_cursed"
package.loaded.prowler_cursed_curse = {edit={curseArmorInfo={
  retreatMemoryKey="retreat",armorBuffModifiers={params={
    damageTakenScale=0,buffOverrides={
      {damageDecls="player_power_direct",damageTakenScale=4},
      {damageDecls="equip_flamebelch",damageTakenScale=1},
    }
  }}
}}}
package.loaded.prowler_cursed_dot = {edit={minDamage={defaultValue=10},maxDamage={defaultValue=10},
  damageParms={damageOverTime={intervalMS=2500,minHealthRequired={{minHealthRequiredForDamage=25}}}}}}
package.loaded.prowler_cursed_status = {edit={
  dotData={damage="tick"},startUsingSound="apply",stopUsingSound="lift"}}
local callbacks = {}
on = {}
for _,name in ipairs({"before_damage","after_damage","kill","tick","player_spawn","hud_paint"}) do
  on[name]=function(key,fn) callbacks[name]=fn end
end
net={is_client=function() return false end}
local function actor(id,slot)
  local a={id=id,hp=100,values={}}
  function a:alive() return self.hp>0 end
  function a:health() return self.hp end
  function a:spawn_id() return self.id end
  function a:net_var(k) return self.values[k] end
  function a:set_net_var(k,v) self.values[k]=v end
  function a:is_player() return slot~=nil end
  function a:slot() return slot end
  function a:damage(k,from,point) assert(k=="tick" and from and point); self.hp=self.hp-10 end
  function a:position() return {x=1,y=2,z=0} end
  function a:play_sound(event) self.event=event end
  return a
end
local a,b,p,q=actor(1),actor(2),actor(3,0),actor(4,1)
local api={conditions={}}
local brains={[a]={id=1,m={mem={}}},[b]={id=2,m={mem={}}}}
local status=require("prowler_curse")
local spec=require("prowler_curse_status")[data]
status.install(api)
api.bind_guard(data,brains)
local function hit(victim,caster,decl,n)
  callbacks.after_damage(victim,{damage=decl,dealt=n,amount=1,attacker=caster})
end
local key=spec.net_key
for _,who in ipairs({a,b}) do
  hit(p,who,spec.damage[1],0)
  hit(p,who,"other",10)
  hit(a,who,spec.damage[1],5)
end
assert(not p:net_var(key) and not a:net_var(key))
hit(p,a,"mods/standalone/"..spec.damage[1],1)
hit(p,b,spec.damage[4],1)
hit(q,a,spec.damage[2],1)
assert(p:net_var(key) and not q:net_var(key))
assert(brains[a].m.mem.retreat==1 and api.conditions.idAICondition_Prowler_HasActiveCurse({m=brains[a].m}))
local names=require("combat").archetypes
assert(callbacks.before_damage(a,{damage=names.melee})==4)
assert(callbacks.before_damage(a,{damage=names.heavy_melee})==4)
assert(callbacks.before_damage(a,{damage=names.fire})==1)
assert(callbacks.before_damage(a,{damage=names.shotgun})==0)
assert(callbacks.before_damage(p,{damage=names.shotgun})==nil)
local n=0
player={local_player=function() return p end}
entity={all=function() return {a,b} end}
ui={world_to_screen=function() return 100,200,true end}
local h={width=800,height=600,rect=function() end,text=function() n=n+1 end}
status.display()
callbacks.hud_paint(h)
assert(n==3 and p.event=="apply")
callbacks.kill(a)
assert(p:net_var(key) and callbacks.before_damage(a,{damage=names.shotgun})==nil)
callbacks.tick(2.5)
assert(p.hp==90)
p.hp=25
callbacks.tick(2.5)
assert(p.hp==25)
b.id=77
callbacks.tick(.1)
callbacks.hud_paint(h)
assert(not p:net_var(key) and p.event=="lift" and n==3)
hit(p,b,spec.damage[1],1)
assert(not p:net_var(key))
hit(q,a,spec.damage[3],1)
assert(q:net_var(key))
callbacks.player_spawn(q)
assert(not q:net_var(key))
print("owner, slot, stale handles, damage and local presentation passed")
