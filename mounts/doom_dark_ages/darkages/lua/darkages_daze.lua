-- Per-actor damage meter. Source pain selections supply the animation cycle.
local M = {}

function M.new(settings)
  if not settings then return nil end
  return {settings=settings, value=0, segment=1, visible=settings.meter.showDazeMeter==true}
end

function M.decay(state, now)
  if not state or state.value<=0 or not state.nextDecay then return end
  local row=state.settings.meter.dazeMeterSegments[state.segment]
  if not row or now<=state.nextDecay or row.lockSegment and state.value>=row.maxDamage then return end
  state.value=math.max(0,state.value+(row.decayRate or 0)*(now-state.nextDecay))
  state.nextDecay=now
end

function M.damage(state, hit, now)
  if not state or not hit.amount or hit.amount<=0 then return end
  local meter=state.settings.meter
  if state.untilTime and not meter.allowFillDuringDaze then return end
  if hit.attacker and not meter.allowAIAttacker and not hit.attacker:is_player() and hit.attacker:monster_type() then return end
  if meter.meterDamageFilter or meter.aiConditionFilterList then return end
  M.decay(state,now)
  local amount=hit.amount
  local name=(hit.damage or ""):gsub("^mods/[^/]+/","")
  local auto=state.settings.autofill[name]
  local segments=meter.dazeMeterSegments
  local last=auto and (auto.fillAll and #segments or math.min(#segments,state.segment+(auto.numSegmentsToFill or 0)-1))
  while state.segment<=#segments do
    local row=segments[state.segment]
    if row.segmentDamageFilter or not row.maxDamage or row.maxDamage<=0 then return end
    state.nextDecay=now+(row.decayDelay or 0)/1000
    if last and state.segment<=last then amount=math.max(amount,row.maxDamage-state.value) end
    state.value=state.value+amount
    if state.value<row.maxDamage then return end
    amount=state.value-row.maxDamage
    state.value=0
    state.segment=state.segment+1
    if state.segment>#segments then
      state.segment=1
      return meter.forceDazeOnMeterFill~=false and "PAIN_DAZE" or row.fillPainType
    end
    if row.fillPainType and not (last and state.segment<=last) then return row.fillPainType end
  end
end

local function eligible(flags,air)
  for _,flag in ipairs(flags) do
    if flag~="AICONTEXT_AIRBORNE" or not air then return false end
  end
  return true
end

function M.begin(e,state,routes,now,blend)
  if not routes then return false end
  local air=e:is_on_ground()==false
  local best,score=nil,-1
  for _,row in ipairs(routes) do
    local n=#row.context_flags+#row.set_context_flags
    if n>score and eligible(row.context_flags,air) and eligible(row.set_context_flags,air) then best,score=row,n end
  end
  if not best then return false end
  if state.untilTime then
    local extension=state.settings.extend
    if extension<0 then extension=state.settings.duration end
    state.untilTime=math.max(state.untilTime,now+extension/1000)
    return true
  end
  local duration=state.settings.duration
  local untilTime=duration==0 and math.huge or now+duration/1000
  local previous=e:current_animation()
  local idle=best.release_destinations[1]
  for _,dest in ipairs(best.release_destinations) do if dest==previous then idle=dest;break end end
  e:force_animation_via(best.loop,best.enter,blend)
  state.route,state.idle,state.untilTime,state.leaving=best,idle,untilTime,false
  return true
end

function M.update(e,state,now,blend)
  if not state or not state.untilTime then return false end
  if now<state.untilTime then return true end
  if not state.leaving then
    e:force_animation_via(state.idle,state.route.exit,blend)
    state.leaving=true
    return true
  end
  local current=e:current_animation()
  if current==state.route.enter or current==state.route.loop or current==state.route.exit then return true end
  state.untilTime,state.route,state.idle=nil,nil,nil
  return false
end

return M
