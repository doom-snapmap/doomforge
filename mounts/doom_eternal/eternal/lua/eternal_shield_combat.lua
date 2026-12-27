-- Persistent shield, combat stance, precision and muzzle-gated firing.
-- The default shield is the unnamed shieldDefinitions entry. Its charge
-- and animation state belong to the current machine, never the recipe.
local guard = require("eternal_guard")
local U = require("units").UNITS_PER_METRE
local val = require("fsm").val
local M = {}

-- A legacy attack graph may retain a previous model prefix. Rebase
-- only its node references, only onto states the actor web actually has.
local function actor_attacks(spec, graph)
  if not spec.attack_web_prefix then return graph end
  local prefix, web = spec.attack_web_prefix, require(spec.web)
  local known = {}
  for source, dest in pairs(web.exits) do known[source],known[dest] = true,true end
  local function bind(node)
    local result = {}
    for key, value in pairs(node) do
      if type(value) == "table" then value = bind(value)
      elseif (key=="viaNode" or key=="destNode" or key=="intoNode") and value:sub(1,#prefix)==prefix then
        value = spec.adapter.web_prefix .. value:sub(#prefix+1)
        assert(known[value], "attack missing from actor web " .. value)
      end
      result[key] = value
    end
    return result
  end
  return bind(graph)
end

function M.configure(cfg, spec, component)
  guard.configure(cfg, spec, component)
  cfg.attackgraph = actor_attacks(spec, cfg.attackgraph)
  if spec.armor then
    cfg.armor = require(spec.armor).edit
    cfg.armor_joints = {}
    for _, group in ipairs(cfg.armor.hitGroups) do
      cfg.armor_joints[assert(spec.armor_joints[group], "missing armored joint " .. group)] = true
    end
  end
  local row = assert(cfg.shields[""], "missing default shield")
  for _, def in ipairs(component.shieldDefinitions) do
    if (def.name or "") == "" then
      local edit = require(spec.shield_models[def.shieldDecl]).edit
      assert(not def.isDamageMaster, "multiple linked shields require the master's minimum health")
      row.maximum = def.takesDamage ~= false and edit.startingHealth or nil
      row.scales, row.pains = edit.damageScales, edit.passthroughPains
      row.emp, row.blast = edit.disableFromEMP, def.shieldExplodeDamage
      row.colors, row.overrides = def.shieldColorTable, component.damageBlockOverrides
      row.fail = def.shieldFailSound
    end
  end
  row.collections = {}
  for id, source in pairs(spec.shield_collections or {}) do
    row.collections[id] = require(source).edit
  end
  row.contact, row.activate = true, "FX_SHIELD_ACTIVATE"
  cfg.sound_substitutions, cfg.firing_additives = spec.sound_substitutions or {}, {}
  local behavior = require(spec.behavior).edit
  for key, target in pairs(spec.firing_additives or {}) do
    for _, info in ipairs(behavior.additiveAnimInfos or {}) do
      if target == info.key then cfg.firing_additives[key] = info.anim end
    end
    assert(cfg.firing_additives[key], "missing additive " .. key)
  end
end

local function distance(ctx)
  local t = ctx.A.enemy(ctx.e)
  if t then return ctx.A.distance(ctx.e, t) end
end

local function dot(axis, from, to)
  if not (axis and from and to) then return -1 end
  local x,y,z = to.x - from.x, to.y - from.y, (to.z or 0) - (from.z or 0)
  local n = math.sqrt(x*x + y*y + z*z)
  return n > 0 and (x*axis.x + y*axis.y + z*(axis.z or 0))/n or -1
end

local zero = {x=0,y=0,z=0}
local function facing(ctx)
  local A, e = ctx.A, ctx.e
  local t = A.enemy(e)
  if not t then return -1 end
  if not A.forward then return math.cos(math.rad(A.angle_to(e,t))) end
  return dot(A.forward(e), A.position(e), A.position(t))
end

local function collection(hit)
  if hit.damage_collection then return hit.damage_collection end
  local name = tostring(hit.damage_decl or hit.damage or ""):lower()
  if name:find("heatblast",1,true) or name:find("plasma_rifle_secondary_aoe",1,true) then
    return name:find("mastery",1,true) and "mastery_plasmagun_heatblast" or "mod_plasmagun_heatblast"
  end
  if name:find("microwave",1,true) then return "mod_plasmagun_microwavebeam" end
  if name:find("plasma",1,true) and not name:find("/ai/",1,true) then return "weapon_plasmagun" end
  if name:find("heavy_rifle",1,true) then return "weapon_heavycannon" end
  if name:find("manual_detonate",1,true) then return "mod_rocketlauncher_remotedetonate_all" end
  if name:find("heavy_cannon",1,true) then return "weapon_heavycannon" end
  local _, group = guard.weapon(name)
  return group
end

-- Direct names and child sets can overlap. For example, a heavy cannon hit
-- belongs to both its own rule and the later attacker-position collection.
-- Keep the component's ordering, with host family aliases as a fallback.
local function member(shield,hit,class,id,visiting)
  if id==class then return true end
  local source = shield.collections[id]
  if not source then return false end
  local name = tostring(hit.damage_decl or hit.damage or ""):lower():gsub("^mods/[^/]+/","")
  for _,decl in ipairs(source.damageDecls or {}) do
    if name==decl then return true end
  end
  if not source.childCollections then return false end
  visiting = visiting or {}
  if visiting[id] then return false end
  visiting[id] = true
  for _,child in ipairs(source.childCollections) do
    if member(shield,hit,class,child,visiting) then return true end
  end
  return false
end

-- Armor has its own hit groups, independent of whether the shield is up.
-- The host trace body id is -1 - joint. The SDK supplies just one contact,
-- so leave unlocated hits and multi-contact splash decisions to the engine.
local function armor_scale(cfg, row, m, e, hit)
  if not hit.location or hit.location >= 0 or not e.joints then return end
  if not m.mem.armor_joints then
    local joints = e:joints()
    if not joints then return end
    local ids = {}
    for _, joint in ipairs(joints) do
      if cfg.armor_joints[joint.name] then ids[-1-joint.index] = true end
    end
    m.mem.armor_joints = ids
  end
  if not m.mem.armor_joints[hit.location] then return end
  local name = tostring(hit.damage_decl or hit.damage or ""):lower():gsub("^mods/[^/]+/","")
  local class = hit.damage_collection
  if not class and not name:find("/ai/",1,true) then
    class = collection(hit)
    if not class and name:find("shotgun",1,true) then class = "weapon_shotgun" end
    if not class and name:find("pistol",1,true) then class = "weapon_pistol" end
    if not class and name:find("bfg",1,true) then class = "weapon_bfg" end
  end
  for _, decl in ipairs(cfg.armor.splashDamageDecls or {}) do if name == decl then return end end
  for _, id in ipairs(cfg.armor.damageDeclsOnlyScaleIfOnlyArmorHit or {}) do
    if member(row,hit,class,id) then return end
  end
  for _, id in ipairs(cfg.armor.damageDeclsOnlyScaleIfArmorClosestToDamageOrigin or {}) do
    if member(row,hit,class,id) then return end
  end
  for _, info in ipairs(cfg.armor.damageScales) do
    if member(row,hit,class,info.declCollection) then
      -- damageScale_t + 8, zero initialized by 141e12de0 and read at 1408fd500.
      if (info.scale or 0) == 0 then return false end
      return info.scale
    end
  end
end

-- idDamageParms fields are available through the short lived DamageView.
-- The server hook passes hit.scale separately, before the host charges HP.
local function amount(hit)
  if hit.amount then return hit.amount end
  local p = hit.parms
  if not p or not p.get then return 0 end
  return math.max(0, (tonumber(p:get("maxDamage")) or 0) * (hit.scale or 1))
end

local function blocks(A, e, hit, row)
  if not row.overrides then return guard.crosses(A, e, hit, row) end
  local class, kind = collection(hit), hit.block_type
  local damage = tostring(hit.damage_decl or hit.damage or ""):lower()
  if not kind then
    if damage:find("meathook",1,true) then kind = "MEATHOOK"
    elseif damage:find("melee",1,true) then kind = "MELEE"
    elseif damage:find("chainsaw",1,true) then kind = "CHAINSAW"
    elseif member(row,hit,class,"mod_rocketlauncher_remotedetonate_all") then kind = "PROXIMITY_FLARE" end
  end
  local chosen
  for _, rule in ipairs(row.overrides) do
    if rule.blockType == kind and (not rule.damageDecls or member(row,hit,class,rule.damageDecls)) then
      chosen = rule
      break
    end
  end
  if not chosen then return guard.crosses(A,e,hit,row) end
  local dir = hit.direction
  local cosine
  if dir and not chosen.useAttackerPosition then
    cosine = dot(A.forward(e),dir,zero)
  elseif hit.attacker then
    cosine = dot(A.forward(e),A.position(e),A.position(hit.attacker))
  else return false end
  return cosine + 1e-7 >= math.cos(math.rad(chosen.blockHalfAngleDegrees))
end

local function fraction(m)
  local s = guard.state(m)
  local row = s.enabled[""]
  if not row then return -1 end
  return row.maximum and (s.hp or row.maximum) / row.maximum or 1
end

local function visual(m,e,row)
  local tier, hp = row.attachment, fraction(m)
  for i, color in ipairs(row.colors or {}) do
    if color.value and hp <= color.value and i < #row.colors then
      tier = row.attachment .. "_tier_" .. (i-1)
      break
    end
  end
  if e.yaw and entity and entity.spawn then guard.show(m,e,row,tier) end
end

local function seen(ctx, secs)
  local t, A = ctx.A.enemy(ctx.e), ctx.A
  if not t then return false end
  if A.seen_within then return A.seen_within(ctx.e,t,secs) end
  if A.can_see(ctx.e,t) then return true end
  local last = ctx.m.mem.__last_seen
  return last ~= nil and ctx.m.now()-last <= secs
end

-- Check the current muzzle, not the orientation of the stance's root.
-- The source predicate uses a cosine (1407d7780) with a degree tolerance.
local function aimed(ctx,p)
  local e,A = ctx.e,ctx.A
  local t = A.enemy(e)
  if not t then return false end
  if A.tag_frame then
    local _,f = A.tag_frame(e,"muzzlereference")
    if f then return dot(f,A.position(e),A.position(t)) >= math.cos(math.rad(p.maxAngle)) end
  end
  if e.muzzle_on_target then return e:muzzle_on_target("firing") == true end
  return A.muzzle_on_target and A.muzzle_on_target(e,t) or false
end

function M.install(api, target)
  guard.install(api,target)
  local cfg,C,N,S = api.cfg,api.conditions,api.actions.snippets,api.actions.states
  local row = cfg.shields[""]
  cfg.shield_blocks = blocks
  if cfg.armor then
    cfg.armor_filter = function(m,e,hit) return armor_scale(cfg,row,m,e,hit) end
  end

  function api.activate_shield(m,e,name,recharge)
    local s = guard.state(m)
    api.set_shield(m,e,name,true)
    -- 1409a8f60. A non-master show without recharge floors stored HP
    -- at five. A freshly created shield starts at its declared maximum.
    if recharge or not s.hp then s.hp = row.maximum
    else s.hp = math.max(s.hp,5) end
    visual(m,e,row)
  end

  function api.recharge_shield(m,e,delta)
    local s = guard.state(m)
    if not row.maximum or not delta or not s.enabled[""] then return end
    s.hp = math.min(row.maximum,(s.hp or row.maximum) + delta*row.maximum)
    visual(m,e,row)
  end

  function cfg.shield_hit(m,e,hit,shield)
    local s, A = guard.state(m), m.adapter
    local class, n = collection(hit), amount(hit)
    local explode, broken = false, false
    for _, pass in ipairs(shield.pains or {}) do
      if member(shield,hit,class,pass.damageDeclCollection) then
        m.mem[pass.memoryKeyName] = true
        broken = true
      end
    end
    if shield.maximum then
      for _, scale in ipairs(shield.scales or {}) do
        if member(shield,hit,class,scale.damageCollection) then
          n, explode = n * scale.damageScale, scale.explode
          break
        end
      end
      s.hp = math.max(0,(s.hp or shield.maximum) - n)
      local damage = tostring(hit.damage_decl or hit.damage or ""):lower()
      local emp = hit.emp or damage:find("/emp",1,true) or damage:find("_emp",1,true)
      broken = broken or s.hp <= 0 or (shield.emp and emp)
    end
    if not broken then visual(m,e,shield); return end
    api.set_shield(m,e,"",false)
    if A.fx_condition then A.fx_condition(e, "FX_SHIELD_BREAK", true)
    elseif shield.fail then A.sound(e,shield.fail) end
    if explode and shield.blast then
      if cfg.overload_fx and A.fx_condition then A.fx_condition(e,cfg.overload_fx,true) end
      local pos = A.tag(e,shield.tag) or A.position(e)
      if weapon and weapon.radius_damage then weapon.radius_damage(pos,shield.blast,hit.attacker) end
    end
    -- Apply the blast before requesting a reaction. If the actor survived
    -- the host is free to prefer its own stronger pain.
    if A.wound_pain and A.alive(e) then A.wound_pain(e,"PAIN_INTERRUPT",math.max(n,1)) end
  end

  local interrupt = api.guard_interrupt
  function api.guard_interrupt(m,reaction)
    if reaction=="PAIN_TWITCH" or reaction=="PAIN_TWITCH_HEAVY" or reaction=="PAIN_NONE" then return end
    interrupt(m)
    local s = guard.state(m)
    s.enabled[""],s.current = nil,nil
  end

  N.idAISnippet_Shared_EnableShield = function(ctx,p)
    if not p.onlyIfSpawnedByPlayer or cfg.spawned_by_player then
      api.activate_shield(ctx.m,ctx.e,p.shieldName,p.shouldRecharge ~= false)
    end
  end
  C.idAICondition_Shared_ShouldActivateShield = function(ctx)
    return fraction(ctx.m) < 0 and not ctx.A.engine_pain(ctx.e)
  end

  -- Host geometry can enter a destination without crossing its via clip.
  -- The end of the raising state is the latest possible guard start.
  local anim = S.idShared_Animation
  S.idShared_Animation = setmetatable({exit=function(ctx,p)
    if anim.exit then anim.exit(ctx,p) end
    if p.viaNode == cfg.shield_raise and fraction(ctx.m)<0 and not ctx.A.engine_pain(ctx.e) then
      api.activate_shield(ctx.m,ctx.e,"",true)
    end
  end}, {__index=anim})

  -- Constructors 1420f8550, 1421d6a60. Only the range fields use metres.
  local function in_range(ctx,p,minimum)
    local d, scale = distance(ctx), U * cfg.role_scale
    return d and d >= (p.minDistance or minimum)*scale and d <= (p.maxDistance or 19.5072)*scale
  end
  C.OC_ShouldShieldCharge = function(ctx,p)
    local hp = fraction(ctx.m)
    return hp >= 0 and hp <= (p.maxShieldHealthFraction or 0.5) and in_range(ctx,p,4.8768)
           and "TRANSCODE_PERFORM_ACTION" or false
  end
  C.OC_ShouldHunkerDown = function(ctx,p)
    local hp = fraction(ctx.m)
    if hp < 0 or not distance(ctx) then return false end
    if hp >= (p.maxShieldHealthFraction or 0.5) then return "TRANSCODE_ACTION_FINISHED" end
    return in_range(ctx,p,9.7536) and "TRANSCODE_PERFORM_ACTION" or false
  end
  C.Shared_StateDurationExpired = function(ctx,p)
    return ctx.m:time_in_state(ctx.inst) > val(p.duration,5) and "TRANSCODE_DURATION_EXPIRED" or false
  end
  C.Shared_ShouldAbort = function(ctx,p)
    local d = distance(ctx)
    return d and (d <= p.enemyRange*U or facing(ctx)<p.enemyInMyFOVDot) and "TRANSCODE_STOP" or false
  end

  local function ready(ctx)
    local d, A, e = distance(ctx),ctx.A,ctx.e
    return d and d <= cfg.positioning.maxDistanceFromEnemy*cfg.role_scale and not A.trigger_pulled(e)
  end
  C.COMBAT_ShouldSightEnemy_PrecisionAim = function(ctx)
    local t = ctx.A.enemy(ctx.e)
    return t and ctx.m.mem.__sighted ~= t and ready(ctx) and
        C.idAICondition_Shared_TargetVisible(ctx,{}) and "TRANSCODE_SIGHTED_ENEMY" or false
  end
  C.OC_ShouldPrecisionAim = function(ctx)
    return ready(ctx) and facing(ctx)>=-1.19e-7 and seen(ctx,1) and "TRANSCODE_PERFORM_ACTION" or false
  end
  C.OC_EndPrecisionAim = function(ctx,p)
    local d = distance(ctx)
    if not d or not seen(ctx,2) or d > cfg.positioning.maxDistanceFromEnemy + 200 or
        (p.stopWhenTriggerReleased and not ctx.A.trigger_pulled(ctx.e) and
          not (ctx.A.waiting_first_burst and ctx.A.waiting_first_burst(ctx.e))) then
      return "TRANSCODE_ACTION_FINISHED"
    end
    return false
  end
  S.idOpenCombat_PrecisionAim = {
    enter = function(ctx,p)
      local A,e,t = ctx.A,ctx.e,ctx.A.enemy(ctx.e)
      ctx.m.mem.__sighted = t
      N.idAISnippet_Shared_SetFireMode(ctx,{fireMode="AIFIREMODE_HOLDFIRE"})
      if p.weaponInvIndex then A.equip(e,p.weaponInvIndex) end
      if A.recoil then A.recoil(e,p.recoilStrength or 0) end
      local seq = p.aimCycleAnims
      anim.enter(ctx,{stopsMovement=true,destinationNode=seq[ctx.m.random(#seq)]})
      if t then A.focus(e,t) end
      N.idAISnippet_Shared_SetFireMode(ctx,{fireMode="AIFIREMODE_FIREWHENREADY"})
    end,
    exit = function(ctx,p)
      N.idAISnippet_Shared_SetFireMode(ctx,{fireMode="AIFIREMODE_HOLDFIRE"})
      if p.weaponInvIndex then ctx.A.equip(ctx.e,0) end
      if ctx.A.recoil then ctx.A.recoil(ctx.e,1) end
    end,
  }

  S.idAlertCycle_Default = S.idShared_Default
  C.idAICondition_Shared_IsMuzzleAimedAtTarget = aimed
  N.idAISnippet_Shared_SetRequireMuzzleOnTarget = function(ctx,p)
    ctx.m.mem.__require_muzzle = p.requireMuzzleOnTarget == true
  end
  N.idAISnippet_Shared_PlayAdditiveAnim = function(ctx,p)
    local keys = p.animKeys
    local key = keys[ctx.m.random(#keys)]
    local mem = ctx.m.mem
    mem.__additives = mem.__additives or {}
    mem.__additives[key] = ctx.m.now()
    local alias = cfg.firing_additives[key]
    if alias and ctx.e.weapon_use then ctx.e:weapon_use("recoil:" .. alias) end
  end
  local stop = N.idAISnippet_Shared_StopAdditiveAnim
  N.idAISnippet_Shared_StopAdditiveAnim = function(ctx,p)
    stop(ctx,p)
    for _, key in ipairs(p.animKeys or {}) do
      if cfg.firing_additives[key] and not (ctx.m.mem.__additives or {})[key] and ctx.e.weapon_use then
        ctx.e:weapon_use("default")
      end
    end
  end
  local start = N.idAISnippet_Shared_StartSound
  N.idAISnippet_Shared_StartSound = function(ctx,p)
    if not p.shader then return start(ctx,p) end
    -- Unshipped loop requests use an explicitly selected, banked one-shot
    -- charge cue. A stop re-arms this window without starting a fresh sound.
    local event = cfg.sound_substitutions[p.shader]
    local mem = ctx.m.mem
    mem.__sound_cues = mem.__sound_cues or {}
    if event and not mem.__sound_cues[p.shader] then
      ctx.A.sound(ctx.e,event)
      mem.__sound_cues[p.shader] = true
    end
  end
  N.idAISnippet_Shared_StopSound = function(ctx,p)
    if ctx.m.mem.__sound_cues then ctx.m.mem.__sound_cues[p.shader] = nil end
  end
end

return M
