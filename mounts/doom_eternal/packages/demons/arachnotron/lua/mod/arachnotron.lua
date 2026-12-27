api = 1
-- The Arachnotron's brain: DOOM Eternal's arachnotroncombat FSM, its classes and its attack mechanics,
-- run by the Enemy SDK (scripts\lib\) on the Snapmap+ script API. Every Arachnotron placed or spawned
-- from this mod's entityDef gets its own machine; the attack tokens are shared by every demon of the
-- map. Pain, stagger and death clips stay the engine's.

require("enemy").bind("ai/demon/arachnotron", require("arachnotron_brain").new())

-- The bodies its glory kills play in its place (the generated table of doomforge.eternal.emit).
local has_sync, sync = pcall(require, "arachnotron_sync")
if has_sync then require("eternal_sync").bind(sync) end
