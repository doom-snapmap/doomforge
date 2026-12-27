local M = {}
local classes, child_defs, child_actors, actors, links = {}, {}, {}, {}, {}
local client_poller_installed = false

local function is_client()
  return type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true
end

local function state(owner)
  actors[owner] = actors[owner] or {slots={}}
  return actors[owner]
end

local function class(def)
  classes[def] = classes[def] or {definition=def, observers={}}
  return classes[def]
end

local function ready(owner, row)
  local cfg = row.class
  if row.ready or not cfg or not cfg.count then return end
  for i = 1, cfg.count do
    if not row.slots[i] then return end
  end
  row.ready = true
  for _, obs in ipairs(cfg.observers) do obs.on_ready(owner, {table.unpack(row.slots, 1, cfg.count)}) end
end

local function unbind(owner, row)
  if row.ready then
    row.ready = false
    for _, obs in ipairs(row.class.observers) do
      if obs.on_unbind then obs.on_unbind(owner) end
    end
  end
end

function M.observe(def, callbacks)
  local cfg = class(def)
  cfg.observers[#cfg.observers + 1] = callbacks
  for owner, row in pairs(actors) do
    if row.class == cfg and row.ready then callbacks.on_ready(owner, {table.unpack(row.slots, 1, cfg.count)}) end
  end
end

function M.each(owner, visit)
  visit(owner)
  local row = actors[owner]
  if row then for _, part in pairs(row.slots) do visit(part) end end
end

local function apply(part, mask)
  if mask then
    for _, name in ipairs(mask.hide) do part:run_event("hideShowMesh", true, name) end
    for _, name in ipairs(mask.show) do part:run_event("hideShowMesh", false, name) end
  end
end

local function client_poll()
  for part, link in pairs(links) do
    if part:parent() ~= link.owner or link.owner:definition() ~= link.class.definition then
      local row = actors[link.owner]
      if row and row.slots[link.index] == part then
        unbind(link.owner, row)
        row.slots[link.index] = nil
      end
      part:mirror_parent_looks(false)
      links[part] = nil
    end
  end
  for owner, row in pairs(actors) do
    if not next(row.slots) then
      unbind(owner, row)
      actors[owner] = nil
    end
  end
  for _, part in ipairs(entity.all()) do
    if not links[part] then
      -- definition() returns a relative name only for this mod's entities.
      local def = part:definition()
      local idx, cfg = child_defs[def], child_actors[def]
      if cfg then
        -- The host binds each render child. The snapshot restores that parent
        -- when both entities are available, including after a late join.
        local owner = part:parent()
        if owner and owner:definition() == cfg.definition then
          local row = state(owner)
          if not row.slots[idx] then
            part:mirror_parent_looks(true)
            row.class = cfg
            row.slots[idx] = part
            links[part] = {owner=owner, index=idx, class=cfg}
            ready(owner, row)
          end
        end
      end
    end
  end
end

local function ensure_client_poller()
  if client_poller_installed then return end
  client_poller_installed = true
  if type(every) == "function" then
    every(0.05, client_poll)
  elseif type(on) == "table" and type(on.tick) == "function" then
    on.tick("darkages_render_companions_client", client_poll)
  end
end

function M.bind(actor, def, index, count, wounds)
  local client = is_client()
  local cfg = class(actor)
  if not cfg.count then
    cfg.count = count
    if not client then
      on.spawn(actor, function(owner)
        local row = state(owner)
        row.class = cfg
        ready(owner, row)
      end)
      on.wound(actor, function(owner, node)
        local row = actors[owner]
        if row then
          for _, part in pairs(row.slots) do apply(part, links[part].masks[node]) end
        end
      end)
      on.remove(actor, function(owner)
        local row = actors[owner]
        if row then
          unbind(owner, row)
          actors[owner] = nil
          for _, part in pairs(row.slots) do
            if not (links[part] and links[part].owned) then part:remove() end
          end
        end
      end)
    end
  end
  assert(cfg.count == count)
  if child_defs[def] then
    assert(child_defs[def] == index)
    return
  end
  child_defs[def] = index
  child_actors[def] = cfg
  local masks = {}
  for path, mask in pairs(wounds) do
    local node = path:match("([^/]+)$")
    assert(node and not masks[node], "Ambiguous wound node for " .. def)
    masks[node] = mask
  end
  if client then
    ensure_client_poller()
    return
  end
  local pending = {}
  on.remove(def, function(part)
    pending[part] = nil
    local link = links[part]
    if link then
      local row = actors[link.owner]
      if row and row.slots[index] == part then
        unbind(link.owner, row)
        row.slots[index] = nil
      end
      links[part] = nil
    end
  end)
  on.spawn(def, function(part)
    pending[part] = true
    local function attach(remaining)
      if not pending[part] then return end
      local owner = part:get("animationMaster")
      if not owner then
        if remaining > 0 then
          after(0.05, function() attach(remaining - 1) end)
        else
          pending[part] = nil
          warn(def .. " has no animation owner")
          part:remove()
        end
        return
      end
      pending[part] = nil
      -- The web supplies motion; the spatial bind follows the owner's entity origin.
      local angles = owner:run_event("getAngles")
      part:set_position(owner:position())
      part:run_event("setAngles", {pitch=angles.pitch or angles.x, yaw=angles.yaw or angles.y, roll=angles.roll or angles.z})
      part:run_event("bind", owner)
      if part:run_event("getBindParent") ~= owner then
        warn(def .. " could not bind to its animation owner")
        part:remove()
        return
      end
      if part.mirror_parent_looks then part:mirror_parent_looks(true) end
      local row = state(owner)
      if row.slots[index] then
        unbind(owner, row)
        row.slots[index]:remove()
      end
      local owned = owner.spawn_id and part.spawn_id and require("enemy").own(owner, part)
      row.slots[index] = part
      links[part] = {owner=owner, masks=masks, owned=owned}
      if next(masks) then
        local wounds_list, why = owner:wounds_open()
        if wounds_list then
          for _, node in ipairs(wounds_list) do apply(part, masks[node]) end
        else
          warn("Cannot read initial wounds for " .. def .. ": " .. tostring(why))
        end
      end
      -- The actor propagates later hide/show events to its spatially bound children.
      local hidden = owner:run_event("isHidden")
      part:run_event((hidden == false or hidden == 0) and "show" or "hide")
      ready(owner, row)
    end
    attach(8)
  end)
end

return M
