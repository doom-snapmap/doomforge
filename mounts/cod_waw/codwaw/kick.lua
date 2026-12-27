-- T4 camera and first-person weapon recoil are independent angle/velocity pairs.
local M = {}
local abs, min, max = math.abs, math.min, math.max

local function clamp(x, lo, hi) return max(lo, min(hi, x)) end
local function sign(x) return x > 0 and 1 or x < 0 and -1 or 0 end
local function lerp(a, b, t) return a + (b - a) * t end

local function gun_axis(a, dt, limit, accel, cap, decay, drag)
    local pos, speed = a[1], a[2]
    if abs(pos) < .25 and abs(speed) < 1 then a[1], a[2] = 0, 0; return end
    pos = pos + speed * dt
    if pos > limit then pos, speed = limit, min(speed, 0)
    elseif pos < -limit then pos, speed = -limit, max(speed, 0) end
    speed = speed - sign(pos) * accel * dt
    speed = speed * (1 - decay * dt)
    speed = sign(speed) * max(0, abs(speed) - drag * dt)
    a[1], a[2] = pos, clamp(speed, -cap, cap)
end

local function view_axis(a, dt, center)
    local pos, speed = a[1], a[2]
    if pos == 0 and speed == 0 then return end
    speed = speed - sign(pos) * center * dt
    local delta = speed * dt
    if delta * pos < 0 then delta = delta * .06 end
    local next_pos = pos + delta
    if pos * next_pos < 0 or next_pos == 0 then pos, speed = 0, 0
    elseif abs(next_pos) > 10 then pos, speed = sign(next_pos) * 10, 0
    else pos = next_pos end
    a[1], a[2] = pos, speed
end

local function back_axis(a, dt, max_back)
    local pos, speed = a[1], a[2]
    if abs(pos) < .01 and abs(speed) < .05 then a[1], a[2] = 0, 0; return end
    pos = pos + speed * dt
    if pos > max_back then pos, speed = max_back, min(speed, 0)
    elseif pos < 0 then pos, speed = 0, max(speed, 0) end
    speed = speed - pos * 165 * dt
    speed = speed * max(0, 1 - 18 * dt)
    a[1], a[2] = pos, clamp(speed, -32, 32)
end

function M.new(weapon, shot, t)
    return {weapon=weapon, shot=shot, time=t, last_shot=-10, burst=0,
            gun={{0,0},{0,0}}, view={{0,0},{0,0},{0,0}}, back={0,0}}
end

function M.advance(s, r, zoom, duration)
    local function value(k) return lerp(r.hip[k], r.ads[k], zoom) end
    local accel, cap, decay, drag = value("accel"), value("max_speed"), value("decay"), value("drag")
    local center = value("center")
    local max_back = lerp(1.05, 0.28, zoom)
    while duration > 0 do
        local dt = min(.005, duration)
        gun_axis(s.gun[1], dt, r.max_pitch, accel, cap, decay, drag)
        gun_axis(s.gun[2], dt, r.max_yaw, accel, cap, decay, drag)
        for i=1,3 do view_axis(s.view[i], dt, center) end
        back_axis(s.back, dt, max_back)
        duration = duration - dt
    end
end

function M.shot(s, r, zoom, t, random)
    if t - s.last_shot > r.interval * 1.5 then s.burst = 0 end
    local view = zoom >= 1 and r.ads or r.hip
    local gun = zoom > 0 and r.ads or r.hip
    local scale = s.burst < view.reduced_bullets and view.reduced_percent * .01 or 1
    local pitch = lerp(view.vp0, view.vp1, random()) * scale
    local yaw = lerp(view.vy0, view.vy1, random()) * scale
    s.view[1][2], s.view[2][2], s.view[3][2] = -pitch, yaw, -.5 * yaw
    s.gun[1][2] = s.gun[1][2] + lerp(gun.gp0, gun.gp1, random()) * scale
    s.gun[2][2] = s.gun[2][2] + lerp(gun.gy0, gun.gy1, random()) * scale
    local ads_damp = lerp(1.0, 0.28, zoom)
    local kick_mag = clamp(7 + abs(pitch) * 0.22, 7, 16) * ads_damp
    s.back[2] = clamp(s.back[2] + kick_mag, 0, 22 * ads_damp)
    s.burst, s.last_shot = s.burst + 1, t
end

function M.step(s, r, zoom, count, t)
    local delta = t - s.time
    local shots = count - s.shot
    if delta < 0 or delta > 1 or shots < 0 or shots > 120 then
        return nil, true
    end
    for i=1,shots do
        local stamp = max(s.time, t - (shots-i) * r.interval)
        M.advance(s, r, zoom, stamp - s.time)
        M.shot(s, r, zoom, stamp, math.random)
        s.time = stamp
    end
    M.advance(s, r, zoom, t - s.time)
    s.time, s.shot = t, count
    local p, y, roll = s.view[1][1], s.view[2][1], s.view[3][1]
    local gp, gy = s.gun[1][1], s.gun[2][1]
    local back = s.back[1]
    local max_back = lerp(1.05, 0.28, zoom)
    local clamped_back = min(back, max_back)
    return {p=p, y=y, roll=roll, gp=gp, gy=gy, back=clamped_back}, false
end

function M.frame(s, r, zoom, count, t, base, native_kick)
    local k, reset = M.step(s, r, zoom, count, t)
    if reset or not k then return nil, reset end
    local p, y, roll, gp, gy, clamped_back = k.p, k.y, k.roll, k.gp, k.gy, k.back
    if p == 0 and y == 0 and roll == 0 and gp == 0 and gy == 0 and clamped_back == 0 then return end
    local ads_climb = lerp(1.0, 0.45, zoom)
    if native_kick then
        -- Native idPlayer::weaponKickComponent already drives camera, hands base axis,
        -- and actual bullet/projectile fire direction in unison. Supply only local
        -- weapon kickback and tightly clamped backward translation (zero double-kick).
        if gp == 0 and gy == 0 and clamped_back == 0 then return end
        return {hands_angles={pitch=gp - clamped_back * 1.45 * ads_climb, yaw=gy, roll=gy * 0.45},
                hands_offset={x=-clamped_back, y=0, z=clamped_back * 0.14 * ads_climb}}
    end
    -- Fallback when native set_view_kick is unavailable (e.g. remote MP client):
    local h_pitch = p + gp - clamped_back * 1.45 * ads_climb
    local h_yaw = y + gy
    local h_roll = roll + gy * 0.45
    return {angles={pitch=base.pitch+p, yaw=base.yaw+y, roll=base.roll+roll},
            hands_angles={pitch=h_pitch, yaw=h_yaw, roll=h_roll},
            hands_offset={x=-clamped_back, y=0, z=clamped_back * 0.14 * ads_climb}}
end

return M
