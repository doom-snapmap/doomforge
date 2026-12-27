-- test_pain_gates.lua: the brain reads its falter / pushback lockouts from the demon's damage-state graph
-- (enemy_brain B.pain_gates). Run from doomforge/eternal/lua:
--   lua54 tests/test_pain_gates.lua [<demon>_damagestates.lua ...]
-- Each module given (a converted aidamagestategraph) has its gates printed as "gates <file> <pain> <reaction> <s>".
package.path = "./?.lua;" .. package.path
local B = require("enemy_brain")

local passed, failed = 0, 0
local function check(name, ok, msg)
  if ok then passed = passed + 1 else failed = failed + 1; print("FAIL " .. name .. ": " .. tostring(msg)) end
end

local function pain(r) return { class = "idAIDamageState_StateAction_Pain", params = { reaction = r } } end
local function since(p, s) return { class = "idAIDamageState_LinkCondition_TimeSincePain", params = { painType = p, timeInSeconds = s } } end
local function node(name, actions, conds, enabled)
  return { class = "idDeclAIDamageStateNode", params = { name = name, actions = actions, conditions = conds, enabled = enabled } }
end
local function graph(nodes) return { edit = { subGraphs = { { class = "idDeclAIDamageStateSubGraph", params = { nodes = nodes } } } } } end

-- a node gated on another pain: that pain blocks the node's reaction for the gate's seconds (the Tyrant's form:
-- falter needs 7 s since a pushback, pushback 8 s since a falter)
local g = B.pain_gates(graph({
  node("falter", { pain("PAIN_FALTER") }, { since("PAIN_PUSHBACK", 7), { class = "idAIDamageState_LinkCondition_TimeSinceFrozen", params = { timeInSeconds = 7 } } }),
  node("pushback", { pain("PAIN_PUSHBACK") }, { since("PAIN_FALTER", 8) }),
  node("twitch", { pain("PAIN_TWITCH_HEAVY") }, nil),
}))
check("a pushback blocks falter for 7 s", g.PAIN_PUSHBACK and g.PAIN_PUSHBACK.PAIN_FALTER == 7, g.PAIN_PUSHBACK)
check("a falter blocks pushback for 8 s", g.PAIN_FALTER and g.PAIN_FALTER.PAIN_PUSHBACK == 8, g.PAIN_FALTER)
check("an ungated node blocks nothing", not g.PAIN_TWITCH_HEAVY and (g.PAIN_FALTER or {}).PAIN_TWITCH_HEAVY == nil)

-- a disabled node gates nothing; two gated nodes giving one reaction: the shorter gate (either admits it)
g = B.pain_gates(graph({
  node("off", { pain("PAIN_STUN") }, { since("PAIN_FALTER", 30) }, false),
  node("a", { pain("PAIN_PUSHBACK") }, { since("PAIN_FALTER", 8) }),
  node("b", { pain("PAIN_PUSHBACK") }, { since("PAIN_FALTER", 3) }),
}))
check("a disabled node gates nothing", (g.PAIN_FALTER or {}).PAIN_STUN == nil, g.PAIN_FALTER)
check("the shorter of two gates", (g.PAIN_FALTER or {}).PAIN_PUSHBACK == 3, g.PAIN_FALTER)

-- a gate that names no pain type is on the last pain of any type
g = B.pain_gates(graph({ node("x", { pain("PAIN_FALTER") }, { since(nil, 2) }) }))
check("no painType: any pain", g["*"] and g["*"].PAIN_FALTER == 2, g["*"])
check("no graph: no gates", next(B.pain_gates(nil)) == nil)

for i = 1, #arg do
  local m = dofile(arg[i])
  local gates = B.pain_gates(m)
  local pains = {}
  for p in pairs(gates) do pains[#pains + 1] = p end
  table.sort(pains)
  for _, p in ipairs(pains) do
    local rs = {}
    for r in pairs(gates[p]) do rs[#rs + 1] = r end
    table.sort(rs)
    for _, r in ipairs(rs) do print(string.format("gates %s %s %s %g", arg[i]:match("([^/\\]+)$"), p, r, gates[p][r])) end
  end
end

print(string.format("pain gates: %d passed, %d failed", passed, failed))
os.exit(failed == 0 and 0 or 1)
