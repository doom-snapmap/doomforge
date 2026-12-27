-- The normal brain hands its resolved positioning declaration to the SDK's perch timer.
package.path = arg[1] .. "/?.lua;" .. arg[2] .. "/?.lua;./?.lua;" .. package.path
package.loaded.fsm = {}
package.loaded.test_graph = {}
package.loaded.ai_tokens = {}
package.loaded.enemy_snapmap = { install = function() end }
package.loaded.adapter_product = { fx_hard_stops = function() return true end }
package.loaded.eternal_classes = {
  build = function(cfg) return { cfg = cfg } end,
  hit_window = function(graph) assert(next(graph) == nil) end,
}

local now = 100.0
local adapter = { now = function() return now end, position = function() return { x = 0, y = 0, z = 0 } end }
local spec = { graph = "test_graph", classes = { hangout = "hangout" },
               locomotion = { modes = { "ground", "perch" }, perch = { facings = 8 } } }
local function timer(expected)
  local brain = require("enemy_brain").new(spec, { adapter = adapter })
  local loco = brain.classes.cfg.locomotion
  local e = {}
  local state = loco:st(e)
  state.mode, state.perch = "perch", { phase = "held", dest = { id = 1 } }
  loco:leave(e)
  assert(loco:cooldown_left(e) == expected)
  now = now + 0.5
  assert(loco:cooldown_left(e) == math.max(0, expected - 0.5))
  assert(loco:facing_count() == 8)
end
assert(require("hangout").edit.hangoutCooldownInSeconds == 23.75)
timer(23.75)
assert(spec.locomotion.perch.cooldown_seconds == nil)
package.loaded.hangout.edit.hangoutCooldownInSeconds = 0
timer(0)
spec.locomotion.perch.cooldown_seconds = 2
timer(2)
