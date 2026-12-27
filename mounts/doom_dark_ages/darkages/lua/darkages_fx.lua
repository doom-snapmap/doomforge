-- Dispatch source logic events through the actor's native FX conditions.
local M = {}
local rank = {}
for i, name in ipairs({"NONE","TWITCH","TWITCH_HEAVY","FALTER_LIGHT","INTERRUPT","AUGER_LOOP","STUN_LOOP",
                       "FALTER","PUSHBACK","STUN","AUGER","FIRE","STAGGER","STAGGER_VULNERABLE","KNOCKDOWN",
                       "LIVING_RAGDOLL","DAZE","DEATH","FULL_GIB"}) do
  rank["PAIN_" .. name] = i-1
end

function M.new(cues, env, model, entity_lifetime)
  if not cues or not next(cues) then return end
  local d = {cues=cues, env=env, model=model or env.model, entity_lifetime=entity_lifetime, active={}, opened={}, pains={}, window=0}
  for _, actions in pairs(cues) do
    for _, a in ipairs(actions) do
      for _, g in ipairs(a.guard) do
        if g.pain then
          for _, seconds in pairs(g.pain.types) do d.window=math.max(d.window,seconds) end
        end
      end
    end
  end
  return d
end

local function forget(d, now)
  while d.pains[1] and now-d.pains[1].at>d.window do table.remove(d.pains,1) end
end

