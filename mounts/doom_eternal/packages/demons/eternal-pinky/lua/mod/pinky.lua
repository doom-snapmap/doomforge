api = 1

require("enemy").bind("ai/demon/pinky", require("pinky_brain").new())

local has_sync, sync = pcall(require, "pinky_sync")
if has_sync then require("eternal_sync").bind(sync) end
