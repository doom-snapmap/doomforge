api = 1
-- The Tyrant's brain: DOOM Eternal's tyrantcombat FSM, its classes and its attack mechanics,
-- run by the Enemy SDK (scripts\lib\) on the Snapmap+ script API. Every Tyrant placed or spawned
-- from this mod's entityDef gets its own machine; the attack tokens are shared by every Tyrant of
-- the map. Pain, stagger and death clips stay the engine's.

require("enemy").bind("ai/demon/tyrant", require("tyrant_brain").new())

-- The bodies the Tyrant's glory kills play in its place (the generated table of doomforge.eternal.emit): Eternal's
-- copyTargetGore and ragdoll joint breaks, done by the Eternal library where this Snapmap+ has the calls.
local has_sync, sync = pcall(require, "tyrant_sync")
if has_sync then require("eternal_sync").bind(sync) end
