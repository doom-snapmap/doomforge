local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Pinky",
  graph = "pinky_combat",
  combat_library = "eternal_charge",
  classes = {
    charge = "pinky_charge",
    attackgraph = "pinky_attackgraph",
    positioning = "pinky_positioning",
    position_awareness = "pinky_positionawareness",
  },
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/pinky/",
    inventory = {},
    monster_type = "AI_MONSTER_PINKY",
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/pinky/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
  },
  blend_frames = 5,
  tokens = "ai_tokens",
  damagestates = "pinky_damagestates",
  entity = "pinky_entity",
  positionings = "pinky_positionings",
  behavior = "pinky_behavior",
  tags = "pinky_tags",
  fk = "pinky_fk",
  web = "pinky_web",
  gore = "pinky_gore",
  wound_pains = "pinky_wound_pains",
  destructibles = "pinky_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
