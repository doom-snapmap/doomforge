api = 1
require("enemy").bind("ai/demon/chaingunner", require("chaingunner_brain").new())

local has_sync, sync = pcall(require, "chaingunner_sync")
if has_sync then require("eternal_sync").bind(sync) end
