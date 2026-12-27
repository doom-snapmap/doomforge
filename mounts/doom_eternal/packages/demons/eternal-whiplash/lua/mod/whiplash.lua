api = 1

require("enemy").bind("ai/demon/whiplash", require("whiplash_brain").new())

local has_sync, sync = pcall(require, "whiplash_sync")
if has_sync then require("eternal_sync").bind(sync) end
