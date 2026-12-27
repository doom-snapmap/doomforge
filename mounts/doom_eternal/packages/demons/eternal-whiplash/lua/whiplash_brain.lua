local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Whiplash",
  graph = "whiplash_combat",
  classes = {
    attackgraph = "whiplash_attackgraph",
    positioning = "whiplash_positioning",
    waveblast = "whiplash_waveblast",
    component = "whiplash_component",
    position_awareness = "whiplash_positionawareness",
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
  damagestates = "whiplash_damagestates",
  entity = "whiplash_entity",
  positionings = "whiplash_positionings",
  behavior = "whiplash_behavior",
  tags = "whiplash_tags",
  fk = "whiplash_fk",
  web = "whiplash_web",
  gore = "whiplash_gore",
  wound_pains = "whiplash_wound_pains",
  destructibles = "whiplash_destructibles",
}

function B.new(opts)
  local brain = require("eternal_chain").attach(E.new(B.SPEC, opts), B.SPEC)
  return brain
end

return B
