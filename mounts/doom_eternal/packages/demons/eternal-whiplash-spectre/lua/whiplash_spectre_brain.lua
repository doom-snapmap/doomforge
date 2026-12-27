local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Whiplash Spectre",
  graph = "whiplash_spectre_combat",
  classes = {
    attackgraph = "whiplash_spectre_attackgraph",
    positioning = "whiplash_spectre_positioning",
    waveblast = "whiplash_spectre_waveblast",
    component = "whiplash_spectre_component",
    position_awareness = "whiplash_spectre_positionawareness",
  },
  combat_library = "eternal_chain",
  chain = {
    event = "ae_whiplash_WhipEvent",
    keyframe = "ae_whiplash_WhipJointKeyframe",
    snippet = "idAISnippet_Whiplash_WhipEvent",
    glow_on = "FX_CINEMATIC_1",
    glow_off = "FX_CINEMATIC_2",
    contact_tag = "directstrike_double_hit",
    attack_scalars = { ["animweb/characters/monsters/whiplash/whip/clearout_evades"] = "meleeIndex" },
    hooks = { AI_HAND_LEFT = "whiphook_left", AI_HAND_RIGHT = "whiphook_right" },
  },
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/whiplash/",
    inventory = {},
    monster_type = "AI_MONSTER_WHIPLASH",
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/whiplash/combat/idle",
    locomotion_subwebs = { "combat", "relaxed" },
  },
  blend_frames = 5,
  tokens = "ai_tokens",
  damagestates = "whiplash_spectre_damagestates",
  entity = "whiplash_spectre_entity",
  positionings = "whiplash_spectre_positionings",
  behavior = "whiplash_spectre_behavior",
  tags = "whiplash_spectre_tags",
  fk = "whiplash_spectre_fk",
  web = "whiplash_spectre_web",
  gore = "whiplash_spectre_gore",
  wound_pains = "whiplash_spectre_wound_pains",
  destructibles = "whiplash_spectre_destructibles",
}

function B.new(opts)
  local brain = require("eternal_chain").attach(E.new(B.SPEC, opts), B.SPEC)
  return require("eternal_cloak").attach(brain)
end

return B
