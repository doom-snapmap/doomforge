-- Run the actor's combat FSM and attack graph against the SnapMap+ Enemy SDK.
local fsm = require("fsm")
local adapter = require("adapter_product")
local classes = require("eternal_classes")
local sdk = require("enemy")
local snapmap = require("enemy_snapmap")
local social = require("enemy_target")
local daze = require("darkages_daze")
local parry = require("darkages_parry")
local effects = require("darkages_fx")
local units = require("units").UNITS_PER_METRE
local M = {}

local function has(flags, name)
  return (" " .. (flags or "") .. " "):find(" " .. name .. " ", 1, true) ~= nil
end

local function within(value, range)
  return not range or (not range.minRange or value >= range.minRange)
                   and (not range.maxRange or value <= range.maxRange)
end

local function contains(list, item)
  for _, value in ipairs(list or {}) do if value == item then return true end end
  return false
end

local function direct(e, target)
  return e:clear_walk_line(target) == true
end

local function timer_rows(m, rows)
  for _, row in ipairs(rows or {}) do
    if row.name then
      if row.range then m:timer_set(row.name, row.range)
      else m.timers[row.name] = {t=m.now() + (row.value or 0)} end
    end
  end
end

local function phase(ctx, layers, timing)
  for _, row in ipairs(layers or {}) do
    ctx.m:run_snippets(ctx, row["snippets_onAttack" .. timing])
    timer_rows(ctx.m, row["timers_setOnAttack" .. timing])
  end
end

local function cue_key(args)
  if args[1] == "fire" then return args[2] end
  return args[1] and args[1]:match("^fire:(.+)$")
end

