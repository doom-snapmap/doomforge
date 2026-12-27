-- tyrant_brain.lua: the Tyrant as the Enemy SDK sees it. The brain itself is enemy_brain.lua;
-- this file names the Tyrant's converted modules and the facts only the Tyrant has.

local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })

B.SPEC = {
  name = "Tyrant",
  graph = "tyrantcombat",
  classes = { attackgraph = "tyrant_attackgraph", positioning = "tyrant_positioning",
              targeting = "tyrant_targeting", waveblast = "tyrant_waveblast",
              position_awareness = "tyrant_positionawareness" },
  attacks = "eternal_attacks",
  -- the Tyrant's facts the adapter reads (adapter_product.lua DEFAULT): its animWeb, the explosion's effect
  -- entity, the startingInventory in order (the brain's item indices 0..3 equip these)
  adapter = {
    web_prefix = "animweb/characters/monsters/tyrant/",
    explosion_fx = { ["ai/tyrant/seeker"] = "ai/superheavy/tyrant/wave_explosion" },
    inventory = { "weapon/ai/tyrant/rocket_base", "weapon/ai/tyrant/rocket_combo",
                  "weapon/ai/tyrant/rocket_rain", "weapon/ai/tyrant/rocket_damaged" },
  },
  -- the Tyrant's facts the class library reads (eternal_classes.lua DEFAULT_CFG)
  class_config = {
    rain_clip_T = 40.5797 / 30,             -- missle_mortar_into JKF_FIREPOINT frame / md6 30 fps (lead base)
    rain_launch_tag = "gunmain_part02_lf",  -- the FIREPOINT keyframe's joint
    seeker_tag = "seeker_source",
    beam_damage = { minRetriggerTimeInSeconds = 0.5, radius = 2.5 },   -- damage/ai/tyrant/big_beam
    -- the node an attack returns to when its attack-graph entry names only the clip (via): the combat idle
    -- the tyrantcombat Animation states return to
    attack_dest = "animweb/characters/monsters/tyrant/rocket_combat/idle",
    -- animWeb subwebs that are locomotion (idle, walk, run, the stationary turns)
    locomotion_subwebs = { "rocket_combat", "rocket_relaxed" },
  },
  -- the control tables the brain's splines name (rain and the six seeker splines)
  tables = { ["ai/tyrant_rain_1"] = "table_tyrant_rain_1",
             ["ai/tyrant_seeker_shallow"] = "table_tyrant_seeker_shallow",
             ["ai/tyrant_seeker_mid"] = "table_tyrant_seeker_mid",
             ["ai/tyrant_seeker_deep"] = "table_tyrant_seeker_deep" },
  tokens = "ai_tokens",
  -- the damage-state graph: its TimeSincePain gates are the falter / pushback lockouts (enemy_brain B.pain_gates)
  damagestates = "tyrant_damagestates",
  -- the default blend of Eternal's animweb/characters/monsters/tyrant (defaultBlendDuration 5, frames of 1/30 s):
  -- what a forced node that names no blend of its own is blended in over
  blend_frames = 5,
  tags = "tyrant_tags",
  fk = "tyrant_fk",
  -- the custom flags of Eternal's animWeb nodes (AW_CF_ATTACK, AW_CF_UNINTERRUPTIBLE: when a new attack may start)
  web = "tyrant_web",
  -- the keys of the Eternal entityDef the brain reads (the rear footstep tables)
  entity = "tyrant_entity",
  -- the positioning decls its graph names, by name (the brain pack's positionings module)
  positionings = "tyrant_positionings",
  -- the keys of the Eternal aiBehavior the brain reads (the recoil alias and its remappings by web node)
  behavior = "tyrant_behavior",
  -- the meshes each gore wound hides (the emitter's table from Eternal's baked wound masks)
  gore = "tyrant_gore",
  -- the pain each wound requests when it opens (the emitter writes it when one does: rules.gore.pains)
  wound_pains = "tyrant_wound_pains",
  -- the breakables the gore throws and their Eternal destructible decls (the emitter's table)
  destructibles = "tyrant_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

--- The control tables as the brain builds them (kept for the offline harness).
function B.tables(attacks) return E.tables(attacks, B.SPEC.tables) end

return B
