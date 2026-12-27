-- Shield component, damage-state SDPS entries and the behavior's friendlyToSpawn.
-- One campaign owner and its summoned actor, build 25216728. ShieldProtectingMe
-- (1407d8b70) tests a segment in the named attachment's local bounds.
local fsm = require("fsm")
local summon = require("eternal_summon")
local U = require("units").UNITS_PER_METRE
local val = fsm.val
local M = {}
local guarded = setmetatable({}, {__mode="k"})

local weapon = require("eternal_classes").weapon
M.weapon = weapon

function M.configure(cfg, spec, component)
  local behavior = spec.behavior and require(spec.behavior).edit or {}
  cfg.death_effects = behavior.damageBehaviors
  cfg.sound_hooks = {}
  local function sound(event)
    local replacement = (spec.sound_substitutions or {})[event]
    if replacement ~= nil then return replacement end
    return event
  end
  for _, hook in ipairs((behavior.soundInfo or {}).soundHooks or {}) do cfg.sound_hooks[hook.name] = sound(hook.soundEvent) end
  if not component or not component.shieldDefinitions then return end
  cfg.mitigation = {}
  for _, row in ipairs((behavior.damageBehaviors or {}).damageMitigationInfo or {}) do
    cfg.mitigation[row.name] = row.damageCollection
  end
  cfg.shields = {}
  cfg.deflect_sets = {}
  for _, set in ipairs(component.deflectAnimSets or {}) do
    if set.deflectAnims and set.deflectAnims[1] then cfg.deflect_sets[set.name] = set.deflectAnims end
  end
  local ignore = {}
  for _, decl in ipairs(component.ignoreProjectilesForDeflect or {}) do ignore[decl] = true end
  for _, row in ipairs(component.shieldDefinitions) do
    local edit = require(assert(spec.shield_models[row.shieldDecl])).edit
    local box = edit.clipModelInfo
    -- The default shield has no name field and uses the model's shield tag.
    cfg.shields[row.name or ""] = { tag = row.bindTagName or "shield", size = box.size, offset = box.offset,
      impacts = edit.impactMappings,
      ignore = row.neverHide and ignore or nil,
      attachment = (spec.shield_attachments or {})[row.shieldDecl] and row.shieldDecl,
      start = sound(row.shieldOnSound or component.shieldOnSound), impact = sound(row.shieldDamageSound),
      category = row.neverHide and "DEFLECT" or "SHIELD" }
  end
  cfg.counters = {}
  local graph = require(spec.damagestates).edit
  local nodes = {}
  for _, sub in ipairs(graph.subGraphs or {}) do
    for _, node in ipairs(sub.params.nodes or {}) do
      nodes[node.params.name] = node.params
    end
  end
  for _, link in ipairs(graph.links or {}) do
    local p = link.params
    if p.startNode == "not_injured" then
      for _, condition in ipairs(p.conditions or {}) do
        if condition.class == "idAIDamageState_LinkCondition_SDPS" then
          for _, entry in ipairs(condition.params.entries or {}) do
            if entry.totalDamageNeeded and (entry.bucketType == "PAIN_FALTER" or entry.bucketType == "PAIN_PUSHBACK") then
              local node = nodes[p.endNode] or {}
              local row = {bucketType=entry.bucketType,totalDamageNeeded=entry.totalDamageNeeded,
                reentry=val(entry.overrideMinReEnterSeconds or node.minReEnterSeconds,0), waits={}}
              for _, gate in ipairs(node.conditions or {}) do
                if gate.class == "idAIDamageState_LinkCondition_TimeSincePain" then
                  row.waits[gate.params.painType] = gate.params.timeInSeconds
                end
              end
              for _, collection in ipairs(entry.damageCollections or {}) do cfg.counters[collection] = row end
              for _, decl in ipairs(entry.damageDecls or {}) do cfg.counters[decl] = row end
            end
          end
        end
      end
    end
  end
