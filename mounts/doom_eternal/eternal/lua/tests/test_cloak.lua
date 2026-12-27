local cloak = require("eternal_cloak")
local e={}
local phase="mods/s/phase/skin"
local override={}
function e:surfaces()
  return {{index=0,material=phase},{index=1,material="mods/s/eyes"},{index=2,material=phase}}
end
function e:surface_material(i) return override[i] or phase end
function e:set_surface_material(i,name)
  assert(i~=1)
  override[i]=name
end
local brain=cloak.attach({
  adapter={fx_condition=function(_,condition,start) return condition,start end},
  spawn=function(_,a) return a end,death=function(_,a) return a end,
})
assert(brain.spawn(e,13)==13)
override[0]="mods/s/skin"
override[2]="mods/s/foreign"
brain.adapter.fx_condition(e,"FX_CINEMATIC_5",false)
assert(override[0])
local name,start=brain.adapter.fx_condition(e,"FX_CINEMATIC_5",true)
assert(name=="FX_CINEMATIC_5" and start and not override[0])
assert(override[2]=="mods/s/foreign")
assert(brain.death(e,42)==42 and override[0]=="mods/s/skin")
brain.adapter.fx_condition(e,"FX_CINEMATIC_5",true)
assert(override[0]=="mods/s/skin" and override[2]=="mods/s/foreign")
brain.remove(e)
brain.adapter.fx_condition(e,"FX_CINEMATIC_5",true)
assert(override[0]=="mods/s/skin")
brain.spawn(e)
brain.adapter.fx_condition(e,"FX_CINEMATIC_5",true)
assert(not override[0])

-- No actor spawn/death client listeners. The remote can first observe a
-- corpse from a late snapshot, including a briefly unavailable animator.
local tick, all, binds
every = function(seconds, callback)
  assert(seconds == .1 and not tick)
  tick = callback
  return {}
end
entity = {all = function(kind) assert(kind=="ai"); return all end}
local function replica(def)
  local r = {live=true,writes=0,private={}}
  function r:definition() return def end
  function r:data() return self.private end
  function r:alive() return self.live end
  function r:surfaces()
    if not self.ready then return nil end
    return {{index=3,material=self.material or phase},{index=4,material="mods/s/unrelated"}}
  end
  function r:set_surface_material(index,m)
    assert(index==3 and m=="mods/s/skin")
    self.writes=self.writes+1
    if self.unavailable then return false end
    self.material=m
    return true
  end
  return r
end
local remote,late,other=replica("actor"),replica("second"),replica("unrelated")
all={remote,late,other}
brain.client.bind("actor")
local second=cloak.attach({adapter={},client={bind=function(def) binds=def end}})
second.client.bind("second")
assert(binds=="second")
remote.ready=true;late.live=false;other.live=false;other.ready=true
tick()
assert(remote.writes==0 and late.writes==0 and other.writes==0)
remote.live=false;late.ready=true;late.unavailable=true
tick()
assert(remote.writes==1 and late.writes==1 and not late.private.cloak_revealed)
late.unavailable=false
tick();tick()
assert(remote.writes==1 and late.writes==2 and late.private.cloak_revealed)
assert(other.writes==0)
