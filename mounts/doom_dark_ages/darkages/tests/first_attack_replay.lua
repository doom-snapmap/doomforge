-- Replay the generated entry through the product SDK with recorded engine method contracts.
local root = arg[1]
package.path = root .. "/scripts/lib/?.lua;" .. os.getenv("SNAPMAP_SDK_LUA") .. "/?.lua;" .. package.path
local at, def, callbacks, cues = 0, "mods/proof000/actor", {}, {}
function now() return at end
on = {enemy = function(name) assert(name == def); return on end}
local here = arg[0]:match("^(.*[/\\])") or ""
physics = {vec3=dofile(here .. "../../sim/mock_values.lua").vec}
setmetatable(on, {__index=dofile(here .. "../../sim/mock_hooks.lua")({defs={}})})
entity = {all=function() return {} end}
for _, name in ipairs({"spawn","think","pain","death","remove","damage","projectile"}) do
  on[name] = function(name_def, f) assert(name_def == def); callbacks[name] = f end
end
function on.frame_event(name, cue, fn) assert(name == def); cues[cue] = fn end
local states = setmetatable({}, {__index=function(_, e) return require("enemy").state(e) end})
dofile(root .. "/scripts/darkages_attack.lua")
local data = require("attack_data")

local function body(x)
  local e = {p = {x=x,y=0,z=0}, alive_now=true, visible=true, casts=0, contacts=0, targets={}}
  function e:position() return self.p end
  function e:yaw() return self.heading or 0 end
  function e:velocity() return {x=3,y=4,z=0} end
  function e:distance(t) return math.sqrt((t.p.x-self.p.x)^2+(t.p.y-self.p.y)^2+(t.p.z-self.p.z)^2) end
  function e:alive() return self.alive_now end
  function e:off_limits() return false end
  function e:is_player() return true end
  function e:can_see() return self.visible end
  function e:relations() return self.targets end
  function e:team() return "TEAM_NONE" end
  function e:disposition(other)
    for _,r in ipairs(self:relations()) do
      if r.entity == other then
        if r.emotion == "friendly" then return "friendly",false end
        return "hostile",true
      end
    end
  end
  function e:enemy() return self.selected end
  function e:set_enemy(t) self.selected=t end
  function e:clear_walk_line(t) assert(t==self.selected);return not self.detour end
  function e:snapmap_order() return true,self.order end
  function e:native_follow_path() return self.following end
  function e:pain() return self.reaction end
  function e:current_animation() return self.node end
  function e:animation_event(id) return id=="DEST_REACHED" and self.node==data.dest end
  function e:force_animation_via(dest,via,blend)
    assert(dest==data.dest and via==data.via and blend==data.blend)
    self.casts=self.casts+1
    self.node=via
  end
  function e:stop() self.moving=nil end
  function e:move_done() return not self.moving end
  function e:move_to(p) self.moving=p end
  function e:move_to_entity(t) self.moving=t end
  function e:pursue(t) return self:move_to_entity(t) end
  function e:face(t) self.facing=t end
  function e:aim_at(target) assert(target == nil or type(target.alive) == "function"); self.aim=target end
  function e:damage() self.contacts=self.contacts+1 end
  return e
end
local e, t = body(0), body(400)
local function hostile(x) return {entity=x, respect="peer", emotion="hate", awareness="confirmed"} end
local ally = body(1)
e.targets = {{entity=ally, respect="peer", emotion="friendly", awareness="confirmed"},hostile(t)}
callbacks.spawn(e)
local function tick()
  at=at+0.05
  callbacks.think(e,0.05)
end
tick()
assert(e.selected==t and e.casts==0 and e.moving==t)
t.p.x=100
e.heading=120; tick(); assert(e.casts==0)
e.heading=0; t.p.z=220; tick(); assert(e.casts==0)
t.p.z=0; e.visible=false; tick(); assert(e.casts==0)
e.visible=true; e.detour=true; tick(); assert(e.casts==0)
e.detour=false; e.following=true; tick(); assert(e.casts==0)
e.following=false; tick(); assert(e.casts==1 and e.aim==t and e.facing.x>t.p.x)
tick(); assert(states[e].active.entered)
cues.darkages(e,{"attack_check"}); cues.darkages(e,{"release_wait"})
assert(states[e].active.attack_check and states[e].active.release_wait and t.contacts==0)
e.node="hands_melee/to_idle"; tick(); assert(states[e].active)
e.node=data.dest; tick()
assert(not states[e].active and states[e].timers.attack==at+1)
tick(); assert(e.casts==2)
callbacks.pain(e,"PAIN_TWITCH"); assert(states[e].active)
callbacks.pain(e,"PAIN_FALTER"); assert(not states[e].active)
e.reaction="PAIN_FALTER"; cues.darkages(e,{"release_wait"}); tick(); assert(e.casts==2)
e.reaction=nil; e.targets={}; tick(); assert(e.casts==2)
e.targets={hostile(t)}; tick(); assert(e.casts==3)
local finished = states[e].timers.attack
e.following=true; tick(); tick()
assert(not states[e].active and states[e].timers.attack==finished and e.casts==3)
cues.darkages(e,{"release_wait"}); assert(not states[e].active)
e.following=false; tick(); assert(states[e].active and e.casts==4)
e.following=true; cues.darkages(e,{"attack_check"}); assert(not states[e].active.attack_check)
tick(); assert(not states[e].active)
callbacks.death(e); e.alive_now=false
tick(); cues.darkages(e,{"attack_check"}); assert(not states[e] and e.casts==4)
callbacks.remove(e)
