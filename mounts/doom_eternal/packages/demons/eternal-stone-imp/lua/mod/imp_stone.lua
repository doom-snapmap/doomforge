api = 1
require("enemy").bind("ai/demon/imp_stone", require("imp_stone_brain").new())

local has_sync, sync = pcall(require, "imp_stone_sync")
if has_sync then require("eternal_sync").bind(sync) end
