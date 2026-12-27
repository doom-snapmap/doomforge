-- Native frame commands switch surfaces during authored clips. Host
-- fallback for a combat-graph cloak request or a death outside a clip.
local C = {}
local definitions = {}
local watcher

-- on.death runs only on the host. Material overrides are local, whereas
-- health is in the actor's snapshot. This also covers clients joining
-- while a corpse is still present. Never control the remote AI.
local function reveal_corpses()
  for _, e in ipairs(entity.all("ai")) do
    if not e:alive() and definitions[e:definition()] then
      local data = e:data()
      if data and not data.cloak_revealed then
        local surfaces = e:surfaces()
        local complete = surfaces and #surfaces > 0
        for _, row in ipairs(surfaces or {}) do
          local plain, n = (row.material or ""):gsub("^(mods/[^/]+/)phase/", "%1", 1)
          if n == 1 and not e:set_surface_material(row.index, plain) then complete = false end
        end
        data.cloak_revealed = complete
      end
    end
  end
end

function C.attach(brain)
  local actors = {}
  local function observe(e)
    local a = { surfaces = {} }
    actors[e] = a
    if e.surfaces then
      for _, row in ipairs(e:surfaces() or {}) do
        local name = row.material or ""
        local plain, count = name:gsub("^(mods/[^/]+/)phase/", "%1", 1)
        if count == 1 then
          a.surfaces[#a.surfaces+1] = { index=row.index, phase=name, plain=plain }
        end
      end
    end
    return a
  end

  local function apply(e, a, phase)
    if a.dead or not e.set_surface_material then return end
    for _, s in ipairs(a.surfaces) do
      local material = e:surface_material(s.index)
      if phase and material == s.plain then
        e:set_surface_material(s.index, nil)
      elseif not phase and material == s.phase then
        e:set_surface_material(s.index, s.plain)
      end
    end
  end

  local function wrap(name, before)
    local prior = brain[name]
    brain[name] = function(e, ...)
      before(e)
      if prior then return prior(e, ...) end
    end
  end

  wrap("spawn", observe)
  wrap("death", function(e)
    local a = actors[e] or observe(e)
    apply(e, a, false)
    a.dead = true
  end)
  wrap("remove", function(e) actors[e] = nil end)
  local fx = brain.adapter.fx_condition
  brain.adapter.fx_condition = function(e, condition, start)
    if start and condition == "FX_CINEMATIC_5" and actors[e] then
      apply(e, actors[e], true)
    end
    if fx then return fx(e, condition, start) end
  end
  local client = brain.client or {}
  brain.client = client
  local prior = client.bind
  client.bind = function(def)
    if prior then prior(def) end
    definitions[def] = true
    if not watcher and every and entity and entity.all then
      watcher = every(0.1, reveal_corpses)
    end
  end
  return brain
end

return C
