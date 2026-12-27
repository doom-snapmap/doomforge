-- requires.lua <scripts folder> <product src/sdk/lua> <entry name>
-- The modules a mod's entry script loads, under the product's own require (doomforge.doom2016.checks.requires).
--
-- The entry runs as the product starts it at map start, with `require` exactly as the product's runtime loads a
-- module (snapmap-plus src/backend/script/script_lib_base.c sb_require): a name of [A-Za-z0-9_-] only, the mod's
-- scripts/lib/<name>.lua, else one of the SDK's libraries Snapmap+ ships (src/sdk/lua). Every product call is a no-op
-- stub: what is watched is the modules the entry and its brain's construction ask for, not what the brain does (the
-- product API check names every call the scripts make). One line per module asked for:
--   LOADED mod|sdk <name>
--   MISSING <name> pcall|direct      (pcall: the asker was pcall(require, ...), so nothing in the game reports it)
-- then ENTRY ok, or ENTRY error <message>.
local SCRIPTS, SDK, ENTRY = assert(arg[1]), assert(arg[2]), assert(arg[3])
local loaded, said = {}, {}
local function readable(p) local f = io.open(p, "rb"); if f then f:close(); return true end return false end
local function once(line) if not said[line] then said[line] = true; print(line) end end

-- pcall(require, name): the next require call is the protected one (the host has no debug library to ask the caller)
local real_pcall, protected_next = pcall, false

local function product_require(name)
  local protected = protected_next
  protected_next = false
  if type(name) ~= "string" or not name:match("^[A-Za-z0-9_%-]+$") then
    error("\"require\" was given " .. tostring(name), 2)
  end
  if loaded[name] ~= nil then return loaded[name] end
  local path, from = SCRIPTS .. "/lib/" .. name .. ".lua", "mod"
  if not readable(path) then path, from = SDK .. "/" .. name .. ".lua", "sdk" end
  if not readable(path) then
    once("MISSING " .. name .. " " .. (protected and "pcall" or "direct"))
    error("\"require\" found no scripts\\lib\\" .. name .. ".lua in this mod", 2)
  end
  once("LOADED " .. from .. " " .. name)
  local chunk = assert(loadfile(path, "t", _ENV))
  local v = chunk(name)
  if v == nil then v = true end
  loaded[name] = v
  return v
end

local stub
stub = setmetatable({}, { __index = function() return stub end, __call = function() return stub end })
on = setmetatable({}, { __index = function() return function() end end })
-- Both forms register callbacks without running them while the entry loads.
on.enemy = function() return on end
warn, after = function() end, function() end
native = function(n) return n end
require = product_require
pcall = function(f, ...)
  protected_next = f == product_require
  return real_pcall(f, ...)
end
setmetatable(_G, { __index = function() return stub end })

local chunk = assert(loadfile(SCRIPTS .. "/" .. ENTRY .. ".lua", "t", _ENV))
local ok, err = real_pcall(chunk)
print(ok and "ENTRY ok" or ("ENTRY error " .. tostring(err):gsub("\n", " ")))
