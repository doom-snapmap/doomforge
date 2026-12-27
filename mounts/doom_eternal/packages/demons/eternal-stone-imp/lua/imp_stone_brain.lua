local UPM = require("units").UNITS_PER_METRE
local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Stone Imp",
  graph = "imp_stone_combat",
  classes = {
    attackgraph = "imp_stone_attackgraph",
    positioning = "imp_stone_positioning",
    hangout = "imp_stone_positioning_hangout",
    position_awareness = "imp_stone_positionawareness",
  },
  combat_library = "eternal_guard",
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/imp/",
    inventory = { "weapon/ai/imp_stone/fireball", "ammo/ai/imp_stone/fireball" },
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/imp/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
    -- Attack graph lead, the local origin sphere and forward end deltas in metres.
    lead_seconds = 0.5,
    trace_spheres = { push_back_immolator = {z=1.2, radius=.7} },
    animation_distances = {
      ["animweb/characters/monsters/imp/hands_immolate/out_miss"] = 9.385930061,
      ["animweb/characters/monsters/imp/hands_immolate/out_miss_to_into"] = 4.663989067,
    },
    damage_collections = {
      mod_shotgun_fullauto = require("imp_stone_fullauto"),
    },
    reposition_types = { ["animweb/characters/monsters/imp/hands_combat/throws"] = "ANIMTYPE_THROW" },
    -- The position component names its own model. Its inherited web owns these nodes.
    reposition_nodes = {
      ["animweb/characters/monsters/imp_stone/hands_combat/throws"] = "animweb/characters/monsters/imp/hands_combat/throws",
      ["animweb/characters/monsters/imp_stone/hands_combat/sidesteps"] = "animweb/characters/monsters/imp/hands_combat/sidesteps",
      ["animweb/characters/monsters/imp_stone/hands_combat/idle"] = "animweb/characters/monsters/imp/hands_combat/idle",
    },
    throw_runtime = require("eternal_throws"),
    throw_nodes = {
      hangout_idle = "animweb/characters/monsters/imp/wallclimb_hangout/idle",
      angry = "animweb/characters/monsters/imp/hands_override/angry_rage",
      taunt = "animweb/characters/monsters/imp/hands_override/taunt_rage",
    },
    launch_events = { ae_launchItem = true },
    projectiles = {
      ["projectile/ai/imp_stone/fireball"] = require("imp_stone_fireball").edit.notHitscanInfo,
    },
    throw_tag = "righthandindex1",
    character_height = 1.6 * UPM,
  },
  locomotion = { modes = { "ground", "perch" }, perch = { arrive_radius = 0.6096 * UPM, facings = 8 } },
  positionings = "imp_stone_positionings",
  tables = {},
  tokens = "ai_tokens",
  damagestates = "imp_stone_damagestates",
  blend_frames = 5,
  tags = "imp_stone_tags",
  fk = "imp_stone_fk",
  web = "imp_stone_web",
  entity = "imp_stone_entity",
  behavior = "imp_stone_behavior",
  gore = "imp_stone_gore",
  wound_pains = "imp_stone_wound_pains",
  destructibles = "imp_stone_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
