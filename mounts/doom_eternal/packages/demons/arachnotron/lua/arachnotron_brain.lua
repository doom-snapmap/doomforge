-- arachnotron_brain.lua: the Arachnotron as the Enemy SDK sees it. The brain itself is enemy_brain.lua;
-- this file names the Arachnotron's converted modules and the few facts no Eternal decl gives.

local E = require("enemy_brain")
local B = setmetatable({}, { __index = E })
local UPM = require("units").UNITS_PER_METRE

B.SPEC = {
  name = "Arachnotron",
  graph = "arachnotroncombat",
  -- the converted Eternal decls the class library reads: the attack graph, the default and hangout positioning
  -- parms, the laser targeter (its pinpoint laser), the AI component (grenadeLauncherInfo, beamShotRange) and its
  -- position-awareness component (the pose sets Shared_Reposition chooses from)
  classes = { attackgraph = "arachnotron_attackgraph", positioning = "arachnotron_positioning",
              hangout = "arachnotron_positioning_hangout", targeting = "arachnotron_targeting",
              component = "arachnotron_component", position_awareness = "arachnotron_positionawareness" },
  attacks = "eternal_attacks",
  -- the facts the adapter reads (adapter_product.lua DEFAULT): its animWeb, the startingInventory in order (the
  -- brain's item indices 0..7 equip these; entitydef ai/heavy/arachnotron)
  adapter = {
    web_prefix = "animweb/characters/monsters/arachnotron/",
    inventory = { "weapon/ai/arachnotron/pulse_cannon", "ammo/ai/arachnotron/cannon_pulse_round",
                  "weapon/ai/arachnotron/beam_shot", "ammo/ai/arachnotron/beam_shot",
                  "weapon/ai/arachnotron/pulse_cannon_rapid_fire", "weapon/ai/arachnotron/pulse_cannon_hangout",
                  "weapon/ai/arachnotron/big_shot", "ammo/ai/arachnotron/big_shot_round" },
  },
  class_config = {
    -- the node an attack returns to when its attack-graph entry names only the clip: every destNode of
    -- attackgraph/ai/arachnotron is cannon_combat/idle
    attack_dest = "animweb/characters/monsters/arachnotron/cannon_combat/idle",
    -- animWeb subwebs that are locomotion (idle, walk, run, the stationary turns): the cannon stances
    locomotion_subwebs = { "cannon_combat", "cannon_relaxed" },
    -- the grenade: the component's own launch row of the grenade clips (md6Def arachnotron.md6: 24 rows, each naming
    -- its launcher tag), the first row's tag for the arc test before the clip plays (grenade_cycle frame 6), and the
    -- demon's height for the dodge box (entitydef ai/heavy/arachnotron clipModelInfo size z 2 m = 105 units)
    launch_events = { ae_arachnotron_LaunchGrenade = true },
    throw_tag = "grenade_left1",
    character_height = 2 * UPM,
  },
  -- the hangout (Eternal's wall and ceiling spots, Snapmap+'s perch mode): the cooldown is default_hangout's
  -- hangoutCooldownInSeconds, the arrival radius Eternal's (FUN_1407c96f0: 0.6096 m), the eight wall facings the
  -- wall_hangout turn clips cover
  locomotion = { modes = { "ground", "perch" },
                 perch = { arrive_radius = 0.6096 * UPM, facings = 8 } },
  tables = {},
  tokens = "ai_tokens",
  -- the damage-state graph: its TimeSincePain gates are the falter / pushback lockouts (enemy_brain B.pain_gates)
  damagestates = "arachnotron_damagestates",
  -- animweb/characters/monsters/arachnotron defaultBlendDuration 5 (frames of 1/30 s)
  blend_frames = 5,
  tags = "arachnotron_tags",
  fk = "arachnotron_fk",
  web = "arachnotron_web",
  entity = "arachnotron_entity",
  -- the positioning decls its graph names, by name (the brain pack's positionings module)
  positionings = "arachnotron_positionings",
  behavior = "arachnotron_behavior",
  gore = "arachnotron_gore",
  -- the pain each wound requests when it opens (the emitter writes it when one does: rules.gore.pains)
  wound_pains = "arachnotron_wound_pains",
  destructibles = "arachnotron_destructibles",
}

function B.new(opts) return E.new(B.SPEC, opts) end

return B
