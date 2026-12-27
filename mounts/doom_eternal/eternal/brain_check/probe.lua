-- probe.lua <eternal lua dir> <brain lib dir> <demon spec module> <cases.lua>: ask the port's own brain the brain
-- checker's questions (doomforge.eternal.brain_check), and print its answers as JSON.
--
-- The classes are built exactly as the shipped brain builds them (enemy_brain.class_config on the demon's spec, then
-- eternal_classes.build), on the converted modules the mod carries, with the offline harness's simulated adapter
-- (tests/sim_adapter.lua). Nothing here knows Eternal's answer: cases.lua carries only the questions.
--
--   cases.classes   = { { id, class, where = { link = pos } | { owner = "link 5 x" | "state f/s", path = "a.1" },
--                         situation = { metres, angle, visible, memory = { [key] = value, ["<key>_ago"] = seconds } } } }
--   cases.evaluator = { { id, graph = <a converted-graph table>, measure = "dwell" | "count" | "same_update",
--                         state, next, seconds } }
local LIB, PACK, SPEC, CASES = assert(arg[1]), assert(arg[2]), assert(arg[3]), assert(arg[4])
package.path = PACK .. "/?.lua;" .. LIB .. "/?.lua;" .. LIB .. "/tests/?.lua;" .. (os.getenv("SNAPMAP_SDK_LUA") or ".") ..
  "/?.lua;" .. package.path

local fsm = require("fsm")
local classes_mod = require("eternal_classes")
local E = require("enemy_brain")
if not E.class_config then
  -- a mod emitted before the brain's class configuration was its own function: build it with the library's
  E = dofile(LIB .. "/enemy_brain.lua")
end
local Sim = require("sim_adapter")
local demon = require(SPEC)
local spec = demon.SPEC
local G = require(spec.graph)
local cases = dofile(CASES)

local function js(v)
  local t = type(v)
  if t == "nil" then return "null" end
  if t == "boolean" then return tostring(v) end
  if t == "number" then return (v ~= v or v == math.huge or v == -math.huge) and "null" or string.format("%.6g", v) end
  if t == "string" then return '"' .. v:gsub('[%c"\\]', function(c) return string.format("\\u%04x", c:byte()) end) .. '"' end
  local n = 0
  for _ in pairs(v) do n = n + 1 end
  if n == #v then
    local o = {}
    for i, x in ipairs(v) do o[i] = js(x) end
    return "[" .. table.concat(o, ",") .. "]"
  end
  local o = {}
  for k, x in pairs(v) do o[#o + 1] = js(tostring(k)) .. ":" .. js(x) end
  table.sort(o)
  return "{" .. table.concat(o, ",") .. "}"
end

local cfg = E.class_config(spec, {})
local cls = classes_mod.build(cfg)
local tokens_ok, tokens = pcall(require, spec.tokens or "ai_tokens")

local function world()
  fsm.reset_tokens()
  if fsm.reset_warnings then fsm.reset_warnings() end
  local sim = Sim.new({ seed = 3 })
  sim.me.name = spec.name
  local A = sim:adapter()
  return sim, A
end

local function state_of(name)
  for _, f in pairs(G.fsms) do
    if f.states[name] then return f.states[name] end
  end
end

local function params_at(where)
  if where.link then
    local l = G.links[where.link]
    return l.class, l.params or {}, state_of(l.from), state_of(l.to)
  end
  local owner, root, from, to = where.owner, nil, nil, nil
  local pos = owner:match("^link (%d+) ")
  if pos then
    local l = G.links[tonumber(pos)]
    root, from, to = l.params or {}, state_of(l.from), state_of(l.to)
  else
    local fname, sname = owner:match("^state ([^/]+)/(.+)$")
    local s = G.fsms[fname].states[sname]
    root, from, to = s.params or {}, s, s
  end
  local node = root
  for part in where.path:gmatch("[^.]+") do
    node = node[tonumber(part) or part]
    if node == nil then return nil end
  end
  return node.class, node.params or {}, from, to
end

local out = { classes = {}, evaluator = {} }
for _, c in ipairs(cases.classes or {}) do
  local sim, A = world()
  local m = fsm.new(G, cls.conditions, cls.actions, { adapter = A, now = function() return sim.t end,
    random = A.random, tokens = tokens_ok and tokens or nil, difficulty = 1, warn = function() end })
  local s = c.situation
  sim.visible = s.visible ~= false
  sim:place(s.metres, s.angle or 0, 0)
  -- a memory key "<key>_ago" is an event that many seconds ago: the key holds its game time (the strategy chooser's inputs)
  for k, v in pairs(s.memory or {}) do
    local base = type(k) == "string" and k:match("^(.+)_ago$") or nil
    if base then m.mem[base] = sim.t - v else m.mem[k] = v end
  end
  local klass, p, from, to = params_at(c.where)
  local f = klass and cls.conditions[klass]
  local row = { id = c.id, class = klass }
  if not f then
    row.error = "the library has no class " .. tostring(klass)
  else
    local ctx = { m = m, e = sim.me, A = A, inst = {}, state = from, target = to }
    local ok, r = pcall(f, ctx, p)
    if ok then row.answer = tostring(r) else row.error = tostring(r) end
  end
  out.classes[#out.classes + 1] = row
end

for _, c in ipairs(cases.evaluator or {}) do
  local sim, A = world()
  local m = fsm.new(c.graph, cls.conditions, cls.actions, { adapter = A, now = function() return sim.t end,
    random = A.random, warn = function() end })
  local dt = 1 / 60
  local entered, left, count, same = nil, nil, 0, nil
  local steps = math.floor((c.seconds or 3) * 60)
  for _ = 1, steps do
    sim.t = sim.t + dt
    local before = m:in_state(c.state)
    m:update(sim.me)
    local now_in = m:in_state(c.state)
    if c.measure == "dwell" then
      if not entered and now_in then entered = sim.t end
      if entered and not left and m:in_state(c.next) then left = sim.t end
    elseif c.measure == "count" then
      for _, r in ipairs(m.path or {}) do
        if r.kind == "enter" and r.to == c.state and not r.__counted then r.__counted = true; count = count + 1 end
      end
    elseif c.measure == "same_update" then
      -- 1: the passthrough was still the state after an update; 0: the next state came in the same update
      if now_in then same = 1 end
      if same == nil and m:in_state(c.next) then same = 0 end
    end
  end
  local row = { id = c.id }
  if c.measure == "dwell" then row.answer = (entered and left) and (left - entered) or nil
  elseif c.measure == "count" then row.answer = count
  else row.answer = same end
  out.evaluator[#out.evaluator + 1] = row
end

io.write(js(out))
