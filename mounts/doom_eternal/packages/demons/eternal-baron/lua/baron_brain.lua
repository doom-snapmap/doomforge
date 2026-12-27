local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Baron of Hell",
  graph = "baroncombat",
  classes = { attackgraph = "baron_attackgraph", positioning = "baron_positioning",
              component = "baron_component", position_awareness = "baron_positionawareness" },
  attacks = "eternal_attacks",
  adapter = { web_prefix = "animweb/characters/monsters/baron/", monster_type = "AI_MONSTER_BARON" },
  class_config = {
    attack_dest = "animweb/characters/monsters/baron/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
  },
  tables = {},
  tokens = "ai_tokens",
  damagestates = "baron_damagestates",
  blend_frames = 5,
  tags = "baron_tags",
  fk = "baron_fk",
  web = "baron_web",
  entity = "baron_entity",
  positionings = "baron_positionings",
  behavior = "baron_behavior",
  gore = "baron_gore",
  wound_pains = "baron_wound_pains",
  destructibles = "baron_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
