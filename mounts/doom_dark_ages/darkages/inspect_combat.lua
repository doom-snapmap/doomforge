-- Load the shipped modules with the product SDK and report each unimplemented source class.
local roots = {assert(arg[1]), assert(arg[2])}
local fallback = require
function require(name)
  if package.loaded[name] ~= nil then return package.loaded[name] end
  local rel = name:gsub("%.", "/") .. ".lua"
  for _,root in ipairs(roots) do
    local path = root .. "/" .. rel
    local file = io.open(path, "rb")
    if file then
      local source = file:read("a")
      file:close()
      local module = assert(load(source, "@" .. path, "t"))(name, path)
      if module == nil then module = true end
      package.loaded[name] = module
      return module
    end
  end
  return fallback(name)
end
-- Inspect bindings only. No effects run during the class walk.
render = {}
local here = arg[0]:match("^(.*[/\\])") or ""
on = dofile(here .. "../sim/mock_hooks.lua")({defs={}})
local data=require("combat_data")
if data.summons then data.summons.entities={} end
local modules={graph=require("combat_fsm"),attacks=require("attack_graph")}
if data.components.flight_offsets then modules.flight=require("darkages_flight") end
if data.components.prediction or data.components.throw_variants then modules.aim=require("darkages_aim") end
if data.summons then modules.summons=require("darkages_summons") end
local combat=require("darkages_combat").bind("actors/test",data,modules)
local graph=require("combat_fsm")
local missing={}
local attack_sites={}
local known={}
local function register_attack(node,path,active,role)
  if type(node)~="table" then return end
  if node.enabled==false or (node.params and node.params.enabled==false) then active=false end
  if role and node.class then
    local options=node.params or {}
    local flags=" "..(options.flags or "").." "..(options.conditionFlags or "").." "
    local enabled=active and not flags:find(" DISABLED ",1,true) and not flags:find(" CF_DISABLED ",1,true)
    local names=graph.vocabulary[role=="condition" and "conditions" or "snippets"]
    local key=role.." "..node.class
    if not known[key] then
      local present=false
      for _,name in ipairs(names) do if name==node.class then present=true; break end end
      if not present then names[#names+1]=node.class end
      known[key]=true
    end
    attack_sites[#attack_sites+1]={role,node.class,path,enabled}
  end
  for key,child in pairs(node) do
    if type(child)=="table" then
      local next_role = type(key)=="number" and role or nil
      if key=="conditions" or key=="requiredConditions" then next_role="condition"
      elseif type(key)=="string" and key:match("^snippets") then next_role="snippet" end
      register_attack(child,path.."/"..tostring(key),active,next_role)
    end
  end
end
register_attack(require("attack_graph").edit,"attack_graph",true)
local count=0
for _,names in pairs(graph.vocabulary) do count=count+#names end
print("class_roles\t"..count)
for _,name in ipairs(require("fsm").missing_classes(graph,combat.classes.conditions,combat.classes.actions)) do
  print("missing\t"..name)
  missing[name]=true
end

-- For ordinary encounters only the leader and debug-test predicates are constant.
local function possible(p,allow_or)
  local checks=p and p.requiredConditions or {}
  local any=allow_or and (" "..(p and p.flags or "").." "):find(" FLAG_OR_CONDITIONS ",1,true)
  for _,check in ipairs(checks) do
    local opt=check.params or {}
    local flags=" "..(opt.conditionFlags or "").." "
    local ok=true
    if not flags:find(" CF_DISABLED ",1,true) and (check.class=="idAICondition_Shared_IsLeaderType"
        or check.class=="idAICondition_Shared_ShouldRunBehaviorTestFSM") then
      ok=combat.classes.conditions[check.class]({m={mem={}}},opt)
      if opt.invertLogic or flags:find(" CF_INVERT_LOGIC ",1,true) then ok=not ok end
    end
    if any and ok then return true end
    if not any and not ok then return false end
  end
  return not any or #checks==0
end

local reached,links={},{}
local function visit(group,name)
  local f=graph.fsms[group]
  local n=f and f.states[name]
  if not n or reached[n] or n.disabled then return end
  reached[n]=true
  if n.childFSM and graph.fsms[n.childFSM] then visit(n.childFSM,graph.fsms[n.childFSM].default) end
  for _,index in ipairs(n.links) do
    local link=graph.links[index]
    local to=f.states[link.to]
    if not link.disabled and to and not to.disabled and possible(link.params,false) and possible(to.params,true) then
      links[link]=true
      visit(group,link.to)
    end
  end
end
visit(graph.root,graph.fsms[graph.root].default)

local function site(role,class,path,accessible)
  local key=class and role.." "..class
  if key and missing[key] then
    print(table.concat({"site",key,accessible and "possible" or "excluded",path},"\t"))
  end
end
local function inspect(node,path,accessible)
  if type(node)~="table" then return end
  local p=node.params or {}
  local disabled=(" "..(p.flags or "").." "):find(" DISABLED ",1,true)
  local condition_disabled=(" "..(p.conditionFlags or "").." "):find(" CF_DISABLED ",1,true)
  site("snippet",node.class,path,accessible and not disabled)
  site("condition",node.class,path,accessible and not condition_disabled)
  for key,v in pairs(node) do
    if type(v)=="table" then inspect(v,path.."/"..tostring(key),accessible) end
  end
end
for _,row in ipairs(attack_sites) do site(table.unpack(row)) end
for _,group in ipairs(graph.fsm_order) do
  local f=graph.fsms[group]
  inspect(f.fsmType_new,group,reached[f.states[f.default]])
  for _,name in ipairs(f.state_order) do
    local state,path=f.states[name],group.."/"..name
    if not state.disabled then
      site("state",state.class,path,reached[state])
      inspect(state.params,path,reached[state])
    end
  end
end
for _,link in ipairs(graph.links) do
  local path=link.fsm.."/"..link.from.."->"..link.to
  if not link.disabled then
    site("transition",link.class,path,links[link])
    inspect(link.params,path,links[link])
  end
end
