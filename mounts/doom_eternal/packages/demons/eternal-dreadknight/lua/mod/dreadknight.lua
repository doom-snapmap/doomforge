api = 1

require("enemy").bind("ai/demon/dreadknight", require("dreadknight_brain").new())

local has_sync, sync = pcall(require, "dreadknight_sync")
if has_sync then require("eternal_sync").bind(sync) end
