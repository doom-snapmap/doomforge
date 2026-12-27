api = 1
require("enemy").bind("ai/demon/shield_soldier", require("shield_soldier_brain").new())

local has_sync, sync = pcall(require, "shield_soldier_sync")
if has_sync then require("eternal_sync").bind(sync) end
