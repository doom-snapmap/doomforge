-- Linked melee weapons. The source component supplies the two joint
-- sequences, trail declarations, contact damage and trigger identifiers.
local M = {}
local has_flag = require("fsm").has_flag
local UPM = require("units").UNITS_PER_METRE
local levels = {DIFFICULTY_EASY=0, DIFFICULTY_MEDIUM=1, DIFFICULTY_HARD=2,
                DIFFICULTY_NIGHTMARE=3, DIFFICULTY_ULTRA_NIGHTMARE=4}

-- 25216728 FUN_141fee7e0 defaults a row to easy and each override
-- to -1. The highest applicable row wins as a unit (143d16b20).
local function difficulty_wave(P, wave, difficulty)
  local chosen, floor = nil, -1
  for _, row in ipairs(wave.waveDataDifficultyOverrides or {}) do
    local level = assert(levels[row.difficulty or "DIFFICULTY_EASY"], "unknown wave difficulty")
    if level > floor and level <= difficulty then chosen, floor = row, level end
  end
  if not chosen then return end
  if (chosen.overrideSpeed or -1) >= 0 then P.speed = chosen.overrideSpeed * UPM end
  local rate = (chosen.overrideSeekTargetRate or {}).value
  if rate and rate >= 0 then P.seek_rate = rate end
end

