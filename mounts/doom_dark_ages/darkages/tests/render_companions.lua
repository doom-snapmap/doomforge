package.path = arg[1] .. "/?.lua;" .. package.path
local after_queue, hooks = {}, {}
after = function(_, callback) after_queue[#after_queue + 1] = callback end
warn = error
on = {}
for _, kind in ipairs({"spawn", "remove", "wound"}) do
  hooks[kind] = {}
  on[kind] = function(def, fn) hooks[kind][def] = fn end
end
local function entity(def)
  local e = {def=def, events={}, hidden=true}
  function e:get(field) assert(field == "animationMaster"); return self.owner end
  function e:position() return {x=15,y=24,z=5} end
  function e:set_position(pos) self.pos = pos end
  function e:wounds_open() return {"left_arm"} end
  function e:remove() hooks.remove[self.def](self); self.removed = true end
  function e:run_event(op, a, b)
    if op == "getAngles" then return {x=5,y=81,z=6} end
    if op == "setAngles" then self.angles = a end
    if op == "bind" and not self.refuse_bind then self.bound = a end
    if op == "isHidden" then return self.hidden end
    if op == "show" then assert(self.bound); self.hidden = false end
    if op == "hide" then self.hidden = true end
    if op == "getBindParent" then return self.bound end
    if op == "hideShowMesh" then self.events[#self.events+1] = {a,b} end
  end
  return e
end
local M = require("render_companions")
local masks = {["decls/gorewounds/second/left_arm"]={hide={"skin"},show={"cap"}},
               ["decls/gorewounds/second/eye"]={hide={},show={"eye_cap"}}}
local a, b, owner = entity("part1"), entity("part2"), entity("actor")
local ready, unbound = 0, 0
M.bind("actor", "part1", 1, 2, masks)
M.bind("actor", "part2", 2, 2, {})
M.observe("actor", {on_ready=function(o, parts)
  assert(o == owner and parts[1] == a and parts[2] == b)
  ready = ready + 1
end, on_unbind=function(o) assert(o == owner); unbound = unbound + 1 end})
hooks.spawn.part2(b)
b.owner, a.owner = owner, owner
after_queue[1]()
assert(b.hidden)
owner.hidden = false
hooks.spawn.part1(a)
assert(not a.hidden)
assert(ready == 0)
hooks.spawn.actor(owner)
assert(a.pos.z == 5 and a.angles.roll == 6 and a.bound == owner and ready == 1)
assert(#a.events == 2 and a.events[1][1] and a.events[1][2] == "skin" and a.events[2][2] == "cap")
hooks.wound.actor(owner, "eye")
assert(a.events[3][2] == "eye_cap" and #b.events == 0)
local observed = 0
M.observe("actor", {on_ready=function() observed = observed+1 end})
assert(observed == 1)
b:remove()
assert(unbound == 1)
b = entity("part2")
b.owner = owner
hooks.spawn.part2(b)
assert(ready == 2 and observed == 2)
owner:remove()
assert(a.removed and b.removed and unbound == 2)
local failing = entity("part1")
failing.owner, failing.refuse_bind = entity("actor"), true
warn = function(message) assert(message:find("could not bind", 1, true)) end
hooks.spawn.part1(failing)
assert(failing.hidden and failing.removed)

-- The joiner receives spatial parents and local relative definition names.
package.loaded["render_companions"] = nil
net = { is_client = function() return true end }
local poll_fn
every = function(_, fn) poll_fn = fn end
on = setmetatable({}, { __index = function(_, k)
  return function() error("unexpected server hook on client: " .. tostring(k)) end
end })
local world = {}
_G.entity = {all = function() return world end}
local function client_ent(def)
  local e = {def = def, alive_flag = true}
  function e:definition() if self.alive_flag then return self.def end end
  function e:alive() return self.alive_flag end
  function e:parent() if self.alive_flag then return self.bound end end
  function e:mirror_parent_looks(v) self.mirrored = v end
  return e
end
local MC = require("render_companions")
local cready, cunbound = 0, 0
MC.bind("c_actor", "c_part1", 1, 2, {})
MC.bind("c_actor", "c_part2", 2, 2, {})
local cowner = client_ent("c_actor")
local cp1 = client_ent("c_part1")
local cp2 = client_ent("c_part2")
local foreign = client_ent("mods/foreign1/c_part2")
cp1.bound, foreign.bound = cowner, cowner
MC.observe("c_actor", {
  on_ready = function(o, parts)
    assert(o == cowner and parts[1] == cp1 and parts[2] == cp2)
    cready = cready + 1
  end,
  on_unbind = function(o)
    assert(o == cowner)
    cunbound = cunbound + 1
  end,
})
world = { cp2, cp1, foreign, cowner }
assert(type(poll_fn) == "function")
poll_fn()
assert(cready == 0 and cp1.mirrored == true and not foreign.mirrored)
cp2.bound = cowner
poll_fn()
assert(cready == 1 and cp2.mirrored == true)
cp2.bound = client_ent("unrelated")
poll_fn()
assert(cunbound == 1 and not cp2.mirrored)
cp2.bound = cowner
poll_fn()
assert(cready == 2)
cp2.alive_flag = false
poll_fn()
assert(cunbound == 2)

