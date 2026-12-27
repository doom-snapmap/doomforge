-- Play finite render-model curves on every part, including a part that binds mid-curve.
local companions = require("render_companions")
local M = {}

local function apply(part, curve, elapsed)
  local a = curve.action
  local left = math.max(0, a.milliseconds - math.floor(1000*elapsed + .5))
  local t = a.milliseconds > 0 and 1-left/a.milliseconds or 1
  if a.field == "scale" then
    local lo, hi = a.from, a.to
    local x, y, z = lo[1]+(hi[1]-lo[1])*t, lo[2]+(hi[2]-lo[2])*t, lo[3]+(hi[3]-lo[3])*t
    part:run_event("lerpRenderScale", x, y, z, 0, 0, 0)
    if left > 0 then part:run_event("lerpRenderScale", hi[1], hi[2], hi[3], left, 0, 0) end
  else
    local value = a.from + (a.to-a.from)*t
    part:run_event("lerpRenderParmFrom", curve.parm, {value,0,0}, 0, {a.to,0,0}, 0, left)
  end
end

function M.bind(def, now, after, cues)
  if type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true then
    return function() end
  end
  if cues then
    local used = false
    for _, actions in pairs(cues) do
      for _, a in ipairs(actions) do if a.op == "model_curve" then used = true end end
    end
    if not used then return end
  end
  local actors = {}
  companions.observe(def, {on_ready=function(owner, parts)
    local state = actors[owner]
    if state then
      for _, curve in pairs(state.curves) do
        for _, part in ipairs(parts) do apply(part, curve, now()-curve.at) end
      end
    end
  end})
  on.remove(def, function(owner)
    local state = actors[owner]
    if state then for _, timer in pairs(state.pending) do timer:cancel() end end
    actors[owner] = nil
  end)
  return function(owner, a)
    local state = actors[owner] or {curves={}, pending={}}
    actors[owner] = state
    local field = a.field
    if state.pending[a] then state.pending[a]:cancel(); state.pending[a]=nil end
    local at = now()+a.delay
    local function begin()
      state.pending[a] = nil
      local curve = {action=a, at=at}
      if field ~= "scale" then curve.parm = decl("renderParm", native(field)) end
      state.curves[field] = curve
      local elapsed = math.max(0, now()-at)
      companions.each(owner, function(part) apply(part, curve, elapsed) end)
    end
    if a.delay > 0 then state.pending[a] = after(a.delay, begin) else begin() end
  end
end

return M
