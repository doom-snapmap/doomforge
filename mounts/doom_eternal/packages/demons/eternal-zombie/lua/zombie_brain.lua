local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Zombie",
  graph = "zombie_combat",
  classes = { attackgraph = "zombie_attackgraph" },
  combat_library = "eternal_guard",
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/zombie_tier_1/",
    inventory = {  },
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/zombie_tier_1/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
  },
  tables = {},
  tokens = "ai_tokens",
  damagestates = "zombie_damagestates",
  blend_frames = 5,
  tags = "zombie_tags",
  fk = "zombie_fk",
  web = "zombie_web",
  entity = "zombie_entity",
  behavior = "zombie_behavior",
  gore = "zombie_gore",
  wound_pains = "zombie_wound_pains",
  destructibles = "zombie_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