function M.bind(def, data, options)
  local graph = options.graph
  local attacks = options.attacks
  local A = options.adapter or adapter.new({web_prefix=data.web .. "/",force_blend_frames=data.blend})
  local model_fx, summoned
  local reflected_damage=(data.parry or {}).reflected_damage or {}
  local shield_effect=parry.feedback(data.parry_feedback)
  local function native_request(e,pending)
    local path="actorVolatile.pain.painParms."
    local kind=e:get(path.."mNextPainReaction")
    if not require("enemy_status").is_reserved_native(kind) then return end
    -- The engine retains its last request. Match its damage and instigator to this hit.
    local damage=e:get(path.."mDamageParms.baseDamageDecl")
    if damage and damage~=pending.damage and damage:gsub("^mods/[^/]+/","")~=pending.damage then return end
    local attacker=e:get(path.."mAttacker")
    if attacker and pending.attacker and attacker~=pending.attacker then return end
    local inflictor=e:get(path.."mInflictor")
    if pending.inflictor and inflictor and inflictor~=pending.inflictor then return end
    return kind
  end
  local function pain_memory(m,kind)
    for _,op in ipairs((data.reflected_hit_on_enter or {})[kind] or {}) do
      local at=m.mem.lastReflectedDamage
      m.mem[op.key]=(at and m.now()-at<op.within_ms/1000) and 1 or 0
      if m.notes then m:note("pain_memory",op.key.."="..m.mem[op.key]) end
    end
  end
  local cls = classes.build({attackgraph=attacks, node_flags=data.flags, attack_blend_frames=data.blend})
  local target = classes.target
  local grid = require("darkages_grid").new(data,A.now)
  local C, N, S = cls.conditions, cls.actions.snippets, cls.actions.states
  C.idAICondition_Shared_CurrentAILOD = function(ctx, p)
    local lod = p and p.lod
    return not lod or lod == "NORMAL" or lod == "AI_LOD_NORMAL"
  end
  local step_flight = options.flight and options.flight.bind(cls, A, data.components.flight_offsets,
                                                              data.components.flight_bank_scalars)
  if options.aim then options.aim.bind(cls,A,data.components,target) end
  local summons = options.summons
  local child_environment = {now=A.now, after=after, play=render.play_effect, stop=render.stop_effect, wound=A.wound_active, model_program=options.model_fx,
    hostile=function(owner,other) return social.holds(A,owner,other,social.COMBAT) end}
  local function bind()
    if options.model_fx then model_fx = options.model_fx.bind(def, A.now, after, data.effect_cues) end
    if summons then summoned = summons.bind(data.summons, child_environment) end
  end
  if summons then
    C.idAICondition_Shared_PainElemental_HasRushLostSoul = function(ctx)
      return ctx.m.mem.summons.count()>0
    end
    C.idAICondition_Shared_PainElemental_IsRushingLostSoul = function(ctx)
      return ctx.m.mem.summons.is_rushing()
    end
    C.idAICondition_PainElemental_LostSoulsNum = function(ctx, p)
      local n = ctx.m.mem.summons.count()
      return (not p.minLostSouls or n >= p.minLostSouls) and (not p.maxLostSouls or n <= p.maxLostSouls)
    end
    N.idAISnippet_Shared_PainElementalDropLostSoul = function(ctx) ctx.m.mem.summons.drop() end
  end
  local animate = S.idShared_Animation.enter
  S.idShared_Animation.enter = function(ctx, p)
    if not p.destinationNodeNameMemoryKey and not p.viaNodeNameMemoryKey then return animate(ctx, p) end
    local memory = ctx.m.mem
    local resolved = setmetatable({
      destinationNode = memory[p.destinationNodeNameMemoryKey],
      viaNode = memory[p.viaNodeNameMemoryKey],
    }, {__index=p})
    return animate(ctx, resolved)
  end
  local throw=S.idShared_ThrowProjectile
  S.idShared_ThrowProjectile={
    enter=function(ctx,p)
      local mem=ctx.m.mem
      local gate=mem.__throw and data.throw_gates and data.throw_gates[mem.__throw.anim]
      mem.throwGate=gate and {cues=gate} or nil
      throw.enter(ctx,p)
    end,
    finished=function(ctx,p)
      if ctx.m.mem.throwGate then return ctx.m.mem.throwGate.ready==true end
      return throw.finished(ctx,p)
    end,
    exit=function(ctx,p)
      ctx.m.mem.throwGate=nil
      if throw.exit then throw.exit(ctx,p) end
    end}
  local machines, parents = {}, {}
  for _, g in ipairs(attacks.edit.subGraphs) do
    for _, n in ipairs(g.params.nodes or {}) do
      for _, a in ipairs(n.params.attackList or {}) do parents[a] = {g.params, n.params, a} end
    end
  end
  local function context(e) return {e=e,A=A,m=machines[e]} end
  C.Shared_DefaultUse = function(ctx)
    if ctx.target and ctx.target.childFSM then
      local usable=ctx.m:can_use(ctx.e,ctx.inst,ctx.target)
      if usable=="deferred" then return "TRANSCODE_DEFERRED" end
      if not usable then return false end
    end
    return "TRANSCODE_DEFAULT_USE"
  end
  C.idAICondition_Shared_DistanceToEnemy = function(ctx,p)
    local t = target(ctx)
    return t ~= nil and within(A.distance(ctx.e,t),p.distanceRange)
  end
  C.idAICondition_Shared_EnemyInArc = function(ctx,p)
    local t = target(ctx)
    return t ~= nil and math.abs(A.angle_to(ctx.e,t)) <= (p.arcWidth or 0)
  end
  C.idAICondition_Shared_HasDirectNavPathToEnemy = function(ctx)
    local t = target(ctx)
    return t ~= nil and direct(ctx.e,t)
  end
  C.idAICondition_Shared_IsEnemyMoving = function(ctx,p)
    local t = target(ctx)
    local v = t and t:velocity()
    if not v or v.x*v.x+v.y*v.y == 0 then return false end
    if not p.degreeTolerance then return true end
    local a,b=ctx.e:position(),t:position()
    if not a or not b then return false end
    local angle = math.deg(math.atan(a.y-b.y,a.x-b.x)-math.atan(v.y,v.x))
    return math.abs((angle+180)%360-180) <= p.degreeTolerance
  end
  C.idAICondition_Shared_AnimWebNodes = function(ctx,p)
    local node = data.web .. "/" .. (ctx.e:current_animation() or "")
    return (not p.webNodes_include or contains(p.webNodes_include,node)) and not contains(p.webNodes_exclude,node)
  end
  C.idAICondition_Shared_CompareTempIntKeyValue = function(ctx,p)
    return (ctx.m.mem[p.keyName] or 0) == (p.value or 0)
  end
  C.idAICondition_Shared_InsurePendingTargets = function(ctx)
    local t = target(ctx)
    return t and A.alive(t) and not t:off_limits()
  end
  C.idAICondition_Shared_IsLeaderType = function(ctx,p)
    return (ctx.m.mem.leaderType or "LEADER_TYPE_NONE") == p.leaderType
  end
  -- SnapMap encounters do not supply a Dark Ages encounter group's role volume.
  C.idAICondition_Shared_IsEnemyInRadiusOfRole = function(ctx,p) return p.succeedIfNoGroup ~= false end
  C.idAICondition_Shared_TargetFilter_IdealRole = function(ctx,p)
    local t=target(ctx)
    if p.filters~="I_AM_CLOSEST" or not t then return false end
    local reach=A.distance(ctx.e,t)
    for _,other in ipairs(A.other_ais(ctx.e,t:position(),reach)) do
      if other.enemy==t and A.distance(other.entity,t)<reach then return false end
    end
    return true
  end
  C.idAICondition_Shared_AIInRangeOnLeftSide = function(ctx,p)
    local e = ctx.e
    local mask = " "..(p.monsterType or "").." "
    local kind = A.monster_type(e)
    if not kind or not mask:find(" "..kind.." ",1,true) then return false end
    local pos, forward = e:position(), A.forward(e)
    if not pos or not forward then return false end
    local radius = (p.radius or 0)*units
    local best, side = radius*radius, nil
    for _,row in ipairs(A.other_ais(e,pos,radius)) do
      if row.pos then
        local x,y,z = row.pos.x-pos.x,row.pos.y-pos.y,row.pos.z-pos.z
        local distance = x*x+y*y+z*z
        if distance <= best then
          best, side = distance, forward.x*y-forward.y*x
        end
      end
    end
    return side~=nil and (p.useRight and side<=0 or not p.useRight and side>=0)
  end
  C.idAICondition_Shared_ShouldRunBehaviorTestFSM = function() return false end
  C.idAICondition_Shared_AimedAt = function(ctx,p)
    local t = target(ctx)
    return t ~= nil and social.aimed_at(A, ctx.e, t, p and (p.coneAngle or p.maxAngle or p.angle) or 15) == true
  end
  C.Shared_HasPlayerAimedAtMeForLongEnough = function(ctx,p)
    local t = target(ctx)
    if not t then return false end
    local dur = social.aimed_duration(A, ctx.e, t, ctx.m.now(), p and p.coneAngle or 15)
    local need = (p and (p.duration or p.time or p.seconds)) or 0.5
    return dur >= need and "TRANSCODE_YES" or false
  end
  C.idAICondition_Shared_TargetOffensiveCapabilities = function(ctx,p)
    local t = target(ctx)
    return t ~= nil and social.has_offensive_capabilities(t, p and p.require, p and p.exclude) == true
  end
  C.idAICondition_HasTempMemoryKeyOfType = function(ctx,p)
    return p ~= nil and p.memoryKey ~= nil and ctx.m.mem[p.memoryKey] ~= nil
  end
  C.idAICondition_ProjectileAwareness_IsProjectileInValidThreatRange = function(ctx,p)
    local t = target(ctx)
    return t ~= nil and ctx.e:can_see(t) == true
  end
  C.idAICondition_Shared_CheckZOffsetToEnemy = function(ctx,p)
    local t = target(ctx)
    local a,b = ctx.e:position(), t and t:position()
    if not a or not b then return false end
    local dz = math.abs(b.z - a.z)
    if p and p.minOffset and dz < p.minOffset * units then return false end
    if p and p.maxOffset and dz > p.maxOffset * units then return false end
    return true
  end
  C.idAICondition_Shared_IsAggressor = function(ctx)
    return ctx.m.mem.aggressor ~= false
  end
  C.idAICondition_Shared_IsFlyingCoverPositionOn = function(ctx)
    return ctx.m.mem.flyingCoverOn == true
  end
  C.idAICondition_Shared_IsMemoryKeyInTargetRange = function(ctx,p)
    local t = target(ctx)
    local pt, q = p and p.keyName and ctx.m.mem[p.keyName], t and t:position()
    if not pt or not q or not pt.x then return false end
    local dx, dy, dz = q.x - pt.x, q.y - pt.y, q.z - pt.z
    local dist = math.sqrt(dx*dx + dy*dy + dz*dz)
    if p.minDistance and dist < p.minDistance * units then return false end
    if p.maxDistance and dist > p.maxDistance * units then return false end
    return true
  end
  S.idShared_MoveToPositionInBlackboard = {
    enter = function(ctx, p)
      local goal = p and p.destinationMemoryKey and ctx.m.mem[p.destinationMemoryKey]
      if goal and goal.x then
        local t = target(ctx)
        if t then ctx.A.focus(ctx.e, t) end
        ctx.A.move_to_position(ctx.e, goal, p.arrivalRadius and p.arrivalRadius * units or nil, p.moveFlags)
        ctx.m.mem.__motion = "move"
        ctx.m.mem.__move_dest = goal
      end
    end,
    finished = function(ctx) return ctx.A.move_done(ctx.e) end,
  }
  local function shield_anchor(e)
    local pos, fwd = e:position(), A.forward(e)
    if not pos or not fwd then return nil, nil end
    return {x=pos.x+fwd.x*2.2*units, y=pos.y+fwd.y*2.2*units, z=pos.z}, fwd
  end
  local function clear_shields(e, m, play_despawn)
    if not m or not m.mem.shieldFx then return end
    for sname, fx_ent in pairs(m.mem.shieldFx) do
      if fx_ent and fx_ent:alive() then
        A.halt_effect(fx_ent, "FX_PROJECTILE_STOP")
        A.stop_effect(fx_ent)
      end
      m.mem.shieldFx[sname] = nil
      local spec = data.components.shields and data.components.shields[sname]
      if play_despawn and spec then
        if spec.fail_sound_ref and e:alive() then e:play_sound(spec.fail_sound_ref) end
        if spec.despawn_entity and e:alive() then
          local pt, fwd = shield_anchor(e)
          if pt then
            local burst = A.play_effect(spec.despawn_entity, pt, fwd)
            if burst then after(1.5, function() if burst:alive() then A.stop_effect(burst) end end) end
          end
        end
      end
    end
  end
  N.idAISnippet_SanityCheck_ModelVisibility = function() end
  N.idAISnippet_Shared_BreakSpearkHookIfNotFullyHooked = function() end
  N.idAISnippet_Shared_EnableDisableHitTestGroups = function() end
  N.idAISnippet_Shared_FlightForceFocusOnEnemy = function(ctx, p)
    local on = not p or p.focusOnEnemy ~= false
    ctx.m.mem.flightForceFocus = on
    if on then
      local t = target(ctx)
      if t then A.focus(ctx.e, t) end
    end
  end
  N.idAISnippet_Shared_FlightMoveYawAngleResetData = function(ctx)
    ctx.m.mem.flightYawReset = true
  end
  N.idAISnippet_Shared_SetAggressorComponentThink = function(ctx)
    ctx.m.mem.aggressor = true
  end
  N.idAISnippet_Shared_SetCoverMoveToFlying = function(ctx, p)
    if not p or not p.keyName then return end
    local goal = ctx.m.mem.__move_goal or ctx.e:position()
    if goal and goal.x then
      local lo = p.flightZOffset and p.flightZOffset.minRange or 4
      local hi = p.flightZOffset and p.flightZOffset.maxRange or lo
      local zoff = (lo + (hi - lo) * ctx.m:uniform()) * units
      ctx.m.mem[p.keyName] = {x=goal.x, y=goal.y, z=goal.z + zoff}
    end
  end
  N.idAISnippet_Shared_EnableShield = function(ctx, p)
    local sname = p and p.shieldName
    if not sname then return end
    local m, e = ctx.m, ctx.e
    m.mem.shieldFx = m.mem.shieldFx or {}
    local spec = data.components.shields and data.components.shields[sname]
    if not spec then return end
    if spec.on_sound_ref and e:alive() then e:play_sound(spec.on_sound_ref) end
    if spec.fx_entity and not (m.mem.shieldFx[sname] and m.mem.shieldFx[sname]:alive()) then
      local pt, fwd = shield_anchor(e)
      if pt then m.mem.shieldFx[sname] = A.play_effect(spec.fx_entity, pt, fwd) end
    end
  end
  N.idAISnippet_Shared_DisableShield = function(ctx, p)
    local sname = p and p.shieldName
    local m, e = ctx.m, ctx.e
    if not m.mem.shieldFx then return end
    if not sname then clear_shields(e, m, true); return end
    local fx_ent = m.mem.shieldFx[sname]
    if fx_ent and fx_ent:alive() then
      A.halt_effect(fx_ent, "FX_PROJECTILE_STOP")
      A.stop_effect(fx_ent)
    end
    m.mem.shieldFx[sname] = nil
    local spec = data.components.shields and data.components.shields[sname]
    if spec and e:alive() then
      if spec.fail_sound_ref then e:play_sound(spec.fail_sound_ref) end
      if spec.despawn_entity then
        local pt, fwd = shield_anchor(e)
        if pt then
          local burst = A.play_effect(spec.despawn_entity, pt, fwd)
          if burst then after(1.5, function() if burst:alive() then A.stop_effect(burst) end end) end
        end
      end
    end
  end
  N.idAISnippet_Shared_LogicEvent = function(ctx, p)
    local ev = p and p.logicEventProperties and p.logicEventProperties.event and p.logicEventProperties.event.string
    if not ev then return end
    local tag = ev:match(":([^:]+)$") or ev
    local m, e = ctx.m, ctx.e
    local barrages = data.components.wall_barrages
    if not barrages then return end
    for start_name, spec in pairs(barrages) do
      if tag == spec.end_event then
        m.mem.wallBarrage = nil
        clear_shields(e, m, true)
        return
      elseif tag == start_name then
        local gen = (m.mem.wallBarrageGen or 0) + 1
        m.mem.wallBarrageGen = gen
        m.mem.wallBarrage = gen
        local flip = m:uniform() < 0.5 and 0 or 1
        run(function()
          if spec.initial_delay_ms and spec.initial_delay_ms > 0 then wait(spec.initial_delay_ms / 1000) end
          local count = spec.shots or 4
          for i = 1, count do
            if m.mem.wallBarrage ~= gen or m.stopped or sdk.suspended(e) then return end
            local t = target(context(e))
            if t and social.holds(A, e, t, social.COMBAT) then
              local is_a = ((i + flip) % 2) == 1
              local decl = (i == count)
                and (is_a and spec.projectile_a_final or spec.projectile_b_final)
                or (is_a and spec.projectile_a or spec.projectile_b)
              local pos, fwd = e:position(), A.forward(e)
              if decl and data.shots[decl] and pos and fwd then
                local side = is_a and 1 or -1
                local lat = (spec.lateral_distance or 0) * units * side
                local h = spec.height_offset or {}
                local rx, ry = -fwd.y, fwd.x
                local orig = {
                  x = pos.x + fwd.x * (h.x or 0) * units + rx * lat,
                  y = pos.y + fwd.y * (h.y or 0) * units + ry * lat,
                  z = pos.z + (h.z or 0) * units,
                }
                local shot = grid.fire(e, decl, orig, t)
                local function remember(s) m.mem.projectileAttacks[s] = m.mem.attackSequence or 0 end
                if shot then remember(shot); grid.launch(e, t, decl, shot, remember) end
              end
            end
            if i < count then wait((spec.fire_rate_ms or 1500) / 1000) end
          end
          if m.mem.wallBarrage == gen then
            m.mem.wallBarrage = nil
            m.mem[spec.done_key or "ElectricWallEnd"] = "done"
          end
        end)
        return
      end
    end
  end
  N.idAISnippet_Shared_ConditionalSnippets = function(ctx,p)
    if not p then return end
    local ok = true
    if p.conditions and #p.conditions > 0 then
      if has(p.flags, "FLAG_OR_CONDITIONS") then
        ok = false
        for _, cond in ipairs(p.conditions) do
          if ctx.m:check_condition(ctx, cond) then ok = true; break end
        end
      else
        ok = ctx.m:check_conditions(ctx, p.conditions)
      end
    end
    if ok and p.snippets then ctx.m:run_snippets(ctx, p.snippets) end
  end
  N.idAISnippet_Shared_DebugLog = function(ctx,p)
    if ctx.m.notes and p then ctx.m:note("debug", tostring(p.text or p.message or "")) end
  end
  C.idAICondition_Attack_ValidationCriteria = function(ctx,p)
    return cls.criteria_ok(ctx,p.validationCriteria,"attack")
  end
  C.Shared_HasOrder = function(ctx)
    local order=snapmap.of(ctx.e).order
    return order and "TRANSCODE_YES" or "TRANSCODE_NO"
  end
  C.Shared_LastAttackHit = function(ctx)
    return ctx.m.mem.lastAttackHit and "TRANSCODE_YES" or "TRANSCODE_NO"
  end
  C.idAICondition_Shared_DamagedTarget = function(ctx,p)
    local t,at=target(ctx),ctx.m.now()
    if not t then return false end
    for _,row in ipairs(p.requiredDamages or {}) do
      local sum,count=0,0
      for _,event in ipairs(ctx.m.mem.hitHistory or {}) do
        if event.target==t and at-event.time <= (row.secondsInPast or 0) then
          sum=sum+event.amount
          count=count+1
        end
      end
      if sum < (row.damageTotal or 0) or count < (row.totalHits or 0) then return false end
    end
    return true
  end
  N.idAISnippet_Shared_Despawn = function(ctx) ctx.e:remove() end
  N.idAISnippet_Shared_ResetDeltaCorrection = function(ctx) ctx.e:reset_motion_correction() end
  N.idAISnippet_Shared_SetRandomTempKeySelector = function(ctx,p)
    if not p.chanceCount or p.chanceCount < 1 then return end
    local weights, total = {},0
    for i=1,p.chanceCount do
      local row=(p.chanceList or {})[i]
      local weight=type(row)=="table" and row.chance or type(row)=="number" and row or 1
      total=total+weight
      weights[i]=total
    end
    local selected=ctx.m:uniform()*total
    for i,sum in ipairs(weights) do
      if selected<sum then ctx.m.mem[p.memoryKey]=i-1;return end
    end
  end
  N.idAISnippet_Shared_ShowHide_DazeMeter = function(ctx,p)
    local state=ctx.m.mem.daze
    if state then state.visible=p.show~=false end
  end
  N.idAISnippet_Shared_SetActionTargetToSlayer = function(ctx)
    local t=ctx.e:enemy()
    if t then ctx.m.mem.__action_target=t end
  end
  N.idAISnippet_Shared_SetOverrideTargetOriginMaxPredictionTime = function(ctx,p)
    ctx.m.mem.targetPredictionLimit=p.targetOriginMaxPredictionTime
  end
  N.idAISnippet_Shared_ClearOverrideTargetOriginMaxPredictionTime = function(ctx)
    ctx.m.mem.targetPredictionLimit=nil
  end
  N.idAISnippet_Shared_ExplodeProjectileInBBKey = function(ctx,p)
    local shot = ctx.m.blackboard[p.projectileBBKey]
    if shot and shot:alive() then shot:explode() end
    ctx.m.blackboard[p.projectileBBKey]=nil
  end
  N.idAISnippet_Shared_SetFakePathDataIndex = function(ctx,p) ctx.m.mem.path_data_index=p.index end
  N.idAISnippet_Shared_SetTimers = function(ctx,p) timer_rows(ctx.m,p.timers) end
  local knight=data.components.aicomponent_hellknight
  local combo=knight and (knight.comboData or {})
  N.idAISnippet_Shared_ClearHKCmpComboStamina = function(ctx,p)
    ctx.m.mem.comboStamina=0
    if p.markAsUsed then ctx.m.mem.staminaUsedAt=ctx.m.now() end
  end
  N.idAISnippet_Shared_IncreaseHKCmpComboStamina = function(ctx,p)
    if not combo then return end
    local m=ctx.m
    if m.mem.staminaUsedAt and (m.now()-m.mem.staminaUsedAt)*1000 < (combo.cooldown or 0) then return end
    local i=({COMBO_ONE=1,COMBO_TWO=2,COMBO_THREE=3})[p.comboType or "COMBO_ONE"]
    if not i then return end
    local values=combo.comboStaminaValues or {}
    local step=values[i] or values["item["..(i-1).."]"] or {}
    m.mem.comboStamina=(m.mem.comboStamina or 0)+(step.baseValue or 0)
  end
  C.idAICondition_Shared_ISHKCmpComboStaminaFull = function(ctx)
    local max=combo and (combo.maxValue or 100)
    return max and max>0 and (ctx.m.mem.comboStamina or 0)>=max or false
  end
  local function valid(e,via,at)
    local m,t=machines[e],e:enemy()
    local layers=parents[at]
    if not m or not t or not A.alive(t) or t:off_limits() or not layers then return false,"no combat target" end
    local ctx,p,q=context(e),e:position(),t:position()
    if not p or not q then return false,"missing target or actor origin" end
    for i,row in ipairs(layers) do
      if row.enabled == false then return false,"disabled attack entry" end
      local vc=row.validationCriteria or {}
      local function enabled(flag)
        if vc.validatorTypes == nil then return i==3 end
        return has(vc.validatorTypes,flag)
      end
      if has(row.flags,"AIATTACKFLAG_VISIBILITY_REQUIRED") and not e:can_see(t) then return false,"target not visible" end
      if has(row.flags,"AIATTACKFLAG_CHECK_DIRECT_NAV_TO_TARGET") or has(vc.advancedFlags,"VALIDITY_CHECK_DIRECT_NAV_TO_TARGET") then
        if not direct(e,t) then return false,"direct walk line obstructed" end
      end
      if enabled("VALIDATE_DISTANCE") and not within(q.z-p.z,vc.distanceRange_Vertical) then return false,"target height" end
      if enabled("VALIDATE_DIRECTION") and vc.arcVerticalHalfLength then
        local dx,dy=q.x-p.x,q.y-p.y
        local pitch=math.deg(math.atan(q.z-p.z,math.sqrt(dx*dx+dy*dy)))
        if math.abs(pitch-(vc.arcVerticalDirection or 0)) > vc.arcVerticalHalfLength then return false,"vertical arc" end
      end
      if enabled("VALIDATE_AI_CONDITIONS") then
        local ok,why=m:check_conditions(ctx,vc.conditions)
        if not ok then return false,why end
      end
      if enabled("VALIDATE_TOKENS") then
        for _,tok in ipairs(vc.requiredTokens or {}) do
          local key=type(tok)=="table" and tok.tokenType or tok
          if key and not fsm.token_available_for(m,key) then return false,m.notes and ("token "..key) end
        end
      end
      if enabled("VALIDATE_ANIM_DELTA") and via and (not options.flight or i==3) then
        local node=A.to_web(via)
        local test="VALIDATE_ANIM_DELTA"
        if options.flight then
          local travel=has(m.mem.attackFlags,"AIATTACKFLAG_ANIM_DELTA")
          for _,layer in ipairs(layers) do travel=travel or has(layer.flags,"AIATTACKFLAG_ANIM_DELTA") end
          test=travel and "TF_FLIGHT_LINE" or ""
        end
        local ok,why=e:animation_fits(node,{tests=test,side=0})
        if not ok then return false,m.notes and ("animation travel "..node..": "..tostring(why)) end
      end
      if m.mem.revalidating and row.reValidationConditions then
        local ok,why=m:check_conditions(ctx,row.reValidationConditions)
        if not ok then return false,why end
      end
    end
    local next_nodes = m.mem.comboFrom and data.links[m.mem.comboFrom]
    if next_nodes and m.mem.comboCategory == layers[1].name and not contains(next_nodes,layers[2].name) then return false,"combo successor" end
    return true
  end
  A.attack_valid=valid
  local choose = C.Shared_ShouldAttack
  C.Shared_ShouldAttack = function(ctx,p,link)
    ctx.m.mem.comboCategory=p.categoryName
    ctx.m.mem.attackFlags=p.attackFlags
    ctx.m.mem.revalidating=has(p.attackFlags,"AIATTACKFLAG_REVALIDATING")
    local result=choose(ctx,p,link)
    ctx.m.mem.revalidating=nil
    ctx.m.mem.attackFlags=nil
    return result
  end
  local attack=S.idShared_Attack
  local function clear(e)
    local m=machines[e]
    if not m then return end
    m.mem.__attack_in_progress=nil
    m.mem.__current_attack=nil
    m.mem.__pending_attack=nil
    m.mem.__attack_check=nil
    m.mem.comboFrom=nil
    m.mem.sourceAttack=nil
  end
  A.attack_started=function(e,pick)
    local ctx=context(e)
    ctx.m.mem.attackSequence=(ctx.m.mem.attackSequence or 0)+1
    ctx.m.mem.lastAttackHit=false
    ctx.m.mem.sourceAttack=pick
    ctx.m.mem.comboFrom=pick.node
    phase(ctx,parents[pick.attack],"Start")
  end
  S.idShared_Attack = {enter=attack.enter,finished=attack.finished,exit=function(ctx,p)
    local pick=ctx.m.mem.sourceAttack
    if pick then
      phase(ctx,parents[pick.attack],"Finish")
      ctx.m.mem.sourceAttack=nil
    end
    attack.exit(ctx,p)
  end}
  local function release(e,args)
    local m=machines[e]
    local cue=args[1]=="effect" and args[2] or args[1] and args[1]:match("^effect:(.+)$")
    if cue then
      if m and not m.stopped and e:alive() then effects.dispatch(m.mem.fx,e,cue) end
      return
    end
    if not m or m.stopped or sdk.suspended(e)
       or m.mem.daze and m.mem.daze.untilTime then return end
    if args[1] == "summon" and summons then
      local event = data.summons.events[args[2]]
      if event then m.mem.summons.event(e, event) end
      return
    end
    if args[1]=="guard" then
      parry.open(m.mem.parry,args[2],e:current_animation())
      if m.notes then m:note("guard",tostring(args[2])) end
      return
    elseif args[1]=="guard_end" then
      parry.close(m.mem.parry,args[2])
      return
    end
    if args[1]=="attack_check" then cls.frame_event(m,e,"ae_makeAttackCheck",{}); return end
    local key=cue_key(args)
    local wait_key=args[1]=="release_wait" and args[2] or args[1] and args[1]:match("^release_wait:(.+)$")
    if m.mem.throwGate and m.mem.throwGate.cues[wait_key or key] then m.mem.throwGate.ready=true end
    if args[1]=="release_wait" or wait_key then m:remember("release_wait",{}); return end
    local cmd=data.events[key]
    if not cmd then return end
    local t=target(context(e))
    if not t or not social.holds(A,e,t,social.COMBAT) then return end
    local proj=cmd.projectile
    for _,r in ipairs(data.remaps) do
      if r.sourceDecl==proj then
        local accept=true
        for _,cond in ipairs(r.conditions or {}) do
          if not m:check_condition(context(e),{class=cond.className,params=cond.object}) then accept=false;break end
        end
        if accept then proj=r.targetDecl;break end
      end
    end
    if data.shots[proj] then
      local p=grid.fire(e,proj,cmd.tag,t)
      if m.notes then
        local function coords(v)
          return v and string.format("%.2f,%.2f,%.2f",v.x,v.y,v.z) or "unavailable"
        end
        m:note("projectileTag",table.concat({cmd.tag,coords(e:tag(cmd.tag)),coords(e:position()),
               m.note_name,proj,p and tostring(p:definition()) or "no projectile",
               coords(p and p:position())},"\t"))
      end
      if p and cmd.store then m.blackboard[cmd.store]=p end
      local function remember(shot)
        m.mem.projectileAttacks[shot]=m.mem.attackSequence or 0
      end
      if p then remember(p) end
      grid.launch(e,t,proj,p,remember)
    end
  end
  local function suspend(e,reason)
    local m=machines[e]
    if m then
      m.mem.wallBarrage=nil
      clear_shields(e,m,false)
      effects.interrupt(m.mem.fx,e)
      parry.close(m.mem.parry)
      if physics.noting() then m:listen(e,physics.note);m:note("control","suspended","control") end
      clear(e)
      m.mem.pendingReaction=nil
      if m.mem.daze then m.mem.daze.untilTime=nil end
      if m.root then m:leave(e) end
      if reason=="path" then
        m.released,m.claiming=true,nil
        m.mem.focus=nil
        m.mem.__action_target=nil
      end
    end
  end
  local function remove(e)
    local m=machines[e]
    if m then m.mem.wallBarrage=nil; clear_shields(e,m,false) end
    if m and m.mem.summons then m.mem.summons.close() end
    if m then effects.interrupt(m.mem.fx,e);clear(e);m:stop(e,"removed");machines[e]=nil end
  end
  local function leave_combat(e,m)
    if m.root then suspend(e) end
    if m.mem.focus then A.focus(e,nil) end
    m.mem.focus=nil
    m.mem.__action_target=nil
  end
  local missing_wound = {}
  local function spawn(e)
    if data.twitch_response and #data.twitch_response > 0 then
      if not e:twitch_response(data.twitch_response) then warn("Cannot apply damage weights to this actor's hit reactions") end
    end
    for wound, meshes in pairs(data.wound_hides or {}) do
      local ok, why = A.wound_hides(e, wound, meshes)
      if not ok and not missing_wound[wound] then
        missing_wound[wound] = true
        warn("Cannot register wound "..wound..": "..tostring(why))
      end
    end
    for wound, groups in pairs(data.wound_hit_groups or {}) do
      for _, group in ipairs(groups) do
        local ok, why = e:wound_disables_hit_group(wound, group)
        if not ok then warn("Cannot disable hit group "..group.." on wound "..wound..": "..tostring(why)) end
      end
    end
    machines[e]=fsm.new(graph,C,cls.actions,{adapter=A,now=A.now,random=A.random,tokens=data.tokens,
      difficulty=options.difficulty or math.tointeger(game.difficulty()) or 1,
      path_cap=128,on_stop=cls.shutdown,on_pipe=cls.on_pipe})
    machines[e].mem.projectileAttacks=setmetatable({}, {__mode="k"})
    machines[e].mem.daze=daze.new(data.components.daze)
    machines[e].mem.parry=parry.new(data.components.parry,data.parry,data.parry_windows)
    if summons then machines[e].mem.summons = summons.new(data.summons, summoned) end
    local m=machines[e]
    m.mem.fx=effects.new(data.effect_cues,{now=A.now,after=after,play=render.play_effect,stop=render.stop_effect,model=model_fx,
      leader_type=function() return m.mem.leaderType end,
      wound=A.wound_active,hostile=function(owner,other) return social.holds(A,owner,other,social.COMBAT) end,
      note=function(op,slot) if m.notes then m:note("effect",op.." "..slot) end end})
  end
  local function think(e,dt,state)
    local m=machines[e]
    if not m or m.stopped then return end
    m.released,m.claiming=state.released,state.claiming
    m:listen(e,physics.noting() and physics.note or nil)
    effects.check_animation(m.mem.fx,e)
    daze.decay(m.mem.daze,m.now())
    m.mem.previousDamage=m.mem.frameDamage or 0
    m.mem.frameDamage=0
    local pending=m.mem.pendingReaction
    if pending then
      -- Damage arrives before the engine selects this hit's body reaction.
      if m.now()<=pending.at then return end
      m.mem.pendingReaction=nil
      local nextPain=native_request(e,pending)
      if nextPain then
        if m.notes then m:note("daze_yield",nextPain) end
        return
      end
      if data.pain_cycles[pending.kind] then
        if not m.mem.daze.untilTime then suspend(e) end
        if daze.begin(e,m.mem.daze,data.pain_cycles[pending.kind],m.now(),data.blend) then
          pain_memory(m,pending.kind)
        end
      else
        e:request_pain(pending.kind,pending.amount)
      end
    end
    if daze.update(e,m.mem.daze,m.now(),data.blend) then return end
    local enemy=state.target
    if not enemy then
      if m.notes then m:note("control",m.claiming and "reclaiming" or "no hostile relation","control") end
      return
    end
    if combo and (m.mem.comboStamina or 0)>0 then
      if enemy and A.distance(e,enemy) > (combo.minDistanceToTargetToClear or 15)*units then m.mem.comboStamina=0
      elseif combo.enableDecayRate then
        m.mem.comboStamina=math.max(0,math.min(combo.maxValue or 100,m.mem.comboStamina+(combo.decayRate or 0)*dt))
      end
    end
    if enemy~=m.mem.focus then
      m.mem.focus=enemy
      m.mem.__action_target=enemy
      if enemy then A.focus(e,enemy) end
    end
    if m.notes then
      local t=A.enemy(e)
      local inputs={t and "enemy" or "no enemy",t and tostring(A.awareness(e)) or "",
                    tostring(e:current_animation()),tostring(e:pain())}
      m:note("control",table.concat(inputs,"\t"),"control")
    end
    cls.tick(m,e,dt)
    m:update(e)
    if step_flight then step_flight(m,e) end
    if m.mem.shieldFx and next(m.mem.shieldFx) then
      local pt, fwd = shield_anchor(e)
      if pt then
        for sname, fx_ent in pairs(m.mem.shieldFx) do
          if fx_ent and fx_ent:alive() then A.move_effect(fx_ent, pt, fwd) else m.mem.shieldFx[sname] = nil end
        end
      end
    end
  end
  local function pain(e,kind,decl,attacker)
    local m=machines[e]
    if m then
      pain_memory(m,kind)
      effects.pain(m.mem.fx,e,kind,attacker)
      m:remember("pain",{reaction=kind,damage=(m.mem.frameDamage or 0)+(m.mem.previousDamage or 0),
                         decl=decl,attacker=attacker})
      cls.pain_event(m,kind)
    end
  end
  local function damage(e,hit)
    local m=machines[e]
    if m then
      m.mem.frameDamage=(m.mem.frameDamage or 0)+hit.amount
      m:remember("damage",hit)
      local source=(hit.damage or ""):gsub("^mods/[^/]+/","")
      if hit.amount>0 and reflected_damage[source] then m.mem.lastReflectedDamage=m.now() end
      local guarded,points,shield=parry.damage(m.mem.parry,e,hit,m.now())
      if shield and shield_effect then
        local placed=shield_effect(shield,m.now())
        if placed~=nil and m.notes then m:note("effect",(placed and "parry_success " or "parry_missing ")..data.parry_feedback.effect) end
      end
      if points and m.notes then m:note("parry",tostring(points).."/"..m.mem.parry.bucket.maxValue) end
      local reaction=daze.damage(m.mem.daze,hit,m.now())
      if reaction then m:remember("daze_segment",{reaction=reaction}) end
      reaction=reaction or guarded
      if reaction then
        effects.pain(m.mem.fx,e,reaction,hit.attacker)
        if m.notes then m:note(points and "parry_reaction" or "daze",reaction) end
        if not sdk.suspended(e)
           and (data.pain_cycles[reaction] or reaction=="PAIN_FALTER" or reaction=="PAIN_PUSHBACK") then
          local previous=m.mem.pendingReaction
          if not previous or not data.pain_cycles[previous.kind] or data.pain_cycles[reaction] then
            m.mem.pendingReaction={kind=reaction,amount=hit.amount,damage=hit.damage,
                                   attacker=hit.attacker,inflictor=hit.inflictor,at=m.now()}
          end
        end
      end
    end
  end
  local function hit(e,victim,record)
    local m=machines[e]
    if not m or m.stopped or record.attacker~=e or not victim or record.amount<=0 then return end
    local source=record.inflictor and m.mem.projectileAttacks[record.inflictor]
    if m.mem.__current_attack and victim==target(context(e)) and (not source or source==m.mem.attackSequence) then
      m.mem.lastAttackHit=true
    end
    if data.hit_window>0 then
      local at=m.now()
      local history=m.mem.hitHistory or {}
      while history[1] and at-history[1].time>data.hit_window do table.remove(history,1) end
      history[#history+1]={time=at,target=victim,amount=record.amount}
      m.mem.hitHistory=history
    end
  end
  sdk.class({
    adapter=A, native_search=true, bind=bind, spawn=spawn, think=think, suspend=suspend,
    leave_combat=function(e) if machines[e] then leave_combat(e,machines[e]) end end,
    pain=pain, damage=damage, hit=hit, death=remove, remove=remove,
    frame_events={"darkages", data.components.parry and "equipment_parry" or nil},
    frame=function(e,n,args)
      local m=machines[e]
      if not m or m.stopped or m.mem.daze and m.mem.daze.untilTime then return end
      if n=="darkages" then release(e,args)
      elseif n=="equipment_parry" then parry.confirm(m.mem.parry,e,args)
      else cls.frame_event(m,e,n,args) end
    end,
  }):bind(def)
  return {machines=machines, classes=cls, valid=valid,release=release}
end

return M
