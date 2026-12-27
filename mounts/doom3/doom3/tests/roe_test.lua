-- Exercise the production callbacks with deterministic physics and real-time clocks.
package.path = assert(os.getenv("SNAPMAP_SDK_LUA")) .. "/?.lua;" .. package.path
on = {}
local roe = dofile(arg[1])
local clock, scale, env, nearby, blocked, down = 0,.8,nil,{},false,true
local beams,lights,loops,actions,wall,contact = 0,0,0,{}
function now() return clock end
game = {real_time=now,time_scale=function() return scale end,
        set_time_scale=function(v) scale=v; return true end}
render = {set_environment=function(name) env=name; return true end,
          clear_environment=function() env=nil end,draw_beam=function() beams=beams+1 end,
          play_effect=function() lights=lights+1; return {exists=function() return true end} end,
          move_effect=function() end,stop_effect=function() lights=lights-1 end}
local V={}
V.__index=V
local function v(x,y,z) return setmetatable({x=x,y=y,z=z},V) end
function V.__add(a,b) return v(a.x+b.x,a.y+b.y,a.z+b.z) end
function V.__sub(a,b) return v(a.x-b.x,a.y-b.y,a.z-b.z) end
function V.__mul(a,n) return v(a.x*n,a.y*n,a.z*n) end
function V:dot(b) return self.x*b.x+self.y*b.y+self.z*b.z end
function V:length() return math.sqrt(self:dot(self)) end
function V:normalized() return self*(1/self:length()) end
physics={vec3=v,angle_vectors=function() return v(1,0,0),v(0,1,0),v(0,0,1) end,
         trace=function() if blocked then return {fraction=.1} end end,
         trace_box=function(a,b)
             if wall and b.x>wall and a.x<wall then return {fraction=(wall-a.x)/(b.x-a.x)} end
             if contact then return {entity=contact,pos=b,fraction=.9} end
         end, entities_near=function() return nearby end}
local E={}
E.__index=E
local function entity(name,x)
    return setmetatable({name=name,pos=v(x,0,0),vel=v(-350,0,0),solid=true,hp=100},E)
end
function E:definition() return self.name end
function E:exists() return not self.removed end
function E:alive() return self.hp>0 end
function E:physics_body() return self end
function E:mass() return 10 end
function E:class() return self.cls or "idEntity" end
function E:is_pushable() return self.push end
function E:is_projectile() return self.shot end
function E:remove() self.removed=true; return true end
function E:emp_stun(on) self.stunned=on; return true end
function E:wake_physics() self.awake=true end
function E:launch(decl,pos,velocity)
    self.launched = {decl=decl,pos=pos,velocity=velocity}
    return self.launched
end
function E:health() return self.hp end
function E:is_player() return self.name=="player" end
function E:monster_type() return self.monster end
function E:position() return self.pos end
function E:velocity() return self.vel end
function E:bounds() return v(-1,-1,0),v(1,1,0) end
function E:view_angles() return {} end
function E:is_solid() return self.solid end
function E:set_solid(b) self.solid=b; return true end
function E:set_position(b) self.pos=b; return true end
function E:set_velocity(b) self.vel=b; return true end
function E:weapon_muzzle_pos() return self.pos end
function E:damage_hit(hit) self.hp=self.hp-hit.amount; self.credit=hit.attacker end
function E:has_weapon() return true end
function E:weapon_prop(k) return self[k] end
function E:hands_state() return {} end
local cmd={held=function() return down end, clear_button=function() end}
local p,b=entity("player",0),entity("player",0)
local q=entity("imp_fireball",200)
local r={kind="grabber",trace=4,radius=128,range=512,max_speed=2000,limit=3,hold=96,throw=1333,
         beep1=1.5,beep2=2.25,beep3=2.5,beep4=2.75,cooldown=1,open_time=.4,
         round="bullets/test",light="blue",reach=42,shock=120,idle_time=.5,
         damage_impfireball_catch=450,snd_warning="warning"}
local warnings=0
local function sound(_,name,loop)
    if name=="warning" then warnings=warnings+1 end
    if loop then
        loops=loops+1
        return {stop=function() loops=loops-1 end,set_position=function() end}
    end
