api = 1

require("enemy").bind("ai/demon/spectre", require("spectre_brain").new())

local has_sync, sync = pcall(require, "spectre_sync")
if has_sync then require("eternal_sync").bind(sync) end
