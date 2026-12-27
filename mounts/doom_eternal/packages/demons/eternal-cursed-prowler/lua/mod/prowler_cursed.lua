api = 1
require("eternal_phase").watch("ai/demon/prowler_cursed")
require("prowler_curse").display()
require("enemy").bind("ai/demon/prowler_cursed", require("prowler_cursed_brain").new())

local has_sync, sync = pcall(require, "prowler_cursed_sync")
if has_sync then require("eternal_sync").bind(sync) end
