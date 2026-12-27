local UPM = require("units").UNITS_PER_METRE
local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Imp",
  graph = "imp_combat",
  classes = {
    attackgraph = "imp_attackgraph",
    positioning = "imp_positioning",
    hangout = "imp_positioning_hangout",
    position_awareness = "imp_positionawareness",
  },
  combat_library = "eternal_guard",
  attacks = "eternal_attacks",
  adapter = {
    web_prefix = "animweb/characters/monsters/imp/",
    inventory = { "weapon/ai/imp/fireball", "ammo/ai/imp/fireball", "weapon/ai/imp/fireball_fastball", "ammo/ai/imp/fireball_fastball" },
  },
  class_config = {
    attack_dest = "animweb/characters/monsters/imp/hands_combat/idle",
    locomotion_subwebs = { "hands_combat", "hands_relaxed" },
    reposition_types = { ["animweb/characters/monsters/imp/hands_combat/throws"] = "ANIMTYPE_THROW" },
    throw_runtime = require("eternal_throws"),
    throw_variants = { ["animweb/characters/monsters/imp/hands_throw/fastball_out"] = 2 },
    throw_nodes = {
      hangout_idle = "animweb/characters/monsters/imp/wallclimb_hangout/idle",
      angry = "animweb/characters/monsters/imp/hands_override/angry_rage",
      taunt = "animweb/characters/monsters/imp/hands_override/taunt_rage",
    },
    launch_events = { ae_launchItem = true },
    projectiles = {
      ["projectile/ai/imp/fireball"] = require("imp_fireball").edit.notHitscanInfo,
      ["projectile/ai/imp/fireball_fastball"] = require("imp_fireball_fastball").edit.notHitscanInfo,
    },
    throw_tag = "righthandindex1",
    character_height = 1.6 * UPM,
  },
  locomotion = { modes = { "ground", "perch" }, perch = { arrive_radius = 0.6096 * UPM, facings = 8 } },
  positionings = "imp_positionings",
  tables = {},
  tokens = "ai_tokens",
  damagestates = "imp_damagestates",
  blend_frames = 5,
  tags = "imp_tags",
  fk = "imp_fk",
  web = "imp_web",
  entity = "imp_entity",
  behavior = "imp_behavior",
  gore = "imp_gore",
  wound_pains = "imp_wound_pains",
  destructibles = "imp_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
