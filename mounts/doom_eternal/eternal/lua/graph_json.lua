-- graph_json.lua <lib dir> <graph module>: a converted combat graph as JSON on stdout, for doomforge.audit brain.
--   { root, fsms = { name = { default, states = { name = { class, child, disabled, reach, need = [cond], links = [link] } } } } }
--   cond = { class, invert, range = [min, max] or null, maxAngle, use2D }
--   link = { to, class, code, disabled, conds = [cond], range, maxAngle, minSeconds }
-- reach: "" when an enabled link from a reachable state names the state (a passthrough only when one of its own
-- links is enabled and leads on) or it is the default of an FSM a reachable state runs; else why not.
local lib, modname = arg[1], arg[2]
package.path = lib .. "/?.lua;" .. package.path
local G = require(modname)
local imm = { idShared_Passthrough_Immediate = true }

local function js(v)
  local t = type(v)
  if t == "nil" then return "null" end
  if t == "boolean" or t == "number" then return tostring(v) end
  if t == "string" then return '"' .. v:gsub('[%c"\\]', function(c) return string.format("\\u%04x", c:byte()) end) .. '"' end
  if #v > 0 or next(v) == nil then
    local o = {}
    for i, x in ipairs(v) do o[i] = js(x) end
    return "[" .. table.concat(o, ",") .. "]"
  end
  local keys, o = {}, {}
  for k in pairs(v) do keys[#keys + 1] = k end
  table.sort(keys)
  for _, k in ipairs(keys) do o[#o + 1] = js(tostring(k)) .. ":" .. js(v[k]) end
  return "{" .. table.concat(o, ",") .. "}"
end
local function num(x) if type(x) == "table" then return x.value end return x end
local function range(p) if type(p) == "table" and type(p.range) == "table" then return { p.range.minRange or false, p.range.maxRange or false } end end
local function cond(c)
  local p = c.params or {}
  local inv = p.invertLogic or (type(p.conditionFlags) == "string" and p.conditionFlags:find("INVERT") ~= nil) or false
  return { class = c.class, invert = inv, range = range(p), maxAngle = num(p.maxAngle), use2D = p.use2Dchecks or false }
end
local function conds(list)
  local o = {}
  for _, c in ipairs(list or {}) do if type(c) == "table" and c.class then o[#o + 1] = cond(c) end end
  return o
end

local reach = {}
local changed = true
local function mark(f, s) local k = f .. "/" .. s; if not reach[k] then reach[k] = true; changed = true end end
local function usable(def, sd, seen)
  if not sd or sd.disabled then return false end
  if not imm[sd.class] then return true end
  seen = seen or {}
  if seen[sd] then return false end
  seen[sd] = true
  for _, pos in ipairs(sd.links or {}) do
    local l = G.links[pos]
    if not l.disabled and usable(def, def.states[l.to], seen) then return true end
  end
  return false
end
mark(G.root, G.fsms[G.root].default)
while changed do
  changed = false
  for fname, def in pairs(G.fsms) do
    for sname, sd in pairs(def.states) do
      if reach[fname .. "/" .. sname] then
        if sd.childFSM and sd.childFSM ~= "" and G.fsms[sd.childFSM] then mark(sd.childFSM, G.fsms[sd.childFSM].default) end
        for _, pos in ipairs(sd.links or {}) do
          local l = G.links[pos]
          if not l.disabled and usable(def, def.states[l.to]) then mark(fname, l.to) end
        end
      end
    end
  end
end

local out = { root = G.root, fsms = {} }
for fname, def in pairs(G.fsms) do
  local f = { default = def.default, states = {} }
  out.fsms[fname] = f
  for sname, sd in pairs(def.states) do
    local p = sd.params or {}
    local why = ""
    if sd.disabled then why = "the state is switched off in the source decl (DEBUGFLAG_DISABLED_STATE)"
    elseif not reach[fname .. "/" .. sname] then why = "no enabled link from a reachable state leads to it" end
    local links = {}
    for _, pos in ipairs(sd.links or {}) do
      local l = G.links[pos]
      local lp = l.params or {}
      links[#links + 1] = { to = l.to, class = l.class, code = l.transCode or false, disabled = l.disabled or false,
                            conds = conds(lp.requiredConditions), range = range(lp), maxAngle = num(lp.maxAngle),
                            minSeconds = num(lp.minSecondsInState) }
    end
    f.states[sname] = { class = sd.class, child = sd.childFSM or false, disabled = sd.disabled or false, reach = why,
                        need = conds(p.requiredConditions), links = links }
  end
end
print(js(out))
