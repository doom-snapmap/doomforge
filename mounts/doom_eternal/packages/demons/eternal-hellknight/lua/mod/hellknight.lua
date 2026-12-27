api = 1

require("enemy").bind("ai/demon/hellknight", require("hellknight_brain").new())

local has_sync, sync = pcall(require, "hellknight_sync")
if has_sync then require("eternal_sync").bind(sync) end
