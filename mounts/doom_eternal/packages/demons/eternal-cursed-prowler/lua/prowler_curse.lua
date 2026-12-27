-- A curse belongs to a caster and one living recipient. SnapMap does not have
-- the Slayer's Blood Punch meter, so a direct fist hit spends its equivalent.
local UPM = require("units").UNITS_PER_METRE
local specs = require("prowler_curse_status")
local armor = require("prowler_cursed_curse").edit.curseArmorInfo
local modifiers = armor.armorBuffModifiers.params
local Curse = {}

-- The local start and end events of statuseffects/ai/prowler_curse use a
-- screen vignette with this linear RGB. Fall off toward the centre of the view.
function Curse.display()
  for def,spec in pairs(specs) do
    local marked
    on.hud_paint(spec.net_key,function(h)
      local p = player.local_player()
      local cursed = p and p:alive() and p:net_var(spec.net_key)
      if cursed and marked ~= p then
        p:play_sound(spec.alert)
        marked = p
      elseif marked and not cursed then
        if marked == p then p:play_sound(spec.removed) end
        marked = nil
      end
      if not cursed then return end
      local w, height = h.width, h.height
      local opts = {align="center",shadow=true,color={.5,1,.4,1}}
      h.text(w/2,height*.13,"CURSED   |   Melee the Cursed Prowler",opts)
      if ui.world_to_screen then
        for _,caster in ipairs(entity.all({def=def})) do
          if caster:alive() and caster:net_var(spec.net_key.."_slot") == p:slot() then
            local at = caster:position()
            local x,y,visible = ui.world_to_screen(at.x,at.y,at.z+2*UPM)
            if visible then h.text(x,y,"MELEE",opts) end
          end
        end
      end
      local size = math.max(1,math.min(w,height)/80)
      for i=0,11 do
        local x = i*size
        local color = {0,.533276975,.0930590034,.66*(1-i/12)^2}
        h.rect(0,x,w,size,color)
        h.rect(0,height-x-size,w,size,color)
        h.rect(x,0,size,height,color)
        h.rect(w-x-size,0,size,height,color)
      end
    end)
  end
end

local function scale(hit)
  local weapons = require("combat").archetypes
  local name = hit.damage_decl or hit.damage
  local collection
  if name == weapons.melee or name == weapons.heavy_melee then collection = "player_power_direct"
  elseif name == weapons.fire then collection = "equip_flamebelch" end
  for _,exception in ipairs(modifiers.buffOverrides) do
    if exception.damageDecls == collection then return exception.damageTakenScale end
  end
  return modifiers.damageTakenScale
end

function Curse.install(api)
  local active = {}
  local C = api.conditions
  C.idAICondition_Prowler_HasActiveCurse = function(ctx)
    return ctx.m.mem.__curse ~= nil
  end
  local bind = api.bind_guard
  function api.bind_guard(def,brains)
    if bind then bind(def,brains) end
    if net.is_client() then return end
    local spec = assert(specs[def])
    local key = spec.net_key
    local function clear(caster)
      local old = active[caster]
      if not old then return end
      active[caster] = nil
      old.m.mem.__curse = nil
      if caster:spawn_id() == old.source_id then caster:set_net_var(key.."_slot",nil) end
      for _,other in pairs(active) do
        if other.player == old.player and other.id == old.id then return end
      end
      if old.player:spawn_id() == old.id then old.player:set_net_var(key,false) end
    end
    local function end_status(e)
      clear(e)
      for caster,row in pairs(active) do
        if row.player == e then clear(caster) end
      end
    end
    local function bound(e)
      local brain = brains[e]
      if brain and brain.id == e:spawn_id() and e:alive() then return brain.m end
    end
    local attacks = {}
    for _,name in ipairs(spec.damage) do attacks[name] = true end
    on.after_damage(key,function(p,hit)
      if (hit.dealt or hit.amount or 0) <= 0 or not p:is_player() or not p:alive() then return end
      local caster = hit.attacker
      local m = bound(caster)
      if not m or active[caster] then return end
      local name = hit.damage_decl or hit.damage or ""
      if not attacks[name] and not attacks[name:gsub("^mods/[^/]+/","")] then return end
      local row = {player=p,id=p:spawn_id(),source_id=caster:spawn_id(),m=m,elapsed=0}
      active[caster], m.mem.__curse = row, row
      m.mem[armor.retreatMemoryKey] = 1
      caster:set_net_var(key.."_slot",p:slot())
      p:set_net_var(key,true)
    end)
    on.before_damage(key,function(e,hit)
      local row = active[e]
      if row and bound(e) == row.m and row.player:alive() then return scale(hit) end
    end)
    on.tick(key,function(dt)
      for caster,row in pairs(active) do
        local p = row.player
        if bound(caster) ~= row.m or p:spawn_id() ~= row.id or not p:alive() then
          clear(caster)
        else
          row.elapsed = row.elapsed + dt
          while row.elapsed >= spec.period and active[caster] == row do
            row.elapsed = row.elapsed - spec.period
            if (p:health() or 0) > spec.min_hp then
              p:damage(spec.dot_damage,caster,caster:position())
            end
          end
        end
      end
    end)
    on.kill(key,end_status)
    on.player_spawn(key,end_status)
    local stop = api.combat_stop
    function api.combat_stop(m,e,reason)
      clear(e)
      if stop then stop(m,e,reason) end
    end
  end
end
return Curse