function M.pain(d, e, kind, attacker)
  if not d or not rank[kind] then return end
  local now=d.env.now()
  forget(d,now)
  d.pains[#d.pains+1]={kind=kind,at=now,attacker=attacker,enemy=attacker and d.env.hostile(e,attacker)}
end

local function pain_matches(d,e,rule,now)
  for expected, seconds in pairs(rule.types) do
    local matching=false
    for _, p in ipairs(d.pains) do
      if now-p.at<=seconds and (p.kind==expected or rule.acceptAnyGreaterThan and rank[p.kind]>=rank[expected])
         and (not rule.onlyFromEnemies or p.enemy) and (not rule.onlyFromTarget or p.attacker==e:enemy()) then
        matching=true
        break
      end
    end
    if rule.requireAll and not matching then return false end
    if not rule.requireAll and matching then return true end
  end
  return rule.requireAll==true
end

local function allowed(d,e,guards,now)
  for _, g in ipairs(guards) do
    local ok=false
    if g.pain then
      ok=pain_matches(d,e,g.pain,now)
    elseif g.leader_type then
      ok=(d.env.leader_type and d.env.leader_type(e) or "LEADER_TYPE_NONE")==g.leader_type
    elseif g.wounds then
      for _, wound in ipairs(g.wounds) do
        if d.opened[wound] or d.env.wound(e,wound) then d.opened[wound]=true;ok=true;break end
      end
    end
    if ok~=g.equals then return false end
  end
  return true
end

local function stop(d,e,slot,entry)
  if entry.timer then entry.timer:cancel() end
  if entry.stop_timer then entry.stop_timer:cancel() end
  if entry.paths then d.ribbon.close(entry.paths) end
  for _,handle in ipairs(entry.attached or {}) do d.env.stop(handle) end
  if entry.playing and entry.native then d.env.stop(e,slot) end
  d.active[slot]=nil
end

function M.interrupt(d,e)
  if not d then return end
  for slot,item in pairs(d.active) do stop(d,e,slot,item) end
end

function M.check_animation(d,e)
  if not d or not next(d.active) then return end
  if not d.entity_lifetime and d.animation~=e:current_animation() then M.interrupt(d,e);return end
  local fresh={}
  for slot,item in pairs(d.active) do
    if item.paths and item.playing then
      local ok,result=d.ribbon.draw(item.paths,e,d.env.now()-item.started,item.duration,item.lifetime,d.env.spawn or entity.spawn)
      if not ok then
        if d.env.note then d.env.note("refused",slot.." "..result) end
        stop(d,e,slot,item)
      elseif result>0 and not item.drawn then
        item.drawn=true
        if d.env.note then d.env.note("draw",slot.." "..result.." points") end
      end
    end
    if d.active[slot] and item.wound_stops and not item.stop_timer then
      for _,rule in ipairs(item.wound_stops) do
        for _,name in ipairs(rule.wounds) do
          if not d.opened[name] and d.env.wound(e,name) then
            d.opened[name]=true
            fresh[name]=true
          end
          if fresh[name] and item.playing then
            if rule.delay==0 then stop(d,e,slot,item)
            else
              item.stop_timer=d.env.after(rule.delay,function()
                item.stop_timer=nil
                if d.active[slot]==item then stop(d,e,slot,item) end
              end)
            end
            break
          end
        end
        if not d.active[slot] or item.stop_timer then break end
      end
    end
  end
end

local function place_world(d,e,action,origin)
  local points, pos = {}, {}
  for i, component in ipairs(action.position) do
    local name = component.tag or ""
    local point = points[name]
    if not point then
      if component.tag then point=e:tag(name) else point=origin or e:position() end
      if not point then return false end
      points[name]=point
    end
    pos[i] = point[component.axis] + component.offset
  end
  local handle=d.env.play(action.effect:gsub("^entities/",""),pos)
  if handle then d.env.after(action.lifetime,function() d.env.stop(handle) end) end
  return handle~=nil
end

function M.dispatch(d,e,key,origin)
  local actions=d and d.cues[key]
  if not actions then return false end
  M.check_animation(d,e)
  if not d.entity_lifetime then d.animation=e:current_animation() end
  local now=d.env.now()
  forget(d,now)
  for _, a in ipairs(actions) do
    if a.op=="sound" then
      if key~="death" or e:definition() then
        (d.env.sound or e.play_sound)(e,(a.sound:gsub("^sounds/","")))
      end
    elseif a.op=="world_sound" then
      local position=origin or e:position()
      local emitter=position and (d.env.spawn or entity.spawn)(a.effect:gsub("^entities/",""),position)
      if emitter then
        -- The speaker lets its positional one-shot finish after it is removed.
        emitter:run_event("on")
        emitter:remove()
      end
    elseif a.op=="world" then
      local played=place_world(d,e,a,origin)
      if d.env.note then d.env.note(played and "place" or "refused",a.effect) end
    elseif a.op=="model_curve" then
      if allowed(d,e,a.guard,now) then d.model(e,a) end
    elseif allowed(d,e,a.guard,now) then
      local slot=a.slot
      local old=d.active[slot]
      if a.op=="stop" then
        if old then
          if a.delay==0 then stop(d,e,slot,old)
          else
            if old.stop_timer then old.stop_timer:cancel() end
            old.stop_timer=d.env.after(a.delay,function()
              old.stop_timer=nil
              if d.active[slot]==old then stop(d,e,slot,old) end
            end)
          end
        end
      else
        if old then stop(d,e,slot,old) end
        local item={wound_stops=a.wound_stops,native=not a.attached and (not a.paths or slot:sub(1,7)~="ribbon_")}
        for _,rule in ipairs(a.wound_stops or {}) do
          for _,name in ipairs(rule.wounds) do
            if d.env.wound(e,name) then d.opened[name]=true end
          end
        end
        d.active[slot]=item
        local function start()
          item.timer=nil
          if d.active[slot]~=item then return end
          if not e:alive() or not d.entity_lifetime and e:current_animation()~=d.animation then stop(d,e,slot,item);return end
          item.playing=not item.native or d.env.play(e,slot)
          if a.attached then
            local effect=a.attached.effect:gsub("^entities/","")
            item.attached={}
            local tags=a.attached.tags
            for _,tag in ipairs(#tags>0 and tags or {false}) do
              local handle=d.env.play(effect,e,tag or nil)
              if handle then item.attached[#item.attached+1]=handle end
            end
            item.playing=#item.attached>0
          end
          if a.paths and item.playing then
            d.ribbon=d.ribbon or require("darkages_ribbon")
            item.started,item.duration,item.lifetime=d.env.now(),a.duration,a.lifetime
            item.paths=d.ribbon.open(a.paths,item.started)
            if not d.ribbon.draw(item.paths,e,0,a.duration,a.lifetime,d.env.spawn or entity.spawn) then
              stop(d,e,slot,item)
              item.playing=false
            end
          end
          if d.env.note then d.env.note(item.playing and "start" or "refused",slot) end
          if not item.playing then d.active[slot]=nil;return end
          item.timer=d.env.after(a.lifetime,function()
            if d.active[slot]==item then
              if item.paths then d.ribbon.close(item.paths) end
              for _,handle in ipairs(item.attached or {}) do d.env.stop(handle) end
              d.active[slot]=nil
            end
          end)
        end
        if a.delay==0 then start() else item.timer=d.env.after(a.delay,start) end
      end
    elseif d.env.note then d.env.note("blocked",a.slot) end
  end
  return true
end

return M
