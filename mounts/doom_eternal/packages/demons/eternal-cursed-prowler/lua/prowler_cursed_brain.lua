local UPM = require("units").UNITS_PER_METRE
local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Cursed Prowler",
  graph = "prowler_cursed_combat",
  classes = {
    attackgraph = "prowler_cursed_attackgraph",
    positioning = "prowler_cursed_positioning",
    hangout = "prowler_cursed_positioning_hangout",
    position_awareness = "prowler_cursed_positionawareness",
  },
  combat_library = "eternal_guard",
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/prowler/",
    inventory = { "weapon/ai/prowler_cursed/shadow_bolt_single", "ammo/ai/prowler_cursed/shadow_bolt_single", "weapon/ai/prowler_cursed/shadow_bolt_multi", "ammo/ai/prowler_cursed/shadow_bolt_multi" },
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/prowler/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
    reposition_types = { ["animweb/characters/monsters/prowler/hands_combat/bolt_throws"] = "ANIMTYPE_THROW" },
    throw_runtime = require("eternal_phase"),
    status = require("prowler_curse"),
    cover = {
      ["prowler_cursed/retreat"] = require("prowler_cursed_retreat").edit.data,
      ["prowler_cursed/retreat_occluded"] = require("prowler_cursed_retreat_occluded").edit.data,
    },
    phase = require("prowler_cursed_path").edit,
    throw_nodes = {},
    launch_events = { ae_launchItem = true },
    projectiles = {
      ["projectile/ai/prowler_cursed/shadow_bolt_single"] = require("prowler_cursed_shadow_bolt_single").edit.notHitscanInfo,
      ["projectile/ai/prowler_cursed/shadow_bolt_multi"] = require("prowler_cursed_shadow_bolt_multi").edit.notHitscanInfo,
    },
    throw_tag = "index_part02_rt",
    character_height = 1.6 * UPM,
  },
  locomotion = { modes = { "ground" } },
  positionings = "prowler_cursed_positionings",
  tables = {},
  tokens = "ai_tokens",
  damagestates = "prowler_cursed_damagestates",
  blend_frames = 5,
  tags = "prowler_cursed_tags",
  fk = "prowler_cursed_fk",
  web = "prowler_cursed_web",
  entity = "prowler_cursed_entity",
  behavior = "prowler_cursed_behavior",
  gore = "prowler_cursed_gore",
  wound_pains = "prowler_cursed_wound_pains",
  destructibles = "prowler_cursed_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