end
local function action(_,name) actions[name]=(actions[name] or 0)+1; return true end
local s={}
local function grab(t) clock=t; roe.input(p,cmd,r,s,t,sound,action) end
grab(0); grab(.6)
assert(actions.d3_open==1 and actions.d3_idleopen and loops==2 and lights==1 and beams==2)
grab(2.9); assert(warnings==4 and s.warning)
grab(3); assert(not s.open and lights==0 and loops==0 and actions.d3_close)
grab(3.5); assert(not s.open)
local imp=entity("imp",30)
grab(4); contact=imp; down=false; grab(4.1); contact=nil
assert(imp.hp==-20 and imp.credit==p and lights==0)
down=true
q.shot=true; q.pos=v(480,45,0); q.vel=v(-3500,0,0)
nearby={q}
blocked=true; grab(5.2); assert(not s.grip)
blocked=false; q.pos.y=150; grab(5.25); assert(not s.grip)
q.pos.y=45; local prop=entity("prop",140); prop.push=true
nearby={prop,q}; grab(5.3)
assert(s.grip.round and q.removed and lights==2)
grab(5.4); assert(s.grip.point.x>96 and s.grip.point.x<480)
grab(8.1); assert(warnings==8 and s.grip and s.warning)
grab(8.21); assert(not s.grip and lights==0 and loops==0)
assert(p.launched.decl=="bullets/test/damage_impfireball_catch" and p.launched.velocity.x==1333)
local aimed=entity("lost_soul",180); aimed.monster=true
nearby={aimed}; grab(9.3); assert(s.grip.kind=="actor" and aimed.stunned and not aimed.solid)
local other={}
roe.input(b,cmd,r,other,9.3,sound,action)
assert(not other.grip); roe.clear(other)
grab(9.4); down=false; grab(9.5); assert(aimed.vel.x==1333 and aimed.solid and not aimed.stunned)
local victim=entity("victim",230)
roe.collision(aimed,{entity=victim}); roe.collision(aimed,{entity=victim})
assert(victim.hp==-350 and aimed.hp<=0 and aimed.credit==p and victim.credit==p)
down=true
for i,cls in ipairs({"idProp2","idProp_Coop","idExplosive","idDynamicEntity","idGoreEntity"}) do
    local t=10+i*2
    local body=entity("physics",60); body.cls=cls
    nearby={body}; wall=72; grab(t); grab(t+.1)
    assert(s.grip.kind=="prop" and body.pos.x<72 and not body.solid)
    wall=nil; roe.clear(s); assert(body.solid and body.awake and not s.grip and loops==0)
end
aimed=entity("heavy",200); aimed.monster=true
nearby={aimed}; grab(23); assert(not s.grip)
cmd.inhibited=true; grab(23.1); assert(not s.open and lights==0 and loops==0)
-- Sweep a thrown explosive into a victim between two physics callbacks.
cmd.inhibited=false
local barrel=entity("barrel",90); barrel.cls="idExplosive"
nearby={barrel}; grab(25); assert(s.grip and s.grip.explosive)
down=false; grab(25.1); assert(barrel.solid and barrel.vel.x==1333)
local bystander=entity("bystander",150)
barrel.pos=v(175,0,0); contact=bystander; roe.tick(25.2); contact=nil
roe.collision(barrel,{entity=bystander})
assert(barrel.hp<=0 and barrel.credit==p and bystander.hp==-350 and bystander.credit==p)
-- Death releases a physical corpse even without another input callback.
local corpse=entity("debris",90); corpse.cls="idGoreEntity"; corpse.hp=0
nearby={corpse}; down=true; grab(27); assert(s.grip and not corpse.solid)
p.hp=0; clock=27.1; roe.tick(clock); p.hp=100
assert(corpse.solid and not s.grip and loops==0 and lights==0)

-- A remote client draws its own view and sounds from the host's state only.
local remote = {}
local before = beams
roe.present(p,r,remote,24,{searching=true},sound,action)
roe.present(p,r,remote,25,{holding=true,beeps=2},sound,action)
roe.present(p,r,remote,25.1,{holding=true,beeps=2},sound,action)
assert(loops==2 and lights==0 and beams==before+3 and warnings==10 and not remote.grip)
roe.present(p,r,remote,25.2,{fired=true},sound,action)
assert(loops==0 and not remote.open)

-- Force the axes of the inner eight and outer twelve independently.
local gun={center=8,count=20,center_x=5,center_y=10,outer_x=22,outer_y=15}
local pellet=entity("pellet",0)
local scatter,random={},math.random
for i=1,20 do
    local draws={1,1,i%2==1 and 0 or .25}
    math.random=function() return table.remove(draws,1) end
    roe.pellet(p,pellet,gun,scatter)
    local v=pellet.vel
    local x,y=i<=8 and 5 or 22,i<=8 and 10 or 15
    assert(math.abs(v:length()-350)<1e-6 and #draws==0)
    assert(math.abs(v.y/v.x-(i%2==1 and math.sin(math.rad(x)) or 0))<1e-6)
    assert(math.abs(v.z/v.x-(i%2==0 and math.sin(math.rad(y)) or 0))<1e-6)
end
math.random=random
assert(scatter.pellet==0)
cmd.inhibited=false; clock=8
local a={kind="artifact",starting_charges=3,power_tier=3,scale=.25,souls=3,duration=15,environment="hell"}
s={}; p.starting_charges=0; p.power_tier=1
assert(not roe.activate(p,s,a,sound))
roe.harvest(p,imp,a,s,sound,action); roe.harvest(p,imp,a,s,sound,action)
assert(s.charges==1 and roe.activate(p,s,a,sound)==nil and s.charges==0)
assert(scale==.25 and env=="hell" and roe.damage(p,{attacker=p})==nil)
local second={}
clock=10
assert(roe.activate(b,second,a,sound)==nil and second.charges==2)
assert(not roe.activate(b,second,a,sound) and second.charges==2)
assert(roe.damage(b,{attacker=p})==false and roe.damage(p,{attacker=b})==2)
assert(roe.damage(p,{attacker=b},{kind="melee"})==30)
roe.clear(second)
clock=23; roe.tick(10); assert(scale==.25 and env)
clock=25; roe.tick(11); assert(scale==.8 and not env and roe.damage(b,{attacker=p})==nil)
b.power_tier=2
assert(roe.activate(b,{},a,sound)==nil)
assert(roe.damage(p,{attacker=b})==2 and roe.damage(b,{attacker=p})==nil)
roe.dead(b); assert(scale==.8 and not env)
assert(roe.activate(b,{},a,sound)==nil)
roe.reset(); assert(scale==.8 and not env)
