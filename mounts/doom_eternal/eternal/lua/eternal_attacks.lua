-- eternal_attacks.lua: DOOM Eternal's attack mechanics as script functions, every engine read or
-- command through the adapter table A (adapter_product.lua binds it to the Snapmap+ scripting API,
-- tests/sim_adapter.lua to a simulation). The laws are DOOM Eternal's (Steam build 25216728,
-- program /DOOMEternalx64vk.25216728.exe; lane TY4b ANSWERS sections 1 to 4 and 9, re-read by
-- TYG2); distances are DOOM 2016 units (Eternal metres x UPM, units.lua), angles degrees, times seconds.
--
--   beam    laser targeter per-frame ray from the muzzle tag along its forward axis, 190.48 m,
--           the query answered one frame later, the impact FX at the hit, radius damage of the
--           laser's damage decl at the hit point every frame, each victim gated by the decl's
--           minRetriggerTimeInSeconds (0.5 s for big_beam) (FUN_1409707a0, FUN_1406c48c0)
--   helix   rocket corkscrew about the fixed launch line: F, R, W drawn once per rocket, the chase
--           point O + (t + F) D + rotate(r, D, W dt) every frame (FUN_140964550, FUN_14096ff00);
--           spline rockets chase F ahead along their rain spline, then the end tangent
--   rain    LaserTargeter_HasValidSpline: lead = T + base1 + d mult1 + base2 + d mult2, each spline x
--           each validation offset traced to the predicted target, YES at minValidTargetingSetNum
--           (default 1); nine impact points, per-axis offset scale min or max 50/50; Catmull-Rom
--           splines whose height is table value x horizontal distance, clamped to maxHeight
--           (FUN_1409fc020, FUN_140968c10, FUN_140968e20, FUN_14096d930)
--   seeker  wave released at ae_waveBlastTelegraph on the stored nav path, else the stored seeker
--           spline, else a straight line; 30 m/s from startOffset 1.2192 m; every 0.2 s the
--           remaining path turns about the lead, yaw only, by at most 15 deg/s x 0.2 s = 3 deg and
--           is rescaled toward the target distance; the lead emitter (and the wave's sound) moves
--           with the front, the body emitter is left on the ground every 2.4384 m / density of
--           travel; it ends, exploding, within 2 m (2D) and 2 m (Z) of the target, when a 0.4 m
--           forward trace from 1 m above the lead hits the world (after 3 m), at the path's end
--           or at 100 m; the body emitters go `lifetime` seconds after the end, the lead and the
--           burst 5 s after (FUN_14070f390, FUN_1409d1220, FUN_1409c0930, FUN_1409d7a10,
--           FUN_1409d3a20, FUN_1409c5bd0, FUN_1409c49f0; R-M7-eternal-foot-green-wave-laser Q3)

local M = {}
local UPM = require("units").UNITS_PER_METRE   -- DOOM 2016 units per Eternal metre (doomforge/doom2016/units.py)
M.UPM = UPM

-- ------------------------------------------------------------------ vectors -------------------
local function v(x, y, z) return { x = x or 0, y = y or 0, z = z or 0 } end
local function add(a, b) return v(a.x + b.x, a.y + b.y, a.z + b.z) end
local function sub(a, b) return v(a.x - b.x, a.y - b.y, a.z - b.z) end
local function mul(a, s) return v(a.x * s, a.y * s, a.z * s) end
local function dot(a, b) return a.x * b.x + a.y * b.y + a.z * b.z end
local function cross(a, b) return v(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x) end
local function len(a) return math.sqrt(dot(a, a)) end
local function len2d(a) return math.sqrt(a.x * a.x + a.y * a.y) end
local function norm(a) local l = len(a); if l < 1e-9 then return v(1, 0, 0) end; return mul(a, 1 / l) end
local function lerp(a, b, t) return add(a, mul(sub(b, a), t)) end
M.vec = { v = v, add = add, sub = sub, mul = mul, dot = dot, cross = cross, len = len, len2d = len2d,
          norm = norm, lerp = lerp }

-- Rotate a about the unit axis k by deg degrees (Rodrigues).
local function rotate(a, k, deg)
  local r = math.rad(deg)
  local c, s = math.cos(r), math.sin(r)
  return add(add(mul(a, c), mul(cross(k, a), s)), mul(k, dot(k, a) * (1 - c)))
end
M.rotate = rotate

local function uniform(rand, lo, hi)          -- rand(n) -> 1..n; 15 bits like Eternal's generator
  lo = lo or 0; hi = hi or lo
  return lo + (hi - lo) * ((rand(32768) - 1) / 32768)
end
M.uniform = uniform

local function range(r, dmin, dmax)
  r = r or {}
  return r.minRange or dmin, r.maxRange or dmax
end

local function val(x, d) if type(x) == "table" then x = x.value end; if x == nil then return d end; return x end

-- ------------------------------------------------------------------ the beam ------------------
-- One beam per laser of the main_beam collection. st.on is switched by EnableLaser (the collection
-- enabled), st.lit by the laser state (the clip's ae_setLaserState rows, the SetLaserState snippet);
-- the ray and its damage run only while both are true (Eternal FUN_1409707a0 updates the records
-- that are on).
function M.beam_new(laser, damage_decl)
  local dd = damage_decl or {}
  return {
    tag = laser and laser.tagName or "muzzlereference",
    fx_name = laser and laser.fxEmitter,                      -- the laser collection's own (Eternal's data)
    decl = laser and laser.damage,
    range = 190.48 * UPM,                                     -- 0x1409707a0: origin + axis * 190.48
    retrigger = dd.minRetriggerTimeInSeconds or 0.5,          -- the beam's damage decl (the spec's beam_damage)
    radius = (dd.radius or 2.5) * UPM,                         -- the decl's radius around the hit
    last = {},                                                -- victim -> last damage time
    pending = nil, fx = nil, on = false, lit = false,
  }
