api = 1
require("eternal_phase").watch("ai/demon/prowler")
require("enemy").bind("ai/demon/prowler", require("prowler_brain").new())

local has_sync, sync = pcall(require, "prowler_sync")
if has_sync then require("eternal_sync").bind(sync) end
