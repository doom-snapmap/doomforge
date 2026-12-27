-- test_eternal_sync.lua: eternal_sync.lua's rules against fake product entities (no engine): the wound copy of a
-- helper body (copyTargetGore), and the constraint notifies.
--
-- usage: lua54 tests/test_eternal_sync.lua   (run from doomforge/eternal/lua)

local here = (arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or ".")
package.path = here .. "/?.lua;" .. here .. "/../../doom2016/lua/?.lua;" .. package.path

local S = require("eternal_sync")

local failed, total = 0, 0
local function case(name, fn)
  total = total + 1
  local ok, err = pcall(fn)
  if not ok then failed = failed + 1 end
  print((ok and "PASS " or "FAIL ") .. name .. (ok and "" or ("\n  " .. tostring(err))))
end

-- a fake entity: `calls` names the product calls it answers; events it is sent are recorded
local function entity(calls)
  local e = { sent = {}, broke = {}, posed = {} }
  e.run_event = function(self, name, ...) self.sent[#self.sent + 1] = { name, ... }; return true end
  for name, fn in pairs(calls or {}) do e[name] = fn end
  return e
end

local function registry()
  local r = { spawn = {}, frame = {} }
  r.spawn_fn = function(def, fn) r.spawn[def] = fn end
  r.frame_fn = function(def, command, fn) r.frame[def .. "|" .. command] = fn end
  return { spawn = r.spawn_fn, frame_event = r.frame_fn }, r
end

case("copyTargetGore opens on the helper every node open on the target that the helper's graph has", function()
  local target = entity({ wounds_open = function() return { "head_severed", "gk_eye_stab", "chest_chunk_left" } end })
  local helper = entity({ sync_partner = function() return target end })
  local reg, r = registry()
  local lines = {}
  S.bind({ ["body/precut"] = { nodes = { "chest_chunk_left", "head_severed", "gk_front_head" } } }, reg,
         function(l) lines[#lines + 1] = l end)
  r.spawn["body/precut"](helper)
  assert(#helper.sent == 2, "two nodes opened, got " .. #helper.sent)
  assert(helper.sent[1][1] == "ae_goreEnableByName" and helper.sent[1][2] == "head_severed")
  assert(helper.sent[2][2] == "chest_chunk_left")
  assert(#lines == 0, lines[1])
end)

case("the cut stops the original target's sprays, never the helper's death effects", function()
  local cmd, stops = { "stopAllGoreFXForStuntDouble" }, 0
  local target = entity({ stop_gore_fx = function() stops = stops + 1; return true end })
  local helper = entity({ sync_partner = function() return target end })
  assert(S.route(helper, cmd) and stops == 1)
  target.stop_gore_fx = function() return false end
  assert(not S.route(helper, cmd))
  target = nil
  assert(S.route(helper, cmd) and stops == 1)
  assert(not S.route(helper, { "unrecognized" }))
end)

case("a breakConstraint notify breaks the figure's constraint named by its child body", function()
  local helper = entity({ break_constraint = function(self, name, ...)
    assert(select("#", ...) == 0)
    self.broke[#self.broke + 1] = { name }; return true end })
  local reg, r = registry()
  S.bind({ ["body/precut"] = { nodes = {} } }, reg, function() end)
  r.frame["body/precut|eternal"](helper, { "breakConstraint", "ragdoll_Torso_Spine_Md_to_ragdoll_CSHead_Head_Md",
                                           "( 1 1 0 )" })
  assert(#helper.broke == 1 and helper.broke[1][1] == "cshead_head_md", tostring(helper.broke[1][1]))
end)

case("a constraint the figure does not name by its child is tried by Eternal's own name, then said once", function()
  local tried = {}
  local helper = entity({ break_constraint = function(self, name)
    tried[#tried + 1] = name; return false, "no constraint named " .. name end })
  local reg, r = registry()
  local lines = {}
  S.bind({ ["body/precut"] = { nodes = {} } }, reg, function(l) lines[#lines + 1] = l end)
  r.frame["body/precut|eternal"](helper, { "breakConstraint", "ragdoll_A_to_ragdoll_B", "( 1 1 0 )" })
  r.frame["body/precut|eternal"](helper, { "breakConstraint", "ragdoll_A_to_ragdoll_B", "( 1 1 0 )" })
  assert(tried[1] == "b" and tried[2] == "ragdoll_A_to_ragdoll_B", tostring(tried[1]))
  assert(#lines == 1 and lines[1]:find("no constraint named", 1, true), tostring(lines[1]))
end)

case("a breakPoseConstraint notify is done by construction and asks the entity for no call", function()
  local asked = {}
  local plain = setmetatable(entity({}), { __index = function(_, k) asked[#asked + 1] = k end })
  local reg, r = registry()
  local lines = {}
  S.bind({ ["body/precut"] = { nodes = {} } }, reg, function(l) lines[#lines + 1] = l end)
  r.frame["body/precut|eternal"](plain, { "breakPoseConstraint", "cshead_neck_part02_md" })
  for _, k in ipairs(asked) do assert(k ~= "break_pose_constraint", "asked for break_pose_constraint") end
  assert(#lines == 0, tostring(lines[1]))
end)

case("a helper bound after its spawn is asked again until its sync answers", function()
  local target = entity({ wounds_open = function() return { "head_severed" } end })
  local answers = 0
  local helper = entity({ sync_partner = function()
    answers = answers + 1
    if answers < 3 then return nil, "the entity is in no sync now" end
    return target end })
  local reg, r = registry()
  local queue = {}
  S.bind({ ["body/precut"] = { nodes = { "head_severed" } } }, reg, function() end,
         function(s, fn) queue[#queue + 1] = fn end)
  r.spawn["body/precut"](helper)
  while #queue > 0 do table.remove(queue, 1)() end
  assert(answers == 3, answers)
  assert(#helper.sent == 1 and helper.sent[1][2] == "head_severed")
end)

case("a helper never bound stops asking after the tries", function()
  local asked = 0
  local helper = entity({ sync_partner = function() asked = asked + 1; return nil end })
  local reg, r = registry()
  local queue = {}
  S.bind({ ["body/precut"] = { nodes = {} } }, reg, function() end, function(s, fn) queue[#queue + 1] = fn end)
  r.spawn["body/precut"](helper)
  while #queue > 0 do table.remove(queue, 1)() end
  assert(asked == S.PARTNER_TRIES, asked)
end)

case("the table's hides name the skin each wound of the helper removes", function()
  local hidden = {}
  local helper = entity({ wound_hides = function(self, wound, meshes) hidden[wound] = meshes; return true end,
                          sync_partner = function() return nil end })
  local reg, r = registry()
  local lines = {}
  S.bind({ ["body/precut"] = { nodes = {}, hides = { ["wounds/precut/head"] = { "head_skin" } } } }, reg,
         function(l) lines[#lines + 1] = l end, function() end)
  r.spawn["body/precut"](helper)
  assert(hidden["wounds/precut/head"][1] == "head_skin")
  assert(#lines == 0, tostring(lines[1]))
end)

case("the figure's names for an Eternal constraint", function()
  local n = S.figure_names("ragdoll_CSTorsoHorizontalA_Spine_Part03_Md_to_ragdoll_CSHead_Head_Part01_Md")
  assert(n[1] == "cshead_head_part01_md" and n[2]:find("_to_", 1, true))
  assert(#S.figure_names("plain") == 1)
end)

print(string.format("%d passed, %d failed", total - failed, failed))
os.exit(failed == 0 and 0 or 1)