end

local function beam_dark(st, A)
  if st.fx then A.stop_effect(st.fx); st.fx = nil end
  st.pending = nil
end

function M.beam_set(st, A, e, on)
  st.on = on
  if not on then beam_dark(st, A) end
end

function M.beam_light(st, A, on)
  st.lit = on
  if not on then beam_dark(st, A) end
end

-- Per frame while on. Returns the hit point used this frame (the previous frame's ray).
function M.beam_tick(st, A, e, now)
  if not (st.on and st.lit) then return nil end
  local used = st.pending                       -- the asynchronous query answers one frame later
  local o, f = A.tag(e, st.tag)
  local tr = A.trace(o, add(o, mul(norm(f), st.range)), { kind = "laser", ignore = e })
  st.pending = tr and tr.position or add(o, mul(norm(f), st.range))
  if not used then return nil end
  if st.fx then A.move_effect(st.fx, used) else st.fx = A.play_effect(st.fx_name, used) end
  for _, victim in ipairs(A.entities_near(used, st.radius) or {}) do
    if victim ~= e and A.alive(victim) then
      local t = st.last[victim]
      if t == nil or now - t >= st.retrigger then
        st.last[victim] = now
        A.damage(victim, st.decl, e, used)
      end
    end
  end
  return used
end

-- ------------------------------------------------------------------ rocket helix --------------
-- A function(text) a live session sets to read each rocket: one line at its launch (helix, origin, direction, the
-- rain point it was given) and one when it is gone (its last position, its flight time, the miss from its point).
M.helix_log = nil
-- helices: lasertargeter rocketHelixes (raw decl, metres). Picks at random among the helices that
-- list the rocket's entityDef (FUN_1417a35d0); nil when none.
function M.helix_pick(helices, def, rand)
  local hits = {}
  for _, h in ipairs(helices or {}) do
    for _, d in ipairs(h.projectileEntityDefs or {}) do if d == def then hits[#hits + 1] = h end end
  end
  if #hits == 0 then return nil end
  return hits[rand(#hits)]
end

-- Defaults when a range is omitted (decl-list constructor 0x142062953): F 2.4384, R 1.2192 m,
-- W 360..720 deg/s.
function M.helix_attach(helix, rocket, origin, dir, rand, spline)
  local fmin, fmax = range(helix.chaseTargetDistance_forward, 2.4384, 2.4384)
  local rmin, rmax = range(helix.chaseTargetDistance_radial, 1.2192, 1.2192)
  local wmin, wmax = range(helix.chaseTargetRotationRate, 360, 720)
  local D = norm(dir)
  local F = uniform(rand, fmin, fmax) * UPM
  local R = uniform(rand, rmin, rmax) * UPM
  local W = uniform(rand, wmin, wmax)
  -- a random vector in a 9.7536 m cube made perpendicular to D
  local q = v(uniform(rand, -1, 1), uniform(rand, -1, 1), uniform(rand, -1, 1))
  local p = sub(q, mul(D, dot(q, D)))
  if len(p) < 1e-6 then p = cross(D, v(0, 0, 1)); if len(p) < 1e-6 then p = cross(D, v(0, 1, 0)) end end
  local rec = { rocket = rocket, O = origin, D = D, F = F, W = W, r = mul(norm(p), R),
                spline = (helix.allowSplineTargeting and spline) or nil, name = helix.name }
  rec.chase = add(add(origin, mul(D, F)), rec.r)
  if M.helix_log then
    local g = rec.spline and rec.spline[#rec.spline]
    M.helix_log(("launch helix=%s origin=%.0f,%.0f,%.0f dir=%.3f,%.3f,%.3f F=%.0f R=%.0f W=%.0f point=%s"):format(
      tostring(helix.name), origin.x, origin.y, origin.z, D.x, D.y, D.z, F, R, W,
      g and ("%.0f,%.0f,%.0f"):format(g.x, g.y, g.z) or "none"))
  end
  return rec
end

-- Per frame. Returns the chase point, or nil when the rocket is gone (record dies).
function M.helix_tick(rec, A, dt)
  if not A.projectile_alive(rec.rocket) then
    if M.helix_log and rec.last then
      local g = rec.spline and rec.spline[#rec.spline]
      M.helix_log(("end helix=%s last=%.0f,%.0f,%.0f flight=%.2f point=%s miss=%s"):format(tostring(rec.name),
        rec.last.x, rec.last.y, rec.last.z, rec.age or 0, g and ("%.0f,%.0f,%.0f"):format(g.x, g.y, g.z) or "none",
        g and ("%.0f"):format(len2d(sub(rec.last, g))) or "-"))
    end
    return nil
  end
  local pos = A.projectile_position(rec.rocket)
  rec.last, rec.age = pos, (rec.age or 0) + dt
  if rec.spline then
    rec.chase = M.spline_chase(rec.spline, pos, rec.F)
  else
    local t = dot(sub(pos, rec.O), rec.D)
    rec.r = rotate(rec.r, rec.D, rec.W * dt)
    rec.chase = add(add(rec.O, mul(rec.D, t + rec.F)), rec.r)
  end
  A.steer_projectile(rec.rocket, rec.chase)
  return rec.chase
end

-- The point `ahead` units along the polyline beyond the closest point to pos; past the end, the
-- end tangent continues.
function M.spline_chase(pts, pos, ahead)
  local best, bi, bt = math.huge, 1, 0
  for i = 1, #pts - 1 do
    local a, b = pts[i], pts[i + 1]
    local ab = sub(b, a)
    local l2 = dot(ab, ab)
    local t = l2 > 0 and math.max(0, math.min(1, dot(sub(pos, a), ab) / l2)) or 0
    local d = len(sub(pos, lerp(a, b, t)))
    if d < best then best, bi, bt = d, i, t end
  end
  local left = ahead
  local cur = lerp(pts[bi], pts[bi + 1], bt)
  local i = bi
  while i < #pts do
    local seg = len(sub(pts[i + 1], cur))
    if seg >= left then return add(cur, mul(norm(sub(pts[i + 1], cur)), left)) end
    left = left - seg
    cur = pts[i + 1]
    i = i + 1
  end
  local tan = norm(sub(pts[#pts], pts[#pts - 1]))
  return add(pts[#pts], mul(tan, left))
end

-- ------------------------------------------------------------------ rain ----------------------
-- A table decl (idDeclTable) as knots: times[0] = 0 and values[0], values[n-1] = 0 when omitted.
function M.table_knots(tbl)
  local vals = ((tbl or {}).edit or tbl or {}).table or tbl
  local tv = vals and vals.values or {}
  local n = tv.numKnots or 0
  local times, values = {}, {}
  for k, x in pairs(tv.times or {}) do
    local i = tonumber(tostring(k):match("%[(%d+)%]") or k)
    if i then times[i] = x end
  end
  for k, x in pairs(tv.values or {}) do
    local i = tonumber(tostring(k):match("%[(%d+)%]") or k)
    if i then values[i] = x end
  end
  local out = {}
  for i = 0, n - 1 do out[#out + 1] = { t = times[i] or 0, v = values[i] or 0 } end
  return out
end

-- A Catmull-Rom curve through ctrl (ends doubled), n samples a segment, as a polyline that passes through
-- every control point.
function M.catmull_rom(ctrl, n)
  n = n or 8
  if #ctrl < 3 then return ctrl end
  local pts = {}
  for i = 1, #ctrl - 1 do
    local p0 = ctrl[math.max(1, i - 1)]
    local p1, p2 = ctrl[i], ctrl[i + 1]
    local p3 = ctrl[math.min(#ctrl, i + 2)]
    for s = 0, n - 1 do
      local t = s / n
      local t2, t3 = t * t, t * t * t
      local function c(a, b, cc, d)
        return 0.5 * ((2 * b) + (-a + cc) * t + (2 * a - 5 * b + 4 * cc - d) * t2 + (-a + 3 * b - 3 * cc + d) * t3)
      end
      pts[#pts + 1] = v(c(p0.x, p1.x, p2.x, p3.x), c(p0.y, p1.y, p2.y, p3.y), c(p0.z, p1.z, p2.z, p3.z))
    end
  end
  pts[#pts + 1] = ctrl[#ctrl]
  return pts
end

-- Catmull-Rom from launch to impact: per knot, the height above the launch-impact line is
-- value x horizontal distance, clamped to maxHeight (units). n samples per segment.
function M.rain_spline(launch, impact, knots, max_height, n)
  n = n or 4
  local hd = len2d(sub(impact, launch))
  local ctrl = {}
  for _, k in ipairs(knots) do
    local base = lerp(launch, impact, k.t)
    local h = math.min(k.v * hd, max_height or math.huge)
    ctrl[#ctrl + 1] = add(base, v(0, 0, h))
  end
  if #ctrl < 2 then return { launch, impact } end
  local pts = {}
  for i = 1, #ctrl - 1 do
    local p0 = ctrl[math.max(1, i - 1)]
    local p1, p2 = ctrl[i], ctrl[i + 1]
    local p3 = ctrl[math.min(#ctrl, i + 2)]
    for s = 0, n - 1 do
      local t = s / n
      local t2, t3 = t * t, t * t * t
      local function c(a, b, cc, d) return 0.5 * ((2 * b) + (-a + cc) * t + (2 * a - 5 * b + 4 * cc - d) * t2 + (-a + 3 * b - 3 * cc + d) * t3) end
      pts[#pts + 1] = v(c(p0.x, p1.x, p2.x, p3.x), c(p0.y, p1.y, p2.y, p3.y), c(p0.z, p1.z, p2.z, p3.z))
    end
  end
  pts[#pts + 1] = ctrl[#ctrl]
  return pts
end

-- FUN_140968e20: seconds ahead the target is predicted. T = the attack clip's FIREPOINT keyframe
-- time; d = distance to the target's known position in metres.
function M.rain_lead(def, T, d_m)
  return T + (def.leadTargetBase_1 or 0) + d_m * (def.leadTargetMultiplier_1 or 0)
           + (def.leadTargetBase_2 or 0) + d_m * (def.leadTargetMultiplier_2 or 0)
end

-- The target frame: X = 2D direction from the demon to the target, Y its left perpendicular.
local function target_frame(from, to)
  local x = norm(v(to.x - from.x, to.y - from.y, 0))
  return x, v(-x.y, x.x, 0)
end

local function offset_point(P, X, Y, o, sx, sy)
  return add(add(add(P, mul(X, (o.x or 0) * sx * UPM)), mul(Y, (o.y or 0) * sy * UPM)), v(0, 0, (o.z or 0) * UPM))
end

-- Validity (LaserTargeter_HasValidSpline): every spline of the set x every validation offset
-- (one default (0,0,0) entry when the decl lists none) traced from the launch point to the
-- predicted target. Returns the number of clear candidates, the number of candidates and the
-- predicted point. tables: controlPointTable name -> knots. clip_T: FIREPOINT seconds.
function M.rain_validate(A, e, t, def, tables, launch, clip_T, opts)
  opts = opts or {}
  local my, tp = A.position(e), A.position(t)
  local d_m = len(sub(tp, my)) / UPM
  local vr_min, vr_max = range(def.validRange, 0, 999)
  if d_m < vr_min or d_m > vr_max then return 0, 0, nil end
  local P = A.predict(t, M.rain_lead(def, clip_T, d_m), my)
  local X, Y = target_frame(my, P)
  local voffs = def.offsets_validation
  if voffs == nil or #voffs == 0 then voffs = { {} } end
  local clear, n = 0, 0
  for _, sp in ipairs(def.splines or {}) do
    local knots = tables[sp.controlPointTable] or { { t = 0, v = 0 }, { t = 1, v = 0 } }
    for _, o in ipairs(voffs) do
      n = n + 1
      local target = offset_point(P, X, Y, o, 1, 1)
      local pts = M.rain_spline(launch, target, knots, (sp.maxHeight or 999) * UPM)
      local last = #pts - 1
      if opts.skipLastSegment then last = last - 1 end
      local ok = true
      for i = 1, last do
        local tr = A.trace(pts[i], pts[i + 1], { kind = "spline", ignore = e, candidate = n,
                                                 size = val(def.validationBoundsSize, 0) * UPM })
        if tr and tr.hit then ok = false; break end
      end
      if ok then clear = clear + 1 end
    end
  end
  return clear, n, P
end

-- The impact points (FUN_14096d930): each offset's X scaled by offsetScaleX.min or .max with
-- probability 1/2, Y likewise, independently; in the target frame around the predicted point.
function M.rain_points(def, from, P, rand)
  local X, Y = target_frame(from, P)
  local xmin, xmax = range(def.offsetScaleX, 1, 1)
  local ymin, ymax = range(def.offsetScaleY, 1, 1)
  local out = {}
  for _, o in ipairs(def.offsets or {}) do
    local sx = (rand(2) == 1) and xmin or xmax
    local sy = (rand(2) == 1) and ymin or ymax
    out[#out + 1] = offset_point(P, X, Y, o, sx, sy)
  end
  return out
end

-- ------------------------------------------------------------------ seeker wave ---------------
-- wave: aicomponent_waveblast waveAttacks_new item (raw decl, metres); defaults from
-- newRetroWaveData_t's constructor 0x141fce4e0.
function M.seeker_params(wave)
  wave = wave or {}
  return {
    speed = (wave.speed or 15.24) * UPM,
    lifetime = wave.lifetime or 10,
    start_offset = (wave.startOffset or 1.2192) * UPM,
    explode_dist = (wave.explodeDist or 2) * UPM,
    explode_z = (wave.explodeZ or 2) * UPM,
    on_lead_collision = wave.explodeOnLeadCollision ~= false,
    trace_dist = (wave.explodeOnCollisionTraceDist or 0.5) * UPM,
    trace_height = (wave.explodeOnCollisionTraceHeight or 1.0) * UPM,
    seek_rate = val(wave.seekTargetRate, 0),
    seek_delay = val(wave.seekUpdateDelay, 0.2),
    seek_min_dist = (val(wave.seekMinDistFromTarget, 0)) * UPM,
    front_width = (wave.wavefrontWidth or 2.4384) * UPM,
    front_height = (wave.wavefrontHeight or 1.2192) * UPM,
    front_damage = wave.wavefrontDamage,
    explode_damage = wave.explodeDamage,
    explosion = wave.explosionDecl,
    explode_fx = wave.explodeEmitter,
    lead_fx = (wave.emitterData or {}).leadEmitter,
    nav_ground = (wave.seekTestFlags or "TF_NAV_GROUND"):find("TF_NAV_GROUND") ~= nil,
    -- the body: emitterData.emitter every 2.4384 m / density of travel (FUN_1409c0930), on the
    -- ground under the front (a trace from radiusHeight above it to radiusHeight below)
    body_fx = (wave.emitterData or {}).emitter,
    body_spacing = ((wave.emitterData or {}).density or 0) > 0 and 2.4384 * UPM / (wave.emitterData or {}).density or nil,
    radius_height = (wave.radiusHeight or 4.877) * UPM,
    sound = (wave.emitterData or {}).emitterSoundEvent,
    max_distance = 100.0 * UPM,                     -- the spline case's cap (FUN_1409cfb80)
    collision_after = 3.0 * UPM,                    -- the lead collision query starts past 3 m
    burst_seconds = 5.0,                           -- the burst goes 5 s after the end
    lead_fade = 0.15,                              -- the lead's fadeOutTime (waveblast_lead item `wave`): it goes then
    explosion_up = 0.1905 * UPM,                    -- the explosion decl starts this far above the front
  }
end

local function path_length(pts)
  local l = 0
  for i = 1, #pts - 1 do l = l + len(sub(pts[i + 1], pts[i])) end
  return l
end

local function point_at(pts, s)
  for i = 1, #pts - 1 do
    local seg = len(sub(pts[i + 1], pts[i]))
    if s <= seg then return lerp(pts[i], pts[i + 1], seg > 0 and s / seg or 0), i end
    s = s - seg
  end
  return pts[#pts], #pts - 1
end

M.SEEKER_LINE_EXTRA = 4.877 * UPM
-- A function(text) a live session sets to read the wave: one line at the cast (the path's source, points,
-- length) and one per think (front, heading, target, heading error, seek step, end reason).
M.seeker_log = nil

-- The path at release (ae_waveBlastTelegraph, FUN_14070f390): the stored nav path, else the
-- stored seeker spline shifted onto the tag, else a straight line from the tag to the target.
function M.seeker_path(start, nav_path, spline, target_point)
  if nav_path and #nav_path >= 2 then
    local pts = { start }
    for i = 2, #nav_path do pts[#pts + 1] = nav_path[i] end
    return M.catmull_rom(pts), "nav"                  -- FUN_140710360: a Catmull-Rom curve through the path's points
  end
  if spline and #spline >= 2 then
    local shift = sub(start, spline[1])
    local pts = {}
    for i, p in ipairs(spline) do
      local w = 1 - (i - 1) / (#spline - 1)            -- per-point falloff of the start shift
      pts[i] = add(p, mul(shift, w))
    end
    return M.catmull_rom(pts), "spline"
  end
  -- the straight line runs 4.877 m past the target point (FUN_1409cfa80)
  local d = sub(target_point, start)
  local l = len(d)
  if l < 1e-6 then return { start, target_point }, "line" end
  return { start, add(target_point, mul(d, M.SEEKER_LINE_EXTRA / l)) }, "line"
end

-- kind "line": the straight line, which ends at its own end; a nav path or a spline also ends at
-- 100 m of travel (FUN_1409cfb80).
function M.seeker_launch(P, path, target, now, kind)
  return { P = P, path = path, s = P.start_offset, t0 = now, next_seek = now + P.seek_delay,
           target = target, hit = {}, done = nil, lead = point_at(path, P.start_offset),
           travelled = P.start_offset, total = path_length(path), since_body = math.huge, bodies = {},
           max_distance = kind ~= "line" and P.max_distance or math.huge }
end

-- The wave's end (FUN_1409c5bd0, FUN_1409c49f0): the lead emitter stops and bursts, the explode
-- emitter bursts at the front, the explode damage and the explosion decl at the front; what is to
-- be removed later goes into st.trash as { handle, time }.
local function seeker_end(st, A, e, now, dir)
  local P = st.P
  local lead = st.lead
  st.trash = st.trash or {}
  if st.lead_fx then
    -- Eternal stops the lead emitter's effect and then sends it the burst condition (FUN_1409c5bd0); 2016's
    -- own wave does the same to its lead entity (StopFX(FX_NONE), StartFX(FX_PROJECTILE_EXPLODE)). Without
    -- the stop the lead's looping front keeps drawing at the place the wave ended until it is removed.
    local stopped = A.halt_effect and A.halt_effect(st.lead_fx, "FX_NONE")
    if A.effect_event then A.effect_event(st.lead_fx, "FX_PROJECTILE_EXPLODE") end
    -- Eternal keeps the stopped lead 5 s (its stop ends the lead's items; what they emitted fades out). When the
    -- running effect could not be stopped the lead's looping front would keep drawing at the end point (measured:
    -- still drawn 1.6 s after the end), so the entity then goes after the item's fade time (150 ms).
    st.trash[#st.trash + 1] = { st.lead_fx, now + (stopped and P.burst_seconds or P.lead_fade) }
    st.lead_fx = nil
  end
  if P.explode_fx then
    local h = A.play_effect(P.explode_fx, lead, dir)
    if h then
      if A.effect_event then A.effect_event(h, "FX_PROJECTILE_EXPLODE") end
      st.trash[#st.trash + 1] = { h, now + P.burst_seconds }
    end
  end
  if P.explode_damage then
    -- the explosion decl's effect entity (its particle runs 5 s) goes with the burst
    local h = A.explode(v(lead.x, lead.y, lead.z + P.explosion_up), P.explode_damage, P.explosion, e)
    if h then st.trash[#st.trash + 1] = { h, now + P.burst_seconds } end
  end
  for _, h in ipairs(st.bodies) do st.trash[#st.trash + 1] = { h, now + P.lifetime } end
  st.bodies = {}
end

--- What a finished wave left in the world goes when its time comes. Returns true while any is left.
function M.seeker_cleanup(st, A, now)
  local keep = {}
  for _, row in ipairs(st.trash or {}) do
    if now >= row[2] then A.stop_effect(row[1]) else keep[#keep + 1] = row end
  end
  st.trash = keep
  return #keep > 0
end

-- Every seek_delay: the remaining path is turned about the lead toward the predicted target,
-- yaw only, by at most seek_rate x seek_delay degrees, and rescaled toward the target distance.
function M.seeker_seek(st, predicted)
  local P = st.P
  local lead, idx = point_at(st.path, st.s)
  local rest = { lead }
  for i = idx + 1, #st.path do rest[#rest + 1] = st.path[i] end
  if #rest < 2 then return 0 end
  local to = sub(predicted, lead)
  if len2d(to) <= P.seek_min_dist and P.seek_min_dist > 0 then return 0 end
  local cur = sub(rest[#rest], lead)
  local want = math.deg(math.atan(to.y, to.x))
  local have = math.deg(math.atan(cur.y, cur.x))
  local d = (want - have + 180) % 360 - 180
  local cap = P.seek_rate * P.seek_delay
  if d > cap then d = cap elseif d < -cap then d = -cap end
  local old_len = path_length(rest)
  local scale = old_len > 1e-6 and (len2d(to) / len2d(cur)) or 1
  if len2d(cur) < 1e-6 then scale = 1 end
  local out = { lead }
  for i = 2, #rest do
    local r = sub(rest[i], lead)
    local rr = rotate(v(r.x, r.y, 0), v(0, 0, 1), d)
    out[i] = add(lead, v(rr.x * scale, rr.y * scale, r.z))
  end
  st.path = out
  st.s = 0
  return d
end

-- Per frame. Returns "explode" when the wave ended this frame (it always ends exploding), or nil
-- while travelling.
-- 25216728 FUN_1409d3a20 tests each victim against the closest point on
-- the previous-to-current front segment. The emitter uses this point
-- minus its offset along the wave direction and lives for three seconds.
local function front_hits(st, A, e, prev, lead, dir, now)
  local P, delta = st.P, sub(lead,prev)
  local d2 = dot(delta,delta)
  local midpoint = mul(add(prev,lead),.5)
  local reach = math.sqrt(d2)/2 + math.sqrt(P.front_width^2 + P.front_height^2)
  for _, victim in ipairs(A.entities_near(midpoint, reach) or {}) do
    if victim ~= e and not st.hit[victim] and A.alive(victim) then
      local origin = A.position(victim)
      local center = A.center and A.center(victim) or origin
      local t = d2 > 0 and math.min(1, math.max(0, dot(sub(center,prev),delta)/d2)) or 0
      local contact = add(prev, mul(delta,t))
      local lo, hi
      if A.bounds then lo, hi = A.bounds(victim) end
      local dz = contact.z - origin.z
      if len2d(sub(center,contact)) <= P.front_width and dz >= (lo and lo.z or 0)-P.front_height
          and dz <= (hi and hi.z or 0)+P.front_height then
        local lift = v(0, 0, P.trace_height)
        local tr = A.trace(add(contact,lift), add(origin,lift), {kind="world",ignore=e})
        if not (tr and tr.hit and tr.world) then
          st.hit[victim] = true
          A.damage(victim, P.front_damage, e, contact)
          if P.hit_fx then
            local h = A.play_effect(P.hit_fx, sub(contact,mul(dir,P.hit_offset)), dir)
            st.trash = st.trash or {}
            if h then st.trash[#st.trash+1] = {h,now+3} end
          end
        end
      end
    end
  end
end

function M.seeker_tick(st, A, e, dt, now)
  if st.done then return st.done end
  local P = st.P
  local tpos = (not P.sweep_front or A.alive(st.target)) and A.position(st.target)
  if P.sweep_front and not tpos then
    st.done, st.reason = "aborted", "target_lost"
    st.trash = st.trash or {}
    if st.lead_fx then A.stop_effect(st.lead_fx); st.lead_fx = nil end
    for _, h in ipairs(st.bodies) do A.stop_effect(h) end
    st.bodies = {}
    return st.done
  end
  if P.seek_rate > 0 and now >= st.next_seek then
    st.next_seek = now + P.seek_delay
    local eta = len2d(sub(tpos, st.lead)) / P.speed
    st.seek_step = M.seeker_seek(st, A.predict(st.target, eta, A.alive(e) and A.position(e) or nil))
    st.total = path_length(st.path)
  end
  local step = P.speed * dt
  st.s = st.s + step
  st.travelled = st.travelled + step
  local lead = point_at(st.path, st.s)
  if P.nav_ground then lead = A.ground_below(lead) or lead end
  local dir = norm(v(lead.x - st.lead.x, lead.y - st.lead.y, 0))
  if P.sweep_front then
    -- A frame can advance farther than the lead's collision probe. Sweep
    -- before placing any damage so a narrow wall cannot be skipped.
    local lift = v(0, 0, P.trace_height)
    local stop = add(add(lead, lift), mul(dir, P.trace_dist))
    -- The authored start offset can already cross a barrier on the
    -- launch frame. Sweep the entire distance from the hook once.
    local from = st.swept and st.lead or st.path[1]
    st.swept = true
    local tr = A.trace(add(from, lift), stop, { kind="world", ignore=e })
    if tr and tr.hit and tr.world then
      if tr.position then st.lead = sub(tr.position, lift) end
      st.done, st.reason = "explode", "lead_collision"
      seeker_end(st, A, e, now, dir)
      return st.done
    end
  end
  local previous = st.lead
  st.lead = lead
  -- the lead emitter and the wave's sound move with the front
  if P.lead_fx then
    if st.lead_fx then A.move_effect(st.lead_fx, lead, dir)
    else
      st.lead_fx = A.play_effect(P.lead_fx, lead, dir)
      if st.lead_fx and P.sound and A.sound then A.sound(st.lead_fx, P.sound) end
    end
  end
  -- the body: one emitter on the ground each spacing of travel
  if P.body_fx and P.body_spacing then
    st.since_body = st.since_body + step
    if st.since_body >= P.body_spacing then
      local top = v(lead.x, lead.y, lead.z + P.radius_height)
      local tr = A.trace(top, v(lead.x, lead.y, lead.z - P.radius_height), { kind = "world", ignore = e })
      if tr and tr.hit then
        local h = A.play_effect(P.body_fx, tr.position, dir)
        if h then st.bodies[#st.bodies + 1] = h end
        st.since_body = 0
      end
    end
  end
  if P.front_damage and P.sweep_front then
    front_hits(st, A, e, previous, lead, dir, now)
  elseif P.front_damage then
    for _, victim in ipairs(A.entities_near(lead, P.front_width) or {}) do
      if victim ~= e and not st.hit[victim] and math.abs(A.position(victim).z - lead.z) <= P.front_height then
        st.hit[victim] = true
        A.damage(victim, P.front_damage, e, lead)
      end
    end
  end
  local dz = math.abs(tpos.z - lead.z)
  if (P.explode_dist > 0 and len2d(sub(tpos, lead)) <= P.explode_dist and dz < P.explode_z) then
    st.done, st.reason = "explode", "target"
  elseif st.travelled >= st.max_distance then
    st.done, st.reason = "explode", "max_distance"
  elseif st.s >= st.total then
    st.done, st.reason = "explode", "path_end"
  elseif not P.sweep_front and P.on_lead_collision and P.trace_dist > 0 and st.travelled > P.collision_after then
    local o = add(lead, v(0, 0, P.trace_height))
    local tr = A.trace(o, add(o, mul(dir, P.trace_dist)), { kind = "world", ignore = e })
    if tr and tr.hit and tr.world then st.done, st.reason = "explode", "lead_collision" end
  end
  if M.seeker_log then
    local to, goal = sub(tpos, lead), st.path[#st.path]
    local heading = math.deg(math.atan(dir.y, dir.x))
    local err = ((math.deg(math.atan(to.y, to.x)) - heading + 180) % 360) - 180
    M.seeker_log(("think t=%.3f lead=%.0f,%.0f,%.0f heading=%.1f target=%.0f,%.0f,%.0f d2=%.0f err=%.1f s=%.0f " ..
      "total=%.0f travelled=%.0f points=%d goal=%.0f,%.0f seek=%s bodies=%d end=%s"):format(now, lead.x, lead.y, lead.z,
      heading, tpos.x, tpos.y, tpos.z, len2d(to), err, st.s, st.total, st.travelled, #st.path, goal.x, goal.y,
      st.seek_step and ("%.2f"):format(st.seek_step) or "-", #st.bodies, st.done and st.reason or "-"))
  end
  st.seek_step = nil
  if st.done == "explode" then seeker_end(st, A, e, now, dir) end
  return st.done
end

return M
