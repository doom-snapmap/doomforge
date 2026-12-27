-- One Dark Ages attack route. Its animation owns the swept joints and damage.
local sdk = require("enemy")
local snapmap = require("enemy_snapmap")
local M = {}
local A = snapmap.default_adapter()

local function arc_delta(a, b)
  return (a - b + 180) % 360 - 180
end

local function eligible(data, state, e, t, at)
  local p, q, heading = e:position(), t:position(), e:yaw()
  if not p or not q or not heading then return false end
  local dx, dy, dz = q.x - p.x, q.y - p.y, q.z - p.z
  local flat = math.sqrt(dx*dx + dy*dy)
  local distance = math.sqrt(flat*flat + dz*dz)
  local yaw = math.deg(math.atan(dy, dx)) - heading
  local pitch = math.deg(math.atan(dz, flat))
  for _, rule in ipairs(data.criteria) do
    if (rule.distance_min and distance < rule.distance_min) or (rule.distance_max and distance > rule.distance_max)
        or (rule.height_min and dz < rule.height_min) or (rule.height_max and dz > rule.height_max) then
      return false, "distance"
    end
    if (rule.yaw_half and math.abs(arc_delta(yaw, rule.yaw or 0)) > rule.yaw_half)
        or (rule.pitch_half and math.abs(pitch) > rule.pitch_half) then return false, "direction" end
    for _, name in ipairs(rule.timers) do
      if (state.timers[name] or 0) > at then return false end
    end
    if #rule.walk_states > 0 then
      local stopped = e:move_done()
      local allowed = false
      for _, mode in ipairs(rule.walk_states) do
        allowed = allowed or (stopped ~= false and mode == "VALIDITY_USABLE_WHILE_STOPPED")
                          or (stopped == false and mode == "VALIDITY_USABLE_WHILE_WALKING")
      end
      if not allowed then return false end
    end
  end
  if data.visibility and not e:can_see(t) then return false end
  if data.direct_nav and not e:clear_walk_line(t) then return false end
  return true
end

function M.bind(def, data)
  local function cancel(e)
    local s = sdk.state(e)
    if s then s.active = nil end
  end
  local function finish(s, at)
    for name, seconds in pairs(data.finish_timers) do s.timers[name] = at + seconds end
    s.active = nil
  end
  local function think(e, dt, t, s)
    local at = now()
    local swing = s.active
    if swing then
      local node = e:current_animation()
      if node == data.via then swing.entered = true end
      if at <= swing.requested then return end
      if swing.entered and node == data.dest and e:animation_event("DEST_REACHED") then finish(s, at)
      elseif swing.entered and node ~= data.via and node ~= data.dest and not data.bridges[node] then cancel(e)
      elseif not swing.entered and at - swing.requested > data.duration + data.blend then cancel(e) end
      return
    end
    if t:off_limits() then return end
    local ok, reason = eligible(data, s, e, t, at)
    if not ok then
      if reason == "distance" then A.move_to_entity(e, t, 0) end
      e:face(t)
      return
    end
    A.stop(e)
    local facing = t
    if data.lead > 0 then
      local q, v = t:position(), t:velocity()
      if q and v then facing = {x=q.x+v.x*data.lead, y=q.y+v.y*data.lead, z=q.z+v.z*data.lead} end
    end
    e:face(facing)
    e:aim_at(t)
    s.active = {requested = at}
    e:force_animation_via(data.dest, data.via, data.blend)
  end
  local function cue(e, channel, args, s)
    local swing = s.active
    if channel ~= "darkages" or not swing then return end
    if args[1] == "attack_check" or args[1] == "release_wait" then
      swing.entered = true
      swing[args[1]] = true
    end
  end
  return sdk.class({
    adapter = A, init = function(_, s) s.timers = {} end,
    combat_think = think, suspend = cancel, leave_combat = cancel,
    frame_events = {"darkages"}, frame = cue,
  }):bind(def)
end

return M
