-- test_pack_brain_modules.lua: two demons' brains in ONE Lua state (a pack mod: one state serves every demon of it)
-- each read their own data (R-SK1). In the eternal-demons pack the Arachnotron's brain read the Tyrant's minThrowDot,
-- approximateNavSpeed, behaviour keys and positioning decls, from modules of one demon's data under names every demon
-- wrote (ai_behavior, ai_editable, ai_positioning). The library now reads each from the modules its spec names.
--
-- usage: lua54 tests/test_pack_brain_modules.lua <first pack dir> <first spec> <second pack dir> <second spec>
--   (run from doomforge/eternal/lua; a pack dir is doomforge.eternal.rules.brain.pack's output for that demon, a spec
--   the brain module of doomforge/demons/<demon>/lua)

local here = (arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or ".")
local A_PACK, A_SPEC, B_PACK, B_SPEC = arg[1], arg[2], arg[3], arg[4]
assert(B_SPEC, "usage: test_pack_brain_modules.lua <pack> <spec> <pack> <spec>")
local demons = here .. "/../../demons"
package.path = here .. "/?.lua;" .. A_PACK .. "/?.lua;" .. B_PACK .. "/?.lua;" .. demons .. "/tyrant/lua/?.lua;"
  .. demons .. "/arachnotron/lua/?.lua;" .. demons .. "/soldier_blaster/lua/?.lua;" .. package.path
package.path = (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path

local E = require("enemy_brain")
local failed, total = 0, 0
local function case(name, fn)
  total = total + 1
  local ok, err = pcall(fn)
  if not ok then failed = failed + 1 end
  print((ok and "PASS " or "FAIL ") .. name .. (ok and "" or ("\n  " .. tostring(err))))
end

local function own(pack, module)
  local f = assert(loadfile(pack .. "/" .. module .. ".lua"), "no " .. module .. " in " .. pack)
  return f()
end

local specs = { { pack = A_PACK, spec = require(A_SPEC).SPEC }, { pack = B_PACK, spec = require(B_SPEC).SPEC } }

case("each demon's class config holds its own aiBehavior keys and positioning decls, in one Lua state", function()
  local cfgs = {}
  for i, d in ipairs(specs) do
    cfgs[i] = E.class_config(d.spec, {})
    local beh = own(d.pack, d.spec.behavior).edit
    assert(cfgs[i].behavior ~= nil, d.spec.name .. ": the class config has no behaviour keys")
    assert(cfgs[i].behavior.minThrowDot == beh.minThrowDot, ("%s: minThrowDot %s, its own %s"):format(d.spec.name,
      tostring(cfgs[i].behavior.minThrowDot), tostring(beh.minThrowDot)))
    assert(cfgs[i].behavior.movement.approximateNavSpeed == beh.movement.approximateNavSpeed, d.spec.name)
    local pos = own(d.pack, d.spec.positionings)
    assert(cfgs[i].positionings ~= nil and cfgs[i].positionings.default == pos.default,
      d.spec.name .. ": positionings " .. tostring(cfgs[i].positionings and cfgs[i].positionings.default))
  end
  assert(cfgs[1].behavior.minThrowDot ~= cfgs[2].behavior.minThrowDot, "the two demons' minThrowDot are equal here")
  assert(cfgs[1].positionings.default ~= cfgs[2].positionings.default, "the two demons' positioning decls are one")
end)

case("the behaviour-key list is built from the entityDef keys module the spec names, not a shared one", function()
  package.loaded["demon_x_entity"] = { edit = { aiEditable = { behaviorKeys_allowed = { "KEY_A" } } } }
  package.loaded["demon_y_entity"] = { edit = {} }
  local graph = { fsm_order = { "f" }, fsms = { f = { params = { behaviorKeys = { "KEY_A", "KEY_B" } },
                                                      state_order = {}, states = {} } } }
  local x = E.behavior_keys(graph, nil, "demon_x_entity")
  local y = E.behavior_keys(graph, nil, "demon_y_entity")
  assert(#x == 1 and x[1] == "KEY_A", "x keys " .. #x)
  assert(#y == 0, "y keys " .. #y)
end)

print(("%d cases, %d passed, %d failed"):format(total, total - failed, failed))
os.exit(failed == 0 and 0 or 1)
