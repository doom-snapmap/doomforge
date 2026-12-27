local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Spectre",
  graph = "spectre_combat",
  combat_library = "eternal_charge",
  classes = {
    charge = "spectre_charge",
    attackgraph = "spectre_attackgraph",
    positioning = "spectre_positioning",
    position_awareness = "spectre_positionawareness",
  },
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/pinky/",
    inventory = {},
    monster_type = "AI_MONSTER_SPECTRE",
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/pinky/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
  },
  blend_frames = 5,
  tokens = "ai_tokens",
  damagestates = "spectre_damagestates",
  entity = "spectre_entity",
  positionings = "spectre_positionings",
  behavior = "spectre_behavior",
  tags = "spectre_tags",
  fk = "spectre_fk",
  web = "spectre_web",
  gore = "spectre_gore",
  wound_pains = "spectre_wound_pains",
  destructibles = "spectre_destructibles",
}

function B.new(opts) return require("eternal_cloak").attach(E.new(B.SPEC, opts)) end

return B
