-- The damage-over-time declaration has the same threshold at every difficulty.
local status = require("prowler_cursed_status").edit
local weapons = require("combat").archetypes
local dot = require("prowler_cursed_dot").edit
local tuning = dot.damageParms.damageOverTime
local threshold = tuning.minHealthRequired[1].minHealthRequiredForDamage
for _, row in ipairs(tuning.minHealthRequired) do
  assert(row.minHealthRequiredForDamage == threshold)
end
assert(dot.minDamage.defaultValue == dot.maxDamage.defaultValue)
return {
  ["ai/demon/prowler_cursed"] = {
    damage = {
      "damage/ai/prowler_cursed/melee",
      "damage/ai/prowler_cursed/melee_teleport",
      "damage/ai/prowler_cursed/shadow_bolt_single",
      "damage/ai/prowler_cursed/shadow_bolt_multi",
    },
    alert = status.startUsingSound,
    removed = status.stopUsingSound,
    blocked_damage = weapons.rifle,
    kill_damage = weapons.melee,
    net_key = "prowler_curse",
    dot_damage = status.dotData.damage,
    dot_amount = dot.maxDamage.defaultValue,
    period = tuning.intervalMS / 1000,
    min_hp = threshold,
  },
}
