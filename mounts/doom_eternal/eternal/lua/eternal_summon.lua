-- Campaign friendlyToSpawn, one observed behavior and three retained event rows.
-- The graph tests a live reference (25216728 FUN_1407d7bd0). Keep its generation.
local M = {}
local owners = setmetatable({}, {__mode="k"})
local despawn = {}
local effects = {}

-- Profiles come from spawnSettings and the model's hit-test groups. Damage traces
-- are only available in the synchronous callback, including the killing shot.
local impacts = { PW_DB_SHOTGUN="double_barrel", PW_SHOTGUN="shotgun", PW_BALLISTA="gauss_rifle",
                  PW_HEAVY_CANNON="heavy_cannon", PW_CHAINGUN="heavy_cannon" }

-- func/fx has no encounter to retire it. Let the one-second arrival and the
-- longest trails finish, then release only this generation of the emitter.
local function burst(play, effect, point, normal)
  if not point then return end
  local h = play(effect, point, normal)
  if not h then return end
  local id = h:spawn_id()
  after(2, function()
    if h:exists() and h:spawn_id() == id then render.stop_effect(h) end
  end)
end

function M.effects(profile)
  if net and net.is_client and net.is_client() then return end
  local def = profile.definition
  effects[def] = profile
  if not profile.shots then return end
  on.after_damage("summon_impact/" .. def, function(e, hit)
    if not hit.point or e:definition() ~= def then return end
    local damage = hit.damage or ""
    if damage:find("splash") or damage:find("detonate") then return end
    local weapon = require("eternal_guard").weapon(damage)
    local family = impacts[weapon]
    if not family and damage:find("pistol") then family = "heavy_cannon" end
    local effect = profile.shots[family]
    if effect then burst(render.play_effect, effect, hit.point, hit.normal) end
  end)
end

function M.alive(m)
  local ref = m.mem.__summoned
  return ref ~= nil and ref.entity:spawn_id() == ref.id and ref.entity:alive() == true
end

function M.spawn(m, owner, profile, target)
  if not profile or M.alive(m) or m.stopped or not owner:alive() then return end
  local child, reason = owner:summon(profile.definition, profile.tag, false, false)
  if not child then return nil, reason end
  local sdk = require("enemy")
  if not sdk.own(owner, child, target) then
    child:remove()
    return nil, "The summoned actor could not be registered with its owner."
  end
  m.mem.__summoned = { entity = child, id = child:spawn_id() }
  owners[child] = {entity=owner, owner_id=owner:spawn_id(), id=child:spawn_id()}
  m:timer_set("spawned_something")
  if target and target:alive() then child:set_enemy(target) end
  return child
end

function M.owner(child)
  local r = owners[child]
  if r and r.id == child:spawn_id() and r.owner_id == r.entity:spawn_id() then return r.entity end
end

-- 25216728: 140730df0 compares the child's stored owner, then posts the
-- timeout event with delay 1000 (1417fafc0 converts milliseconds to ticks).
-- Install before enemy.bind registers its recursive death cleanup. Ordinary
-- removal/reset still goes through that cleanup without a grace period.
function M.bind_timeout(def, brains)
  on.death(def, function(owner)
    local brain = brains[owner]
    if not brain or not M.alive(brain.m) then return end
    local ref = brain.m.mem.__summoned
    local child, id = ref.entity, ref.id
    if M.owner(child) ~= owner then return end
    local sdk = require("enemy")
    if sdk.phase.busy(child) then return end
    local detached = false
    local function timeout()
      if not detached or child:spawn_id() ~= id or not child:alive() then return end
      if sdk.phase.busy(child) then after(0, timeout); return end
      local play = despawn[child:definition()]
      if play then play(child) end
      owners[child] = nil
      child:remove()
    end
    if after(1, timeout) then detached = sdk.disown(owner, child) end
  end)
end

function M.bind(definition, spec)
  local brain = require("enemy_brain").new(spec)
  brain.helper = true
  local hooks = brain.classes.cfg.sound_hooks
  local spawn, death = brain.spawn, brain.death
  if hooks.despawn then
    despawn[definition] = function(e) brain.A.sound(e, hooks.despawn) end
  end
  function brain.spawn(e)
    local machine = spawn(e)
    local profile = effects[definition]
    if profile and profile.spawn then burst(brain.A.play_effect, profile.spawn, brain.A.position(e)) end
    if hooks.spawn then brain.A.sound(e, hooks.spawn) end
    return machine
  end
  function brain.death(e)
    death(e)
    if hooks.killed then brain.A.sound(e, hooks.killed) end
  end
  return require("enemy").bind(definition, brain)
end

return M