end

local function shield_state(m)
  local s = m.mem.__shield
  if not s then
    s = { enabled = {}, hits = {}, suppressed = {}, mitigation = {} }
    m.mem.__shield = s
  end
  return s
end

local function hide(s)
  local prop = s.prop
  s.prop = nil
  if prop and prop.entity:spawn_id() == prop.id then prop.entity:remove() end
end

local function show(m, e, row, attachment)
  if not row or not row.attachment then return end
  local s = shield_state(m)
  attachment = attachment or row.attachment
  if s.prop and s.prop.name == attachment and s.prop.entity:spawn_id() == s.prop.id then return end
  hide(s)
  local pos = m.adapter.tag(e,row.tag)
  if not pos then return end
  local prop = entity.spawn(attachment,pos,e:yaw())
  if not prop then return end
  if not prop:bind_to_tag(e,row.tag,true) then prop:remove(); return end
  s.prop = {entity=prop,id=prop:spawn_id(),name=attachment}
end

local function allowed(m, key)
  local op = m.features[key]
  return op ~= "DISALLOW" and op ~= "SUPPRESS" and not shield_state(m).suppressed[key]
end

local function active(m, name)
  local s = shield_state(m)
  return s.enabled[name] ~= nil and allowed(m, s.enabled[name].category)
end

-- FUN_1407d8ab0 compares the named shield's +0xd18 strictly against
-- now minus secondsInPast. FUN_1420f2cd0 initializes the interval to 1 s.
function M.damaged(m, p)
  local s = shield_state(m)
  local t = s.hits[p.shieldName or s.current]
  return t ~= nil and t > m.now() - val(p.secondsInPast, 1)
end

local function center(A, e)
  local p = A.position(e)
  if not p or not e.bounds then return p end
  local lo, hi = e:bounds()
  if not lo or not hi then return p end
  return {x=p.x+(lo.x+hi.x)/2,y=p.y+(lo.y+hi.y)/2,z=p.z+(lo.z+hi.z)/2}
end

local function crosses(A, e, hit, shield)
  local pos = (shield.contact and hit.point) or center(A,e)
  if not pos then return false end
  local delta, limit = hit.direction, math.huge
  if delta then
    delta = {x=-delta.x,y=-delta.y,z=-(delta.z or 0)}
  elseif hit.attacker then
    local other = center(A,hit.attacker)
    if not other then return false end
    delta, limit = {x=other.x-pos.x,y=other.y-pos.y,z=other.z-pos.z}, 1
  end
  if not delta or (delta.x==0 and delta.y==0 and delta.z==0) then return false end
  local origin,f,l,u = A.tag_frame(e,shield.tag)
  if not origin or not f or not l or not u then return false end
  -- Slab clipping is equivalent to the separating-axis test at 140369980.
  -- Host mapping: the local box stands on its offset, centered in x and y.
  local enter = 0
  local function slab(axis,key)
    local p = axis.x*(pos.x-origin.x)+axis.y*(pos.y-origin.y)+axis.z*(pos.z-origin.z)
    local d = axis.x*delta.x+axis.y*delta.y+axis.z*delta.z
    local width = shield.size[key]*U
    local lo = (shield.offset[key] or 0)*U - (key=="z" and 0 or width/2)
    local hi = lo+width
    if math.abs(d)<1e-8 then return p>=lo and p<=hi end
    local a,b = (lo-p)/d,(hi-p)/d
    enter,limit = math.max(enter,math.min(a,b)),math.min(limit,math.max(a,b))
    return enter<=limit
  end
  if not (slab(f,"x") and slab(l,"y") and slab(u,"z")) then return false end
  -- A deflector can enclose the actor's center. Filter outgoing rays there.
  return enter>0 or f.x*delta.x+f.y*delta.y+f.z*delta.z>0
end

