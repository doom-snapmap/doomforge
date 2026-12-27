-- eternal_predict.lua: where a target will be `seconds` from now, as DOOM Eternal's AI predicts it
-- (Steam build 25216728: FUN_14080d2e0 -> FUN_14080c450; estimator FUN_140809e60, extrapolation
-- FUN_140821960). Pure Lua: positions and times come from the caller.
--
-- Eternal does not multiply the target's velocity by the time. It keeps the target's recent positions and
--   1. averages the velocity of each pair of samples of the last `sampleWindow` (0.5 s) that points into the
--      half space of the current velocity, weighted by the sample's age (sampleWeightTable); the same pairs give a
--      turn rate (the signed angle between successive directions, per second) and a mean velocity in the frame of
--      the direction before, whose length is the speed;
--   2. measures over `confidenceSampleWindow` (1 s) how far each pair's velocity (in that frame, 2D) lies from the
--      mean, relative to the mean speed, weighted by age (confidenceWeightTable): below confidenceMinVDelta (0.2)
--      the confidence is 1, above confidenceMaxVDelta (2) it is 0, linear between; a target with fewer than two
--      samples in the window or no mean speed has confidence 0;
--   3. walks from the target's position in steps of 0.1 s along the CURRENT velocity's 2D direction at
--      speed x confidence, turning the step by turn rate x confidence x 0.1 s each step; the height is kept;
--   4. keeps the point on the target's side of the plane through the predictor that faces the target, and clips
--      the walk on the navigation mesh (here: a world trace the caller supplies).
-- A target that jinks is therefore predicted where it stands; one that runs straight, where it will be; one that
-- runs into a wall, at the wall. The values are aipredictionknobs/default, the only set the game ships
-- (aiglobalsettings/default names it for every demon), and its two tables. The per-demon accuracy offset
-- (FUN_1407a0b40: predictionAccuracy, set by one superheavy demon's entityDef only) is not applied.
--
-- [inferred] the tables are sampled at age / window by linear interpolation of their knots (the engine indexes
-- a baked array); weightMax, the confidence weight range and the speed scale at knob +0x44 are 1, 0..1 and 1
-- (the decl sets none of them; the constructor was not read).

local P = {}

P.KNOBS = {
  sampleWindow = 0.5, weightMin = 0, weightMax = 1,
  sampleWeights = { { 0, 1 }, { 0.196509868, 0.907166123 }, { 0.37708649, 0.617263854 },
                    { 0.53793627, 0.112377822 }, { 0.764795125, 0.0293159485 }, { 1, 0 } },
  confidenceSampleWindow = 1, confidenceWeightMax = 1, confidenceMin = 0, confidenceMax = 1,
  confidenceWeights = { { 0, 1 }, { 0.195751145, 0.996742666 }, { 0.291350543, 0.967426717 },
                        { 0.477996975, 0.73289901 }, { 0.617602408, 0.379478812 },
                        { 0.795144141, 0.140065134 }, { 1, 0 } },
  confidenceMinVDelta = 0.2, confidenceMaxVDelta = 2,
  speedScale = 1,
  step = 0.1,                 -- the walk's step, seconds
  min_interval = 1 / 60,      -- a ring takes at most one sample in this time
  ring = 128,
}

local function tbl(knots, x)
  if x <= knots[1][1] then return knots[1][2] end
  for i = 2, #knots do
    if x <= knots[i][1] then
      local a, b = knots[i - 1], knots[i]
      local span = b[1] - a[1]
      return span > 0 and a[2] + (b[2] - a[2]) * (x - a[1]) / span or b[2]
    end
  end
  return knots[#knots][2]
end

local function clamp(x, lo, hi) if x < lo then return lo elseif x > hi then return hi end return x end
local function len3(x, y, z) return math.sqrt(x * x + y * y + z * z) end

--- A ring of positions. ring = P.ring_new(); P.ring_add(ring, pos, now).
function P.ring_new() return { n = 0, head = 0, buf = {}, last = nil } end

function P.ring_add(r, p, now, K)
  K = K or P.KNOBS
  if r.last and now - r.last < K.min_interval then return false end
  r.head = r.head % K.ring + 1
  r.buf[r.head] = { x = p.x, y = p.y, z = p.z, t = now }
  r.n = math.min(r.n + 1, K.ring)
  r.last = now
  return true
end

--- The ring's samples, newest first, no older than `window` seconds before `now`.
function P.ring_recent(r, now, window, K)
  K = K or P.KNOBS
  local out = {}
  for i = 0, r.n - 1 do
    local s = r.buf[(r.head - 1 - i) % K.ring + 1]
    if not s or now - s.t > window then break end
    out[#out + 1] = s
  end
  return out
end

--- The estimate: speed (units/s), turn (deg/s, counter-clockwise positive), confidence 0..1; both already
-- scaled by the confidence as the engine stores them. samples: newest first, every sample of the longer window.
function P.estimate(samples, vcur, now, K)
  K = K or P.KNOBS
  local s1 = {}
  for _, s in ipairs(samples) do if now - s.t <= K.sampleWindow then s1[#s1 + 1] = s end end
  local cl = len3(vcur.x, vcur.y, vcur.z)
  if #s1 < 2 then return { speed = cl, turn = 0, confidence = 1, raw_speed = cl } end
  local cx, cy, cz = 0, 0, 0
  if cl > 1e-6 then cx, cy, cz = vcur.x / cl, vcur.y / cl, vcur.z / cl end
  local newest = s1[1].t
  local wsum, turn, wturn = 0, 0, 0
  local lf, ll, lu, wl = 0, 0, 0, 0             -- the mean velocity in the frame of the direction before
  local px, py, pz                               -- the direction of the pair before (a newer pair)
  local function frame(dx, dy, dz)               -- forward, left, up of a direction (idVec3::ToMat3)
    local d = math.sqrt(dx * dx + dy * dy)
    if d < 1e-6 then return 1, 0, 0, 0, 1, 0 end
    return dx, dy, dz, -dy / d, dx / d, 0
  end
  for i = 1, #s1 - 1 do
    local a, b = s1[i], s1[i + 1]
    local dt = a.t - b.t
    if dt > 0 then
      local vx, vy, vz = (a.x - b.x) / dt, (a.y - b.y) / dt, (a.z - b.z) / dt
      local vl = len3(vx, vy, vz)
      local dx, dy, dz = 0, 0, 0
      if vl > 1e-6 then dx, dy, dz = vx / vl, vy / vl, vz / vl end
      if dx * cx + dy * cy + dz * cz >= 0 then
        local w = clamp(K.weightMin + (K.weightMax - K.weightMin) * tbl(K.sampleWeights, clamp((newest - a.t) / K.sampleWindow, 0, 1)),
                        K.weightMin, K.weightMax)
        wsum = wsum + w
        if px and (px ~= 0 or py ~= 0 or pz ~= 0) then
          local dot = px * dx + py * dy + pz * dz
          if dot > 0 then
            local sign = (px * dy - py * dx) >= 0 and -1 or 1
            turn = turn + math.deg(math.acos(clamp(dot, -1, 1))) * sign * w / dt
            wturn = wturn + w
            local fx, fy, fz, lx, ly, lz = frame(px, py, pz)
            lf = lf + (vx * fx + vy * fy + vz * fz) * w
            ll = ll + (vx * lx + vy * ly + vz * lz) * w
            lu = lu + vz * w * 0                     -- the up row is not used by the speed or the confidence
            wl = wl + w
          end
        end
        px, py, pz = dx, dy, dz
      end
    end
  end
  if wl > 0 then lf, ll = lf / wl, ll / wl end
  if wturn > 0 then turn = turn / wturn end
  local raw = math.sqrt(lf * lf + ll * ll)
  -- confidence over the longer window
  local conf = 0
  if #samples > 1 and raw > 1e-6 then
    local acc, wacc = 0, 0
    px, py, pz = nil, nil, nil
    local newest2 = samples[1].t
    for i = 1, #samples - 1 do
      local a, b = samples[i], samples[i + 1]
      local dt = a.t - b.t
      if dt > 0 and now - a.t <= K.confidenceSampleWindow then
        local vx, vy, vz = (a.x - b.x) / dt, (a.y - b.y) / dt, (a.z - b.z) / dt
        local vl = len3(vx, vy, vz)
        local dx, dy, dz = 0, 0, 0
        if vl > 1e-6 then dx, dy, dz = vx / vl, vy / vl, vz / vl end
        if px and (px ~= 0 or py ~= 0 or pz ~= 0) then
          local w = clamp(K.confidenceMin + (K.confidenceMax - K.confidenceMin)
                          * tbl(K.confidenceWeights, clamp((newest2 - a.t) / K.confidenceSampleWindow, 0, 1)),
                          K.confidenceMin, K.confidenceMax)
          local fx, fy, fz, lx, ly, lz = frame(px, py, pz)
          local df = (vx * fx + vy * fy + vz * fz) - lf
          local dl = (vx * lx + vy * ly + vz * lz) - ll
          acc = acc + math.sqrt(df * df + dl * dl) / raw * w
          wacc = wacc + w
        end
        px, py, pz = dx, dy, dz
      end
    end
    local c = acc / (wacc ~= 0 and wacc or 1)
    if c < K.confidenceMinVDelta then conf = 1
    elseif c <= K.confidenceMaxVDelta then conf = 1 - (c - K.confidenceMinVDelta) / (K.confidenceMaxVDelta - K.confidenceMinVDelta)
    else conf = 0 end
  end
  conf = clamp(conf * K.confidenceWeightMax + (1 - K.confidenceWeightMax), 0, 1)
  return { speed = raw * conf * K.speedScale, turn = turn * conf, confidence = conf, raw_speed = raw }
end

--- The walk (FUN_140821960): from pos along the current velocity's 2D direction, 0.1 s steps, each turned by
-- turn x 0.1 degrees; the height is the target's own.
function P.extrapolate(pos, vcur, est, seconds, K)
  K = K or P.KNOBS
  local d = math.sqrt(vcur.x * vcur.x + vcur.y * vcur.y)
  if seconds <= 0 or d < 1e-6 or est.speed <= 0 then return { x = pos.x, y = pos.y, z = pos.z } end
  local sx, sy = vcur.x / d * est.speed * K.step, vcur.y / d * est.speed * K.step
  local a = math.rad(est.turn * K.step)
  local ca, sa = math.cos(a), math.sin(a)
  local x, y = pos.x, pos.y
  local t, limit = 0, (seconds > K.step) and (seconds - K.step) or 0
  while t < limit do
    t = t + K.step
    x, y = x + sx, y + sy
    sx, sy = sx * ca - sy * sa, sx * sa + sy * ca
  end
  return { x = x + sx, y = y + sy, z = pos.z }
end

--- The whole prediction. o: { samples (newest first), pos, velocity, now, seconds, from (the predictor's
-- position, optional), clip (function(from, to) -> the point a walk from..to reaches, optional) }.
function P.predict(o, K)
  K = K or P.KNOBS
  local est = P.estimate(o.samples or {}, o.velocity, o.now, K)
  local p = P.extrapolate(o.pos, o.velocity, est, o.seconds, K)
  if o.from then
    -- the target is not predicted behind the plane through the predictor that faces it
    local nx, ny, nz = o.pos.x - o.from.x, o.pos.y - o.from.y, o.pos.z - o.from.z
    local l = len3(nx, ny, nz)
    if l > 1e-6 then
      nx, ny, nz = nx / l, ny / l, nz / l
      local side = (p.x - o.from.x) * nx + (p.y - o.from.y) * ny + (p.z - o.from.z) * nz
      if side < 0 then p = { x = p.x - side * nx, y = p.y - side * ny, z = p.z - side * nz } end
    end
  end
  if o.clip then p = o.clip(o.pos, p) or p end
  return p, est
end

return P
