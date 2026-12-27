api = 1
require("enemy").bind("ai/demon/mecha_zombie", require("mecha_zombie_brain").new())

local has_sync, sync = pcall(require, "mecha_zombie_sync")
if has_sync then require("eternal_sync").bind(sync) end
