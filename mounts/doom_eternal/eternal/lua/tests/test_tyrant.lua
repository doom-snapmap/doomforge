-- test_tyrant.lua: the offline cases (tests/tyrant_cases.lua) against the simulated adapter.
--
-- usage: lua54 tests/test_tyrant.lua <generated pack dir> [<TY4 out dir for frame events>] [filter]
-- run from doomforge/scripting/lua (package.path is set from this file's location).
-- The same cases run through adapter_product.lua on the product's runtime: work/TB1/proof.

local here = (arg[0]:match([[^(.*)[/\]tests[/\][^/\]*$]]) or ".")
package.path = here .. "/?.lua;" .. here .. "/tests/?.lua;" .. here .. "/../../demons/tyrant/lua/?.lua;" .. package.path
package.path = (os.getenv("SNAPMAP_SDK_LUA") or ".") .. "/?.lua;" .. package.path   -- Snapmap+'s script SDK
local PACK = assert(arg[1], "usage: test_tyrant.lua <pack dir> [<TY4 out dir>] [filter]")
local TY4 = arg[2]

local H = {
  filter = arg[3],
  debug = os.getenv("TYG2_DEBUG") ~= nil,
  load = function(name) return dofile(PACK .. "/" .. name .. ".lua") end,
  frame_rows = TY4 and require("frame_rows")(TY4) or {},
}

function H.bind(w)
  local A = w.sim:adapter()
  w.A, w.e, w.t = A, w.sim.me, w.sim.enemy_ent
end
function H.focus() end
function H.tick() end
function H.frame(w, name, args) w.cls.frame_event(w.m, w.e, name, args) end
function H.pain_clip(w, r)
  local node = w.cls.pain_anim(w.m, H.modules.paingraph, r, "DAMAGEDIR_FRONT")
  if node then w.A.pain_anim(w.e, node) end
end
function H.projectile(w, origin, dir, speed)
  local p = require("sim_adapter").projectile(origin, dir, speed)
  return p, p
end

local results, failed = require("tyrant_cases")(H)
local skipped = 0
for _, r in ipairs(results) do if r.skipped then skipped = skipped + 1 end end
print(("%d cases, %d passed, %d skipped, %d failed"):format(#results, #results - failed - skipped, skipped, failed))
os.exit(failed == 0 and 0 or 1)
