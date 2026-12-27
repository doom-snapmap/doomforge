local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Hell Knight",
  graph = "hellknight_combat",
  classes = {
    attackgraph = "hellknight_attackgraph",
    positioning = "hellknight_positioning",
    component = "hellknight_component",
    position_awareness = "hellknight_positionawareness",
  },
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/hellknight/",
    inventory = {},
    monster_type = "AI_MONSTER_HELLKNIGHT",
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/hellknight/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
  },
  blend_frames = 5,
  tokens = "ai_tokens",
  damagestates = "hellknight_damagestates",
  entity = "hellknight_entity",
  positionings = "hellknight_positionings",
  behavior = "hellknight_behavior",
  tags = "hellknight_tags",
  fk = "hellknight_fk",
  web = "hellknight_web",
  gore = "hellknight_gore",
  wound_pains = "hellknight_wound_pains",
  destructibles = "hellknight_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