-- The host reports a damage decl, not the original projectile's ancestry.
-- Prefer a matching family and use the base bullet for unclassified hitscan.
local function impact(A, e, shield, damage)
  if not shield.impacts then return end
  local id = type(damage) == "string" and damage:lower():gsub("_", "") or ""
  local effect
  for _, row in ipairs(shield.impacts) do
    local family = row.projectileDecl:match("[^/]+$"):gsub("_", "")
    if id:find(family, 1, true) then effect = row.fxEntDef; break end
    if family == "bullet" then effect = row.fxEntDef end
  end
  if effect then
    local pos = A.tag(e, shield.tag)
    if pos then
      local h = A.play_effect(effect, pos)
      if h then after(0.65, function() A.stop_effect(h) end) end
    end
  end
end

local function shield_guard(m, e, hit, cfg)
  local A, s = m.adapter, shield_state(m)
  if m.stopped or not hit or hit.attacker == e or not A.alive(e) then return end
  local damage = hit.damage_decl or hit.damage
  local mitigation = s.mitigation[hit.damage_collection or damage]
  if mitigation and hit.attacker and (mitigation == true or
      (mitigation.entity == hit.attacker and mitigation.id == A.generation(hit.attacker))) then return false end
  if A.engine_pain(e) or s.counter then return end
  local projectile = hit.projectile_decl
  if not projectile and hit.inflictor and hit.inflictor.definition then
    projectile = hit.inflictor:definition()
  end
  -- The host supplies gunfire on before_damage. Notify the graph even when
  -- the first shot found no active shield. Only an active collider cancels it.
  if cfg and hit.attacker and hit.attacker == A.enemy(e) and allowed(m, "DEFLECT") then
    local t = hit.attacker
    local w = t.active_weapon and weapon(t:active_weapon()) or weapon(damage)
    if w then
      for _, row in pairs(cfg.shields) do
        if row.category == "DEFLECT" and not (row.ignore and row.ignore[projectile])
            and crosses(A, e, hit, row) then
          m:remember("gunfire", {attacker=t})
          m:remember("fsm_event", {code="TRANSCODE_GUNFIRE"})
          break
        end
      end
    end
  end
  local name = s.current
  if not active(m, name) then
    for candidate in pairs(s.enabled) do
      if active(m,candidate) then name = candidate; break end
    end
  end
  if not active(m, name) then return end
  local shield = s.enabled[name]
  if shield.ignore and shield.ignore[projectile] then return end
  local blocks = cfg and cfg.shield_blocks or crosses
  if not blocks(A, e, hit, shield) then return end
  s.hits[name] = m.now()
  s.last_block = damage
  s.last_attacker = hit.attacker
  impact(A, e, shield, damage)
  if shield.impact then A.sound(e, shield.impact) end
  if cfg and cfg.shield_hit then cfg.shield_hit(m, e, hit, shield) end
  return false
end

function M.guard(m, e, hit, cfg)
  local blocked = shield_guard(m,e,hit,cfg)
  if blocked == false then return false end
  if cfg and cfg.armor_filter and not m.stopped and hit and hit.attacker ~= e and m.adapter.alive(e) then
    return cfg.armor_filter(m,e,hit)
  end
end

local function throw(m, e, args, cfg, target)
  local tag, decl, A = args[1], args[2], m.adapter
  local mod = (cfg.projectiles or {})[decl]
  if not mod or not target then return end
  local start, aim = A.tag(e, tag), center(A,target)
  if not start or not aim then return end
  local dx, dy, dz = aim.x - start.x, aim.y - start.y, aim.z - start.z
  local length = math.sqrt(dx*dx + dy*dy + dz*dz)
  if length == 0 then return end
  local info = require(mod).edit.notHitscanInfo
  local pick = m.mem.__attack_in_progress and m.mem.__current_attack
  local attack = pick and pick.attack
  if attack and attack.leadTarget and attack.projDecl == decl and A.predict then
    local current = A.position(target)
    local future = A.predict(target, length / (info.speed.defaultValue * U), start)
    if current and future then
      dx, dy, dz = dx+future.x-current.x, dy+future.y-current.y, dz+future.z-current.z
      length = math.sqrt(dx*dx + dy*dy + dz*dz)
      if length == 0 then return end
    end
  end
  local scale = info.speed.defaultValue * U / length
  local projectile = A.launch(e, decl, tag, {x=dx*scale, y=dy*scale, z=dz*scale})
  if projectile and info.physicsProperties.motionProperties.gravityFactor == 0 then
    A.projectile_gravity(projectile, 0)
  end
