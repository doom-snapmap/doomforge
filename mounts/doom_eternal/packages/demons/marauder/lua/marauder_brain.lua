local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Marauder",
  graph = "marauder_combat",
  combat_library = "eternal_guard",
  shield_models = {
    ["ai/superheavy/marauder/shield_large_b"] = "marauder_shield_large",
    ["ai/superheavy/marauder/shield_medium"] = "marauder_shield_deflect",
  },
  shield_attachments = { ["ai/superheavy/marauder/shield_large_b"] = true },
  -- The original impact event has no bank entry. Use the deflect clip's event.
  sound_substitutions = {
    play_sfx_hellified_shotgunner_powershield_impacts = "play_marauder_axe_deflect_01",
  },
  classes = { attackgraph = "marauder_attackgraph", positioning = "marauder_positioning",
              component = "marauder_component", position_awareness = "marauder_positionawareness" },
  attacks = "eternal_attacks",
  adapter = { web_prefix = "animweb/characters/monsters/marauder/",
              inventory = { "weapon/ai/marauder/shotgun" } },
  class_config = {
    attack_dest = "animweb/characters/monsters/marauder/combat/idle",
    draw_shots = {
      left_hand = { tag = "left_hand_muzzle", projectile = "projectile/ai/marauder/shotgun",
                    spread = require("marauder_shotgun").edit.spreadParams.spread },
    },
    projectiles = { ["projectile/ai/marauder/axe"] = "marauder_axe" },
    summon = { definition = require("marauder_behavior").edit.customInfo.friendlyToSpawn, tag = "origin" },
    locomotion_subwebs = { "combat", "relaxed" },
  },
  blend_frames = 5,
  entity = "marauder_entity",
  positionings = "marauder_positionings",
  gore = "marauder_gore",
  wound_pains = "marauder_wound_pains",
  destructibles = "marauder_destructibles",
  tokens = "ai_tokens",
  damagestates = "marauder_damagestates",
  behavior = "marauder_behavior",
  tags = "marauder_tags",
  fk = "marauder_fk",
  web = "marauder_web",
}

B.COMPANION = {
  name = "Spectral Wolf",
  graph = "marauder_wolf_combat",
  classes = { attackgraph = "marauder_wolf_attackgraph" },
  behavior = "marauder_wolf_behavior",
  combat_library = "eternal_guard",
  attacks = "eternal_attacks",
  adapter = { web_prefix = "animweb/characters/monsters/marauder_wolf/" },
  class_config = {
    attack_dest = "animweb/characters/monsters/marauder_wolf/combat/idle",
    locomotion_subwebs = { "combat" },
  },
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
