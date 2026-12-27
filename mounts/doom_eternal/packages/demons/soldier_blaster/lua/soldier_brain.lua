-- soldier_brain.lua: the Soldier as the Enemy SDK sees it. The brain itself is enemy_brain.lua;
-- this file names the Soldier's converted modules and the few facts no Eternal decl gives.

local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Soldier",
  graph = "plasmacombat",
  -- the converted Eternal decls the class library reads: the attack graph (the melee swipes), the default
  -- positioning parms (the one the plasma states name, plasma_object, is in the positionings module below), the AI
  -- component of slot 13 (aicomponent/soldier_blaster: the plasma slug) and the position-awareness component
  classes = { attackgraph = "soldier_attackgraph", positioning = "soldier_positioning",
              component = "soldier_component", position_awareness = "soldier_positionawareness" },
  attacks = "eternal_attacks",
  -- the facts the adapter reads (adapter_product.lua DEFAULT): its animWeb, the startingInventory in order
  -- (entitydef ai/fodder/soldier_base: item 0 the plasma rifle, equipped; item 1 the plasma slug, not shown)
  adapter = {
    web_prefix = "animweb/characters/monsters/soldier_blaster/",
    inventory = { "weapon/ai/soldier_blaster/plasma", "weapon/ai/soldier_blaster/plasma_slug" },
  },
  class_config = {
    -- every destNode of attackgraph/ai/soldier_blaster is rifle_combat/idle
    attack_dest = "animweb/characters/monsters/soldier_blaster/rifle_combat/idle",
    -- the animWeb subwebs that are locomotion: the rifle stances
    locomotion_subwebs = { "rifle_combat", "rifle_relaxed" },
  },
  tables = {},
  tokens = "ai_tokens",
  -- the damage-state graph: its TimeSincePain gates are the falter / pushback lockouts (enemy_brain B.pain_gates)
  damagestates = "soldier_damagestates",
  -- animweb/characters/monsters/soldier_blaster defaultBlendDuration 5 (frames of 1/30 s)
  blend_frames = 5,
  tags = "soldier_tags",
  fk = "soldier_fk",
  web = "soldier_web",
  entity = "soldier_entity",
  -- the positioning decls its graph names, by name (the brain pack's positionings module)
  positionings = "soldier_positionings",
  behavior = "soldier_behavior",
  gore = "soldier_gore",
  -- the pain each wound requests when it opens (the emitter writes it when one does: rules.gore.pains)
  wound_pains = "soldier_wound_pains",
  destructibles = "soldier_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