end

M.crosses, M.show, M.state = crosses, show, shield_state

function M.install(api, target)
  local cfg, C, N, S = api.cfg, api.conditions, api.actions.snippets, api.actions.states
  require("eternal_guard_queries").install(api,target)
  local function toggle(m, e, name, enable)
    local s = shield_state(m)
    if not name or name == "" then name = s.current or "" end
    local row = cfg.shields and cfg.shields[name]
    if not row then return end
    if enable then
      if not s.enabled[name] then
        if row.activate and m.adapter.fx_condition then m.adapter.fx_condition(e, row.activate, true)
        elseif row.start then m.adapter.sound(e, row.start) end
      end
      s.enabled[name], s.current = row, name
      guarded[e] = {m=m,id=m.adapter.generation(e)}
    else
      s.enabled[name] = nil
      if name == s.current then s.current = next(s.enabled) end
      if row.attachment then hide(s) end
      if not s.current then guarded[e] = nil end
    end
  end

  api.set_shield = toggle
  N.idAISnippet_Shared_EnableShield = function(ctx, p) toggle(ctx.m, ctx.e, p.shieldName, true) end
  N.idAISnippet_Shared_DisableShield = function(ctx, p) toggle(ctx.m, ctx.e, p.shieldName, false) end
  C.idAICondition_Shared_ShieldActive = function(ctx, p)
    return active(ctx.m, p.shieldName or shield_state(ctx.m).current)
  end
  C.idAICondition_Shared_ShieldDamaged = function(ctx, p) return M.damaged(ctx.m, p) end
  C.idAICondition_Shared_ShieldProtectingMe = function(ctx, p)
    local t = target(ctx)
    local name = p.shieldName or shield_state(ctx.m).current
    return active(ctx.m, name) and (not t or crosses(ctx.A, ctx.e, {attacker=t}, cfg.shields[name]))
  end
  C.idAICondition_Shared_IsFeatureAllowed = function(ctx, p) return allowed(ctx.m, p.featureCategory) end
  C.idAICondition_Shared_IsSummonedEntityAlive = function(ctx) return summon.alive(ctx.m) end
  C.idAICondition_Shared_TimersRequired = function(ctx, p) return ctx.m:timers_ok(p.timers_required) end
  C.idAICondition_Shared_DistanceToEnemy = function(ctx, p)
    local t, r = target(ctx), p.distanceRange or {}
    if not t then return false end
    local d = ctx.A.distance(ctx.e, t)/U
    return d >= (r.minRange or 0) and d <= (r.maxRange or math.huge)
  end
  N.idAISnippet_Shared_ConditionalSnippets = function(ctx, p)
    if ctx.m:check_conditions(ctx, p.conditions) then ctx.m:run_snippets(ctx, p.snippets) end
  end
  N.idAISnippet_Shared_SetIOKey = function(ctx, p)
    ctx.m.io_keys = ctx.m.io_keys or {}
    ctx.m.io_keys[p.keyName] = p.keyValue or 0
  end
  C.idAICondition_Shared_HasIOKey = function(ctx, p)
    local n = (ctx.m.io_keys or {})[p.keyName] or 0
    local expected = p.keyValue or 1
    return n == expected or (p.acceptGreaterThan ~= false and n > expected)
  end
  N.idAISnippet_Shared_SetAnimwebScalar = function(ctx,p)
    ctx.A.anim_variable(ctx.e, p.scalarName, val(p.value, 1))
  end
  N.idAISnippet_Shared_FocusOnActionTarget = function(ctx)
    local t = target(ctx)
    if t then ctx.A.focus(ctx.e, t) end
  end
  N.idAISnippet_Shared_SetActionTargetToSlayer = function(ctx)
    local t = ctx.A.enemy(ctx.e)
    if t and ctx.A.is_player(t) then ctx.m.mem.__action_target = t end
  end
  N.idAISnippet_Shared_ForceAwareness = function(ctx)
    local t = target(ctx)
    if t then ctx.A.set_enemy(ctx.e, t) end
  end
  C.idAICondition_Shared_TargetBehaviorType = function(ctx,p)
    local t = target(ctx)
    local g = t and guarded[t]
    local up = g and g.id == ctx.A.generation(t) and active(g.m, shield_state(g.m).current)
    return t ~= nil and (p.exclude ~= "SHIELDED" or not up)
  end
  S.idAlertCycle_Pain = { finished = function(ctx) return not ctx.A.engine_pain(ctx.e) end }
  S.idShared_Idle = S.idShared_IdleStage
  S.idShared_MoveTo = S.idShared_Reposition
  S.idShared_MoveTowardEntity = S.idShared_MoveTowardEnemy
  N.idAISnippet_Shared_Explode = function(ctx) return ctx.e:detonate() end
  N.idAISnippet_Shared_AddDeltaCorrectionCategory = function(ctx,p)
    local mem = ctx.m.mem
    mem.__delta_categories = mem.__delta_categories or {}
    for key in (p.deltaCorrectionCategory or ""):gmatch("%S+") do mem.__delta_categories[key] = true end
    local t = target(ctx)
    if t then ctx.A.focus(ctx.e,t) end
  end
  N.idAISnippet_Shared_SetMoveCycleAnims = function(ctx,p)
    local gait = ctx.m.mem.__gait
    for _, cycle in ipairs(p.moveCycleAnims or {}) do
      if not cycle.walkstate or cycle.walkstate == gait then
        ctx.A.animation_state(ctx.e,cycle.anim)
        return
      end
    end
    if not p.moveCycleAnims then ctx.A.animation_state(ctx.e,cfg.attack_dest) end
  end
  N.idAISnippet_Shared_MitigateDamage = function(ctx,p)
    local s = shield_state(ctx.m)
    local collection = (cfg.mitigation or {})[p.damageMitigationName]
    if not collection then return end
    local t = target(ctx)
    if p.stop then s.mitigation[collection] = nil
    elseif p.usePotentialTargets then s.mitigation[collection] = true
    elseif p.useActionTarget ~= false and t then s.mitigation[collection] = {entity=t,id=ctx.A.generation(t)} end
  end
  -- Only a matching host damage event can report these source-specific attacks.
  local function attacking(id)
    return function(ctx)
      local s = shield_state(ctx.m)
      return type(s.last_block) == "string" and s.last_block:find(id,1,true) ~= nil and s.last_attacker == target(ctx)
    end
  end
  local function blocked(id)
    return function(ctx)
      local s = shield_state(ctx.m)
      if type(s.last_block) == "string" and s.last_block:find(id,1,true) then
        ctx.m:remember("blocked", {damage=s.last_block,attacker=s.last_attacker})
        s.last_block, s.last_attacker = nil, nil
      end
    end
  end
  C.idAICondition_Shared_IsSlayerAttackingMeWithBloodPunch = attacking("blood_punch")
  C.idAICondition_Shared_IsSlayerAttackingMeWithCrucible = attacking("crucible")
  C.idAICondition_Shared_IsSlayerAttackingMeWithDestroyer = attacking("destroyer")
  C.idAICondition_Shared_IsSlayerAttackingMeWithMicrowave = attacking("microwave")
  N.idAISnippet_Shared_OnBlockedBloodPunch = blocked("blood_punch")
  N.idAISnippet_Shared_OnBlockedCrucible = blocked("crucible")
  N.idAISnippet_Shared_OnBlockedDestroyer = blocked("destroyer")
  N.idAISnippet_Shared_OnBlockedMicrowave = blocked("microwave")
  N.idAISnippet_Shared_StartSound = function(ctx, p)
    local event = cfg.sound_hooks[p.soundHookName]
    if event then ctx.A.sound(ctx.e, event) end
  end

  function api.guard_interrupt(m)
    local s = shield_state(m)
    hide(s)
    s.counter, s.suppressed, s.mitigation = nil, {}, {}
  end
  function api.combat_stop(m,e,reason)
    api.guard_interrupt(m)
    guarded[e] = nil
    local effects = cfg.death_effects
    if reason ~= "death" or not effects then return end
    local id = m.adapter.generation(e)
    local function later(ms, fn)
      after((ms or 0)/1000, function()
        if e:spawn_id() == id then fn() end
      end)
    end
    for _, row in ipairs(effects.breakConstraintsOnDeath or {}) do
      -- The host names a converted hinge by its child joint, just as on
      -- the replacement body used for a sync kill.
      later(row.breakDelayMS, function()
        require("eternal_sync").route(e, {"breakConstraint", row.constraintName})
      end)
    end
    for _, row in ipairs(effects.hideMeshesOnDeath or {}) do
      later(row.hideDelayMS, function() e:set_surface_visible(row.meshName, false) end)
    end
    local dropped = false
    for _, row in ipairs(effects.hideEquipSlotItemsOnDeath or {}) do
      later(row.hideDelayMS, function()
        e:run_event("hideAttachment", row.equipSlot:gsub("^EQUIP_", ""):lower())
        if row.drop and not dropped then
          dropped = true
          e:run_event("dropWeapons")
        end
      end)
    end
  end
  if cfg.draw_shots then
    function api.hand_shot(m, e, hand)
      local shot = cfg.draw_shots[hand]
      local A = m.adapter
      local victim = A.enemy(e)
      if not shot or not victim then return end
      local muzzle = A.tag(e, shot.tag)
      local target, forward = A.position(victim), A.forward(e)
      if not muzzle or not target then return end
      -- A close target can be inside the reach of the barrel. Start behind
      -- it in that case so the cone never shoots back through the weapon.
      local function beyond(p)
        return forward and (target.x-p.x)*forward.x + (target.y-p.y)*forward.y <= 0
      end
      if beyond(muzzle) then
        muzzle = A.tag(e, hand)
        if beyond(muzzle) then muzzle = center(A, e) end
      end
      -- The entity form uses the engine's current world bounds center,
      -- even when script reflection cannot supply local bounds.
      if muzzle then e:fire(shot.projectile, muzzle, victim, shot.spread) end
    end
  end
  function api.combat_frame(m, e, event, args)
    local s = shield_state(m)
    -- Older converted layers put event metadata before the command operands.
    -- In particular, a disabled show must never be interpreted as a hide.
    if args[1] and type(args[1]) == "string" and args[1]:match("^ANIM_EVENT_FLAG_") then
      if args[1]:find("ANIM_EVENT_FLAG_DISABLED",1,true) then return true end
      args = {table.unpack(args, 2)}
    end
    if event == "ae_soundTagTracking" then
      -- The host sound event follows its owner. It cannot track an individual animated tag.
      m.adapter.sound(e, args[1])
    elseif event == "ae_featureCategory" then
      local key, op = args[1], args[2]
      if op == "SUPPRESS" or op == "UNSUPPRESS" then
        s.suppressed[key] = op == "SUPPRESS" or nil
        if args[3] == "counter" then s.counter = op == "SUPPRESS" and {} or nil end
      else m.features[key] = op end
    elseif event == "ae_showShieldAttachment" then
      -- The bool is rechargeShield, not visibility (registration 14029f560).
      local name = args[2] or ""
      if api.activate_shield then api.activate_shield(m, e, name, tonumber(args[1]) == 1)
      else show(m, e, (cfg.shields or {})[name]) end
    elseif event == "ae_rechargeShield" and api.recharge_shield then
      api.recharge_shield(m, e, tonumber(args[1]))
    elseif event == "ae_hideShieldAttachment" then
      if api.activate_shield then toggle(m, e, args[1], false)
      else
        local row = (cfg.shields or {})[args[1]]
        if not args[1] or args[1] == "" or (row and s.prop and s.prop.name == row.attachment) then hide(s) end
      end
    elseif event == "ae_detonateSelf" then e:detonate()
    elseif event == "ae_spawnSomething" then
      summon.spawn(m, e, cfg.summon, target({m=m,e=e,A=m.adapter}))
    elseif event == "ae_throwProjectile" then
      throw(m,e,args,cfg,target({m=m,e=e,A=m.adapter}))
    else return false end
    return true
  end
  if cfg.shields then
    -- An immediate state's on-enter IO assignments select the child branch.
    -- CanUse looks ahead before the transition is committed. Preview only
    -- the assignments, then restore the original map even for a refused link.
    local can_use = C.Shared_CanUse
    C.Shared_CanUse = function(ctx, p, link)
      local prior, preview = ctx.m.io_keys
      for _, action in ipairs((ctx.state.params or {}).onEnterSnippets or {}) do
        if action.class == "idAISnippet_Shared_SetIOKey" and not action.disabled then
          preview = preview or setmetatable({}, {__index=prior})
          preview[action.params.keyName] = action.params.keyValue or 0
        end
      end
      if not preview then return can_use(ctx, p, link) end
      ctx.m.io_keys = preview
      local result = can_use(ctx, p, link)
      ctx.m.io_keys = prior
      return result
    end
    local dodge = C.Shared_ShouldDeflectProjectile
    C.Shared_ShouldDeflectProjectile = function(ctx, p)
      if not p.setName or not (cfg.deflect_sets or {})[p.setName] then
        return dodge and dodge(ctx, p) or false
      end
      if not allowed(ctx.m, "DEFLECT") then return false end
      if p.hitscan then
        local recent, event = ctx.m:event_since("gunfire", cfg.fsm_event_seconds)
        if not recent or event.data.attacker ~= target(ctx) then return false end
        if not ctx.probe then ctx.m:consume("gunfire") end
        return "TRANSCODE_YES"
      end
      -- A named set supplies the clip in the destination state. Reuse the
      -- incoming trajectory test with this transition's character bounds.
      return dodge(ctx, {ignoreAnimation=true, characterBounds=p.characterBounds})
    end
    function api.bind_guard(def, brains)
      if cfg.summon then summon.bind_timeout(def, brains) end
      on.before_damage("guard/" .. def, function(e, hit)
        local b = brains[e]
        if b and require("enemy").state(e) then return M.guard(b.m, e, hit, cfg) end
      end)
    end
    function api.damage(m, e, hit)
      local window = shield_state(m).counter
      if not window or not hit or (hit.amount or 0) <= 0 then return end
      local decl = hit.damage_decl or hit.damage
      local _, collection = weapon(decl)
      local row = cfg.counters[decl] or cfg.counters[hit.damage_collection] or cfg.counters[collection]
      if not row then return end
      window[row] = (window[row] or 0) + hit.amount
      if window[row] >= row.totalDamageNeeded and not window.triggered then
        for _, prev in ipairs(m.pain_history or {}) do
          local wait = prev.reaction == row.bucketType and row.reentry or (row.waits or {})[prev.reaction]
          if wait and m.now() - prev.t < wait then return end
        end
        window.triggered = m.adapter.wound_pain(e, row.bucketType, window[row]) == true
      end
    end
  end
end

return M
