-- product_host.lua: the host H of tyrant_cases.lua inside the Snapmap+ product's own sandboxed
-- script state (work/TB1/proof, "tyrant_proof cases"). The brain's adapter is adapter_product.lua;
-- its calls go through the product's API code (entity, world, AI, combat) to the fake engine
-- seams of the proof harness, which answer from the simulated world (sim_engine.lua over
-- sim_adapter.lua). The Tyrant and its enemy are engine entities of the harness: the Tyrant is
-- recorded as this mod's (placed from its entityDef), the player is not.
--
-- Harness globals (tyrant_proof.c): __eng_new, __eng_live, __eng_launch, __eng_push, __frame,
-- __salt. Test observation only: attack_started and targeting_sequence, which the product adapter
-- leaves empty (no engine call), also note into the sim's log so the cases can read them.

local E = require("sim_engine")
local adapter = require("adapter_product")
local brain_mod = require("tyrant_brain")
local classes_mod = require("eternal_classes")
local attacks = require("eternal_attacks")
local Sim = require("sim_adapter")
ENGINE = E

local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre (doomforge/doom2016/units.py)
local SALT = __salt()
local H = { load = function(name) return require(name) end, frame_rows = require("frame_rows_data") }

local function rain_def()
  for _, d in ipairs(H.modules.targeting.edit.splineTargetingDefinitions) do
    if d.name == "rain" then return d end
  end
end

-- The world's rain obstruction: a ceiling between (or below) the apexes of the rain candidates
-- the targeting would trace now, so `rain_valid` of them stay clear.
local function ceiling(sim)
  local rv = sim.rain_valid or 2
  if rv >= 2 then return nil end
  local def = rain_def()
  local me, t = sim.me.pos, sim.enemy_ent
  local launch = sim.tags["gunmain_part02_lf"] or { x = me.x, y = me.y, z = me.z + 200 }
  local d_m = math.sqrt((t.pos.x - me.x) ^ 2 + (t.pos.y - me.y) ^ 2 + (t.pos.z - me.z) ^ 2) / UPM
  local lead = attacks.rain_lead(def, 40.5797 / 30, d_m)
  local P = { x = t.pos.x + t.vel.x * lead, y = t.pos.y + t.vel.y * lead, z = t.pos.z + t.vel.z * lead }
  local peaks = {}
  for _, sp in ipairs(def.splines) do
    local knots = H.modules.tables[sp.controlPointTable] or { { t = 0, v = 0 }, { t = 1, v = 0 } }
    local top = -math.huge
    for _, q in ipairs(attacks.rain_spline(launch, P, knots, (sp.maxHeight or 999) * UPM)) do top = math.max(top, q.z) end
    peaks[#peaks + 1] = top
  end
  table.sort(peaks)
  if rv <= 0 then return launch.z + (peaks[1] - launch.z) * 0.5 end
  return (peaks[1] + peaks[2]) * 0.5
end

local worlds = {}

function H.bind(w)
  local sim = w.sim
  -- the previous worlds' effect entities are gone (the engine removes a finished effect)
  for _, old in ipairs(worlds) do
    for _, r in ipairs(old.spawned or {}) do
      if r.alive then r.alive = false; __eng_live(E.id_of(r), 0) end
    end
    old.spawned = {}
  end
  worlds[#worlds + 1] = sim
  E.current = sim
  E.world_ms = E.world_ms + 10000000          -- a fresh game-time base per world (spawn rate window)
  local tid = E.register(sim, sim.me, E.KIND_AI, "mods/" .. SALT .. "/ai/demon/tyrant", true)
  local pid = E.register(sim, sim.enemy_ent, E.KIND_PLAYER, "player/sp", false)
  local cfg = { tables = H.modules.tables }
  for k, v in pairs(brain_mod.SPEC.adapter or {}) do cfg[k] = v end
  local A = adapter.new(cfg)
  -- the clock is the product's now() (the harness engine time of this world); only the chance is
  -- the case's seeded generator, so each case draws the same numbers in both hosts (math.random
  -- in the game)
  A.random = function(n) return sim:random(n) end
  -- the proof harness's fake engine has no gore component for e:wounds_open to read: the simulated engine's
  -- wound stands in for it (sim_adapter Sim:wound_open); the adapter's own read is tested in test_adapter_product
  A.wound_active = function(e, wound) return sim:wound_open(wound) end
  -- nor a pain start for e:request_pain: the request is noted (the adapter's call is tested in test_adapter_product)
  A.wound_pain = function(e, reaction, damage) sim:note("pain_request", reaction, damage); return true end
  A.attack_started = function(e, at) sim:note("attack", at.subgraph, at.name, at.viaNode) end
  A.targeting_sequence = function(e, op, name) sim:note("targeting", op, name) end
  w.A, w.e, w.t, w.tid = A, __eng_push(tid), __eng_push(pid), tid
  w.autostop = {}
  sim.ceiling_fn = function() return ceiling(sim) end
end

function H.focus(w) E.current = w.sim end

function H.tick(w)
  E.sync()
  __frame()                                    -- the product's per-frame animation observer
end

-- an Eternal frame row: the animation layer's ae_notify text, split as the runtime splits it,
-- routed as scripts/tyrant.lua routes it
function H.frame(w, name, args)
  local text = E.notify_text(name, args)
  if not text then return end
  local command, a = E.split_notify(text)
  brain_mod.route_frame(w.cls, w.A, w.m, w.e, command, a, w.autostop)
end


-- the engine's pain graph picks the clip, reading the painString selector the brain set through
-- e:pain_string (a requested call)
function H.pain_clip(w, r)
  local node = classes_mod.select_pain_anim(H.modules.paingraph, r, w.sim.pain_string, "DAMAGEDIR_FRONT")
  w.sim.pain_anim = node
  w.sim:note("pain_anim", node)
end

function H.projectile(w, origin, dir, speed)
  local rec = Sim.projectile(origin, dir, speed)
  local id = E.register(w.sim, rec, E.KIND_OTHER, "projectile_ent/ai/tyrant/rocket_combo", false)
  __eng_launch(id, w.tid)
  return rec, __eng_push(id)
end

return H
