api = 1

local actor = require("marauder_brain")
require("eternal_summon").bind(actor.SPEC.class_config.summon.definition, actor.COMPANION)
require("enemy").bind("ai/demon/marauder", actor.new())

local has_sync, sync = pcall(require, "marauder_sync")
if has_sync then require("eternal_sync").bind(sync) end
