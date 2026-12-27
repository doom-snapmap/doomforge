local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Mecha Zombie",
  graph = "mecha_zombie_combat",
  classes = { attackgraph = "mecha_zombie_attackgraph",
              positioning = "mecha_zombie_positioning", component = "mecha_zombie_component",
              position_awareness = "mecha_zombie_positionawareness" },
  combat_library = "eternal_guard",
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/zombie_tier_3/",
    inventory = { "weapon/ai/zombie/plasma_t3", "weapon/ai/zombie/plasma_slug" },
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/zombie_tier_3/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
  },
  tables = {},
  tokens = "ai_tokens",
  damagestates = "mecha_zombie_damagestates",
  blend_frames = 5,
  tags = "mecha_zombie_tags",
  fk = "mecha_zombie_fk",
  web = "mecha_zombie_web",
  entity = "mecha_zombie_entity",
  positionings = "mecha_zombie_positionings",
  behavior = "mecha_zombie_behavior",
  gore = "mecha_zombie_gore",
  wound_pains = "mecha_zombie_wound_pains",
  destructibles = "mecha_zombie_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
