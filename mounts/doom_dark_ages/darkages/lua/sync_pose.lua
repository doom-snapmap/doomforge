local M = {}

local function is_client()
  return type(net) == "table" and type(net.is_client) == "function" and net.is_client() == true
end

local function strip_mod_prefix(def)
  if type(def) ~= "string" then return nil end
  return (def:gsub("^mods/[^/]+/", ""))
end

local function is_alive(ent)
  if not ent then return false end
  if type(ent.alive) ~= "function" then return true end
  local ok, v = pcall(ent.alive, ent)
  return ok and v == true
end

function M.bind(program, definitions)
  local casts, members, pending = {}, {}, {}
  local function remove(entity)
    pending[entity] = nil
    local entry = members[entity]
    if not entry then return end
    local cast = entry.cast
    if cast.bound then
      if is_alive(cast.roles[1]) then
        pcall(cast.roles[1].unbind_pose, cast.roles[1])
      end
      cast.bound = false
    end
    cast.roles[entry.role] = nil
    members[entity] = nil
    if not next(cast.roles) then casts[entry.conductor] = nil end
  end

  local function try_bind_cast(cast)
    if cast.bound then return end
    local others = {}
    for i = 1, #definitions do
      if not cast.roles[i] then return end
      if i > 1 then others[i - 1] = cast.roles[i] end
    end
    local ok, why = cast.roles[1]:bind_pose(program, others)
    cast.bound = ok
    if not ok then warn(why) end
  end

  if is_client() then
    local role_by_def = {}
    for role, variants in ipairs(definitions) do
      for _, def in ipairs(variants) do
        role_by_def[def] = role
      end
    end
    local function poll()
      for entity, entry in pairs(members) do
        local keep = is_alive(entity)
        if keep and type(entity.sync_partner) == "function" then
          local ok_s, _, _, conductor = pcall(entity.sync_partner, entity)
          keep = ok_s and conductor == entry.conductor
        end
        if not keep then remove(entity) end
      end
      local list = entity.all()
      if type(list) ~= "table" then return end
      for _, entity in ipairs(list) do
        if not members[entity] and is_alive(entity) and type(entity.definition) == "function" then
          local ok_d, raw_def = pcall(entity.definition, entity)
          local norm_def = ok_d and strip_mod_prefix(raw_def) or nil
          local role = (ok_d and role_by_def[raw_def]) or (norm_def and role_by_def[norm_def])
          if role and type(entity.sync_partner) == "function" then
            local ok_s, _, _, conductor = pcall(entity.sync_partner, entity)
            if ok_s and conductor then
              local cast = casts[conductor] or {roles = {}}
              casts[conductor] = cast
              if not cast.roles[role] then
                cast.roles[role] = entity
                members[entity] = {cast = cast, conductor = conductor, role = role}
                try_bind_cast(cast)
              end
            end
          end
        end
      end
    end
    if type(every) == "function" then
      every(0.05, poll)
    elseif type(on) == "table" and type(on.tick) == "function" then
      on.tick("darkages_sync_pose_client", poll)
    end
    return
  end

  local function attach(entity, role, tries)
    if not pending[entity] then return end
    local _, _, conductor = entity:sync_partner()
    if not conductor then
      if tries > 0 then after(0.05, function() attach(entity, role, tries - 1) end)
      else pending[entity] = nil end
      return
    end
    pending[entity] = nil
    local cast = casts[conductor] or {roles = {}}
    casts[conductor] = cast
    if cast.roles[role] then
      warn("Two execution models claimed the same pose role")
      return
    end
    cast.roles[role] = entity
    members[entity] = {cast = cast, conductor = conductor, role = role}
    try_bind_cast(cast)
  end
  for role, variants in ipairs(definitions) do
    for _, def in ipairs(variants) do
      on.spawn(def, function(entity)
        pending[entity] = true
        attach(entity, role, 8)
      end)
      on.remove(def, remove)
    end
  end
end

return M
