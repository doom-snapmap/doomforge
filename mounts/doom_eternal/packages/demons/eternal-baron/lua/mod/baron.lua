api = 1

require("enemy").bind("ai/demon/baron", require("baron_brain").new())

local has_sync, sync = pcall(require, "baron_sync")
if has_sync then require("eternal_sync").bind(sync) end
