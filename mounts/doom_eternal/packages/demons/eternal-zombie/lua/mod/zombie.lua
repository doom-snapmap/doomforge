api = 1
require("enemy").bind("ai/demon/zombie", require("zombie_brain").new())

local has_sync, sync = pcall(require, "zombie_sync")
if has_sync then require("eternal_sync").bind(sync) end
