local here = arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or "."
package.path = here .. "/../../doom2016/lua/?.lua;" .. (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path
local U = require("units").UNITS_PER_METRE
local library = require("eternal_charge")
local timing = {}
package.loaded.charge_timing = {edit={damageBehaviors={staggerLength=3500,staggerLength_Vulnerable=7100}}}
library.configure(timing,{adapter={web_prefix="web/"},classes={charge="charge_timing"}})
assert(timing.stun_seconds==3.5)
package.loaded.charge_timing=nil
local function pos(x,y) return {x=x*U,y=(y or 0)*U,z=0} end
local e,t = {pos=pos(0)}, {pos=pos(8)}
local near,wall,unreachable
local elapsed = 0
local done,at_dest,last_move,last_clip,sent
local A = {
  enemy=function() return t end,
  generation=function(o) return o end,
  alive=function(o) return not o.dead end,
  position=function(o) return o.pos end,
  forward=function() return pos(1/U) end,
  path_to=function() if not unreachable then return 12 end end,
  entities_near=function() return {e,t,near} end,
  is_player=function(o) return o==t end,
  monster_type=function(o) return o.kind end,
  move_to=function(_,goal,flags)
    assert(flags.run)
    last_move=goal;done=false;sent=sent+1
  end,
  aim_point=function() end,
  move_done=function() return done end,
  stop=function() done=true end,
  force_animation=function(_,dest,via)
    last_clip={dest=dest,via=via}
    at_dest=false
  end,
  animation_finished=function() return at_dest end,
  animation_reached=function() return at_dest end,
  trace_demon=function(from,to,opts)
    assert(opts.include_players and opts.ignore==e and opts.size>0 and to.x>from.x)
    return wall
  end,
}
local m={mem={},now=function() return elapsed end,time_in_state=function()return elapsed end}
local ctx={A=A,e=e,m=m}
local api={cfg={charge_web="web/",attack_dest="web/idle",stun_seconds=3.5,behavior={isSpectre=true}},
           actions={states={}},conditions={}}
library.install(api,function() return t end)
local canCharge=api.conditions.PinkyCombat_CanCharge
local charge=api.actions.states.idPinkyCombat_Charge
local p={arrivalTolerance=9,retargetTolerance=0.1,minDistanceForWallHitStun=5}
local function start()
  elapsed=0;e.pos=pos(0);t.pos=pos(8);last_clip=nil;wall=nil;sent=0
  charge.enter(ctx,p)
end
assert(api.conditions.idAICondition_Shared_IsSpectre())
api.cfg.behavior.isSpectre=false
assert(not api.conditions.idAICondition_Shared_IsSpectre())
assert(canCharge(ctx))
near={pos=pos(-1),kind="AI_MONSTER_BARON"}
assert(canCharge(ctx))
near.pos=pos(4,1)
assert(not canCharge(ctx))
near.kind="AI_MONSTER_IMP"
assert(canCharge(ctx))
near=nil
unreachable=true
assert(not canCharge(ctx))
unreachable=false
t.pos=pos(6)
assert(not canCharge(ctx))

start()
assert(m.mem.charge.committed and math.abs(last_move.x/U-10.4384)<0.0001)
t.pos=pos(8,0.08)
charge.update(ctx,p)
assert(sent==1)
t.pos=pos(5,2)
charge.update(ctx,p)
assert(sent==2 and math.abs(math.deg(math.atan(last_move.y,last_move.x))-(math.sqrt(29)-3)*2)<0.001)
e.pos=pos(6)
t.pos=pos(7,1)
charge.update(ctx,p)
assert(last_move.y==0)
t.pos=pos(4,1)
local n=sent
charge.update(ctx,p)
assert(sent==n)
wall={normal=pos(-1/U)}
charge.update(ctx,p)
assert(last_clip.via=="web/stagger/hands_moving_front_pushback_into" and last_clip.dest=="web/stagger/loop_stagger")
at_dest=true;elapsed=3.49
charge.update(ctx,p)
assert(not charge.finished(ctx))
elapsed=3.5
charge.update(ctx,p)
assert(last_clip.via=="web/stagger/out_stagger" and not charge.finished(ctx))
at_dest=true;charge.update(ctx,p)
assert(charge.finished(ctx))
charge.exit(ctx,p)
assert(not m.mem.charge and not m.mem.__motion)
start()
wall={normal=pos(-1/U)}
e.pos=pos(4.99)
charge.update(ctx,p)
assert(last_clip.via=="web/hands_melee/charge_obstacle")
start()
e.pos=pos(6)
wall={normal={x=0,y=0,z=1}}
charge.update(ctx,p)
assert(not last_clip)
wall={entity=t}
charge.update(ctx,p)
assert(last_clip.via=="web/hands_melee/charge_bite")
start()
done=true;charge.update(ctx,p)
assert(last_clip.via=="web/hands_melee/charge_miss")
assert(not charge.finished(ctx))
at_dest=true;charge.update(ctx,p)
assert(charge.finished(ctx))

-- The SDK resolves a player spawn id to the same entity handle as the
-- current target. A world contact has a normal but no entity field.
local adapter = require("adapter_product").new({web_prefix="web/"})
local original = physics
local player_hit
physics = {
  MASK_DEMON=0x00123095, CONTENTS_PLAYER=0x00008000,
  trace=function(from,to,opts)
    assert(opts.ignore==e and opts.radius>0 and to.x>from.x)
    if opts.mask==0x00123095 then return nil end
    assert(opts.mask==0x0012B095)
    if player_hit then return {entity=player_hit,normal=pos(-1/U),position=to} end
    return {normal=pos(-1/U),position=to}
  end,
}
assert(not adapter.trace_demon(pos(0),pos(1),{size=1,ignore=e}))
A.trace_demon = adapter.trace_demon
start()
player_hit={}
charge.update(ctx,p)
assert(not last_clip)
player_hit=t
charge.update(ctx,p)
assert(last_clip.via=="web/hands_melee/charge_bite")
start()
player_hit=nil
e.pos=pos(6)
charge.update(ctx,p)
assert(last_clip.via=="web/stagger/hands_moving_front_pushback_into")
physics=original