function M.configure(cfg, spec, component)
  cfg.chain = spec.chain
  cfg.chain_source = component

  -- FUN_140901660 uses the current via node under validator bit 0x20.
  -- This is what makes a second flurry hit follow the opposite hand.
  cfg.attack_source = function(ctx, vc)
    if not vc.sourceNodes or #vc.sourceNodes == 0 then return true end
    local current = ctx.A.current_animation(ctx.e)
    for _, node in ipairs(vc.sourceNodes) do if node == current then return true end end
    return false
  end
  cfg.attack_select = function(ctx, at)
    local scalar = (spec.chain.attack_scalars or {})[at.viaNode]
    if scalar then ctx.A.anim_variable(ctx.e, scalar, at.attack.animIndex or 0) end
  end
  cfg.animation_path = function(ctx, p, tests, target)
    if p.useActionTargetInsteadOfAnimDisplacement and has_flag(tests, "TF_NAV_PATH") then
      -- 25216728 FUN_1409fca40 compares the path length (+b4) with
      -- the straight distance between endpoints times maxPathLength
      -- (+1c4). The limit is a ratio, even for a long-range attack.
      local A, e, t = ctx.A, ctx.e, target(ctx)
      if not t then return nil, "TRANSCODE_NO" end
      local length, points, status = A.path_length(e, t)
      if status == "searching" then return nil, "TRANSCODE_DEFERRED" end
      if not length or not points or not points[1] then return nil, "TRANSCODE_NO" end
      local start, goal = A.position(e), points[#points]
      if has_flag(p.testOptions, "TF_NAV_PATH_LENGTH") then
        local d = math.sqrt((start.x-goal.x)^2 + (start.y-goal.y)^2 + (start.z-goal.z)^2)
        if length > d * p.maxPathLength then return nil, "TRANSCODE_NO" end
      end
      if has_flag(p.testOptions, "TF_NO_TRAVERSALS_ON_PATH") then
        -- Each segment must be walkable without a traversal link.
        for _, point in ipairs(points) do
          local tr = A.nav_trace(e, point, start)
          if not tr or not (tr.reached or (tr.fraction or 0) >= .999) then return nil, "TRANSCODE_NO" end
          start = point
        end
      end
      tests = tests:gsub("TF_NAV_PATH", "")
    end
    return tests
  end
end

local function begin(s, event, hand)
  if event == "WHIP_EVENT_LASH_FORWARD_START" then s.forward = true
  elseif event == "WHIP_EVENT_LASH_FORWARD_END" then s.forward, s.pending = nil, nil
  elseif event == "WHIP_EVENT_CACHE_MODEL_TRANSFORM" then s.contact = nil
  elseif event:find("_START$", 1) then
    s.hand, s.action, s.spent, s.contact = hand, event, nil, nil
  elseif event:find("_END$", 1) then
    s.hand, s.action, s.forward, s.pending, s.contact = nil, nil, nil, nil, nil
  end
end

local function state(m)
  m.mem.__chain = m.mem.__chain or {}
  return m.mem.__chain
end

local function ribbon(e, joints, decls)
  if not e.draw_ribbon or not e.tag then return end
  local points = {}
  for _, joint in ipairs(joints) do
    local p = e:tag(joint)
    if not p then return end
    points[#points+1] = p
  end
  for _, decl in ipairs(decls) do e:draw_ribbon(points, {decl=decl}) end
end

local function draw(e, s, data)
  if not s.hand then return end
  local joints = data.whipGeneralInfo
  if s.hand ~= "AI_HAND_RIGHT" then ribbon(e, joints.leftWhipJoints, data.whipRibbonList) end
  if s.hand ~= "AI_HAND_LEFT" then ribbon(e, joints.rightWhipJoints, data.whipRibbonList) end
end

-- Presentation follows the same clip notifications on a remote body.
-- It never requests control, spawns damage or moves the actor.
function M.attach(brain, spec)
  local data = require(spec.classes.component).edit
  local actors = {}
  local function clear(e) actors[e] = nil end
  brain.client = {
    frame = function(e, channel, args)
      if channel ~= "eternal" or args[1] ~= spec.chain.event:sub(4) then return end
      local s = actors[e] or {}
      actors[e] = s
      begin(s, args[2], args[3])
    end,
    think = function(e)
      if actors[e] then draw(e, actors[e], data) end
    end,
    pain = clear, death = clear, remove = clear,
  }
  return brain
end

function M.install(api, target)
  local N, cfg = api.actions.snippets, api.cfg
  local c, data = cfg.chain, cfg.chain_source
  local function close(m)
    local s = state(m)
    begin(s, "WHIP_EVENT_GENERIC_ACTION_END", "AI_HAND_DUAL")
  end
  N[c.snippet] = function(ctx, p)
    begin(state(ctx.m), p.eventType, p.handIndex)
  end
  N.idAISnippet_Shared_LerpMeleeGlow = function(ctx, p)
    -- The actor's own FX declare blade-only material parameters and fades.
    local condition = p.turnOn and c.glow_on or c.glow_off
    ctx.A.fx_condition(ctx.e, condition, true)
  end

  -- Commit at the telegraph frame (25216728 FUN_14070f390). A tag on the
  -- swinging tip gives the start point. Aim is the body yaw toward the
  -- target, independent of the hook's roll and the bend in the chain.
  local cast_difficulty
  function api.wave_ready(m, e, t, args)
    local s, A = state(m), m.adapter
    local declared = false
    for _, row in ipairs(cfg.waveblast.edit.waveAttacks_new) do
      if row.name == args[1] then declared = true end
    end
    if not declared then return false end
    if s.action ~= "WHIP_EVENT_LASH_START" or s.spent or c.hooks[s.hand] ~= args[3] then return false end
    if A.engine_pain and A.engine_pain(e) then return false end
    if math.abs(A.angle_to(e,t)) > cfg.turn_deg then
      A.focus(e, t)
      if A.face_body then A.face_body(e, t, 1, cfg.turn_deg) end
      s.pending = args
      return false
    end
    local p = A.tag(e, args[3])
    local ground = p and A.ground_below(p)
    if not ground then return false end
    local o = A.position(e)
    local lift = UPM
    local trace = A.trace({x=o.x,y=o.y,z=o.z+lift}, {x=ground.x,y=ground.y,z=ground.z+lift},
                          {kind="world",ignore=e})
    if trace and trace.hit and trace.world then return false end
    s.pending, s.spent = nil, true
    cast_difficulty = (m.opts or {}).difficulty or 1
    return true
  end

  function api.wave_params(P, wave)
    difficulty_wave(P, wave, cast_difficulty)
    P.sweep_front = true
    P.hit_fx = wave.wavefrontDamageEmitter
    P.hit_offset = (wave.wavefrontDamageEmitterOffset or 0) * UPM
  end

  function api.combat_tick(m,e)
    local s, A = state(m), m.adapter
    if A.engine_pain and A.engine_pain(e) then
      api.combat_interrupt(m,e)
      return
    end
    if s.pending then api.frame_event(m,e,"ae_waveBlastTelegraph",s.pending) end
    if s.hand and A.animation_finished(e) then close(m) end
    draw(e, s, data)
  end

  function api.combat_interrupt(m,e)
    close(m)
    api.abort_waves(m)
  end

  local function contact(m, e, tag)
    local A = m.adapter
    local p = A.tag(e, tag)
    return p and (A.ground_below(p) or p)
  end

  local function burst(A, hit, impact)
    local effect = A.play_effect("fx/summoned/" .. impact, hit, {x=0,y=0,z=1})
    if effect and after then after(5, function() A.stop_effect(effect) end) end
  end

  function api.combat_frame(m, e, event, args)
    local s, A = state(m), m.adapter
    if event == "ae_waveBlast" then
      -- Close the window for a delayed start, never fire a second front.
      s.pending = nil
      if s.spent and c.hooks[s.hand] then
        local hit = contact(m,e,c.hooks[s.hand])
        if hit then burst(A, hit, data.lashImpactEffectTable) end
      end
    elseif event == c.keyframe then
      -- The native trace rows sweep the animated links. Cache the final
      -- pose of both ends for the contact on this same source frame.
      s.contact = {left=contact(m,e,args[3]), right=contact(m,e,args[4])}
    elseif event == c.event then
      begin(s, args[1], args[2])
      if args[1] == "WHIP_EVENT_DIRECTSTRIKE_DAMAGE" and s.action == "WHIP_EVENT_DIRECTSTRIKE_START"
          and not s.spent then
        local hit = s.contact and s.contact.left or contact(m,e,c.contact_tag)
        if not hit then return true end
        s.spent = true
        A.explode(hit, data.directStrikeInfo.directStrikeDamage, nil, e)
        burst(A, hit, data.directStrikeImpactEffectTable)
      end
    else return false end
    return true
  end
end
return M
