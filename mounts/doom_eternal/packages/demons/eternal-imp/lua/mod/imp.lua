api = 1
require("enemy").bind("ai/demon/imp", require("imp_brain").new())

local has_sync, sync = pcall(require, "imp_sync")
if has_sync then require("eternal_sync").bind(sync) end
