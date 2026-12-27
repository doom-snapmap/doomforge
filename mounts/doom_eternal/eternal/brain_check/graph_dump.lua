-- graph_dump.lua <dir of the converted modules> <graph module>: every state, link and class object of a converted
-- Eternal aifsmmanager graph (doomforge.eternal.rules.brain.fsm_lua), with every parameter, as JSON on stdout.
--
--   { root, fsms = [ { name, default, states = [ name ] } ],
--     states = [ { fsm, name, class, child, disabled, params } ],
--     links = [ { pos, index, fsm, name, from, to, class, code, order, disabled, params } ],
--     objects = [ { owner, class, path } ] }      -- every { class = ..., params = ... } nested in a state or a link
--
-- params is the class object's parameters with nested class objects replaced by { ["@class"] = name } (each listed
-- in objects with the dotted path it sits at); a number written { value = x } stays as it is.
local dir, modname = arg[1], arg[2]
package.path = dir .. "/?.lua;" .. package.path
local G = require(modname)

local function js(v)
  local t = type(v)
  if t == "nil" then return "null" end
  if t == "boolean" then return tostring(v) end
  if t == "number" then
    if v ~= v or v == math.huge or v == -math.huge then return "null" end
    return string.format("%.17g", v)
  end
  if t == "string" then return '"' .. v:gsub('[%c"\\]', function(c) return string.format("\\u%04x", c:byte()) end) .. '"' end
  local n = 0
  for _ in pairs(v) do n = n + 1 end
  if n == #v then
    local o = {}
    for i, x in ipairs(v) do o[i] = js(x) end
    return "[" .. table.concat(o, ",") .. "]"
  end
  local keys, o = {}, {}
  for k in pairs(v) do keys[#keys + 1] = k end
  table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
  for _, k in ipairs(keys) do o[#o + 1] = js(tostring(k)) .. ":" .. js(v[k]) end
  return "{" .. table.concat(o, ",") .. "}"
end

local objects = {}
local function strip(owner, p, path)
  if type(p) ~= "table" then return p end
  if type(p.class) == "string" and (p.params ~= nil) then
    -- Recursing can append more objects. Compute the index only afterwards,
    -- otherwise this assignment overwrites the first child visited by pairs().
    local params = strip(owner, p.params, path)
    objects[#objects + 1] = { owner = owner, class = p.class, path = path, params = params }
    return { ["@class"] = p.class }
  end
  local out = {}
  for k, v in pairs(p) do out[k] = strip(owner, v, path == "" and tostring(k) or (path .. "." .. tostring(k))) end
  return out
end

local out = { root = G.root, fsms = {}, states = {}, links = {}, objects = objects }
for _, fname in ipairs(G.fsm_order or {}) do
  local f = G.fsms[fname]
  local names = {}
  for _, s in ipairs(f.state_order or {}) do names[#names + 1] = s end
  out.fsms[#out.fsms + 1] = { name = fname, default = f.default, states = names }
  for _, sname in ipairs(f.state_order or {}) do
    local s = f.states[sname]
    local owner = "state " .. fname .. "/" .. sname
    out.states[#out.states + 1] = { fsm = fname, name = sname, class = s.class, child = s.childFSM or s.childFSMName or s.child,
      disabled = s.disabled or false, links = s.links, params = strip(owner, s.params or {}, "") }
  end
end
for pos, l in ipairs(G.links or {}) do
  local owner = "link " .. tostring(pos) .. " " .. tostring(l.name)
  out.links[#out.links + 1] = { pos = pos, index = l.index, fsm = l.fsm, name = l.name, from = l.from, to = l.to,
    class = l.class, code = l.transCode, order = l.orderIndex, disabled = l.disabled or false,
    params = strip(owner, l.params or {}, "") }
end
table.sort(objects, function(a, b)
  if a.owner ~= b.owner then return a.owner < b.owner end
  return a.path < b.path
end)
io.write(js(out))
