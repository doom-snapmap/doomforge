api = 1
-- The Soldier's brain: DOOM Eternal's plasmacombat FSM (the hellsoldier layer), its classes and its attack
-- mechanics, run by the Enemy SDK (scripts\lib\) on the Snapmap+ script API. Every Soldier placed or spawned
-- from this mod's entityDef gets its own machine; the attack tokens are shared by every demon of the map.
-- Pain, stagger and death clips stay the engine's.

require("enemy").bind("ai/demon/soldier", require("soldier_brain").new())

-- The bodies its glory kills play in its place (the generated table of doomforge.eternal.emit).
local has_sync, sync = pcall(require, "soldier_sync")
if has_sync then require("eternal_sync").bind(sync) end
