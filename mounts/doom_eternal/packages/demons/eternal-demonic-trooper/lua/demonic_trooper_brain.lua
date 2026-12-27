local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Demonic Trooper",
  graph = "demonic_trooper_combat",
  classes = { attackgraph = "demonic_trooper_attackgraph", positioning = "demonic_trooper_positioning",
              position_awareness = "demonic_trooper_positionawareness" },
  combat_library = "eternal_guard",
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/ambient/demonic_trooper/",
    strict_muzzle = true,
    inventory = { "weapon/ai/demonic_trooper/energy_assault_rifle" },
  },
  class_config = {
    attack_dest = "animweb/characters/ambient/demonic_trooper/rifle_combat/idle",
    locomotion_subwebs = { "rifle_combat", "rifle_relaxed" },
  },
  tables = {},
  tokens = "ai_tokens",
  damagestates = "demonic_trooper_damagestates",
  blend_frames = 5,
  tags = "demonic_trooper_tags",
  fk = "demonic_trooper_fk",
  web = "demonic_trooper_web",
  entity = "demonic_trooper_entity",
  positionings = "demonic_trooper_positionings",
  behavior = "demonic_trooper_behavior",
  gore = "demonic_trooper_gore",
  wound_pains = "demonic_trooper_wound_pains",
  destructibles = "demonic_trooper_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
