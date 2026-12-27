-- replay.lua <eternal lua dir> <brain lib dir> <demon spec module> <scenarios.lua>: run the shipped brain's whole
-- machine (its converted graph, attack graph, positioning parms, web flags and spec, built as enemy_brain builds them)
-- on the offline harness's simulated adapter, and print each scenario's transitions as an inspector-shaped trace
-- (brain.enter / brain.link records with the script time), for doomforge.eternal.brain_check.trace.
--
--   scenarios = { { id, metres, angle, seconds, positions = bool, visible = bool, seed } }
local LIB, PACK, SPEC, SCEN = assert(arg[1]), assert(arg[2]), assert(arg[3]), assert(arg[4])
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
local spec = require(SPEC).SPEC
local G = require(spec.graph)
local scenarios = dofile(SCEN)

local function js(v)
  local t = type(v)
  if t == "nil" then return "null" end
  if t == "boolean" then return tostring(v) end
  if t == "number" then return string.format("%.4f", v) end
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

local tokens_ok, tokens = pcall(require, spec.tokens or "ai_tokens")
local out = {}
for _, sc in ipairs(scenarios) do
  fsm.reset_tokens()
  if fsm.reset_warnings then fsm.reset_warnings() end
  local sim = Sim.new({ seed = sc.seed or 11 })
  sim.me.name = spec.name
  sim.new_position, sim.superior, sim.reposition = sc.positions, sc.positions, sc.positions
  sim.visible = sc.visible ~= false
  local A = sim:adapter()
  local cls = classes_mod.build(E.class_config(spec, {}))
  local trace, t0 = {}, sim.t
  local m = fsm.new(G, cls.conditions, cls.actions, { adapter = A, now = function() return sim.t end,
    random = A.random, tokens = tokens_ok and tokens or nil, difficulty = 1, warn = function() end,
    on_transition = function(r)
      local kind = r.kind == "link" and "brain.link" or (r.kind == "enter" and "brain.enter" or ("brain." .. tostring(r.kind)))
      trace[#trace + 1] = { kind = kind, fsm = r.fsm, from = r.from, to = r.to, state = r.to, link = r.link,
                            depth = r.depth, st = r.t - t0 }
    end })
  sim:place(sc.metres, sc.angle or 0)
  local dt = 1 / 60
  local ok, err = pcall(function()
    for _ = 1, math.floor((sc.seconds or 60) * 60) do
      sim:tick(dt)
      if cls.tick then cls.tick(m, sim.me, dt) end
      m:update(sim.me)
      if A.fire_tick then A.fire_tick(sim.me) end
    end
  end)
  out[#out + 1] = { id = sc.id, seconds = sc.seconds or 60, events = trace, error = (not ok) and tostring(err) or nil }
end
io.write(js(out))
