local UPM = require("units").UNITS_PER_METRE
local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Prowler",
  graph = "prowler_combat",
  classes = {
    attackgraph = "prowler_attackgraph",
    positioning = "prowler_positioning",
    hangout = "prowler_positioning_hangout",
    position_awareness = "prowler_positionawareness",
  },
  combat_library = "eternal_guard",
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/prowler/",
    inventory = { "weapon/ai/prowler/shadow_bolt_single", "ammo/ai/prowler/shadow_bolt_single", "weapon/ai/prowler/shadow_bolt_multi", "ammo/ai/prowler/shadow_bolt_multi" },
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/prowler/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
    reposition_types = { ["animweb/characters/monsters/prowler/hands_combat/bolt_throws"] = "ANIMTYPE_THROW" },
    throw_runtime = require("eternal_phase"),
    phase = require("prowler_path").edit,
    throw_nodes = {},
    launch_events = { ae_launchItem = true },
    projectiles = {
      ["projectile/ai/prowler/shadow_bolt_single"] = require("prowler_shadow_bolt_single").edit.notHitscanInfo,
      ["projectile/ai/prowler/shadow_bolt_multi"] = require("prowler_shadow_bolt_multi").edit.notHitscanInfo,
    },
    throw_tag = "index_part02_rt",
    character_height = 1.6 * UPM,
  },
  locomotion = { modes = { "ground" } },
  positionings = "prowler_positionings",
  tables = {},
  tokens = "ai_tokens",
  damagestates = "prowler_damagestates",
  blend_frames = 5,
  tags = "prowler_tags",
  fk = "prowler_fk",
  web = "prowler_web",
  entity = "prowler_entity",
  behavior = "prowler_behavior",
  gore = "prowler_gore",
  wound_pains = "prowler_wound_pains",
  destructibles = "prowler_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
