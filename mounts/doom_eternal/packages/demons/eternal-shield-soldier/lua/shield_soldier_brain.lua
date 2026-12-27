local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Shield Soldier",
  graph = "shotguncombat",
  attack_web_prefix = "animweb/characters/monsters/hellified_soldier/",
  combat_library = "eternal_shield_combat",
  shield_collections = {
    player_power_direct = "shield_soldier_hits_player_power_direct",
    weapon_plasmagun = "shield_soldier_hits_weapon_plasmagun",
    mod_plasmagun_heatblast = "shield_soldier_hits_mod_plasmagun_heatblast",
    mod_plasmagun_microwavebeam = "shield_soldier_hits_mod_plasmagun_microwavebeam",
    mastery_plasmagun_heatblast = "shield_soldier_hits_mastery_plasmagun_heatblast",
  },
  shield_models = { ["ai/fodder/soldier/shield_proto"] = "shield_soldier_shield" },
  shield_attachments = { ["ai/fodder/soldier/shield_proto"] = true },
  sound_substitutions = {
    play_hellified_shotgunner_shieldform_noclip = "play_hell_soldier_shield_on",
    play_sfx_hellified_shotgunner_powershield_impacts = false,
  },
  classes = { attackgraph = "shield_soldier_attackgraph", positioning = "shield_soldier_positioning",
              component = "shield_soldier_component", position_awareness = "shield_soldier_positionawareness" },
  attacks = "eternal_attacks",
  adapter = { strict_muzzle = true, strict_automatic = true, web_prefix = "animweb/characters/monsters/soldier_blaster/",
              inventory = { "weapon/ai/soldier_shield/shotgun", "weapon/ai/soldier_shield/shotgun_precision" } },
  class_config = {
    overload_fx = "FX_CINEMATIC_10",
    shield_raise = "animweb/characters/monsters/soldier_blaster/rifle_shield_combat/from_relaxed",
    attack_dest = "animweb/characters/monsters/soldier_blaster/rifle_shield_combat/idle",
    locomotion_subwebs = { "rifle_shield_combat", "rifle_combat", "rifle_relaxed" },
  },
  blend_frames = 5,
  tokens = "ai_tokens",
  damagestates = "shield_soldier_damagestates",
  entity = "shield_soldier_entity",
  positionings = "shield_soldier_positionings",
  behavior = "shield_soldier_behavior",
  tags = "shield_soldier_tags",
  fk = "shield_soldier_fk",
  web = "shield_soldier_web",
  gore = "shield_soldier_gore",
  wound_pains = "shield_soldier_wound_pains",
  destructibles = "shield_soldier_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
