local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Dread Knight",
  graph = "dreadknight_combat",
  classes = {
    attackgraph = "dreadknight_attackgraph",
    positioning = "dreadknight_positioning",
    component = "dreadknight_component",
    position_awareness = "dreadknight_positionawareness",
  },
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/dreadknight/",
    monster_type = "AI_MONSTER_DREADKNIGHT",
    inventory = { "weapon/ai/imp/fireball", "weapon/ai/imp/fireball" },
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/dreadknight/combat/idle",
    locomotion_subwebs = { "combat", "relaxed" },
  },
  blend_frames = 5,
  tokens = "ai_tokens",
  damagestates = "dreadknight_damagestates",
  entity = "dreadknight_entity",
  positionings = "dreadknight_positionings",
  behavior = "dreadknight_behavior",
  tags = "dreadknight_tags",
  fk = "dreadknight_fk",
  web = "dreadknight_web",
  gore = "dreadknight_gore",
  wound_pains = "dreadknight_wound_pains",
  destructibles = "dreadknight_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
