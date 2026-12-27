-- test_fsm_update.lua: fsm.lua's update against DOOM Eternal's (build 25216728), on hand-built graphs:
--   1 a deferred answer defers the evaluation and the later links still run but none is taken (FUN_140a41510)
--   2 a CanUse probe that defers answers DEFERRED (0x140a37190 returns 7)
--   3 the chain a CanUse probe found is the child's start (0x140a37190 stores it, 0x140a3e620 takes it)
--   4 a child started inside its parent's state enter is updated once in that update (FUN_140a3f740's next
--     update time), also when the parent's new state continues the update (FLAG_UPDATE_IMMEDIATELY)
-- Run: lua54 tests/test_fsm_update.lua (from doomforge/eternal/lua). Prints "N passed, M failed".
package.path = "./?.lua;" .. package.path
local fsm = require("fsm")

local passed, failed = 0, 0
local function check(name, ok, msg)
  if ok then passed = passed + 1 else failed = failed + 1; print("FAIL " .. name .. ": " .. tostring(msg)) end
end

-- graph builder: fsms = { name = { default = s, states = { s = { class, child, flags, links = { {to, class, code} } } } } }
local function graph(root, spec)
  local G = { fsms = {}, links = {}, root = root }
  for fname, f in pairs(spec) do
    local states = {}
    for sname, s in pairs(f.states) do
      local positions = {}
      for i, l in ipairs(s.links or {}) do
        G.links[#G.links + 1] = { fsm = fname, from = sname, to = l[1], class = l[2], transCode = l[3],
                                  orderIndex = i - 1, params = l[4] or {} }
        positions[#positions + 1] = #G.links
      end
      states[sname] = { name = sname, class = s.class, childFSM = s.child, links = positions,
                        params = { flags = s.flags } }
    end
    G.fsms[fname] = { name = fname, default = f.default, states = states }
  end
  return G
end

local function machine(G, C, S)
  local t = 0
  local m = fsm.new(G, C, { states = S, snippets = {} }, { now = function() return t end, allow_missing = true,
                                                         random = function(n) return n end })
  return m, function(dt) t = t + (dt or 0.016) end
end

local function state_of(m, depth)
  local inst = m.root
  for _ = 1, depth or 0 do inst = inst and inst.child end
  return inst and inst.state and inst.state.name
end

-- 1 ------------------------------------------------------------------------------------------------
do
  local later = 0
  local G = graph("f", { f = { default = "a", states = {
    a = { class = "idAIState", links = { { "b", "Wait" }, { "c", "Later" } } },
    b = { class = "idAIState" }, c = { class = "idAIState" } } } })
  local C = { Wait = function() return "TRANSCODE_DEFERRED" end,
              Later = function() later = later + 1; return true end }
  local m, tick = machine(G, C, { idAIState = {} })
  m:update({}); tick()
  check("1 nothing taken after a deferral", state_of(m) == "a", state_of(m))
  check("1 the later link's condition ran", later >= 1, later)
end

-- 2, 3 -----------------------------------------------------------------------------------------------
do
  local answer = "TRANSCODE_DEFERRED"
  local flip = 0
  local G = graph("p", {
    p = { default = "idle", states = {
      idle = { class = "idAIState", links = { { "use", "Shared_CanUse", "TRANSCODE_CAN_USE" }, { "other", "Yes" } } },
      use = { class = "idShared_ExecuteChildFSM", child = "c" },
      other = { class = "idAIState" } } },
    c = { default = "d", states = {
      d = { class = "idShared_Passthrough_Immediate", links = { { "s1", "Anim" }, { "s2", "Yes" } } },
      s1 = { class = "idAIState" }, s2 = { class = "idAIState" } } } })
  local C = { Yes = function() return true end,
              Shared_CanUse = function(ctx)
                local ok = ctx.m:can_use(ctx.e, ctx.inst, ctx.target)
                if ok == "deferred" then return "TRANSCODE_DEFERRED" end
                return ok and "TRANSCODE_CAN_USE" or false
              end,
              -- the animation test: deferred while "searching"; then yes only for the probe's ask
              Anim = function()
                if answer then return answer end
                flip = flip + 1
                return flip == 1
              end }
  local S = { idAIState = {}, idShared_ExecuteChildFSM = {}, idShared_Passthrough_Immediate = {} }
  local m, tick = machine(G, C, S)
  m:update({}); tick()
  check("2 a deferred probe holds the parent", state_of(m) == "idle", state_of(m))
  answer = nil
  m:update({}); tick()
  check("3 the probe's yes takes the link", state_of(m) == "use", state_of(m))
  check("3 the child starts on the probe's chain", state_of(m, 1) == "s1", state_of(m, 1))
end

-- An ExecuteChildFSM destination has its own can-use probe even on Shared_DefaultUse.
do
  local G = graph("p", {
    p = { default = "idle", states = {
      idle = { class = "idAIState", links = { { "use", "Shared_DefaultUse" }, { "other", "Yes" } } },
      use = { class = "idShared_ExecuteChildFSM", child = "c" },
      other = { class = "idAIState" } } },
    c = { default = "entry", states = {
      entry = { class = "idShared_Passthrough_Immediate", links = { { "go", "Ready" } } },
      go = { class = "idAIState" } } } })
  local C = { Yes = function() return true end, Shared_DefaultUse = function() return true end,
              Ready = function() return false end }
  local S = { idAIState = {}, idShared_ExecuteChildFSM = {}, idShared_Passthrough_Immediate = {} }
  local m = machine(G,C,S)
  m:update({})
  check("default use declines an immediate child without an exit", state_of(m) == "other", state_of(m))
end

-- 4 ------------------------------------------------------------------------------------------------
do
  local updates = 0
  local G = graph("p", {
    p = { default = "idle", states = {
      idle = { class = "idAIState", links = { { "run", "Yes" } } },
      run = { class = "idShared_ExecuteChildFSM", child = "c", flags = "FLAG_UPDATE_IMMEDIATELY" } } },
    c = { default = "w", states = { w = { class = "Counted" } } } })
  local C = { Yes = function() return true end }
  local S = { idAIState = {}, idShared_ExecuteChildFSM = {}, Counted = { update = function() updates = updates + 1 end } }
  local m, tick = machine(G, C, S)
  m:update({}); tick()
  check("4 the parent entered the child state", state_of(m) == "run", state_of(m))
  check("4 the child was updated once in that update", updates == 1, updates)
  m:update({}); tick()
  check("4 and once in the next", updates == 2, updates)
end

-- 5 ------------------------------------------------------------------------------------------------
-- A stage or a passthrough carries the action of the state it was entered from (Eternal's state flag 0x20,
-- FUN_140a3f0c0), so its ChildFinished is that move's end (0x140a00ae0); a class without the keep flag (0x40)
-- ends its action when it exits (FUN_140a421f0); a carrier with no action answers finished (no child in the record).
do
  local moving = true
  local function chain(first_class)
    return graph("p", { p = { default = "start", states = {
      start = { class = first_class, links = { { "cycle", "Yes" } } },
      cycle = { class = "idShared_MoveStage", links = { { "fin", "Yes" } } },
      fin = { class = "idShared_Passthrough", links = { { "done", "Shared_ChildFinished" } } },
      done = { class = "idAIStateDone" } } } })
  end
  local C = { Yes = function() return true end,
              Shared_ChildFinished = function(ctx) return ctx.m:child_done(ctx.e, ctx.inst, ctx.state) and "TRANSCODE_CHILD_FINISHED" end }
  local S = { idShared_MoveStage = {}, idShared_Passthrough = {}, idAIStateDone = {}, idAIState = {},
              idShared_RepositionMajor = { finished = function() return not moving end },
              idShared_FaceEnemy = { finished = function() return false end } }
  local m, tick = machine(chain("idShared_RepositionMajor"), C, S)
  for _ = 1, 3 do m:update({}); tick() end
  check("5 the passthrough after a move stage waits for the move the chain carries", state_of(m) == "fin", state_of(m))
  moving = false
  m:update({}); tick()
  check("5 it leaves on ChildFinished when that move ends (the R-LV6 stall)", state_of(m) == "done", state_of(m))
  local m2, tick2 = machine(chain("idShared_FaceEnemy"), C, S)
  for _ = 1, 3 do m2:update({}); tick2() end
  check("5 an action whose class does not keep it is ended at its exit: the carrier finds it finished",
        state_of(m2) == "done", state_of(m2))
  local m3, tick3 = machine(chain("idAIState"), C, S)
  for _ = 1, 3 do m3:update({}); tick3() end
  check("5 a carrier with no action to carry answers finished", state_of(m3) == "done", state_of(m3))
end

-- Transition and state flags live in different fields. In particular, a
-- destination-first transition can accept a timer OR a recent event.
do
  local G = graph("test", {test={default="start", states={start={class="idAIState"}}}})
  local ready = false
  local m = machine(G, { Timer=function() return ready end, Event=function() return false end }, {})
  local p = {transitionFlags="FLAG_CHECK_DESTINATION_FIRST FLAG_OR_CONDITIONS",
             requiredConditions={{class="Timer"},{class="Event"}}}
  local link = {params=p}
  check("6 neither alternative", not m:gates_ok({},link))
  ready=true
  check("6 first alternative", m:gates_ok({},link))
  p.transitionFlags="FLAG_CHECK_DESTINATION_FIRST"
  check("6 default requires all conditions", not m:gates_ok({},link))
end

print(string.format("%d passed, %d failed", passed, failed))
if failed > 0 then os.exit(1) end
